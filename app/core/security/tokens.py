"""Session tokens: JWT (``PyJWT``).

Pure functions: no database, no HTTP. Used by the sign-in routes
(``app/modules/users/router_auth.py``) and by the authentication of every
request (``app/modules/users/current_user.py``). Part of ``app.core`` since
v0.7 (it was the second half of ``app/security.py``).

After a successful login, the server issues a JSON Web Token (RFC 7519):
a small signed document ``{"sub": <user id>, "ver": 3, "iat": ..., "exp":
...}``. HS256 = HMAC-SHA256 with ``NUAGE_SECRET_KEY``: without the key,
nobody can create a token or change a single character of one (the
signature would no longer match). Verification never trusts the token's
own header: the accepted algorithm is FIXED to HS256, which blocks the
classic "alg: none" and algorithm-confusion attacks.

A JWT alone cannot be revoked before it expires. Two mechanisms make up
for it (see ``app/modules/users/current_user.py``): every request re-reads the account (deactivated
-> refused at once), and the ``ver`` claim must equal the account's
``token_version`` (a password change increments it -> every older token
is refused).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

import jwt

from app.core.config import Settings

# Name of the session cookie (see app/modules/users/router_auth.py for its attributes).
SESSION_COOKIE: Final = "nuage_session"

JWT_ALGORITHM: Final = "HS256"
# Identifies the tokens of this application: a JWT signed with the same key
# for another purpose (a future "share link" token...) is not a session.
JWT_ISSUER: Final = "nuage-libre"


@dataclass(frozen=True)
class TokenClaims:
    """What a verified session token says: who, and which token version."""

    user_id: uuid.UUID
    version: int


def create_access_token(user_id: uuid.UUID, token_version: int, settings: Settings) -> str:
    """Signed session token for ``user_id``, valid for the configured lifetime."""
    now = datetime.now(UTC)
    claims = {
        "sub": str(user_id),  # "subject": the account the token is about
        "ver": token_version,
        "iss": JWT_ISSUER,
        "iat": now,  # issued at (PyJWT converts datetimes to Unix time)
        "exp": now + timedelta(minutes=settings.access_token_ttl_minutes),
    }
    return jwt.encode(claims, settings.secret_key.get_secret_value(), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str, settings: Settings) -> TokenClaims | None:
    """Verify a session token; return its claims, or None if it is not valid.

    "Not valid" covers every case the same way: bad signature, expired,
    another issuer, missing claim, malformed text. The caller answers 401
    without telling which one, so a forger learns nothing.
    """
    try:
        claims = jwt.decode(
            token,
            settings.secret_key.get_secret_value(),
            # Fixed list: the "alg" written in the token is never trusted.
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            options={"require": ["sub", "ver", "iss", "iat", "exp"]},
        )
        version = claims["ver"]
        # bool is a subclass of int in Python: refuse "ver": true explicitly.
        if not isinstance(version, int) or isinstance(version, bool):
            return None
        return TokenClaims(user_id=uuid.UUID(claims["sub"]), version=version)
    except (jwt.PyJWTError, ValueError, TypeError):
        return None
