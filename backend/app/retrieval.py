import json
from functools import lru_cache
from typing import Any
from uuid import UUID

from sqlalchemy import Connection

from .config import settings
from .db import many
from .metrics import STAGE_TIME
from .schemas import RetrievalRequest
from .worker import embedder

BASE = """SELECT c.id AS chunk_id, c.body, c.page, c.heading, d.id AS document_id,
d.filename, d.version, d.file_type {score}
FROM knowledge_bases k JOIN documents d ON d.kb_id=k.id
JOIN chunks c ON c.document_id=d.id {join}
WHERE k.owner_id=:owner AND k.id=:kb AND d.indexed_at IS NOT NULL
AND (CAST(:document AS uuid) IS NULL OR d.id=:document)
AND (CAST(:file_type AS text) IS NULL OR d.file_type=:file_type)
AND (CAST(:version AS integer) IS NULL OR d.version=:version)
AND (CAST(:version AS integer) IS NOT NULL OR CAST(:document AS uuid) IS NOT NULL OR NOT EXISTS (
    SELECT 1 FROM documents newer WHERE newer.kb_id=d.kb_id
    AND newer.filename=d.filename AND newer.version>d.version AND newer.indexed_at IS NOT NULL
)) {filter}
ORDER BY score DESC, c.id LIMIT :limit"""


def fuse(*rankings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    scores: dict = {}
    rows: dict = {}
    for ranking in rankings:
        for rank, row in enumerate(ranking, 1):
            key = row["chunk_id"]
            rows[key] = row
            scores[key] = scores.get(key, 0.0) + 1 / (60 + rank)
    return [
        dict(rows[key], score=scores[key])
        for key in sorted(scores, key=lambda key: (-scores[key], str(key)))
    ]


@lru_cache(maxsize=1)
def cross_encoder(model: str):
    from sentence_transformers import CrossEncoder

    return CrossEncoder(model, device="cpu", max_length=512, trust_remote_code=False)


@STAGE_TIME.labels("retrieval").time()
def retrieve(conn: Connection, owner: UUID, request: RetrievalRequest):
    question = " ".join(request.question.split())
    params = dict(
        owner=owner,
        kb=request.kb_id,
        document=request.document_id,
        version=request.version,
        file_type=request.file_type,
        limit=max(20, request.top_k * 3),
        question=question,
    )
    ranks = []
    if request.strategy != "keyword":
        provider = embedder()
        with STAGE_TIME.labels("embedding").time():
            vector = json.dumps(provider.query(question))
        score = "1 - (e.embedding <=> CAST(:vector AS vector))"
        ranks.append(
            many(
                conn,
                BASE.format(
                    score=f", {score} AS score",
                    join="JOIN embeddings e ON e.chunk_id=c.id",
                    filter=f"AND e.model=:model AND ({score}) >= 0.35",
                ),
                **params,
                vector=vector,
                model=provider.identity,
            )
        )
    if request.strategy != "semantic":
        query = "websearch_to_tsquery('english', :question)"
        ranks.append(
            many(
                conn,
                BASE.format(
                    score=f", ts_rank_cd(c.search, {query}) AS score",
                    join="",
                    filter=f"AND c.search @@ {query}",
                ),
                **params,
            )
        )
    candidates = fuse(*ranks) if len(ranks) > 1 else ranks[0]
    if request.rerank and candidates:
        scorer = cross_encoder(settings().reranker_model)
        scores = scorer.predict([(question, row["body"]) for row in candidates], batch_size=4)
        candidates = [
            row
            for _, row in sorted(
                zip(scores, candidates, strict=True), key=lambda pair: float(pair[0]), reverse=True
            )
        ]
    unique = []
    seen = set()
    for row in candidates:
        body = " ".join(row["body"].split()).casefold()
        if body not in seen:
            seen.add(body)
            unique.append(row)
    return unique[: request.top_k]
