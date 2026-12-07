# Local operation and recovery

Use `docker compose --profile lightweight up -d db` for native Python. Start the default Ollama localhost server separately. Run `alembic upgrade head` before restarting the API and worker. Check `/health` for liveness, `/ready` for database and migration availability, and the ingestion job endpoint for file errors. A scanned PDF needs OCR before upload. A dead worker lease becomes claimable after 20 minutes, up to three attempts.

Document deletion clears rows, chunks and embeddings and redacts saved answers that cited them. PostgreSQL MVCC pages, WAL, snapshots and backups may retain physical copies until expiry or storage erasure. Use encrypted volumes and limit backup access. Run `python -m backend.app.maintenance` on an operator schedule to enforce the configured retention window for messages, logs and usage. Uploaded files are retained until deletion.

## Backup and restore

Run `umask 077` before exporting. Use `docker compose exec -T db pg_dump -U rag -Fc rag > rag-backup.dump` with a protected destination, then encrypt that backup according to your local policy. Store backups separately from the database volume. Restore into an empty, isolated database with the same PostgreSQL major version and pgvector available using `pg_restore --no-owner --exit-on-error`. Verify row counts, authentication, owner isolation and retrieval before routing traffic. Treat neither a successful dump nor a snapshot as proof of restorability.

API logs omit request bodies and query strings when started with the documented access-log option. Reverse proxies need equivalent redaction. The local rate limiter is process-local, so production multi-replica deployments need a shared ingress limiter. The model adapter retries only connection failures. Use an ingress deadline in addition to the model read timeout, and cap request bodies before multipart parsing.
