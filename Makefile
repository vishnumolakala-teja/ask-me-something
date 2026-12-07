.PHONY: sync check test migrate api worker ui
sync:
	uv sync --locked --extra models --extra ui
check:
	uv run --no-sync ruff check backend frontend tests scripts
	uv run --no-sync ruff format --check backend frontend tests scripts
	uv run --no-sync mypy backend frontend
test:
	uv run --no-sync pytest
migrate:
	uv run --no-sync alembic upgrade head
api:
	uv run --no-sync uvicorn backend.app.main:app --host 127.0.0.1 --no-access-log
worker:
	uv run --no-sync python -m backend.app.worker
ui:
	uv run --no-sync streamlit run frontend/app.py --server.address=127.0.0.1 --server.maxUploadSize=10 --browser.gatherUsageStats=false
