FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS builder
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /fds
COPY uv.lock pyproject.toml /fds/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev --extra s3 --extra gcs --extra azure --extra otel
COPY fds /fds/fds
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra s3 --extra gcs --extra azure --extra otel

# Swagger UI's files for the OpenAPI explorer at /docs, at the version
# explorer/package-lock.json pins, so that page loads nothing from another site.
# Install scripts stay off: the only one, in Swagger UI's dependency
# @scarf/scarf, reports the install to its publisher.
FROM node:26-alpine AS explorer
WORKDIR /explorer
COPY explorer/package.json explorer/package-lock.json /explorer/
RUN npm ci --ignore-scripts --no-audit --no-fund

FROM python:3.14-slim-bookworm
WORKDIR /fds
RUN groupadd --system fds && useradd --system --gid fds --uid 1000 --no-create-home fds
# The app runs from its own virtualenv and never imports the base image's pip,
# so what ships here is only its published advisories. The version glob keeps
# this working when the base image moves to a new Python.
RUN rm -rf /usr/local/lib/python*/site-packages/pip* \
    /usr/local/lib/python*/site-packages/setuptools* \
    /usr/local/lib/python*/site-packages/pkg_resources \
    /usr/local/bin/pip*
# Ownership set by the copy rather than a later chown, which would write a
# second copy of the whole virtualenv into its own layer.
COPY --from=builder --chown=fds:fds /fds /fds
COPY --from=explorer \
    /explorer/node_modules/swagger-ui-dist/swagger-ui-bundle.js \
    /explorer/node_modules/swagger-ui-dist/swagger-ui.css \
    /fds/explorer/assets/
# The FDS mark, which the reference UI shows as its icon too.
COPY ui/src/app/icon.svg /fds/explorer/assets/
# Unbuffered so anything using print() reaches the log stream as it happens.
# Logging itself flushes per record, but print() would otherwise sit in a block
# buffer and be lost if the process died.
ENV PATH="/fds/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER fds
# exec, so uvicorn replaces the shell and becomes PID 1. Without it the shell is
# PID 1, never forwards SIGTERM, and every stop waits out the timeout and kills
# uvicorn mid-request instead of letting it drain. No Server header, which would
# tell every caller which software and so which advisories to try.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn fds.main:app --host 0.0.0.0 --port 8000 --no-server-header"]
