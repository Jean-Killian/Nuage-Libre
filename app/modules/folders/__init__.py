"""Folders module: the logical folders of the private cloud.

Public API (what other modules may import):

- ``FolderService`` and ``get_folder_service``: the files module asks it
  whether a folder exists (``exists``) and how many there are (``count``);
- ``FolderNotFoundError``: raised by the files module too, for a missing
  destination or listed folder.

Inside the module: ``router.py`` (/api/folders), ``service.py``,
``ports.py``, ``repository.py``, ``models.py``, ``schemas.py``,
``policy.py``, ``errors.py``, ``deps.py``.
"""

from app.modules.folders.deps import get_folder_service
from app.modules.folders.errors import FolderNotFoundError
from app.modules.folders.service import FolderService

__all__ = ["FolderNotFoundError", "FolderService", "get_folder_service"]
