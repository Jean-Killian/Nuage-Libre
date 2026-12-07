"""Pydantic schemas (DTOs, Data Transfer Objects) of the users module.

These classes describe what goes *in* and *out* of the HTTP API. They are
deliberately separate from the ORM models (``models.py``):

- Input schemas validate untrusted client data *before* it reaches the
  business logic (types, lengths, required fields). Invalid requests are
  rejected automatically with HTTP 422 and never touch the database.
- Output schemas choose exactly which fields are exposed, so adding an
  internal column to a table never leaks it through the API by accident.

FastAPI also uses them to generate the interactive documentation at /docs.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.users.models import Role
from app.modules.users.policy import (
    PASSWORD_MAX_LENGTH,
    USERNAME_MAX_LENGTH,
    check_password,
    clean_display_name,
    clean_username,
)


# --- Input ---------------------------------------------------------------------
class LoginRequest(BaseModel):
    """Body of ``POST /api/auth/login`` and ``POST /api/auth/token``.

    Only LENGTHS are checked here, not the format rules: a sign-in form must
    not reveal the rules of valid usernames, and the answer to anything
    wrong is the same "Invalid username or password." The maximum length
    bounds the work of Argon2 (see account_policy.py).
    """

    username: str = Field(min_length=1, max_length=USERNAME_MAX_LENGTH + 20)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


class PasswordChange(BaseModel):
    """Body of ``POST /api/auth/password`` (the caller's own password)."""

    current_password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)
    new_password: str

    @field_validator("new_password")
    @classmethod
    def new_password_follows_policy(cls, value: str) -> str:
        return check_password(value)

    @model_validator(mode="after")
    def new_password_differs(self) -> "PasswordChange":
        if self.new_password == self.current_password:
            raise ValueError("The new password must be different from the current one.")
        return self


class UserCreate(BaseModel):
    """Body of ``POST /api/users`` (administrators only)."""

    username: str
    display_name: str
    # A TEMPORARY password chosen by the administrator, given to the person
    # by hand; they change it from their profile (POST /api/auth/password).
    password: str
    # Least privilege: a new account is a plain user unless asked otherwise.
    role: Role = Role.USER

    @field_validator("username")
    @classmethod
    def username_is_valid(cls, value: str) -> str:
        return clean_username(value)

    @field_validator("display_name")
    @classmethod
    def display_name_is_valid(cls, value: str) -> str:
        return clean_display_name(value)

    @field_validator("password")
    @classmethod
    def password_follows_policy(cls, value: str) -> str:
        return check_password(value)


class UserUpdate(BaseModel):
    """Body of ``PATCH /api/users/{id}``: only the fields sent are changed."""

    # extra="forbid": a field the API does not know ("username",
    # "token_version"...) is an error (422), never silently ignored.
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = None
    role: Role | None = None
    is_active: bool | None = None
    # Password reset by the administrator (the person forgot theirs).
    password: str | None = None

    @field_validator("display_name")
    @classmethod
    def display_name_is_valid(cls, value: str | None) -> str | None:
        return None if value is None else clean_display_name(value)

    @field_validator("password")
    @classmethod
    def password_follows_policy(cls, value: str | None) -> str | None:
        return None if value is None else check_password(value)

    @model_validator(mode="after")
    def something_to_change(self) -> "UserUpdate":
        if all(value is None for value in (self.display_name, self.role, self.is_active, self.password)):
            raise ValueError("Nothing to change: send at least one field.")
        return self


# --- Output --------------------------------------------------------------------
class CurrentUserOut(BaseModel):
    """The signed-in account, as the interface needs it (``GET /api/auth/me``)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    display_name: str
    role: Role


class TokenOut(BaseModel):
    """Answer of ``POST /api/auth/token`` (OAuth 2 style, RFC 6749 §5.1)."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105  (the OAuth 2 token type, not a secret)
    expires_in: int  # seconds


class UserOut(CurrentUserOut):
    """One account in the administration panel.

    Never exposed: ``password_hash`` (even hashed, it would allow an
    offline guessing attack) and ``token_version`` (internal).
    """

    is_active: bool
    created_at: datetime
