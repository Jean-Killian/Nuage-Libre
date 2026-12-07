"""REST routes to browse and delete saved conversations (presentation layer).

REST conventions used here:
    GET    /api/conversations        -> list (collection)
    GET    /api/conversations/{id}   -> one resource with its messages
    DELETE /api/conversations/{id}   -> delete, answers 204 No Content

``conversation_id: uuid.UUID`` in the signature means FastAPI rejects any
id that is not a valid UUID with HTTP 422, before our code runs.

Every route acts on behalf of the caller (``get_current_user_id``): only
their own conversations are listed, and another user's conversation is
answered with 404, exactly like a conversation that does not exist
(``ConversationNotFoundError``, answered by ``app/core/error_handlers.py``).
"""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status

from app.modules.chat.deps import get_conversation_service
from app.modules.chat.schemas import ConversationDetail, ConversationSummary
from app.modules.chat.service import ConversationService
from app.modules.users import get_current_user_id

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


@router.get("", response_model=list[ConversationSummary])
async def list_conversations(
    # Query() validates ?limit=: between 1 and 200, so a client cannot ask
    # the server to load millions of rows at once.
    limit: int = Query(default=50, ge=1, le=200),
    user_id: uuid.UUID = Depends(get_current_user_id),
    service: ConversationService = Depends(get_conversation_service),
):
    return await service.list_recent(user_id, limit)


@router.get("/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_current_user_id),
    service: ConversationService = Depends(get_conversation_service),
):
    return await service.get(user_id, conversation_id)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_current_user_id),
    service: ConversationService = Depends(get_conversation_service),
):
    await service.delete(user_id, conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
