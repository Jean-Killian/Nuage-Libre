"""HTTP route for chatting with the model (presentation layer).

A router only deals with HTTP concerns: parsing/validating the request,
calling the service, and turning results into HTTP responses. All the
actual logic lives in ``service.py``. Errors raised before the stream
starts (413, 404, 422, 503) are domain errors, answered by the single
handler of ``app/core/error_handlers.py``.
"""

import uuid

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.modules.chat.deps import get_chat_service
from app.modules.chat.schemas import ChatRequest
from app.modules.chat.service import ChatService
from app.modules.users import get_current_user_id

router = APIRouter(prefix="/api", tags=["chat"])


@router.post(
    "/chat",
    # Documented in /docs: the body is a stream of JSON lines, not one JSON.
    response_class=StreamingResponse,
    responses={
        200: {"content": {"application/x-ndjson": {}}, "description": "Stream of NDJSON events"},
        404: {"description": "Conversation not found"},
        413: {"description": "Message too long"},
        422: {"description": "Invalid body or model not installed"},
        503: {"description": "AI engine unreachable"},
    },
)
async def chat(
    payload: ChatRequest,
    user_id: uuid.UUID = Depends(get_current_user_id),
    service: ChatService = Depends(get_chat_service),
) -> StreamingResponse:
    """Send a message and receive the model's answer as a live stream.

    - ``conversation_id`` omitted -> a new conversation is created for the caller.
    - ``conversation_id`` given  -> the message is added to that conversation
      (404 if it does not exist or belongs to another user).
    - ``model`` (optional) -> model to answer with; must be installed.
    """
    ctx = await service.prepare(user_id, payload.conversation_id, payload.message, payload.model)

    return StreamingResponse(
        service.stream_reply(ctx),
        media_type="application/x-ndjson",
        # Ask reverse proxies (nginx, Caddy...) not to buffer the stream,
        # otherwise tokens would arrive all at once at the end.
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )
