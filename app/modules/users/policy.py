"""Rules for user accounts: usernames, display names and passwords.

Pure functions, no database and no HTTP (like the files module's
``policy.py``), so that the SAME rules are applied everywhere an account
can be created or changed: the API schemas (``schemas.py``), the initial
administrator read from ``.env`` (``bootstrap.py``) and the service. Each function either returns
the cleaned value or raises ``ValueError`` with a message meant for a human
(Pydantic turns it into a 422 answer).

Password policy: why "length only"
-----------------------------------
The rules follow NIST SP 800-63B (rev. 4) and the ANSSI recommendations
for passwords protected by a slow hash:

- a MINIMUM LENGTH of 12 characters. Length is what makes a password hard
  to guess; composition rules ("one capital, one digit, one symbol") are
  explicitly discouraged by NIST: they produce predictable patterns
  ("Password1!") and push people to write passwords down;
- a MAXIMUM LENGTH of 128 characters, large enough for any passphrase or
  password manager, but bounded: every login hashes the submitted password
  with Argon2, and an unbounded input would let a client make the server
  hash megabytes of data per request;
- every character is allowed (spaces, accents, emoji), so passphrases such
  as "le petit nuage boit du thé" are welcome.
"""

import re
import unicodedata
from typing import Final

USERNAME_MIN_LENGTH: Final = 3
USERNAME_MAX_LENGTH: Final = 50
# Lower-case ASCII letters and digits, then also ".", "_" and "-". The
# first character is a letter or a digit, so a username can never look
# like an option ("-rf") or a hidden file (".git"). The SAME pattern is
# enforced by the database (CHECK constraint ck_users_username_format).
USERNAME_PATTERN: Final = r"^[a-z0-9][a-z0-9._-]{2,49}$"
_USERNAME_RE: Final = re.compile(USERNAME_PATTERN)

DISPLAY_NAME_MAX_LENGTH: Final = 100

PASSWORD_MIN_LENGTH: Final = 12
PASSWORD_MAX_LENGTH: Final = 128


def normalize_username(raw: str) -> str:
    """Return the canonical form of a username: stripped and lower-case.

    Usernames are case-insensitive for people ("Killian" and "killian" are
    the same person), so they are always stored and compared in lower case.
    Without this, two accounts "Killian" and "killian" could coexist, and
    the UNIQUE constraint would not prevent the confusion.
    """
    return raw.strip().lower()


def clean_username(raw: str) -> str:
    """Normalise a NEW username and check its format, or raise ValueError."""
    username = normalize_username(raw)
    if not _USERNAME_RE.fullmatch(username):
        raise ValueError(
            f"The username must be {USERNAME_MIN_LENGTH} to {USERNAME_MAX_LENGTH} characters long, "
            "made of lower-case letters, digits, '.', '_' or '-', and start with a letter or a digit."
        )
    return username


def clean_display_name(raw: str) -> str:
    """The name shown in the interface ("Killian"): stripped, NFC, not empty.

    NFC: an "é" typed on macOS arrives as "e" + a combining accent (NFD).
    Normalising keeps one spelling per name. Control characters (newlines,
    the RTLO character that reverses text...) are removed: the name is
    displayed in the interface and must not be able to disguise itself.
    """
    name = unicodedata.normalize("NFC", raw)
    name = "".join(ch for ch in name if unicodedata.category(ch) not in ("Cc", "Cf"))
    name = " ".join(name.split())  # collapse runs of spaces, strip the ends
    if not name:
        raise ValueError("The display name cannot be empty.")
    if len(name) > DISPLAY_NAME_MAX_LENGTH:
        raise ValueError(f"The display name must be at most {DISPLAY_NAME_MAX_LENGTH} characters long.")
    return name


def check_password(password: str) -> str:
    """Check a NEW password against the policy (see module docstring).

    The password is returned unchanged: it is never stripped nor
    normalised, because the user must be able to type exactly the same
    characters again at the next login.
    """
    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"The password must be at least {PASSWORD_MIN_LENGTH} characters long.")
    if len(password) > PASSWORD_MAX_LENGTH:
        raise ValueError(f"The password must be at most {PASSWORD_MAX_LENGTH} characters long.")
    if not password.strip():
        raise ValueError("The password cannot be made of spaces only.")
    return password
