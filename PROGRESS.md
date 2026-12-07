# Implementation progress

## Phase 1 — Foundation

The empty workspace had no Git repository. Git initialization failed because the sandbox makes .git read-only. macOS 26.2 and arm64 verified with sw_vers and uname. df reported 5.2 GiB free. sysctl access was denied, so 8 GB is from the brief. uv found installed CPython 3.12.13. Git, gh, Docker CLI, Homebrew and Terraform are installed. Docker socket access was denied. Ollama and psql were absent from PATH. No install or cloud costs incurred.

Qwen2.5 1.5B is the provisional generation model. The benchmark awaits Ollama. Python configuration and the canonical documentation are in place.

## Phase 2 — Document ingestion

Added bounded local parsers for PDF, UTF-8 text, Markdown, DOCX, CSV and HTML. PDF text retains page metadata. Empty PDFs require OCR. DOCX archives have expanded-size and entry limits. Persistence and retries follow in Phases 4 and 7.

## Phase 3 — Chunking and embeddings

Added configurable tokenizer-aligned chunking and a lazy CPU Sentence Transformers adapter. BGE model-card limits are 384 dimensions and 512 input tokens. Actual throughput and resident memory require a model download.

## Phase 4 — Vector database

Added the Alembic schema, SQLAlchemy pooling, pgvector storage, PostgreSQL full-text index and durable FIFO job leases. Workers publish chunks and embeddings in one transaction. An existing index remains available until a reindex succeeds.

## Phases 5–6 — RAG and retrieval

Added exact cosine and PostgreSQL full-text retrieval, reciprocal rank fusion, optional CPU reranking, bounded prompt assembly and Ollama inference. Generation uses retrieved IDs to validate citations. Citation membership is checked mechanically. Factual entailment requires evaluation.

## Phases 7–8 — API and frontend

Added FastAPI routes for authentication, knowledge bases, upload, reindex, jobs, retrieval, query, SSE, conversations, feedback and metrics. The Streamlit workspace includes sign-in, dashboard, uploads, document status, chat, source excerpts, settings and evaluation reports. SSE sends progress first and releases text after validation.

## Phase 9 — Evaluation and security

The unit/API suite passed 16 tests. PostgreSQL 16 with pgvector and both Alembic migrations ran in a disposable ARM64 container. Running pytest with the real database passed 17 tests. The database path exercised durable ingestion, vector and text retrieval, cross-user access controls, reindexing, source erasure, SSE and feedback with deterministic model substitutes. These results establish behavior for the tested cases. They do not establish model quality at scale.

Ollama 0.40.21 detected Apple M1 Metal. Qwen2.5 1.5B Q4_K_M returned the expected fact and source label in three repeated single-prompt runs. Median wall time was 0.42 seconds with 18 output tokens per response. The pinned BGE checkpoint download failed with ENOSPC. Semantic quality, comparative retrieval quality, answer faithfulness, citation correctness and unsupported handling against the real model stack remain unmeasured. The bundled evaluator reports expected-fragment and document-level proxies.

## Phase 10 — Deployment preparation

Added ARM-oriented Dockerfiles, local Compose profiles, Prometheus and Grafana configuration, CI and an optional private AWS Terraform module. The locked native extras installed successfully. Ruff, formatting and mypy checks ran successfully before the final monitoring and SSE changes. Compose configuration and Terraform formatting were checked locally. Full container builds, Terraform provider validation, dependency audit and hosted CI remain unverified.

Docker Desktop stopped with an ENOSPC error writing its VM log after the model and dependency downloads. Stopped the task's Ollama process and removed the task-created model cache, virtual environment and build-tool caches. This restored 2.6 GiB free at the time of cleanup. Keep the source and lockfiles. Recreate the virtual environment with the README commands after freeing more space. No paid APIs were used and no AWS resources or external publication were created. The AWS estimate is documented separately. The local project has a Git repository, with no remote or commits created.

Docker Desktop recovery check: the CLI restart stalled, the status check timed out, and docker info returned EOF. Docker remains unavailable. No Docker reset or prune was run.

## GitHub AI reviewer

Added an opt-in push workflow that reviews the pushed Git range using the Codex GitHub Action and publishes Markdown in the run summary. It requires an explicitly enabled repository variable and an Actions API key secret. The workflow has read-only repository permissions. It has not run on GitHub because this local checkout has no remote or configured review secret.
