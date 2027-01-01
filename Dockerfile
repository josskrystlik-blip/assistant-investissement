# Image commune à tous les services.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim@sha256:e5b65587bce7de595f299855d7385fe7fca39b8a74baa261ba1b7147afa78e58 AS app
WORKDIR /app
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_NO_CACHE=1
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src src
COPY migrations migrations
COPY alembic.ini ./
RUN uv sync --frozen --no-dev --no-editable && useradd --system --uid 10001 app
USER app
ENV PATH=/app/.venv/bin:$PATH

# Streamlit et ses dépendances restent hors de la console et des serveurs MCP.
FROM app AS dashboard
USER root
RUN uv sync --frozen --no-dev --group dashboard --no-editable
USER app
