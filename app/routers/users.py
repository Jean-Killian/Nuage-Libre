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

Unlike conversations and files, an unknown account answers 404 here
without any concern of revealing its existence: the caller is an
administrator, allowed to see every account (but not their data).
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentUser, require_admin
from app.database import get_session
from app.dependencies import get_user_service
from app.schemas import UserCreate, UserOut, UserUpdate
from app.services.user_service import (
    SelfLockoutError,
    UserChanges,
    UsernameTakenError,
    UserNotFoundError,
    UserService,
)

router = APIRouter(
    prefix="/api/users",
    tags=["users (admin)"],
    dependencies=[Depends(require_admin)],
    responses={401: {"description": "Not signed in"}, 403: {"description": "Administrators only"}},
)


@router.get("", response_model=list[UserOut])
async def list_users(
    session: AsyncSession = Depends(get_session),
    service: UserService = Depends(get_user_service),
):
    """Every account, administrators first."""
    return await service.list_users(session)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=UserOut,
    responses={409: {"description": "Username already taken"}, 422: {"description": "Invalid values"}},
)
async def create_user(
    body: UserCreate,
    response: Response,
    session: AsyncSession = Depends(get_session),
    service: UserService = Depends(get_user_service),
):
    try:
        user = await service.create_user(session, body.username, body.display_name, body.password, body.role)
    except UsernameTakenError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This username is already taken."
        ) from None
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
    session: AsyncSession = Depends(get_session),
    service: UserService = Depends(get_user_service),
):
    changes = UserChanges(
        display_name=body.display_name, role=body.role, is_active=body.is_active, password=body.password
    )
    try:
        return await service.update_user(session, admin.id, user_id, changes)
    except UserNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.") from None
    except SelfLockoutError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You cannot deactivate your own account or remove your own administrator role.",
        ) from None
