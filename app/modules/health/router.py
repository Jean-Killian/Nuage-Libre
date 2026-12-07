"""Health check route: is every dependency of the application reachable?

Used by the web UI (green/red status dot) and, later, by container
orchestration (a HEALTHCHECK can restart the app if it stops responding).
Public on purpose (no session needed): it reveals only "up"/"down", the
engine's version and the default model's name.

A module without business rules: it only asks the core (database) and the
chat module (AI engine, through its ``get_chat_model`` port) whether they
answer.
"""

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.core.db import ping_database
from app.modules.chat.deps import get_chat_model
from app.modules.chat.errors import AIEngineError
from app.modules.chat.ports import ChatModel
from app.modules.health.schemas import HealthOut

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthOut)
async def health(
    engine: ChatModel = Depends(get_chat_model),
    settings: Settings = Depends(get_settings),
) -> HealthOut:
    database = "up" if await ping_database() else "down"

    try:
        version = await engine.version()
        engine_status = "up"
    except AIEngineError:
        version, engine_status = None, "down"

    return HealthOut(ollama=engine_status, database=database, ollama_version=version, model=settings.model)
