"""HTTP routes of authentication (presentation layer).

    POST /api/auth/login      sign in: sets the session cookie      (browser)
    POST /api/auth/token      sign in: returns a Bearer token        (scripts, /docs)
    POST /api/auth/logout     sign out: deletes the cookie           -> 204
    GET  /api/auth/me         the signed-in account                  (401 if none)
    POST /api/auth/password   change one's own password              -> 204

Why an HttpOnly cookie for the browser (and not localStorage)
--------------------------------------------------------------
The session token is a bearer credential: whoever holds it IS the user
until it expires. Where the browser keeps it decides who can steal it.

- ``localStorage`` + an ``Authorization`` header: any JavaScript running in
  the page can read the token. A single XSS flaw (a malicious file name, a
  Markdown answer that escaped sanitising...) would send it to an attacker,
  who could then use the account from anywhere, for hours.
- ``HttpOnly`` cookie: the browser sends it with every request to this
  server, but JavaScript CANNOT read it (``document.cookie`` does not show
  it). An XSS can still act inside the open page, but cannot exfiltrate
  the session.

A cookie has a second, very practical advantage for a private cloud: the
browser sends it by itself on EVERY request, including the ones it makes
natively. ``<a href="/api/files/{id}/download">``, an ``<img>``, a PDF
opened in a new tab or a video that seeks with Range requests cannot carry
a custom ``Authorization`` header set by JavaScript; with a cookie they
just work, still streamed by the server with constant memory.

Cookie attributes: ``HttpOnly`` (see above); ``SameSite=Lax`` (the browser
does not attach it to requests sent by OTHER websites, except plain link
navigations: CSRF protection); ``Path=/``; ``Max-Age`` = token lifetime;
``Secure`` when NUAGE_COOKIE_SECURE=true (HTTPS only, see app/config.py).
Remaining same-site cases are covered by the Origin check of
``app/csrf.py``.

``/api/auth/token`` gives the same token in the JSON body, for clients that
are not browsers (scripts, the "Authorize" button of /docs). The web
interface never uses it.
"""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentUser, get_current_user
from app.config import Settings, get_settings
from app.database import get_session
from app.dependencies import get_user_service
from app.models import User
from app.schemas import CurrentUserOut, LoginRequest, PasswordChange, TokenOut
from app.security import SESSION_COOKIE, create_access_token
from app.services.user_service import InvalidCredentialsError, UserService, WrongPasswordError

router = APIRouter(prefix="/api/auth", tags=["authentication"])

# Same message for an unknown username, a wrong password and a deactivated
# account (see InvalidCredentialsError): nothing to learn from the answer.
INVALID_CREDENTIALS = "Invalid username or password."


def _set_session_cookie(response: Response, user: User, settings: Settings) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=create_access_token(user.id, user.token_version, settings),
        max_age=settings.access_token_ttl_minutes * 60,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


async def _authenticate(service: UserService, session: AsyncSession, body: LoginRequest) -> User:
    try:
        return await service.authenticate(session, body.username, body.password)
    except InvalidCredentialsError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=INVALID_CREDENTIALS,
            headers={"WWW-Authenticate": "Bearer"},
        ) from None


@router.post(
    "/login",
    response_model=CurrentUserOut,
    responses={401: {"description": "Invalid username or password (or deactivated account)"}},
)
async def login(
    body: LoginRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
    service: UserService = Depends(get_user_service),
    settings: Settings = Depends(get_settings),
) -> CurrentUserOut:
    """Check the credentials and open a session (HttpOnly cookie).

    The JSON body (``Content-Type: application/json``) also protects
    against "login CSRF": another website cannot send it without a CORS
    preflight, which this server never accepts.
    """
    user = await _authenticate(service, session, body)
    _set_session_cookie(response, user, settings)
    return CurrentUserOut.model_validate(user)


@router.post(
    "/token",
    response_model=TokenOut,
    responses={401: {"description": "Invalid username or password (or deactivated account)"}},
)
async def issue_token(
    body: LoginRequest,
    session: AsyncSession = Depends(get_session),
    service: UserService = Depends(get_user_service),
    settings: Settings = Depends(get_settings),
) -> TokenOut:
    """Same check as /login, but the token is returned in the body, to be
    sent as ``Authorization: Bearer <token>`` (no cookie is set)."""
    user = await _authenticate(service, session, body)
    return TokenOut(
        access_token=create_access_token(user.id, user.token_version, settings),
        expires_in=settings.access_token_ttl_minutes * 60,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(settings: Settings = Depends(get_settings)) -> Response:
    """Delete the session cookie (works even if the session already expired).

    Signing out of THIS browser only. To end every session of the account
    at once (lost phone...), change the password: it revokes all tokens.
    """
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    # The deletion must repeat the attributes the cookie was set with
    # (path, SameSite, Secure), or the browser keeps the original cookie.
    response.delete_cookie(
        key=SESSION_COOKIE, path="/", httponly=True, samesite="lax", secure=settings.cookie_secure
    )
    return response


@router.get("/me", response_model=CurrentUserOut, responses={401: {"description": "Not signed in"}})
async def me(user: CurrentUser = Depends(get_current_user)) -> CurrentUserOut:
    """The signed-in account. The interface calls it first: 401 = show the login screen."""
    return CurrentUserOut(id=user.id, username=user.username, display_name=user.display_name, role=user.role)


@router.post(
    "/password",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        400: {"description": "The current password is incorrect"},
        422: {"description": "The new password does not follow the policy"},
    },
)
async def change_password(
    body: PasswordChange,
    user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    service: UserService = Depends(get_user_service),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Change the caller's password. Every other session of the account is
    signed out (token_version incremented); this browser gets a new cookie."""
    try:
        updated = await service.change_password(session, user.id, body.current_password, body.new_password)
    except WrongPasswordError:
        # 400, not 401: the session itself is valid; a 401 would make the
        # interface believe it expired and show the login screen.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="The current password is incorrect."
        ) from None
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _set_session_cookie(response, updated, settings)
    return response
