"""Route listing the models available in the drop-down menu (presentation layer).

The list holds no personal data, but it is still reserved to signed-in
users (router-level dependency): it describes the server (installed models,
their sizes), and an anonymous visitor has no use for it.

AI engine unreachable: ``AIEngineError``, answered 503 by app/core/error_handlers.py.
"""

from fastapi import APIRouter, Depends

from app.modules.chat.catalog import ModelCatalog
from app.modules.chat.deps import get_model_catalog
from app.modules.chat.schemas import ModelOut
from app.modules.users import get_current_user

router = APIRouter(
    prefix="/api",
    tags=["models"],
    dependencies=[Depends(get_current_user)],
    responses={401: {"description": "Not signed in"}},
)


@router.get("/models", response_model=list[ModelOut])
async def list_models(catalog: ModelCatalog = Depends(get_model_catalog)) -> list[ModelOut]:
    """Installed chat models, smallest first. The default model is flagged."""
    models = await catalog.chat_models()
    return [
        ModelOut(
            name=m.name,
            family=m.family,
            parameter_size=m.parameter_size,
            quantization=m.quantization,
            size_bytes=m.size_bytes,
            thinking="thinking" in m.capabilities,
            vision="vision" in m.capabilities,
            is_default=m.name == catalog.default_model,
        )
        for m in models
    ]
