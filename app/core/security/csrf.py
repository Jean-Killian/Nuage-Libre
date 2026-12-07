"""CSRF defence in depth: refuse state-changing requests sent by another origin.

Why it is needed once a cookie authenticates the user
------------------------------------------------------
A browser attaches the session cookie to every request sent to this
server, including requests that ANOTHER page triggers (a form that posts
to http://nuage-libre/api/...). This is Cross-Site Request Forgery (CSRF).
Three layers already stop it in Nuage Libre:

1. ``SameSite=Lax`` on the cookie: a request started by another *site* is
   sent without the cookie (except plain link navigations, which are GET).
2. The API only accepts bodies another page cannot send without the
   browser's permission (CORS preflight, never granted here): JSON
   (``Content-Type: application/json``) and raw uploads with a custom
   ``X-File-Name`` header. Tests T-FILE-07 and T-SEC-13 check it.
3. This middleware, for what SameSite does NOT cover: SameSite works on
   *sites* (scheme + registrable domain), and every port of the same
   machine is the SAME site. Another web service of the Bazzite server
   (http://100.67.50.109:8080, a compromised dev server...) would be
   "same-site" and get the cookie attached.

The check (OWASP CSRF Prevention Cheat Sheet, "Verifying Origin with
standard headers"): browsers add an ``Origin`` header to every POST, PUT,
PATCH and DELETE request, and scripts cannot change it. If it is present
and does not designate this server (same host and port as the ``Host``
header the browser used), the request is refused with 403 before any
route runs. A request WITHOUT ``Origin`` does not come from a cross-origin
web page (curl, scripts, tests): it is let through, as CSRF needs a
victim's browser.

It is a pure ASGI middleware (not Starlette's BaseHTTPMiddleware): it does
not wrap the response, so the streamed chat answers and file downloads go
through untouched.
"""

from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

# Methods that must not change anything on the server (RFC 9110 §9.2.1).
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


def is_same_origin(origin: str, host: str | None) -> bool:
    """Does the ``Origin`` header designate the server reached via ``host``?

    ``Origin: null`` (sandboxed frames, local files...) never matches.
    """
    if not host or origin == "null":
        return False
    parts = urlsplit(origin)
    return parts.scheme in ("http", "https") and parts.netloc.lower() == host.lower()


class SameOriginMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in SAFE_METHODS:
            headers = Headers(scope=scope)
            origin = headers.get("origin")
            if origin is not None and not is_same_origin(origin, headers.get("host")):
                response = JSONResponse({"detail": "Cross-origin request refused."}, status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
