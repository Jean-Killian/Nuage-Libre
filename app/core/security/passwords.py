"""Password hashing: Argon2id (``pwdlib``).

Pure functions: no database, no HTTP. The users module
(``app/modules/users/service.py``) is built on top of them. Part of
``app.core`` since v0.7 (it was the first half of ``app/security.py``).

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
"""

import asyncio
import functools
import secrets
from typing import Final

import anyio.to_thread
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from pwdlib.hashers.argon2 import Argon2Hasher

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
        # Locked account ("!", see LOCKED_PASSWORD_HASH in app/modules/users/models.py) or a value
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
