import hashlib
from pathlib import PurePosixPath
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from .auth import Owner
from .chunking import Strategy
from .config import settings
from .db import engine, many, one, run
from .parsing import InvalidDocument, file_type
from .schemas import ChunkOptions

router = APIRouter()
DOC = """SELECT d.id, d.kb_id, d.filename, d.file_type, d.version, d.content_hash,
d.created_at, d.indexed_at, j.id AS job_id, j.status, j.error,
(SELECT count(*) FROM chunks c WHERE c.document_id=d.id) AS chunks
FROM documents d JOIN knowledge_bases k ON k.id=d.kb_id
LEFT JOIN LATERAL (SELECT id,status,error FROM ingestion_jobs WHERE document_id=d.id
ORDER BY created_at DESC,id DESC LIMIT 1) j ON true WHERE k.owner_id=:owner"""


def require(row):
    if row is None:
        raise HTTPException(404, "Resource not found")
    return row


def audit(conn, owner, action, target):
    run(
        conn,
        "INSERT INTO audit_logs(owner_id,action,target) VALUES (:owner,:action,:target)",
        owner=owner,
        action=action,
        target=target,
    )


def owned_base(conn, kb, owner, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    return require(
        one(
            conn,
            "SELECT id FROM knowledge_bases WHERE id=:id AND owner_id=:owner" + suffix,
            id=kb,
            owner=owner,
        )
    )


@router.post("/documents", status_code=202)
def upload(
    owner: Owner,
    kb_id: UUID = Form(),
    files: list[UploadFile] = File(),
    chunk_size: int = Form(400),
    chunk_overlap: int = Form(60),
    chunk_strategy: Strategy = Form("recursive"),
):
    conf = settings()
    if not 1 <= len(files) <= 10:
        raise HTTPException(422, "Upload between one and ten files")
    try:
        options = ChunkOptions(
            chunk_size=chunk_size, chunk_overlap=chunk_overlap, chunk_strategy=chunk_strategy
        )
    except ValidationError as exc:
        raise HTTPException(422, "Invalid chunking options") from exc
    uploads = []
    total = 0
    for file in files:
        filename = PurePosixPath((file.filename or "").replace(chr(92), "/")).name
        if not filename or len(filename) > 240 or any(ord(char) < 32 for char in filename):
            raise HTTPException(422, "Invalid filename")
        try:
            kind = file_type(filename)
        except InvalidDocument as exc:
            raise HTTPException(415, str(exc)) from exc
        raw = file.file.read(conf.max_upload_bytes + 1)
        total += len(raw)
        if len(raw) > conf.max_upload_bytes or total > conf.max_upload_bytes * 2:
            raise HTTPException(413, "File or batch exceeds upload limit")
        if not raw:
            raise HTTPException(422, "File is empty")
        if (kind == "pdf" and not raw.startswith(b"%PDF-")) or (
            kind == "docx" and not raw.startswith(b"PK\x03\x04")
        ):
            raise HTTPException(422, "File signature does not match its extension")
        uploads.append((filename, kind, raw))
    records = []
    with engine().begin() as conn:
        owned_base(conn, kb_id, owner, lock=True)
        for filename, kind, raw in uploads:
            digest = hashlib.sha256(raw).hexdigest()
            existing = one(
                conn,
                """SELECT id FROM documents WHERE kb_id=:kb AND content_hash=:hash""",
                kb=kb_id,
                hash=digest,
            )
            if existing:
                records.append(dict(existing, duplicate=True))
                continue
            document_id = run(
                conn,
                """INSERT INTO documents(
                kb_id, filename, file_type, content, content_hash, version)
                SELECT :kb,:name,:kind,:raw,:hash,coalesce(max(version),0)+1 FROM documents
                WHERE kb_id=:kb AND filename=:name RETURNING id""",
                kb=kb_id,
                name=filename,
                kind=kind,
                raw=raw,
                hash=digest,
            ).scalar_one()
            job_id = enqueue(conn, document_id, options)
            audit(conn, owner, "document.upload", document_id)
            records.append({"id": document_id, "job_id": job_id, "duplicate": False})
    return records


def enqueue(conn, document_id, options: ChunkOptions) -> UUID:
    return run(
        conn,
        """INSERT INTO ingestion_jobs(document_id,options)
        VALUES (:id,CAST(:options AS jsonb)) RETURNING id""",
        id=document_id,
        options=options.model_dump_json(),
    ).scalar_one()


@router.get("/documents")
def documents(
    owner: Owner,
    kb_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    search: str = Query("", max_length=240),
):
    with engine().connect() as conn:
        owned_base(conn, kb_id, owner)
        return many(
            conn,
            DOC
            + """ AND d.kb_id=:kb AND strpos(lower(d.filename),lower(:search))>0
            ORDER BY d.created_at DESC, d.id LIMIT :limit OFFSET :offset""",
            owner=owner,
            kb=kb_id,
            search=search,
            limit=limit,
            offset=offset,
        )


@router.get("/documents/{id}")
def document(owner: Owner, id: UUID):
    with engine().connect() as conn:
        return require(one(conn, DOC + " AND d.id=:id", owner=owner, id=id))


@router.delete("/documents/{id}", status_code=204)
def delete_document(owner: Owner, id: UUID):
    with engine().begin() as conn:
        require(
            one(
                conn,
                """DELETE FROM documents d USING knowledge_bases k
            WHERE d.kb_id=k.id AND k.owner_id=:owner AND d.id=:id RETURNING d.id""",
                owner=owner,
                id=id,
            )
        )
        audit(conn, owner, "document.delete", id)


@router.post("/documents/{id}/reindex", status_code=202)
def reindex(owner: Owner, id: UUID, options: ChunkOptions):
    try:
        with engine().begin() as conn:
            require(
                one(
                    conn,
                    """SELECT d.id FROM documents d JOIN knowledge_bases k ON k.id=d.kb_id
                WHERE d.id=:id AND k.owner_id=:owner FOR UPDATE OF d""",
                    owner=owner,
                    id=id,
                )
            )
            job_id = enqueue(conn, id, options)
            audit(conn, owner, "document.reindex", id)
            return {"job_id": job_id}
    except IntegrityError as exc:
        raise HTTPException(409, "An ingestion job already exists") from exc


@router.get("/ingestion-jobs/{id}")
def ingestion_job(owner: Owner, id: UUID):
    with engine().connect() as conn:
        return require(
            one(
                conn,
                """SELECT j.id,j.document_id,j.status,j.attempts,j.error,
            j.created_at FROM ingestion_jobs j JOIN documents d ON d.id=j.document_id
            JOIN knowledge_bases k ON k.id=d.kb_id WHERE k.owner_id=:owner AND j.id=:id""",
                owner=owner,
                id=id,
            )
        )
