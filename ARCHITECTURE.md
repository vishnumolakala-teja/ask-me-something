# Architecture

```mermaid
flowchart LR
    Streamlit --> FastAPI
    FastAPI --> PostgreSQL[(PostgreSQL + pgvector)]
    Worker --> PostgreSQL
    Worker --> BGE
    FastAPI --> BGE
    FastAPI --> Ollama
```

Uploads create immutable document versions and durable jobs in one transaction. A separate worker leases jobs and publishes chunks and embeddings atomically. Query requests retrieve only from the authenticated user's knowledge base, fuse candidate ranks, assemble a bounded context and validate source identifiers before releasing an answer. Conversation history is used for query resolution and is excluded from evidence.

PostgreSQL holds users, owner-scoped knowledge bases, document versions, chunks, vectors, jobs, conversations, messages, feedback, audit logs and usage. Foreign keys cascade on resource deletion. Exact cosine search is the baseline. A GIN full-text index supports lexical retrieval. A model identity filters vectors before ranking.

Run one API process and one ingestion worker locally. Ollama runs natively on Apple Silicon. Deploy behind private networking or a TLS gateway. PostgreSQL leases allow additional ingestion workers when capacity warrants. Benchmark exact search before adding HNSW.
