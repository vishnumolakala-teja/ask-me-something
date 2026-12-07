FROM ghcr.io/astral-sh/uv:0.11.15 AS uv
FROM python:3.12-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --extra ui --no-cache
FROM python:3.12-slim
WORKDIR /app
RUN useradd --create-home --uid 10001 app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=build /app/.venv /app/.venv
COPY frontend frontend
USER app
CMD ["streamlit", "run", "frontend/app.py", "--server.address=0.0.0.0", "--server.headless=true", "--server.maxUploadSize=10", "--browser.gatherUsageStats=false"]
