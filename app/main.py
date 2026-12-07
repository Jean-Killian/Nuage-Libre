"""Application entry point.

Builds the FastAPI application: registers the routers (one per feature)
and serves the static web interface. Start it with:

    uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

Interactive API documentation is generated automatically at /docs.
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.auth import GHOST_USER_ID
from app.config import get_settings
from app.csrf import SameOriginMiddleware
from app.database import SessionLocal, engine
from app.routers import auth, chat, conversations, files, folders, health, models, users
from app.services.user_service import UserService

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


async def ensure_initial_admin() -> None:
    """Make sure an administrator can sign in (see UserService.ensure_initial_admin).

    Raises InitialAdminError, which stops the server with a clear message,
    if nobody could sign in and .env does not say who the administrator is:
    a server nobody can use is better stopped than silently running.
    """
    settings = get_settings()
    password = settings.admin_password.get_secret_value() if settings.admin_password else None
    async with SessionLocal() as session:
        outcome = await UserService().ensure_initial_admin(
            session,
            seed_user_id=GHOST_USER_ID,
            username=settings.admin_username,
            display_name=settings.admin_display_name or settings.admin_username,
            password=password,
        )
    if outcome == "claimed":
        logger.warning(
            "Initial administrator %r created from the v0.5 account: it owns all the existing data. "
            "Sign in, then remove NUAGE_ADMIN_PASSWORD from .env.",
            settings.admin_username,
        )
    elif outcome == "created":
        logger.warning(
            "Initial administrator %r created. Sign in, then remove NUAGE_ADMIN_PASSWORD from .env.",
            settings.admin_username,
        )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Code run once at startup (before ``yield``) and once at shutdown (after).

    At startup: create the initial administrator if needed. On shutdown we
    close every pooled database connection cleanly, so PostgreSQL does not
    keep orphan sessions open.
    """
    await ensure_initial_admin()
    yield
    await engine.dispose()


app = FastAPI(
    title="Nuage Libre API",
    description="Self-hosted private cloud and AI chat backed by a local Ollama engine.",
    version="0.6.1",
    lifespan=lifespan,
)

# Refuse cross-origin POST / PATCH / DELETE before any route runs (app/csrf.py).
app.add_middleware(SameOriginMiddleware)

# Public routes: health (status dot, container healthcheck) and the
# authentication routes themselves. Every other /api route requires a
# signed-in user (app/auth.py), and /api/users an administrator.
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(chat.router)
app.include_router(conversations.router)
app.include_router(models.router)
app.include_router(files.router)
app.include_router(folders.router)

# Static assets (JS/CSS/images) under /static, and the single-page UI at "/".
app.mount("/static", RevalidatedStaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": REVALIDATE})
