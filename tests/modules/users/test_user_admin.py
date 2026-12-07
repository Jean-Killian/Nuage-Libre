"""Account management (RBAC) and end-to-end isolation between real sessions (v0.6).

``client`` is signed in as the seed account, an administrator. Plain users
are created with ``create_user`` and reached with ``act_as`` (real tokens)
or by really signing in through /api/auth/login.
"""

import httpx
import pytest
from sqlalchemy import text

from app.core.db import get_engine
from app.main import app
from app.modules.users import GHOST_USER_ID
from tests.conftest import bearer, create_folder, create_user, parse_events, upload

PASSWORD = "temporary password 2026"


def new_account(**changes) -> dict:
    return {"username": "alice", "display_name": "Alice", "password": PASSWORD} | changes


# --- Administrators manage the accounts --------------------------------------------
async def test_admin_lists_the_accounts(client):
    """T-ADM-01: administrators first, then by username; no password hash nor
    token version in the answer."""
    await create_user("zoe")
    await create_user("bob")

    response = await client.get("/api/users")

    assert response.status_code == 200
    users = response.json()
    assert [u["username"] for u in users] == ["ghost", "bob", "zoe"]
    assert set(users[0]) == {"id", "username", "display_name", "role", "is_active", "created_at"}


async def test_admin_creates_an_account_that_can_sign_in(client, anonymous_client):
    """T-ADM-02: 201 + Location; the username is stored in lower case; the
    role defaults to "user"; the person signs in with the temporary password."""
    response = await client.post(
        "/api/users", json=new_account(username="Alice", display_name="  Alice  Martin ")
    )

    assert response.status_code == 201
    body = response.json()
    assert response.headers["location"] == f"/api/users/{body['id']}"
    assert (body["username"], body["display_name"], body["role"], body["is_active"]) == (
        "alice",
        "Alice Martin",
        "user",
        True,
    )
    signed_in = await anonymous_client.post(
        "/api/auth/login", json={"username": "alice", "password": PASSWORD}
    )
    assert signed_in.status_code == 200


@pytest.mark.parametrize(
    "changes",
    [
        {"username": "al"},  # too short
        {"username": "alice smith"},  # space
        {"username": "-alice"},  # starts with a symbol
        {"username": "alice/../root"},
        {"password": "short"},  # under 12 characters
        {"password": " " * 20},  # spaces only
        {"password": "x" * 129},  # over 128 characters
        {"display_name": "   "},
        {"display_name": "x" * 101},
        {"role": "superadmin"},
    ],
)
async def test_invalid_accounts_are_refused(client, changes):
    """T-ADM-03: the account rules (account_policy.py) are applied: 422, nothing created."""
    response = await client.post("/api/users", json=new_account(**changes))

    assert response.status_code == 422
    assert [u["username"] for u in (await client.get("/api/users")).json()] == ["ghost"]


async def test_usernames_cannot_be_taken_twice(client):
    """T-ADM-04: same username, whatever the case -> 409."""
    assert (await client.post("/api/users", json=new_account())).status_code == 201

    response = await client.post("/api/users", json=new_account(username="ALICE"))

    assert response.status_code == 409
    assert response.json() == {"detail": "This username is already taken."}


async def test_plain_users_get_403_on_account_management(client, act_as, anonymous_client):
    """T-ADM-05 / T-SEC-20 (RBAC): a signed-in plain user is identified but not
    allowed: 403 on every /api/users route, and nothing changes. Anonymous: 401."""
    member = await create_user("member")
    act_as(member)

    assert (await client.get("/api/users")).status_code == 403
    assert (await client.post("/api/users", json=new_account())).status_code == 403
    response = await client.patch(f"/api/users/{GHOST_USER_ID}", json={"is_active": False})
    assert response.status_code == 403
    assert response.json() == {"detail": "Administrators only."}
    # Trying to make oneself an administrator is refused too.
    assert (await client.patch(f"/api/users/{member}", json={"role": "admin"})).status_code == 403

    assert (await anonymous_client.get("/api/users")).status_code == 401
    async with get_engine().connect() as conn:
        rows = (
            await conn.execute(text("SELECT username, role, is_active FROM users ORDER BY username"))
        ).all()
    assert [tuple(r) for r in rows] == [("ghost", "admin", True), ("member", "user", True)]


async def test_deactivation_signs_out_and_survives_reactivation(client, anonymous_client):
    """T-ADM-06: a deactivated account is refused at once (token AND login);
    once reactivated, it signs in again, but the sessions opened before the
    deactivation stay revoked (token_version)."""
    alice = (await client.post("/api/users", json=new_account())).json()["id"]
    old_session = bearer(alice)
    assert (await anonymous_client.get("/api/auth/me", headers=old_session)).status_code == 200

    response = await client.patch(f"/api/users/{alice}", json={"is_active": False})

    assert response.status_code == 200 and response.json()["is_active"] is False
    assert (await anonymous_client.get("/api/auth/me", headers=old_session)).status_code == 401
    credentials = {"username": "alice", "password": PASSWORD}
    assert (await anonymous_client.post("/api/auth/login", json=credentials)).status_code == 401

    assert (await client.patch(f"/api/users/{alice}", json={"is_active": True})).status_code == 200
    assert (await anonymous_client.get("/api/auth/me", headers=old_session)).status_code == 401
    assert (await anonymous_client.post("/api/auth/login", json=credentials)).status_code == 200


async def test_admins_cannot_lock_themselves_out(client):
    """T-ADM-07: an administrator can neither deactivate nor demote their
    own account (409), so at least one administrator always remains; they
    can still rename themselves."""
    for changes in ({"is_active": False}, {"role": "user"}):
        response = await client.patch(f"/api/users/{GHOST_USER_ID}", json=changes)
        assert response.status_code == 409, changes

    renamed = await client.patch(f"/api/users/{GHOST_USER_ID}", json={"display_name": "Killian"})
    assert renamed.status_code == 200
    assert (await client.get("/api/auth/me")).json()["display_name"] == "Killian"


async def test_admin_resets_a_forgotten_password(client, anonymous_client):
    """T-ADM-08: the new password works, the old one no longer does, and the
    sessions opened with the old one are revoked."""
    alice = (await client.post("/api/users", json=new_account())).json()["id"]
    old_session = bearer(alice)
    new_password = "a brand new temporary one"

    response = await client.patch(f"/api/users/{alice}", json={"password": new_password})

    assert response.status_code == 200
    assert (await anonymous_client.get("/api/auth/me", headers=old_session)).status_code == 401
    login = anonymous_client.post
    assert (
        await login("/api/auth/login", json={"username": "alice", "password": PASSWORD})
    ).status_code == 401
    assert (
        await login("/api/auth/login", json={"username": "alice", "password": new_password})
    ).status_code == 200


async def test_role_changes_apply_at_the_next_request(client, act_as):
    """T-ADM-09: the role is read from the database on every request, so a
    promotion or a demotion applies at once, with the same token."""
    alice = (await client.post("/api/users", json=new_account())).json()["id"]
    assert (await client.patch(f"/api/users/{alice}", json={"role": "admin"})).status_code == 200

    act_as(alice)
    assert (await client.get("/api/users")).status_code == 200
    # Alice, now an administrator, demotes the seed account, which loses
    # access with the very token it still holds.
    assert (await client.patch(f"/api/users/{GHOST_USER_ID}", json={"role": "user"})).status_code == 200
    act_as(GHOST_USER_ID)
    assert (await client.get("/api/users")).status_code == 403


async def test_invalid_updates(client):
    """T-ADM-10: unknown account -> 404; empty body or unknown field (e.g.
    trying to rename the login or set token_version) -> 422."""
    unknown = "00000000-0000-4000-8000-000000000000"
    assert (await client.patch(f"/api/users/{unknown}", json={"is_active": True})).status_code == 404
    assert (await client.patch(f"/api/users/{GHOST_USER_ID}", json={})).status_code == 422
    for field in ({"username": "root"}, {"token_version": 0}, {"password_hash": "x"}):
        assert (await client.patch(f"/api/users/{GHOST_USER_ID}", json=field)).status_code == 422, field


# --- Isolation between two REAL sessions (IDOR) ----------------------------------------
async def signed_in_client(username: str, password: str) -> httpx.AsyncClient:
    """A separate "browser": its own cookie jar, signed in through /api/auth/login."""
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    response = await c.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200
    return c


async def test_user_b_cannot_touch_user_a_data(fake_ollama):
    """T-SEC-21 (IDOR, end to end): Alice and Bob really sign in (cookies).
    Bob, knowing the exact ids of Alice's resources, can neither list, read,
    continue nor delete her conversation, nor see, download or upload into
    her files and folders. Every answer is 404, exactly as for an id that
    does not exist. Being an administrator does not give access either."""
    await create_user("alice", password=PASSWORD)
    await create_user("bob", password=PASSWORD)
    await create_user("root", password=PASSWORD, role="admin")
    alice = await signed_in_client("alice", PASSWORD)
    bob = await signed_in_client("bob", PASSWORD)
    admin = await signed_in_client("root", PASSWORD)
    try:
        conversation = parse_events(await alice.post("/api/chat", json={"message": "my secret"}))[0]["id"]
        folder = (await create_folder(alice, "Private")).json()["id"]
        file_id = (await upload(alice, b"alice's diary", "diary.txt", folder_id=folder)).json()["id"]

        for intruder in (bob, admin):
            assert (await intruder.get("/api/conversations")).json() == []
            assert (await intruder.get(f"/api/conversations/{conversation}")).status_code == 404
            continued = await intruder.post(
                "/api/chat", json={"conversation_id": conversation, "message": "hi"}
            )
            assert continued.status_code == 404
            assert (await intruder.delete(f"/api/conversations/{conversation}")).status_code == 404

            assert (await intruder.get("/api/files")).json() == []
            assert (await intruder.get(f"/api/files?folder_id={folder}")).status_code == 404
            download = await intruder.get(f"/api/files/{file_id}/download")
            assert download.status_code == 404 and b"diary" not in download.content
            assert (await intruder.get(f"/api/folders/{folder}")).status_code == 404
            assert (await upload(intruder, b"x", "planted.txt", folder_id=folder)).status_code == 404
            assert (await intruder.get("/api/files/summary")).json()["files"] == 0

        # Alice still has everything, untouched.
        detail = (await alice.get(f"/api/conversations/{conversation}")).json()
        assert [m["content"] for m in detail["messages"]] == ["my secret", "Hello Killian!"]
        assert (await alice.get(f"/api/files/{file_id}/download")).content == b"alice's diary"
        assert [f["filename"] for f in (await alice.get(f"/api/files?folder_id={folder}")).json()] == [
            "diary.txt"
        ]
    finally:
        for c in (alice, bob, admin):
            await c.aclose()


async def test_files_are_stored_in_one_folder_per_user(fake_ollama):
    """T-SEC-22: on disk, each account's bytes live in its own sub-folder
    "<storage>/<user_id>/" (mode 700), named after server-side UUIDs only."""
    from tests.conftest import TEST_STORAGE_DIR

    alice_id = await create_user("alice", password=PASSWORD)
    bob_id = await create_user("bob", password=PASSWORD)
    alice = await signed_in_client("alice", PASSWORD)
    bob = await signed_in_client("bob", PASSWORD)
    try:
        a = (await upload(alice, b"A", "same name.txt")).json()["id"]
        b = (await upload(bob, b"B", "same name.txt")).json()["id"]
    finally:
        await alice.aclose()
        await bob.aclose()

    assert (TEST_STORAGE_DIR / str(alice_id) / a).read_bytes() == b"A"
    assert (TEST_STORAGE_DIR / str(bob_id) / b).read_bytes() == b"B"
    for owner in (alice_id, bob_id):
        assert (TEST_STORAGE_DIR / str(owner)).stat().st_mode & 0o777 == 0o700
