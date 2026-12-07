from prometheus_client import Counter, Gauge, Histogram

REQUESTS = Counter("rag_requests", "Requests", ["route", "status"])
HTTP_TIME = Histogram("rag_http_seconds", "HTTP response duration")
STAGE_TIME = Histogram("rag_stage_seconds", "Pipeline stage duration", ["stage"])
JOBS = Counter("rag_ingestion_jobs", "Ingestion attempts", ["status"])
QUEUE = Gauge("rag_ingestion_queue_depth", "Queued and leased jobs")
DB_READY = Gauge("rag_database_ready", "Database reachable and migrated")
TOKENS = Counter("rag_llm_tokens", "LLM tokens", ["direction"])
