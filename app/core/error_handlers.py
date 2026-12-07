"""The single translation of domain errors into HTTP answers.

Separate from ``errors.py`` so that the services, which import the error
classes, never import FastAPI. Only the composition root (``app/main.py``)
calls ``register_error_handlers``.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.errors import DomainError


async def _domain_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    # Registered for DomainError only, so exc is always one; the signature
    # is the one Starlette expects from any exception handler, hence the check.
    if not isinstance(exc, DomainError):
        raise exc
    return JSONResponse({"detail": exc.message}, status_code=exc.status_code, headers=exc.headers)


def register_error_handlers(app: FastAPI) -> None:
    """Install the translation of every DomainError (called once, in main.py)."""
    app.add_exception_handler(DomainError, _domain_error_handler)
