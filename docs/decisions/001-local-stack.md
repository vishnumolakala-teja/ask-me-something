# Local stack decisions

- PostgreSQL job leases keep durability and transaction semantics without a Redis broker. Parsing and models run outside the claim transaction and publication is fenced by the lease ID.
- Exact vector search provides a recall baseline for small datasets. Benchmark filtered ANN recall and index maintenance before adding HNSW.
- BGE-small CPU and Qwen2.5 1.5B target the reported 8 GB Apple Silicon machine. Native Ollama can use Metal. Keep the cross-encoder and monitoring disabled for lightweight development.
- Buffer model text until citations validate. The SSE endpoint streams status and validated answer text. The trade-off is time to first answer text.
- Use parameterized SQL via SQLAlchemy Core for PostgreSQL-specific ranking and queue leasing. Alembic owns schema changes.
- Keep the first deployment private and use process-local bearer authentication for the demo. Owner scope is enforced at SQL entry points. Shared workspaces, external identity and a distributed limiter would require a separate design.
