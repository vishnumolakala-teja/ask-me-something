import json
import logging
import os
import time
from functools import lru_cache
from typing import Any, cast

from prometheus_client import start_http_server

from .chunking import Strategy, chunk_sections
from .config import settings
from .db import engine, one, run
from .embeddings import BGE
from .metrics import JOBS, STAGE_TIME
from .parsing import InvalidDocument, parse

logger = logging.getLogger(__name__)


@lru_cache
def embedder() -> BGE:
    config = settings()
    return BGE(config.embedding_model, config.embedding_revision)


def claim() -> dict[str, Any] | None:
    with engine().begin() as conn:
        run(
            conn,
            """UPDATE ingestion_jobs SET status='failed', lease_id=NULL,
            error='Worker retry limit exceeded' WHERE status='running'
            AND lease_until < now() AND attempts >= 3""",
        )
        return one(
            conn,
            """WITH next_job AS (
            SELECT id FROM ingestion_jobs WHERE
            (status='queued' AND available_at <= now()) OR
            (status='running' AND lease_until < now() AND attempts < 3)
            ORDER BY available_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
        ), claimed AS (
            UPDATE ingestion_jobs j SET status='running', attempts=attempts+1,
            lease_id=gen_random_uuid(), lease_until=now()+interval '20 minutes'
            FROM next_job WHERE j.id=next_job.id RETURNING j.*
        ) SELECT claimed.*, d.content, d.file_type FROM claimed
          JOIN documents d ON d.id=claimed.document_id""",
        )


def publish(job, chunks, vectors, model: str):
    with engine().begin() as conn:
        doc = one(conn, "SELECT id FROM documents WHERE id=:id FOR UPDATE", id=job["document_id"])
        if doc is None:
            return
        active = one(
            conn,
            """SELECT id FROM ingestion_jobs
            WHERE id=:id AND status='running' AND lease_id=:lease FOR UPDATE""",
            id=job["id"],
            lease=job["lease_id"],
        )
        if active is None:
            return
        run(conn, "DELETE FROM chunks WHERE document_id=:id", id=doc["id"])
        for ordinal, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
            chunk_id = run(
                conn,
                """INSERT INTO chunks(document_id, ordinal, body, page, heading)
                VALUES (:id,:ordinal,:body,:page,:heading) RETURNING id""",
                id=doc["id"],
                ordinal=ordinal,
                body=chunk.text,
                page=chunk.page,
                heading=chunk.heading,
            ).scalar_one()
            run(
                conn,
                """INSERT INTO embeddings VALUES (:id, :model, CAST(:vector AS vector))""",
                id=chunk_id,
                model=model,
                vector=json.dumps(vector),
            )
        run(conn, "UPDATE documents SET indexed_at=now() WHERE id=:id", id=doc["id"])
        run(
            conn,
            """UPDATE ingestion_jobs SET status='complete', lease_id=NULL, error=NULL
            WHERE id=:id""",
            id=job["id"],
        )
    JOBS.labels("complete").inc()


def process(job):
    try:
        with STAGE_TIME.labels("ingestion").time():
            source = parse(job["content"], job["file_type"])
            options = job["options"]
            provider = embedder()
            chunks = chunk_sections(
                source,
                provider.offsets,
                options["chunk_size"],
                options["chunk_overlap"],
                cast(Strategy, options["chunk_strategy"]),
            )
            if not chunks or len(chunks) > 5000:
                raise InvalidDocument("Document must yield between 1 and 5000 chunks")
            with STAGE_TIME.labels("embedding").time():
                vectors = provider.documents([chunk.text for chunk in chunks])
            publish(job, chunks, vectors, provider.identity)
    except Exception as exc:
        retry = job["attempts"] < 3 and not isinstance(exc, InvalidDocument)
        status = "queued" if retry else "failed"
        error = str(exc) if isinstance(exc, InvalidDocument) else "Indexing failed"
        with engine().begin() as conn:
            run(
                conn,
                """UPDATE ingestion_jobs SET status=:status, error=:error, lease_id=NULL,
                available_at=now()+(:delay * interval '1 second')
                WHERE id=:id AND lease_id=:lease""",
                status=status,
                error=error,
                delay=2 ** job["attempts"],
                id=job["id"],
                lease=job["lease_id"],
            )
        logger.warning("ingestion_failed job=%s kind=%s", job["id"], type(exc).__name__)
        JOBS.labels(status).inc()


def main():
    logging.basicConfig(level=logging.INFO)
    port = int(os.getenv("RAG_WORKER_METRICS_PORT", "0"))
    if port:
        start_http_server(port, addr=os.getenv("RAG_WORKER_METRICS_HOST", "127.0.0.1"))
    while True:
        try:
            job = claim()
            if job is None:
                time.sleep(1)
            else:
                process(job)
        except Exception as exc:
            logger.warning("worker_unavailable kind=%s", type(exc).__name__)
            time.sleep(5)


if __name__ == "__main__":
    main()
