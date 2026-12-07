"""Cryptographic building blocks of authentication: password hashing and tokens.

Pure functions: no database, no HTTP. The services (``user_service.py``)
and the request dependencies (``auth.py``) are built on top of them.

1. Passwords: Argon2id (``pwdlib``)
-----------------------------------
A password is never stored, only a *hash* of it: a one-way function, so a
stolen database does not reveal the passwords. A fast hash (SHA-256) is NOT
enough: a graphics card computes billions of them per second, and tries
every common password against a stolen hash in minutes. Argon2id is a
deliberately SLOW and MEMORY-HARD function, winner of the Password Hashing
Competition (2015), RFC 9106, and the first choice of the OWASP Password
Storage Cheat Sheet:

- each hash costs ~64 MiB of RAM and several passes over it (pwdlib's
  defaults: m=65536 KiB, t=3, p=4, above the OWASP minimum m=19 MiB, t=2).
  Memory is what graphics cards lack, which is what slows an attacker down;
- every hash has its own random salt, stored in the hash string: two users
  with the same password get different hashes, and pre-computed tables
  ("rainbow tables") are useless.

Why ``pwdlib`` and not ``passlib``: passlib is no longer maintained (last
release in 2020) and relies on the ``crypt`` module, removed from Python
3.13 (PEP 594). pwdlib is its modern successor, by the author of
FastAPI-Users, and uses ``argon2-cffi`` (the reference C implementation).

Hashing takes tens of milliseconds of pure CPU work: run directly in an
``async`` function it would freeze the event loop, i.e. EVERY request of
EVERY user (chat streams included) during that time. It therefore runs in
a worker thread. A small semaphore also caps the number of hashes computed
at the same moment: 50 simultaneous login attempts must not take
50 x 64 MiB of RAM on a server that shares its memory with the LLM.

2. Session tokens: JWT (``PyJWT``)
----------------------------------
After a successful login, the server issues a JSON Web Token (RFC 7519):
a small signed document ``{"sub": <user id>, "ver": 3, "iat": ..., "exp":
...}``. HS256 = HMAC-SHA256 with ``NUAGE_SECRET_KEY``: without the key,
nobody can create a token or change a single character of one (the
signature would no longer match). Verification never trusts the token's
own header: the accepted algorithm is FIXED to HS256, which blocks the
classic "alg: none" and algorithm-confusion attacks.

A JWT alone cannot be revoked before it expires. Two mechanisms make up
for it (see ``auth.py``): every request re-reads the account (deactivated
-> refused at once), and the ``ver`` claim must equal the account's
``token_version`` (a password change increments it -> every older token
is refused).
"""

import asyncio
import functools
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

import anyio.to_thread
import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from pwdlib.hashers.argon2 import Argon2Hasher

from app.config import Settings

# Name of the session cookie (see routers/auth.py for its attributes).
SESSION_COOKIE: Final = "nuage_session"

JWT_ALGORITHM: Final = "HS256"
# Identifies the tokens of this application: a JWT signed with the same key
# for another purpose (a future "share link" token...) is not a session.
JWT_ISSUER: Final = "nuage-libre"

# At most this many Argon2 computations at the same time (see module docstring).
MAX_CONCURRENT_HASHES: Final = 4

# Argon2id only: verifying a hash produced by any other algorithm fails.
_password_hash = PasswordHash((Argon2Hasher(),))
_hash_slots = asyncio.Semaphore(MAX_CONCURRENT_HASHES)


async def hash_password(password: str) -> str:
    """Argon2id hash of ``password`` (PHC string, salt included)."""
    async with _hash_slots:
        return await anyio.to_thread.run_sync(_password_hash.hash, password)


@functools.cache
def _dummy_hash() -> str:
    """A real Argon2id hash of a random secret, computed once.

    Used to make a login attempt with an UNKNOWN username take as long as
    one with a known username and a wrong password (see verify_password).
    """
    return _password_hash.hash(secrets.token_urlsafe(32))


def _verify_sync(password: str, stored_hash: str | None) -> tuple[bool, str | None]:
    if stored_hash is None:
        # Unknown user: still compute one full Argon2 verification, then
        # answer "no". Without it, "unknown user" would answer in 1 ms and
        # "wrong password" in 80 ms: measuring the response time would tell
        # an attacker which usernames exist (a timing attack, CWE-208).
        _password_hash.verify(password, _dummy_hash())
        return False, None
    try:
        # verify_and_update: if the stored hash used weaker parameters than
        # today's defaults, also returns a NEW hash to save (transparent
        # upgrade at login, the only moment the clear password is known).
        return _password_hash.verify_and_update(password, stored_hash)
    except UnknownHashError:
        # Locked account ("!", see models.LOCKED_PASSWORD_HASH) or a value
        # that is not an Argon2 hash: nothing can match it. Same cost as a
        # normal verification, for the same timing reason.
        _password_hash.verify(password, _dummy_hash())
        return False, None


async def verify_password(password: str, stored_hash: str | None) -> tuple[bool, str | None]:
    """Check ``password`` against ``stored_hash`` in (roughly) constant time.

    ``stored_hash=None`` means "no such user": a dummy verification of the
    same cost is performed. Returns ``(is_valid, new_hash_or_None)``. The
    final comparison inside argon2 is itself constant-time.
    """
    async with _hash_slots:
        return await anyio.to_thread.run_sync(_verify_sync, password, stored_hash)


# --------------------------------------------------------------------- tokens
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
