import json
import logging
import re
from collections import OrderedDict
from threading import Lock
from time import monotonic
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from fastapi import Query as Parameter
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .auth import PASSWORDS, Owner, secret, token, verify_password
from .config import settings
from .db import engine, many, one, run
from .documents import audit, owned_base, require
from .documents import router as documents_router
from .generation import INSUFFICIENT, Ollama, generate
from .metrics import DB_READY, HTTP_TIME, QUEUE, REQUESTS
from .retrieval import retrieve
from .schemas import Answer, BaseCreate, Citation, Credentials, Feedback, Query, RetrievalRequest

app = FastAPI(title="RAG Knowledge Platform", version="0.1.0")
api = APIRouter(prefix="/v1")
api.include_router(documents_router)
logger = logging.getLogger("uvicorn.error")
RATES: OrderedDict[str, tuple[int, int]] = OrderedDict()
RATE_LOCK = Lock()


def fail(request: Request, status: int, detail: str, headers=None):
    return JSONResponse(
        {"error": {"message": detail, "request_id": request.state.request_id}},
        status_code=status,
        headers=headers,
    )


@app.middleware("http")
async def observation(request: Request, call_next):
    request.state.request_id = str(uuid4())
    start = monotonic()
    response = None
    if request.url.path.startswith("/v1/"):
        conf = settings()
        ip = request.client.host if request.client else "unknown"
        auth_route = request.url.path in {"/v1/auth/login", "/v1/auth/register"}
        key = f"{ip}:{auth_route}"
        ceiling = min(12, conf.rate_per_minute) if auth_route else conf.rate_per_minute
        minute = int(start // 60)
        with RATE_LOCK:
            previous, count = RATES.get(key, (minute, 0))
            count = count + 1 if previous == minute else 1
            RATES[key] = (minute, count)
            RATES.move_to_end(key)
            if len(RATES) > 10000:
                RATES.popitem(last=False)
        if count > ceiling:
            response = fail(request, 429, "Rate limit exceeded", {"Retry-After": "60"})
        if request.url.path == "/v1/documents" and request.method == "POST":
            declared = request.headers.get("content-length", "")
            if not declared.isdecimal():
                response = fail(request, 411, "Content-Length required for uploads")
            elif len(declared) > 10 or int(declared) > conf.max_upload_bytes * 2 + 65536:
                response = fail(request, 413, "Request body exceeds upload limit")
    if response is None:
        try:
            response = await call_next(request)
        except Exception as exc:
            logger.error(
                "request_failed id=%s kind=%s", request.state.request_id, type(exc).__name__
            )
            response = fail(request, 500, "Internal server error")
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    route = getattr(request.scope.get("route"), "path", "unmatched")
    elapsed = monotonic() - start
    HTTP_TIME.observe(elapsed)
    REQUESTS.labels(route, response.status_code).inc()
    logger.info(
        json.dumps(
            {
                "request_id": request.state.request_id,
                "route": route,
                "status": response.status_code,
                "duration_ms": round(elapsed * 1000),
            }
        )
    )
    return response


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    return fail(request, exc.status_code, str(exc.detail), exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return fail(request, 422, "Request parameters are invalid")


@app.exception_handler(SQLAlchemyError)
async def db_error(request: Request, exc: SQLAlchemyError):
    logger.warning("database_error id=%s kind=%s", request.state.request_id, type(exc).__name__)
    return fail(request, 503, "Database unavailable")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    try:
        with engine().connect() as conn:
            pending = run(
                conn,
                """SELECT count(*) FROM ingestion_jobs
                WHERE status IN ('queued','running')""",
            ).scalar_one()
        QUEUE.set(pending)
        DB_READY.set(1)
        return {"status": "ready", "database": "ready"}
    except SQLAlchemyError as exc:
        DB_READY.set(0)
        raise HTTPException(503, "Database unavailable or migrations pending") from exc


@app.get("/metrics", include_in_schema=False)
def metrics():
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


@api.post("/auth/register", status_code=201)
def register(body: Credentials):
    secret()
    if not settings().allow_registration:
        raise HTTPException(403, "Registration is disabled")
    digest = PASSWORDS.hash(body.password)
    try:
        with engine().begin() as conn:
            id = run(
                conn,
                "INSERT INTO users(email,password_hash) VALUES (:email,:hash) RETURNING id",
                email=body.email.casefold(),
                hash=digest,
            ).scalar_one()
            audit(conn, id, "user.register", id)
    except IntegrityError as exc:
        raise HTTPException(409, "Account already exists") from exc
    return {"access_token": token(id), "token_type": "bearer"}


@api.post("/auth/login")
def login(body: Credentials):
    secret()
    with engine().connect() as conn:
        user = one(
            conn,
            "SELECT id,password_hash FROM users WHERE email=:email",
            email=body.email.casefold(),
        )
    if not verify_password(user["password_hash"] if user else None, body.password) or not user:
        raise HTTPException(401, "Invalid email or password")
    with engine().begin() as conn:
        audit(conn, user["id"], "user.login", user["id"])
    return {"access_token": token(user["id"]), "token_type": "bearer"}


@api.post("/knowledge-bases", status_code=201)
def create_base(owner: Owner, body: BaseCreate):
    try:
        with engine().begin() as conn:
            row = require(
                one(
                    conn,
                    """INSERT INTO knowledge_bases(owner_id,name)
                VALUES (:owner,:name) RETURNING id,name,created_at""",
                    owner=owner,
                    name=body.name.strip(),
                )
            )
            audit(conn, owner, "knowledge_base.create", row["id"])
            return row
    except IntegrityError as exc:
        raise HTTPException(409, "Knowledge base already exists") from exc


@api.get("/knowledge-bases")
def bases(owner: Owner, limit: int = Parameter(50, ge=1, le=100), offset: int = Parameter(0, ge=0)):
    with engine().connect() as conn:
        return many(
            conn,
            """SELECT id,name,created_at FROM knowledge_bases WHERE owner_id=:owner
            ORDER BY created_at DESC,id LIMIT :limit OFFSET :offset""",
            owner=owner,
            limit=limit,
            offset=offset,
        )


@api.delete("/knowledge-bases/{id}", status_code=204)
def delete_base(owner: Owner, id: UUID):
    with engine().begin() as conn:
        require(
            one(
                conn,
                """DELETE FROM knowledge_bases WHERE owner_id=:owner AND id=:id
            RETURNING id""",
                owner=owner,
                id=id,
            )
        )
        audit(conn, owner, "knowledge_base.delete", id)


def options(body: RetrievalRequest):
    if body.rerank and not settings().reranker_model:
        raise HTTPException(422, "No reranker is configured")


@api.post("/retrieve", response_model=list[Citation])
def get_retrieval(owner: Owner, body: RetrievalRequest):
    options(body)
    with engine().connect() as conn:
        owned_base(conn, body.kb_id, owner)
        return [Citation(excerpt=row["body"], **row) for row in retrieve(conn, owner, body)]


def owned_conversation(conn, owner, id, kb_id=None):
    return require(
        one(
            conn,
            """SELECT c.id,c.kb_id,c.title,c.created_at FROM conversations c
        JOIN knowledge_bases k ON k.id=c.kb_id WHERE c.id=:id AND k.owner_id=:owner
        AND (CAST(:kb AS uuid) IS NULL OR c.kb_id=:kb)""",
            id=id,
            owner=owner,
            kb=kb_id,
        )
    )


def answer(owner: UUID, body: Query) -> Answer:
    options(body)
    conf = settings()
    if body.model not in {None, conf.ollama_model}:
        raise HTTPException(422, "Requested model is not enabled")
    with engine().connect() as conn:
        owned_base(conn, body.kb_id, owner)
        search = body
        if body.conversation_id:
            owned_conversation(conn, owner, body.conversation_id, body.kb_id)
            if re.search(r"\b(it|they|them|that|those|there|its|this)\b", body.question, re.I):
                previous = one(
                    conn,
                    """SELECT question FROM messages WHERE conversation_id=:id
                    ORDER BY created_at DESC,id DESC LIMIT 1""",
                    id=body.conversation_id,
                )
                if previous:
                    search = body.model_copy(
                        update={"question": (body.question + " " + previous["question"])[:1200]}
                    )
        hits = retrieve(conn, owner, search)
    try:
        result, citations, completion = generate(Ollama(), body.question, hits, body.temperature)
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        raise HTTPException(503, "Local inference unavailable") from exc
    with engine().begin() as conn:
        owned_base(conn, body.kb_id, owner, lock=True)
        # Confirm that chunks still exist after generation. A delete/reindex may have won.
        for source in citations:
            current = one(
                conn,
                """SELECT c.id FROM chunks c JOIN documents d ON d.id=c.document_id
                WHERE c.id=:id AND d.kb_id=:kb FOR SHARE OF c,d""",
                id=source.chunk_id,
                kb=body.kb_id,
            )
            if current is None:
                raise HTTPException(409, "A source changed during generation. Retry the question.")
        conversation = body.conversation_id
        if conversation:
            owned_conversation(conn, owner, conversation, body.kb_id)
        else:
            conversation = run(
                conn,
                """INSERT INTO conversations(kb_id,title) VALUES (:kb,:title)
                RETURNING id""",
                kb=body.kb_id,
                title=body.question[:90],
            ).scalar_one()
        id = run(
            conn,
            """INSERT INTO messages(conversation_id,question,answer,citations)
            VALUES (:conversation,:question,:answer,CAST(:citations AS jsonb)) RETURNING id""",
            conversation=conversation,
            question=body.question,
            answer=result,
            citations=json.dumps([source.model_dump(mode="json") for source in citations]),
        ).scalar_one()
        run(
            conn,
            """INSERT INTO usage_metrics(owner_id, model, input_tokens, output_tokens)
            VALUES (:owner,:model,:inputs,:outputs)""",
            owner=owner,
            model=conf.ollama_model,
            inputs=completion.input_tokens,
            outputs=completion.output_tokens,
        )
    return Answer(
        answer=result,
        citations=citations,
        unsupported=result == INSUFFICIENT,
        conversation_id=conversation,
        message_id=id,
    )


@api.post("/query", response_model=Answer)
def query(owner: Owner, body: Query):
    return answer(owner, body)


@api.post("/query/stream", response_class=StreamingResponse)
def query_stream(owner: Owner, body: Query):
    options(body)
    with engine().connect() as conn:
        owned_base(conn, body.kb_id, owner)
        if body.conversation_id:
            owned_conversation(conn, owner, body.conversation_id, body.kb_id)

    def events():
        yield 'event: status\ndata: {"state":"generating"}\n\n'
        try:
            result = answer(owner, body)
        except HTTPException as exc:
            yield f"event: error\ndata: {json.dumps({'message': exc.detail})}\n\n"
            return
        except Exception as exc:
            logger.warning("stream_failed kind=%s", type(exc).__name__)
            yield 'event: error\ndata: {"message":"Query processing failed"}\n\n'
            return
        for i in range(0, len(result.answer), 64):
            payload = json.dumps({"text": result.answer[i : i + 64]})
            yield f"event: delta\ndata: {payload}\n\n"
        yield f"event: answer\ndata: {result.model_dump_json()}\n\n"

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )


@api.get("/conversations")
def conversations(
    owner: Owner, limit: int = Parameter(50, ge=1, le=100), offset: int = Parameter(0, ge=0)
):
    with engine().connect() as conn:
        return many(
            conn,
            """SELECT c.id,c.kb_id,c.title,c.created_at FROM conversations c
            JOIN knowledge_bases k ON k.id=c.kb_id WHERE k.owner_id=:owner
            ORDER BY c.created_at DESC,c.id LIMIT :limit OFFSET :offset""",
            owner=owner,
            limit=limit,
            offset=offset,
        )


@api.get("/conversations/{id}")
def history(
    owner: Owner,
    id: UUID,
    limit: int = Parameter(50, ge=1, le=100),
    offset: int = Parameter(0, ge=0),
):
    with engine().connect() as conn:
        item = owned_conversation(conn, owner, id)
        messages = many(
            conn,
            """SELECT id,question,answer,citations,created_at,
            EXISTS(SELECT 1 FROM jsonb_array_elements(citations) source
                WHERE NOT EXISTS(SELECT 1 FROM chunks c WHERE c.id=CAST(source->>'chunk_id' AS uuid)
                )) AS source_changed FROM messages WHERE conversation_id=:id
            ORDER BY created_at DESC,id DESC LIMIT :limit OFFSET :offset""",
            id=id,
            limit=limit,
            offset=offset,
        )
        for message in messages:
            if message.pop("source_changed"):
                message.update(answer="A cited source was deleted or reindexed.", citations=[])
        return dict(item, messages=list(reversed(messages)))


@api.delete("/conversations/{id}", status_code=204)
def delete_conversation(owner: Owner, id: UUID):
    with engine().begin() as conn:
        require(
            one(
                conn,
                """DELETE FROM conversations c USING knowledge_bases k
            WHERE c.kb_id=k.id AND k.owner_id=:owner AND c.id=:id RETURNING c.id""",
                owner=owner,
                id=id,
            )
        )
        audit(conn, owner, "conversation.delete", id)


@api.post("/feedback", status_code=204)
def feedback(owner: Owner, body: Feedback):
    with engine().begin() as conn:
        require(
            one(
                conn,
                """INSERT INTO feedback(message_id,rating)
            SELECT m.id,:rating FROM messages m JOIN conversations c ON m.conversation_id=c.id
            JOIN knowledge_bases k ON k.id=c.kb_id WHERE k.owner_id=:owner AND m.id=:id
            ON CONFLICT(message_id) DO UPDATE SET rating=excluded.rating RETURNING message_id""",
                owner=owner,
                id=body.message_id,
                rating=body.rating,
            )
        )


@api.get("/usage")
def usage(owner: Owner):
    with engine().connect() as conn:
        return one(
            conn,
            """SELECT
            (SELECT count(*) FROM knowledge_bases WHERE owner_id=:owner) AS knowledge_bases,
            (SELECT count(*) FROM documents d JOIN knowledge_bases k ON d.kb_id=k.id
                WHERE k.owner_id=:owner) AS documents,
            (SELECT count(*) FROM chunks c JOIN documents d ON c.document_id=d.id
                JOIN knowledge_bases k ON d.kb_id=k.id WHERE k.owner_id=:owner) AS chunks,
            (SELECT count(*) FROM ingestion_jobs j JOIN documents d ON j.document_id=d.id
                JOIN knowledge_bases k ON d.kb_id=k.id WHERE k.owner_id=:owner
                AND j.status IN ('queued','running')) AS active_jobs,
            coalesce(sum(input_tokens),0) AS input_tokens,
            coalesce(sum(output_tokens),0) AS output_tokens, count(*) AS queries
            FROM usage_metrics WHERE owner_id=:owner""",
            owner=owner,
        )


@api.get("/capabilities")
def capabilities(owner: Owner):
    conf = settings()
    return {"provider": "ollama", "model": conf.ollama_model, "reranker": bool(conf.reranker_model)}


app.include_router(api)
