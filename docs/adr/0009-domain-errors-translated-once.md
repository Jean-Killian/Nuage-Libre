# 0009. Raise domain errors in services, translate them to HTTP once

- Status: Accepted
- Date: 2026-12-07

## Context

In v0.6 the services raised their own exception classes and every router
mapped them to HTTP by hand: the routers had 25 `except` blocks, 22 of them
of the form `except XxxError: raise HTTPException(...)` (6 for the upload
route alone). The same error could receive
different codes or messages in two routes, and forgetting one `except`
turned a user mistake into a 500 error. The message shown to the user was
written in the router, far from the rule it explained.

## Decision

- `app/core/errors.py` defines `DomainError` and one subclass per meaning,
  each carrying its HTTP status: `BadRequestError` 400, `UnauthorizedError`
  401 (with `WWW-Authenticate: Bearer`), `NotFoundError` 404,
  `ConflictError` 409, `TooLargeError` 413, `InvalidInputError` 422,
  `ServerError` 500, `ServiceUnavailableError` 503,
  `InsufficientStorageError` 507.
- Each module subclasses them in its `errors.py` with the user-facing
  message (`FolderNameTakenError`: "A folder with this name already exists
  here.").
- One FastAPI handler (`app/core/error_handlers.py`, registered in
  `main.py`) answers `{"detail": message}` with the status: the same shape
  as FastAPI's `HTTPException`, so the web interface did not change.
- `errors.py` imports nothing from FastAPI (the status is a standard-library
  `http.HTTPStatus`), so the services stay free of the web framework.

## Alternatives considered

| Option | Why not |
|---|---|
| Keep `try/except` in every route | Duplication, inconsistent codes, easy to forget |
| Raise `HTTPException` in services | Ties the business code to HTTP and FastAPI |
| A separate error → status mapping table in the web layer | The meaning and the status would live in two places; the chosen form keeps them on the same line |
| RFC 9457 *Problem Details* (`application/problem+json`) | A good standard, but it would change the answer format the interface reads; can be adopted later in the single handler |

## Consequences

- Routers lost their business `try/except` blocks: 3 `except` remain, none
  for a business rule: an undecodable `X-File-Name` header and a client
  disconnecting mid-upload (protocol events the service cannot know), and
  the health check, whose job is to turn an engine failure into "down".
- A business error knows its HTTP status number. This is a deliberate
  compromise: the alternative (a mapping in the web layer) costs more than
  it protects in a web-only application.
- Every status and message of v0.6 is preserved (checked by the 215 API
  tests); T-CORE-01 checks the handler itself.
