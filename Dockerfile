# syntax=docker/dockerfile:1
# What: the image of the Python API (FastAPI + the LangGraph workflows).
# Why: the reference deployment is Docker Compose on one Linux host (docs/DEPLOYMENT.md).
# Build: docker build -t job-copilot-api .

FROM python:3.14-slim AS build

# The same uv version that wrote uv.lock; `--locked` fails the build if the lock is stale.
COPY --from=ghcr.io/astral-sh/uv:0.12.17 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /srv

# Dependencies first: this layer is rebuilt only when pyproject.toml or uv.lock change.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

# The application code, and the synthetic fixtures that offline mode serves.
COPY README.md ./
# The help bot answers from the user guide only (app/services/help.py).
COPY docs/USER_GUIDE.md ./docs/USER_GUIDE.md
COPY app ./app
COPY data/fixtures ./data/fixtures
COPY data/samples ./data/samples
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev


FROM python:3.14-slim

# An unprivileged user; everything the app writes goes to the /data volume.
RUN useradd --system --uid 10001 --home-dir /srv --shell /usr/sbin/nologin app \
    && mkdir -p /data \
    && chown app:app /data

WORKDIR /srv
COPY --from=build --chown=app:app /srv /srv

ENV PATH="/srv/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    RUNTIME_DIR=/data \
    HOME=/tmp

USER app
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=4s --start-period=40s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]

# One worker on purpose: background runs and the workflow checkpointer live in this process
# (docs/DEPLOYMENT.md, "Scope"). The reverse proxy is the only client, so its forwarded
# headers are trusted.
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "*"]
