"""Application entry point: the COMPOSITION ROOT.

This file assembles the application and contains no business logic: it
registers the routers of every module (``app/modules/*``), the single
handler of domain errors (``app/core/error_handlers.py``), the CSRF
middleware, the startup / shutdown code, and serves the static web
interface. It is the only file that knows every module. Start it with:

    uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

Interactive API documentation is generated automatically at /docs.
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import get_settings
from app.core.db import dispose_engine
from app.core.error_handlers import register_error_handlers
from app.core.security.csrf import SameOriginMiddleware
from app.modules.chat import router_chat, router_conversations, router_models
from app.modules.files import router as files_router
from app.modules.folders import router as folders_router
from app.modules.health import router as health_router
from app.modules.users import bootstrap, router_admin, router_auth
from app.modules.users.deps import get_user_service

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

# The web interface must always be up to date and consistent: a browser that
# reused yesterday's app.css with today's files.js would show a broken page.
# Without a Cache-Control header, browsers keep static files "fresh" for a
# guessed period (about 10 % of their age) and do not even ask the server.
# "no-cache" does NOT mean "do not store": the browser keeps its copy but
# asks the server first ("If-None-Match: <ETag>"); an unchanged file costs a
# tiny "304 Not Modified" answer, a changed one is downloaded at once.
REVALIDATE = "no-cache"


class RevalidatedStaticFiles(StaticFiles):
    """StaticFiles whose responses must be re-validated before being reused."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = REVALIDATE
        return response


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("app.main")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Code run once at startup (before ``yield``) and once at shutdown (after).

    At startup: create the initial administrator if needed (users module,
    ``bootstrap.py``). On shutdown we close every pooled database connection
    cleanly, so PostgreSQL does not keep orphan sessions open.
    """
    await bootstrap.ensure_initial_admin(get_settings(), get_user_service())
    yield
    await dispose_engine()


app = FastAPI(
    title="Nuage Libre API",
    description="Self-hosted private cloud and AI chat backed by a local Ollama engine.",
    version="0.7.0",
    lifespan=lifespan,
)

# Refuse cross-origin POST / PATCH / DELETE before any route runs
# (app/core/security/csrf.py).
app.add_middleware(SameOriginMiddleware)

# Every DomainError raised by a service becomes its HTTP answer here, once
# (app/core/error_handlers.py): the routers have no try/except for business errors.
register_error_handlers(app)

# Public routes: health (status dot, container healthcheck) and the
# authentication routes themselves. Every other /api route requires a
# signed-in user (app/modules/users/current_user.py), and /api/users an
# administrator.
app.include_router(health_router.router)
app.include_router(router_auth.router)
app.include_router(router_admin.router)
app.include_router(router_chat.router)
app.include_router(router_conversations.router)
app.include_router(router_models.router)
app.include_router(files_router.router)
app.include_router(folders_router.router)

# Static assets (JS/CSS/images) under /static, and the single-page UI at "/".
app.mount("/static", RevalidatedStaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": REVALIDATE})
