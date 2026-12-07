"""Route listing the models available in the drop-down menu (presentation layer).

The list holds no personal data, but it is still reserved to signed-in
users (router-level dependency): it describes the server (installed models,
their sizes), and an anonymous visitor has no use for it.
"""

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import get_current_user
from app.dependencies import get_model_catalog
from app.schemas import ModelOut
from app.services.model_catalog import ModelCatalog
from app.services.ollama_client import OllamaError

router = APIRouter(
    prefix="/api",
    tags=["models"],
    dependencies=[Depends(get_current_user)],
    responses={401: {"description": "Not signed in"}},
)


@router.get("/models", response_model=list[ModelOut])
async def list_models(catalog: ModelCatalog = Depends(get_model_catalog)) -> list[ModelOut]:
    """Installed chat models, smallest first. The default model is flagged."""
    try:
        models = await catalog.chat_models()
    except OllamaError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from None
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
