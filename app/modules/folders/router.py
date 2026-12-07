"""HTTP routes of the folders of the private cloud (presentation layer).

    POST /api/folders                  create a folder              -> 201 Created
    GET  /api/folders?parent_id=...    sub-folders of a folder (root if absent)
    GET  /api/folders/{id}             one folder and its path (breadcrumb)

The files of a folder are listed by ``GET /api/files?folder_id=...`` and
uploaded into it by ``POST /api/files?folder_id=...`` (app/modules/files/router.py).

Folders are purely logical (database only), so these routes never touch the
disk. Like every route, they act on behalf of ``get_current_user_id()``, and
another user's folder answers 404 exactly like a missing one.

Errors (invalid name or too deep 422, unknown folder 404, name taken 409)
are domain errors raised by the service and translated by the single
handler of ``app/core/error_handlers.py``: the routes below have no
try/except.
"""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status

from app.modules.folders.deps import get_folder_service
from app.modules.folders.schemas import FolderCreate, FolderDetail, FolderOut, FolderRef
from app.modules.folders.service import FolderService
from app.modules.users import get_current_user_id

router = APIRouter(prefix="/api/folders", tags=["folders"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=FolderOut,
    summary="Create a folder in the private cloud",
    responses={
        404: {"description": "Parent folder not found (or owned by another user)"},
        409: {"description": "A folder with this name already exists here (on_conflict = fail)"},
        422: {"description": "Invalid name, or nested deeper than the limit"},
    },
)
async def create_folder(
    body: FolderCreate,
    response: Response,
    user_id: uuid.UUID = Depends(get_current_user_id),
    service: FolderService = Depends(get_folder_service),
) -> FolderOut:
    folder = await service.create(user_id, body.name, body.parent_id, on_conflict=body.on_conflict)
    # REST: a 201 Created response points to the new resource.
    response.headers["Location"] = f"/api/folders/{folder.id}"
    return folder


@router.get(
    "",
    response_model=list[FolderOut],
    responses={404: {"description": "Parent folder not found (or owned by another user)"}},
)
async def list_folders(
    parent_id: uuid.UUID | None = Query(default=None, description="Folder to list; absent = the root."),
    user_id: uuid.UUID = Depends(get_current_user_id),
    service: FolderService = Depends(get_folder_service),
):
    """Sub-folders of ``parent_id`` (the root if absent), sorted by name."""
    return await service.list_children(user_id, parent_id)


@router.get(
    "/{folder_id}",
    response_model=FolderDetail,
    responses={404: {"description": "Folder not found (or owned by another user)"}},
)
async def get_folder(
    # Typed as a UUID: any other value is rejected with 422 before this runs.
    folder_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_current_user_id),
    service: FolderService = Depends(get_folder_service),
) -> FolderDetail:
    """One folder and its path from the root (for the breadcrumb)."""
    view = await service.get(user_id, folder_id)
    folder = view.folder
    return FolderDetail(
        id=folder.id,
        name=folder.name,
        parent_id=folder.parent_id,
        created_at=folder.created_at,
        path=[FolderRef(id=step_id, name=step_name) for step_id, step_name in view.path],
    )
