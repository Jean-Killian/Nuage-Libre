"""Domain errors of the folders module (HTTP status from app/core/errors.py).

``FolderNotFoundError`` is part of the module's public API: the files module
raises it too, when a file is uploaded into, or listed from, a folder that
does not exist. Its message says which folder was missing, because the same
error means "the parent", "the destination" or "this folder" depending on
the operation.
"""

from app.core.errors import ConflictError, InvalidInputError, NotFoundError


class FolderNotFoundError(NotFoundError):
    """No such folder for this user (it does not exist OR belongs to someone else)."""

    def __init__(self, message: str = "Folder not found.") -> None:
        super().__init__(message)


class FolderNameTakenError(ConflictError):
    """A folder with this name already exists in the same parent."""

    def __init__(self, name: str) -> None:
        super().__init__("A folder with this name already exists here.")
        self.name = name


class FolderTooDeepError(InvalidInputError):
    """The new folder would be nested deeper than MAX_FOLDER_DEPTH."""

    def __init__(self, limit: int) -> None:
        super().__init__(f"Folders cannot be nested more than {limit} levels deep.")
        self.limit = limit
