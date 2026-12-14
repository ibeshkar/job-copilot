# What: the FastAPI application: startup, routers, error handling, health checks.
# Why: the web app (web/) talks to the Python workflows only through this API. Everything
#      lives under /api/v1, so one reverse proxy can serve the web app and the API from the
#      same origin (docs/DEPLOYMENT.md).
# Run: uv run uvicorn app.api.main:app --host 127.0.0.1 --port 8000

import importlib
import importlib.util
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text

from app.api.errors import ErrorResponse, install_error_handlers
from app.config import get_settings, legacy_overrides_file
from app.db import repo
from app.db.migrations import schema_version
from app.identity import set_strict_identity
from app.services import runs
from app.utils.logging import configure_logging, get_logger

API_PREFIX = "/api/v1"

# Every module in app/api/routers/ that exposes `router`. A module that is not part of this
# checkout is skipped; one that fails to import stops the server (never a silent gap).
ROUTER_MODULES = (
    "app.api.routers.auth",
    "app.api.routers.runs",
    "app.api.routers.profile",
    "app.api.routers.documents",
    "app.api.routers.jobs",
    "app.api.routers.workflow",
    "app.api.routers.chat",
    "app.api.routers.interview",
    "app.api.routers.insights",
    "app.api.routers.overview",
    "app.api.routers.search",
    "app.api.routers.notifications",
    "app.api.routers.settings",
    "app.api.routers.help",
    "app.api.routers.gmail",
    "app.api.routers.ats",
    "app.api.routers.discovery",
)


class Health(BaseModel):
    status: str
    schema_version: int | None = None
    offline_mode: bool = False


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    from app.services.observability import configure_tracing

    configure_logging()
    repo.init_db()
    configure_tracing()
    interrupted = runs.mark_orphans()
    # From here on, code without a signed-in user fails instead of acting as the local user.
    set_strict_identity(True)
    logger = get_logger(__name__)
    logger.info(
        "API started (schema v%d, %d interrupted runs)",
        schema_version(repo.get_engine()),
        interrupted,
    )
    legacy = legacy_overrides_file(get_settings())
    if legacy is not None:
        logger.warning(
            "Ignoring %s from the removed Streamlit developer page: the model settings now "
            "come only from .env. Delete the file to silence this warning.",
            legacy.name,
        )
    for hook in STARTUP_HOOKS:
        hook()
    try:
        yield
    finally:
        for hook in SHUTDOWN_HOOKS:
            hook()
        set_strict_identity(False)


# Feature packages register background services here (e.g. the mailbox sync scheduler).
STARTUP_HOOKS: list = []
SHUTDOWN_HOOKS: list = []


def _close_graph_storage() -> None:
    """Close the shared checkpoint and memory-store connections (docs/PERSISTENCE.md)."""
    from app.agent.checkpoint import close_checkpointers
    from app.memory.store import close_store

    close_checkpointers()
    close_store()


SHUTDOWN_HOOKS.append(_close_graph_storage)


def _start_mailbox_sync() -> None:
    """Start the background mailbox sync thread (app/gmail/scheduler.py, docs/GMAIL.md)."""
    from app.gmail import scheduler

    scheduler.start()


def _stop_mailbox_sync() -> None:
    from app.gmail import scheduler

    scheduler.stop()


STARTUP_HOOKS.append(_start_mailbox_sync)
SHUTDOWN_HOOKS.insert(0, _stop_mailbox_sync)  # stop syncing before storage is closed


def _start_daily_searches() -> None:
    """Start the daily saved-search runs (app/discovery/scheduler.py, docs/DISCOVERY.md)."""
    from app.discovery import scheduler

    scheduler.start()


def _stop_daily_searches() -> None:
    from app.discovery import scheduler

    scheduler.stop()


STARTUP_HOOKS.append(_start_daily_searches)
SHUTDOWN_HOOKS.insert(0, _stop_daily_searches)


def _include_routers(api: APIRouter) -> None:
    for name in ROUTER_MODULES:
        try:
            found = importlib.util.find_spec(name) is not None
        except ModuleNotFoundError:
            found = False
        if found:
            api.include_router(importlib.import_module(name).router)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Job-Copilot API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=f"{API_PREFIX}/docs",
        openapi_url=f"{API_PREFIX}/openapi.json",
        responses={
            401: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
        },
    )
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    install_error_handlers(app)

    api = APIRouter(prefix=API_PREFIX)
    _include_routers(api)
    app.include_router(api)

    @app.get("/api/health", tags=["health"])
    def health() -> Health:
        """Liveness: the process is up."""
        return Health(status="ok", offline_mode=settings.offline_mode)

    @app.get("/api/ready", tags=["health"])
    def ready() -> Health:
        """Readiness: the database answers and is migrated."""
        engine = repo.get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return Health(
            status="ok", schema_version=schema_version(engine), offline_mode=settings.offline_mode
        )

    return app


app = create_app()
