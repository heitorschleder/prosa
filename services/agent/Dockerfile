# Build context: the repository root (compose.yaml sets it), so the image can include the widget and
# the operator console built from apps/web.
FROM node:22-slim AS web
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
COPY apps/web/vendor ./vendor
RUN npm ci --no-audit --no-fund
COPY apps/web/ ./
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY services/agent/pyproject.toml services/agent/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY services/agent/src ./src
RUN uv sync --locked --no-dev
COPY --from=web /web/dist ./static
ENV STATIC_DIR=/app/static
RUN useradd --system --uid 10001 prosa
USER prosa
EXPOSE 8000
CMD ["uvicorn", "--factory", "prosa_agent.api:create_app_from_env", "--host", "0.0.0.0", "--port", "8000"]
