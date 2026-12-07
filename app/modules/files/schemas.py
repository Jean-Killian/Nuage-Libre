"""Pydantic schemas (DTOs, Data Transfer Objects) of the files module.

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

from pydantic import BaseModel, ConfigDict, computed_field

from app.modules.files.policy import can_preview


# --- Output --------------------------------------------------------------------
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


class CloudSummaryOut(BaseModel):
    """Totals over the whole cloud of the caller (every folder)."""

    model_config = ConfigDict(from_attributes=True)

    files: int
    folders: int
    total_size: int
    in_ai_memory: int
