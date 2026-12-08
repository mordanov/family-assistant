# Build context: repository root (bundles admin-web into the API image).
FROM node:20-slim AS admin-web
WORKDIR /web
COPY admin-web/package.json admin-web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY admin-web ./
ARG VITE_ANDROID_APP_DOWNLOAD_PATH
ENV VITE_ANDROID_APP_DOWNLOAD_PATH=${VITE_ANDROID_APP_DOWNLOAD_PATH}
RUN npm run build

FROM python:3.13-slim AS build
ENV POETRY_VERSION=2.0.1 POETRY_VIRTUALENVS_IN_PROJECT=true POETRY_NO_INTERACTION=1
RUN pip install --no-cache-dir "poetry==${POETRY_VERSION}"
WORKDIR /app
COPY backend/pyproject.toml backend/poetry.lock ./
RUN poetry install --only main --no-root

FROM python:3.13-slim
RUN useradd --system --uid 10001 --home /app assistant
WORKDIR /app
RUN install -d -m 0700 -o assistant /app/data/attachments
ENV PATH="/app/.venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    MIVERALTA_ADMIN_STATIC_DIR=/app/admin_static
COPY --from=build /app/.venv /app/.venv
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY backend/scripts ./scripts
COPY --from=admin-web /web/dist ./admin_static
USER assistant
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2)"
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
