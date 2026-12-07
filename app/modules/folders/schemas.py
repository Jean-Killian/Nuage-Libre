"""Pydantic schemas (DTOs, Data Transfer Objects) of the folders module.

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

from pydantic import BaseModel, ConfigDict, Field


# --- Input ---------------------------------------------------------------------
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


# --- Output --------------------------------------------------------------------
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
