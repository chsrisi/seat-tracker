# syntax=docker/dockerfile:1

# ---- build: resolve deps with uv, collect static files ----------------------
FROM python:3.14-slim AS build

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Dependencies first (cached unless pyproject/uv.lock change). No dev deps.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project

COPY . .

# Settings refuse to load without a secret key; a throwaway one is fine here.
RUN DJANGO_SECRET_KEY=collectstatic-only /app/.venv/bin/python manage.py collectstatic --noinput


# ---- runtime ----------------------------------------------------------------
FROM python:3.14-slim

# Fixed UID so host file permissions (e.g. docker secrets) are predictable.
ARG APP_UID=10001
RUN useradd --system --uid ${APP_UID} --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app
COPY --from=build --chown=app:app /app /app
# Writable spot for SQLite when run without POSTGRES_HOST (dev / single-box).
# /app itself stays root-owned; mount a volume here to keep the data.
RUN mkdir /app/data && chown app:app /app/data

ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SQLITE_PATH=/app/data/db.sqlite3

USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "/app/docker/healthcheck.py"]

ENTRYPOINT ["/app/docker/entrypoint.sh"]
# --proxy-headers: take the client IP from X-Forwarded-For (set by cloudflared).
CMD ["daphne", "--bind", "0.0.0.0", "--port", "8000", "--proxy-headers", "config.asgi:application"]
