FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PORT=8080

WORKDIR /app

# Install uv from the official pinned container image (no curl-pipe-sh).
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /uvx /usr/local/bin/

COPY pyproject.toml README.md ./
COPY math_mystery_agent ./math_mystery_agent
COPY evals ./evals

RUN uv sync --no-dev --extra gcp \
    && useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8080

CMD ["sh", "-c", ".venv/bin/adk api_server --host 0.0.0.0 --port ${PORT} --session_service_uri \"${DATABASE_URL:-sqlite+aiosqlite:///./data/starlight_sessions.db}\" ."]
