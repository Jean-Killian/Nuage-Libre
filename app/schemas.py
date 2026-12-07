"""Pydantic schemas (a.k.a. DTOs, Data Transfer Objects).

These classes describe what goes *in* and *out* of the HTTP API. They are
deliberately separate from the ORM models in ``app/models.py``:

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

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

from app.models import Role
from app.services.account_policy import (
    PASSWORD_MAX_LENGTH,
    USERNAME_MAX_LENGTH,
    check_password,
    clean_display_name,
    clean_username,
)
from app.services.file_policy import can_preview


# --- Input -------------------------------------------------------------------
class ChatRequest(BaseModel):
    """Body of ``POST /api/chat``."""

    # None => start a new conversation. Otherwise, continue an existing one.
    conversation_id: uuid.UUID | None = None
    # max_length is a first safety net; the configurable limit
    # (NUAGE_MAX_MESSAGE_LENGTH) is checked again in the router.
    message: str = Field(min_length=1, max_length=100_000)
    # Model picked in the menu. None => keep the conversation's model (or the
    # default for a new chat). Checked against installed models in the service.
    model: str | None = Field(default=None, min_length=1, max_length=255)

    @field_validator("message")
    @classmethod
    def strip_and_reject_blank(cls, value: str) -> str:
        """Refuse messages made only of spaces / newlines."""
        value = value.strip()
        if not value:
            raise ValueError("Message cannot be blank.")
        return value


class FolderCreate(BaseModel):
    """Body of ``POST /api/folders``."""

    # Generous raw limit: the real rules (cleaning, 255 characters, no "/")
    # are applied by the service, which returns a clear message (422).
    name: str = Field(min_length=1, max_length=1024)
    # None => at the root of the cloud.
    parent_id: uuid.UUID | None = None
    # What to do if a sibling already has this name:
    # - "fail": refuse with 409 (a folder typed by the user: tell them);
    # - "rename": take the next free name, "Photos (2)" (a folder uploaded
    #   from the computer: never merge it into an existing folder).
    on_conflict: Literal["fail", "rename"] = "fail"


# --- Input: authentication and accounts (v0.6) ---------------------------------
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


# --- Output ------------------------------------------------------------------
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


class MessageOut(BaseModel):
    # from_attributes=True lets Pydantic read values directly from an ORM
    # object (message.content) instead of requiring a dict.
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    thinking: str | None
    model: str | None
    token_count: int | None
    generation_ms: int | None
    created_at: datetime


class ConversationSummary(BaseModel):
    """Lightweight representation used by the sidebar list."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    model: str
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationSummary):
    """Full conversation with all its messages."""

    messages: list[MessageOut]


class ModelOut(BaseModel):
    """One entry of the model drop-down menu."""

    name: str
    family: str | None
    parameter_size: str | None
    quantization: str | None
    size_bytes: int
    # Shortcuts for the UI: does the model show its reasoning / accept images?
    thinking: bool
    vision: bool
    is_default: bool


class HealthOut(BaseModel):
    ollama: Literal["up", "down"]
    database: Literal["up", "down"]
    ollama_version: str | None = None
    model: str


class FileOut(BaseModel):
    """One file of the private cloud, as shown in the file manager.

    Deliberately absent: ``file_path`` and ``user_id``. Where the bytes live
    on the server's disk, and who owns them, are internal details that the
    browser never needs; not exposing them leaves nothing to tamper with.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    # Folder the file is shown in (None = the root of the cloud).
    folder_id: uuid.UUID | None
    filename: str
    mime_type: str
    size: int
    is_vectorized: bool
    created_at: datetime

    @computed_field
    @property
    def previewable(self) -> bool:
        """Can the "View" action display it in the browser? Decided by the
        server's allow-list, so the UI never has to duplicate the rule."""
        return can_preview(self.mime_type)


class FolderOut(BaseModel):
    """One folder of the private cloud (``user_id`` is not exposed)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    # None = at the root of the cloud.
    parent_id: uuid.UUID | None
    created_at: datetime


class FolderRef(BaseModel):
    """One step of a folder path (breadcrumb)."""

    id: uuid.UUID
    name: str


class FolderDetail(FolderOut):
    """A folder with its path from the root, for the breadcrumb
    ("My cloud / Courses / 2026"): root first, the folder itself last."""

    path: list[FolderRef]


class CloudSummaryOut(BaseModel):
    """Totals over the whole cloud of the caller (every folder)."""

    model_config = ConfigDict(from_attributes=True)

    files: int
    folders: int
    total_size: int
    in_ai_memory: int
