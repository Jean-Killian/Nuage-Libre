"""Business rules about folders: names, depth, free names.

Pure functions with no I/O, unit-tested on their own
(tests/modules/folders/test_policy.py). They were part of the files'
policy until v0.7; folders now have their own module.
"""

import unicodedata

from app.core.errors import InvalidInputError
from app.core.text import without_invisible_characters

# Same limit as the folders.name column (VARCHAR(255)).
MAX_FOLDER_NAME_LENGTH = 255
# How deep folders can be nested (a folder at the root has depth 1). Real
# trees rarely go past 10 levels; the limit keeps the recursive "path of a
# folder" query bounded and stops a script from building an absurd chain.
MAX_FOLDER_DEPTH = 32


class InvalidFolderNameError(InvalidInputError):
    """The proposed folder name is empty, reserved, too long or contains a separator (422)."""


def clean_folder_name(raw: str) -> str:
    """Turn a folder name sent by the client into a safe DISPLAY name.

    Folders only exist in the database (see the Folder model): their names
    never reach the disk, so, as for files, the point is a tidy and
    unambiguous name, not path traversal. Same hygiene as the file names
    (``app/modules/files/policy.py``: NFC, invisible characters removed,
    spaces stripped), with one difference: a name containing "/" or "\\" is REFUSED rather than cut.
    A browser may add a path in front of a FILE name, which is then safely
    dropped; a folder name is typed by a person, and silently turning
    "Courses/2026" into "2026" would surprise them. Both characters are the
    path separators of every operating system: a folder named with them
    could never be recreated on a disk (future zip download, Samba sync).
    Too long a name is refused too, for the same reason.
    """
    name = unicodedata.normalize("NFC", raw)
    name = without_invisible_characters(name).strip()
    if not name:
        raise InvalidFolderNameError("The folder name is empty.")
    if name in {".", ".."}:
        raise InvalidFolderNameError('"." and ".." are reserved names.')
    if "/" in name or "\\" in name:
        raise InvalidFolderNameError('A folder name cannot contain "/" or "\\".')
    if len(name) > MAX_FOLDER_NAME_LENGTH:
        raise InvalidFolderNameError(f"A folder name is limited to {MAX_FOLDER_NAME_LENGTH} characters.")
    return name


def first_free_name(name: str, taken: set[str]) -> str:
    """``name`` if it is free, else "name (2)", "name (3)"... (like Windows
    Explorer or Google Drive when a copy keeps both versions).

    Used when a folder is UPLOADED next to an existing one with the same
    name: the upload never merges into, or mixes with, existing content.
    The suffix always fits in MAX_FOLDER_NAME_LENGTH (the name is shortened
    if needed).
    """
    if name not in taken:
        return name
    for number in range(2, len(taken) + 2):
        suffix = f" ({number})"
        candidate = name[: MAX_FOLDER_NAME_LENGTH - len(suffix)] + suffix
        if candidate not in taken:
            return candidate
    # Unreachable: len(taken) + 1 candidates cannot all be in ``taken``.
    raise InvalidFolderNameError("No free name was found for this folder.")
