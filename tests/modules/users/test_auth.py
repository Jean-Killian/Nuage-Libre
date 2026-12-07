"""Authentication (v0.6): sign-in, session tokens, revocation, CSRF, bootstrap.

Every test talks to the real application (routes, services, repository,
PostgreSQL); passwords are really hashed with Argon2id and tokens really
signed with HS256. Account management by administrators is tested in
test_user_admin.py.
"""

import statistics
import time
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pwdlib.hashers.argon2 import Argon2Hasher
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_engine
from app.core.security.tokens import JWT_ISSUER, SESSION_COOKIE
from app.modules.users import GHOST_USER_ID
from app.modules.users.deps import get_user_service
from app.modules.users.errors import InitialAdminError
from tests.conftest import bearer, create_user, parse_events

PASSWORD = "correct horse battery staple"
INVALID = {"detail": "Invalid username or password."}


async def login(client, username: str, password: str):
    return await client.post("/api/auth/login", json={"username": username, "password": password})


# --- Sign-in -------------------------------------------------------------------
async def test_valid_login_sets_an_http_only_cookie(anonymous_client):
    """T-AUTH-01: the right credentials open a session in an HttpOnly,
    SameSite=Lax cookie; the cookie alone then authenticates the browser."""
    alice = await create_user("alice", password=PASSWORD, display_name="Alice")

    response = await login(anonymous_client, "alice", PASSWORD)

    assert response.status_code == 200
    assert response.json() == {"id": str(alice), "username": "alice", "display_name": "Alice", "role": "user"}
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=")
    assert "HttpOnly" in cookie  # unreadable by JavaScript (XSS cannot steal it)
    assert "SameSite=lax" in cookie  # not sent with requests started by other sites
    assert "Path=/" in cookie
    assert f"Max-Age={get_settings().access_token_ttl_minutes * 60}" in cookie
    assert "Secure" not in cookie  # NUAGE_COOKIE_SECURE is off by default (HTTP inside Tailscale)

    # The client stored the cookie, as a browser would: no header needed.
    me = await anonymous_client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["username"] == "alice"


async def test_usernames_are_case_insensitive_at_login(anonymous_client):
    """T-AUTH-02: "  Alice " signs in to the account "alice"."""
    await create_user("alice", password=PASSWORD)

    assert (await login(anonymous_client, "  Alice ", PASSWORD)).status_code == 200


async def test_every_failed_login_gets_the_same_answer(anonymous_client):
    """T-AUTH-03 / T-SEC-15: wrong password, unknown username, deactivated
    account and the locked seed account all get the SAME 401 answer, and
    no cookie: the answer reveals nothing about which usernames exist."""
    await create_user("alice", password=PASSWORD)
    await create_user("bob", password=PASSWORD)
    async with get_engine().begin() as conn:
        await conn.execute(text("UPDATE users SET is_active = false WHERE username = 'bob'"))

    attempts = [
        ("alice", "wrong password!!"),
        ("nobody", PASSWORD),
        ("bob", PASSWORD),  # right password, but deactivated
        ("ghost", "!"),  # the seed account is locked: not even its marker works
        ("ghost", PASSWORD),
    ]
    for username, password in attempts:
        response = await login(anonymous_client, username, password)
        assert response.status_code == 401, username
        assert response.json() == INVALID
        assert "set-cookie" not in response.headers
    assert (await anonymous_client.get("/api/auth/me")).status_code == 401


async def test_unknown_username_takes_as_long_as_a_wrong_password(anonymous_client):
    """T-AUTH-04 / T-SEC-16 (timing attack, CWE-208): an unknown username still
    pays for one Argon2 verification. Without the dummy hash, it would answer
    in about 1 ms against tens of ms for a known one."""
    await create_user("alice", password=PASSWORD)

    async def duration(username: str) -> float:
        timings = []
        for _ in range(3):
            start = time.perf_counter()
            assert (await login(anonymous_client, username, "wrong password!!")).status_code == 401
            timings.append(time.perf_counter() - start)
        return statistics.median(timings)

    known, unknown = await duration("alice"), await duration("nobody")

    assert known > 0.01  # Argon2id really runs (tens of milliseconds)
    assert unknown > 0.5 * known


async def test_login_body_is_bounded(anonymous_client):
    """T-AUTH-05: a huge password is refused before Argon2 runs (it would
    otherwise make the server hash megabytes per request)."""
    response = await login(anonymous_client, "alice", "x" * 10_000)

    assert response.status_code == 422


# --- Protected routes ------------------------------------------------------------
SOME_ID = "00000000-0000-4000-8000-000000000000"
PROTECTED = [
    ("GET", "/api/auth/me"),
    ("POST", "/api/auth/password"),
    ("GET", "/api/conversations"),
    ("GET", f"/api/conversations/{SOME_ID}"),
    ("DELETE", f"/api/conversations/{SOME_ID}"),
    ("POST", "/api/chat"),
    ("GET", "/api/models"),
    ("GET", "/api/files"),
    ("POST", "/api/files"),
    ("GET", "/api/files/summary"),
    ("GET", f"/api/files/{SOME_ID}/download"),
    ("GET", "/api/folders"),
    ("POST", "/api/folders"),
    ("GET", f"/api/folders/{SOME_ID}"),
    ("GET", "/api/users"),
    ("POST", "/api/users"),
    ("PATCH", f"/api/users/{SOME_ID}"),
]


@pytest.mark.parametrize(("method", "path"), PROTECTED)
async def test_protected_routes_require_a_session(anonymous_client, method, path):
    """T-AUTH-06 / T-SEC-14: without a session, every route that touches data
    answers 401 (with the WWW-Authenticate header of RFC 6750), before the
    body is even validated."""
    response = await anonymous_client.request(method, path)

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated."}
    assert response.headers["www-authenticate"] == "Bearer"


async def test_public_routes_stay_public(anonymous_client):
    """T-AUTH-07: the page, its static files and the health check do not
    require a session (the login screen must be able to load)."""
    for path in ("/", "/static/js/auth.js", "/static/css/auth.css", "/api/health"):
        assert (await anonymous_client.get(path)).status_code == 200, path


def forge(claims: dict, key: str | None = None, algorithm: str = "HS256") -> dict[str, str]:
    """Authorization header with a hand-made token."""
    token = jwt.encode(
        claims, key if key is not None else get_settings().secret_key.get_secret_value(), algorithm
    )
    return {"Authorization": f"Bearer {token}"}


async def test_forged_or_expired_tokens_are_refused(anonymous_client):
    """T-AUTH-08 / T-SEC-17: a token is only accepted if it is signed with the
    server's key by HS256, not expired, from this issuer, with every claim,
    and for an account that exists."""
    now = datetime.now(UTC)
    good = {
        "sub": str(GHOST_USER_ID),
        "ver": 0,
        "iss": JWT_ISSUER,
        "iat": now,
        "exp": now + timedelta(hours=1),
    }
    assert (await anonymous_client.get("/api/auth/me", headers=forge(good))).status_code == 200

    forged = [
        forge(good, key="another key, long enough for HS256 signing"),  # not our key
        forge(good, key="", algorithm="none"),  # unsigned token ("alg": "none")
        forge(good | {"exp": now - timedelta(seconds=5)}),  # expired
        forge(good | {"iss": "someone-else"}),
        forge({key: value for key, value in good.items() if key != "ver"}),
        forge(good | {"ver": True}),  # not an integer
        forge(good | {"sub": "not-a-uuid"}),
        forge(good | {"sub": str(uuid.uuid4())}),  # well signed, but no such account
        {"Authorization": "Bearer not.a.jwt"},
        {"Authorization": "Basic Z2hvc3Q6IQ=="},  # another scheme
    ]
    for headers in forged:
        response = await anonymous_client.get("/api/auth/me", headers=headers)
        assert response.status_code == 401, headers


async def test_deactivated_account_is_signed_out_at_once(client):
    """T-AUTH-09: deactivating an account (here by SQL) refuses its token at
    the very next request: the account is re-read every time."""
    alice = await create_user("alice")
    headers = bearer(alice)
    assert (await client.get("/api/conversations", headers=headers)).status_code == 200

    async with get_engine().begin() as conn:
        await conn.execute(text("UPDATE users SET is_active = false WHERE id = :id"), {"id": alice})

    assert (await client.get("/api/conversations", headers=headers)).status_code == 401


async def test_logout_deletes_the_cookie(anonymous_client):
    """T-AUTH-10: logout expires the cookie (same attributes, Max-Age=0);
    the browser is then signed out. Logout works without a session too."""
    await create_user("alice", password=PASSWORD)
    await login(anonymous_client, "alice", PASSWORD)

    response = await anonymous_client.post("/api/auth/logout")

    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f'{SESSION_COOKIE}=""') and "Max-Age=0" in cookie
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
    assert (await anonymous_client.get("/api/auth/me")).status_code == 401
    assert (await anonymous_client.post("/api/auth/logout")).status_code == 204


async def test_token_endpoint_for_api_clients(anonymous_client):
    """T-AUTH-11: /api/auth/token returns a Bearer token in the body (no
    cookie), usable in the Authorization header."""
    await create_user("alice", password=PASSWORD)

    response = await anonymous_client.post(
        "/api/auth/token", json={"username": "alice", "password": PASSWORD}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == get_settings().access_token_ttl_minutes * 60
    assert "set-cookie" not in response.headers
    me = await anonymous_client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"}
    )
    assert me.json()["username"] == "alice"
    bad = await anonymous_client.post("/api/auth/token", json={"username": "alice", "password": "nope"})
    assert bad.status_code == 401


# --- Passwords ---------------------------------------------------------------------
async def test_change_password_revokes_the_other_sessions(anonymous_client, client):
    """T-AUTH-12: changing one's password needs the current one, follows the
    policy, signs out every other session (token_version) and gives THIS
    browser a new cookie."""
    alice = await create_user("alice", password=PASSWORD)
    await login(anonymous_client, "alice", PASSWORD)
    other_device = bearer(alice)  # a session opened elsewhere, before the change
    new = "a much longer new passphrase"

    async def change(current, new_password):
        body = {"current_password": current, "new_password": new_password}
        return await anonymous_client.post("/api/auth/password", json=body)

    wrong = await change("not my password", new)
    assert wrong.status_code == 400
    assert wrong.json() == {"detail": "The current password is incorrect."}
    assert (await change(PASSWORD, "too short")).status_code == 422
    assert (await change(PASSWORD, PASSWORD)).status_code == 422  # must differ

    response = await change(PASSWORD, new)

    assert response.status_code == 204
    assert response.headers["set-cookie"].startswith(f"{SESSION_COOKIE}=")
    assert (await anonymous_client.get("/api/auth/me")).status_code == 200  # this browser: new cookie
    assert (await client.get("/api/auth/me", headers=other_device)).status_code == 401  # revoked
    assert (await login(client, "alice", PASSWORD)).status_code == 401
    assert (await login(client, "alice", new)).status_code == 200


async def test_passwords_are_stored_as_argon2id_hashes():
    """T-AUTH-13 / T-SEC-18: the database holds an Argon2id hash with a random
    salt, never the password; the same password gives two different hashes."""
    await create_user("alice", password=PASSWORD)
    await create_user("bob", password=PASSWORD)

    async with get_engine().connect() as conn:
        hashes = (
            await conn.scalars(text("SELECT password_hash FROM users WHERE username IN ('alice', 'bob')"))
        ).all()

    assert len(hashes) == 2 and hashes[0] != hashes[1]  # different salts
    for stored in hashes:
        assert stored.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
        assert PASSWORD not in stored


async def test_weak_hashes_are_upgraded_at_login(anonymous_client):
    """T-AUTH-14: a hash made with weaker Argon2 parameters (an older version
    of the defaults) is re-computed with today's ones at the next login."""
    weak = Argon2Hasher(memory_cost=8192, time_cost=1, parallelism=1).hash(PASSWORD)
    await create_user("alice")
    async with get_engine().begin() as conn:
        await conn.execute(text("UPDATE users SET password_hash = :h WHERE username = 'alice'"), {"h": weak})

    assert (await login(anonymous_client, "alice", PASSWORD)).status_code == 200

    async with get_engine().connect() as conn:
        stored = await conn.scalar(text("SELECT password_hash FROM users WHERE username = 'alice'"))
    assert stored != weak
    assert stored.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
    assert (await login(anonymous_client, "alice", PASSWORD)).status_code == 200


# --- CSRF ----------------------------------------------------------------------------
async def test_cross_origin_state_changes_are_refused(client):
    """T-AUTH-15 / T-SEC-19: a POST / DELETE whose Origin is another site, or
    another PORT of the same machine (same-site for SameSite!), is refused
    with 403 before any route runs. Same origin, no Origin (curl, scripts)
    and safe methods (GET) pass."""
    conversation = parse_events(await client.post("/api/chat", json={"message": "keep me"}))[0]["id"]

    for origin in ("http://evil.example", "http://test:8080", "null"):
        response = await client.delete(f"/api/conversations/{conversation}", headers={"Origin": origin})
        assert response.status_code == 403, origin
        assert response.json() == {"detail": "Cross-origin request refused."}
    assert (await client.get(f"/api/conversations/{conversation}")).status_code == 200  # still there

    assert (
        await client.get("/api/conversations", headers={"Origin": "http://evil.example"})
    ).status_code == 200
    same_origin = await client.delete(f"/api/conversations/{conversation}", headers={"Origin": "http://test"})
    assert same_origin.status_code == 204


# --- Initial administrator -------------------------------------------------------------
async def ensure_admin(username="killian", password=PASSWORD, display_name="Killian"):
    return await get_user_service().ensure_initial_admin(
        seed_user_id=GHOST_USER_ID,
        username=username,
        display_name=display_name,
        password=password,
    )


async def test_initial_admin_claims_the_existing_data(client, anonymous_client):
    """T-AUTH-16: on the upgrade from v0.5, the initial administrator of .env
    CLAIMS the seed account: same id, so the conversations created before
    v0.6 are the administrator's, without moving a single row."""
    old = parse_events(await client.post("/api/chat", json={"message": "written in v0.5"}))[0]["id"]

    assert await ensure_admin() == "claimed"

    response = await login(anonymous_client, "killian", PASSWORD)
    assert response.json() == {
        "id": str(GHOST_USER_ID),
        "username": "killian",
        "display_name": "Killian",
        "role": "admin",
    }
    assert [c["id"] for c in (await anonymous_client.get("/api/conversations")).json()] == [old]
    # The tokens issued before the claim (token_version 0) no longer work.
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_initial_admin_is_created_only_once():
    """T-AUTH-17: once an administrator can sign in, .env is ignored: editing
    NUAGE_ADMIN_PASSWORD later never resets the password of the account."""
    assert await ensure_admin() == "claimed"

    assert await ensure_admin(password="another password from .env") == "existing"
    assert await ensure_admin(password=None) == "existing"


async def test_initial_admin_requires_a_password_in_env():
    """T-AUTH-18: if nobody can administer the application and .env gives no
    password, startup stops with a clear message instead of running a server
    nobody can use."""
    with pytest.raises(InitialAdminError, match="NUAGE_ADMIN_PASSWORD"):
        await ensure_admin(password=None)


async def test_new_admin_when_the_seed_was_already_claimed():
    """T-AUTH-19: if the seed account was already claimed but no administrator
    can sign in any more (deactivated by hand), a NEW administrator is
    created; a username already in use is reported clearly."""
    assert await ensure_admin() == "claimed"
    async with get_engine().begin() as conn:
        await conn.execute(text("UPDATE users SET is_active = false WHERE id = :id"), {"id": GHOST_USER_ID})

    with pytest.raises(InitialAdminError, match="already used"):
        await ensure_admin(username="killian")
    assert await ensure_admin(username="rescue") == "created"
    async with get_engine().connect() as conn:
        role = await conn.scalar(text("SELECT role FROM users WHERE username = 'rescue'"))
    assert role == "admin"
