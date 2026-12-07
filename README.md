# RAG Knowledge Platform

A local-first document QA application with permission-aware hybrid retrieval, verifiable source excerpts, durable ingestion and a Streamlit workspace. The default path uses local models and requires no paid API keys.

```mermaid
flowchart LR
    Browser --> UI[Streamlit]
    UI --> API[FastAPI]
    API --> DB[(PostgreSQL + pgvector)]
    DB --> Worker[Ingestion worker]
    Worker --> DB
    Worker --> BGE[Sentence Transformers / BGE]
    API --> BGE
    API --> Ollama[Ollama / Qwen]
```

## Run on Apple Silicon

Use Python 3.12, uv, Docker Desktop with Compose, and native Ollama. Check free space before installing. Keep at least 5 GiB free for lightweight setup, with more headroom for full image builds and Docker's VM. The local verification run hit disk exhaustion when available space dropped below this level. The lightweight profile puts only PostgreSQL in Docker. Run the commands from the repository root.

```sh
cp .env.example .env
# Edit .env. Generate two independent URL-safe secrets with:
openssl rand -hex 32
openssl rand -hex 32
# Set RAG_JWT_SECRET and set the other secret in both database settings.
docker compose --profile lightweight up -d db
uv sync --locked --extra models --extra ui
uv run --no-sync alembic upgrade head
ollama pull qwen2.5:1.5b
```

Keep Ollama running on localhost. Run these in separate terminals:

```sh
make api
make worker
make ui
```

Open [the workspace](http://127.0.0.1:8501), create an account and a knowledge base, and upload the four files in `datasets/sample-documents`. Wait until their status is **complete**. Then ask “What are the Orion RTO and RPO?” or “Who receives out-of-hours backup restoration notifications?” Expand the cited sources to verify the excerpts. DOCX, PDF, TXT, Markdown, CSV and HTML are supported. Image-only PDFs require OCR before upload.

## API and CLI

Interactive docs are available at [localhost](http://127.0.0.1:8000/docs). Register or log in with `POST /v1/auth/register` or `POST /v1/auth/login`, then pass the returned access token as a bearer token. Use `POST /v1/knowledge-bases` with a name and upload files to `POST /v1/documents` using multipart form fields `kb_id` and repeated `files`. Poll `GET /v1/ingestion-jobs/{id}` for status.

```sh
# RAG_EVAL_TOKEN is an access token for your local synthetic account.
# RAG_DEMO_KB is the ID of the indexed synthetic knowledge base.
curl -fsS http://127.0.0.1:8000/v1/query \
  -H "Authorization: Bearer ${RAG_EVAL_TOKEN}" \
  -H 'Content-Type: application/json' \
  -d "{\"kb_id\":\"${RAG_DEMO_KB}\",\"question\":\"What is the current Orion RTO?\"}"
```

The SSE endpoint sends status, validated text deltas and the final structured answer. Model text is buffered until its source labels validate. A generation-time failure arrives as an SSE error event. Models must be enabled by the operator. Chunking, strategy, top-k and temperature can be selected where applicable.

## Evaluation and verification

Run `uv run --no-sync python scripts/evaluate.py "$RAG_DEMO_KB"` with `RAG_EVAL_TOKEN` in the environment. The script appends to `evaluation-report.json`, which the native UI reads. Use `--retrieval-only` to skip generation. Run `scripts/benchmark_ollama.py` with locally installed model tags to compare wall-clock latency and outputs.

To seed, index and evaluate a disposable knowledge base automatically, run `uv run --no-sync python scripts/demo.py` with the API and worker running. Supply an existing local account token through `RAG_EVAL_TOKEN` to reuse it.

The synthetic dataset covers direct answers, multi-section reasoning, missing information, historical conflict and a document containing an instruction to ignore the application prompt. Automated unit and PostgreSQL workflow checks use deterministic model substitutes where indicated. The evaluator's expected-fragment score is a faithfulness proxy. Review full answers and excerpts for factual entailment. Quality targets are Recall@5 ≥90%, citation correctness ≥95%, faithfulness ≥90%, unsupported handling ≥95%, and zero unauthorized retrievals.

Run `make check` and `make test`. To include the database workflow test, point `RAG_DATABASE_URL` at a dedicated migrated database and set `RAG_TEST_DATABASE=1`. See [implementation progress](PROGRESS.md) for measured results and environment limits.

## AI code review on GitHub

The **AI code review** workflow evaluates pushes to every branch and puts the
findings in the workflow run summary under **Actions**. For a newly created
branch, the review compares the initial snapshot against an empty tree. Existing
branches are reviewed against their previous tip. Findings are advisory.

To enable it in `ask-me-something`, open **Settings → Secrets and variables →
Actions**. Add a repository secret named `OPENAI_API_KEY` and a repository variable
named `AI_CODE_REVIEW_ENABLED` with the value `true`. Enable these only if you
authorize sending your code to OpenAI and accept API usage charges. Keep the
key in GitHub Secrets. Give push access only to collaborators you trust with
the repository's workflows and secrets. Push a commit and open the new
**AI code review** run to read its summary.

## Deploy and operate

- `docker compose --profile full up --build` starts the full application. Ollama is expected at `host.docker.internal:11434` on macOS. Keep native Ollama bound locally and use the lightweight profile if the host bridge is unavailable.
- `docker compose --profile monitoring up --build` adds Prometheus and Grafana on localhost. Set a strong Grafana password first.
- See the [local runbook](docs/runbooks/local.md) for recovery, retention and troubleshooting, and the [optional AWS runbook](docs/runbooks/aws.md) for cost and private deployment.
- Read the [architecture](ARCHITECTURE.md), [decisions](docs/decisions/001-local-stack.md), and [10-phase roadmap](ROADMAP.md) for component boundaries and deployment trade-offs.

This is a demonstration deployment that needs additional hardening before serving external traffic. Use an authenticated TLS gateway and a shared rate limiter for multi-replica production use. Keep the database, model service and metrics private. Automated citation validation verifies source membership. A small local model can still produce unsupported claims. The current store is English-oriented, uses exact search and is tuned for small corpora. OCR, external LLM adapters and third-party evaluation integrations are future work.
