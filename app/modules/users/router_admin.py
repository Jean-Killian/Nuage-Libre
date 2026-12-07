"""HTTP routes of account management: administrators only (presentation layer).

    GET   /api/users          every account
    POST  /api/users          create an account               -> 201 Created
    PATCH /api/users/{id}     rename, change role, (de)activate, reset password

There is deliberately no public sign-up route: on a private cloud, only an
administrator creates accounts. The whole router depends on
``require_admin``: a signed-in plain user gets 403 on every route, and an
anonymous caller 401, before any code of this file runs.

There is no DELETE either: deactivating keeps the account's data and
signs it out at once, and is reversible. Deleting an account must also
delete its files on disk first (``files.user_id`` is ON DELETE RESTRICT,
see docs/DATABASE.md), which is planned as a separate, explicit feature.

Errors (username taken 409, unknown account 404, self lock-out 409) are
domain errors raised by the service and translated by
``app/core/error_handlers.py``.

Unlike conversations and files, an unknown account answers 404 here
without any concern of revealing its existence: the caller is an
administrator, allowed to see every account (but not their data).
"""

import uuid

from fastapi import APIRouter, Depends, Response, status

from app.modules.users.current_user import CurrentUser, require_admin
from app.modules.users.deps import get_user_service
from app.modules.users.schemas import UserCreate, UserOut, UserUpdate
from app.modules.users.service import UserChanges, UserService

router = APIRouter(
    prefix="/api/users",
    tags=["users (admin)"],
    dependencies=[Depends(require_admin)],
    responses={401: {"description": "Not signed in"}, 403: {"description": "Administrators only"}},
)


@router.get("", response_model=list[UserOut])
async def list_users(service: UserService = Depends(get_user_service)):
    """Every account, administrators first."""
    return await service.list_users()


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=UserOut,
    responses={409: {"description": "Username already taken"}, 422: {"description": "Invalid values"}},
)
async def create_user(
    body: UserCreate,
    response: Response,
    service: UserService = Depends(get_user_service),
):
    user = await service.create_user(body.username, body.display_name, body.password, body.role)
    response.headers["Location"] = f"/api/users/{user.id}"
    return user


@router.patch(
    "/{user_id}",
    response_model=UserOut,
    responses={
        404: {"description": "Account not found"},
        409: {"description": "An administrator cannot deactivate or demote their own account"},
        422: {"description": "Invalid values, or nothing to change"},
    },
)
async def update_user(
    user_id: uuid.UUID,
    body: UserUpdate,
    admin: CurrentUser = Depends(require_admin),
    service: UserService = Depends(get_user_service),
):
    changes = UserChanges(
        display_name=body.display_name, role=body.role, is_active=body.is_active, password=body.password
    )
    return await service.update_user(admin.id, user_id, changes)
