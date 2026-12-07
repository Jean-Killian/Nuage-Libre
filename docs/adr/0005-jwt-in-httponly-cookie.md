# 0005. Authenticate with a JWT in an HttpOnly cookie, checked against the database

- Status: Accepted
- Date: 2026-11-13

## Context

From v0.6, several people use the same server and must only see their own
data. Sessions must be revocable at once (deactivated account, changed
password). Downloads, image and PDF previews and video seeking are made by the
browser itself (`<a>`, `<img>`, `<video>`), which cannot add an
`Authorization` header.

## Decision

On sign-in, the server returns a **JWT signed with HS256** (`sub`, `ver`,
`iss`, `iat`, `exp` = 12 h) in a cookie `HttpOnly; SameSite=Lax`. Every
request verifies the signature with the algorithm fixed by the server, then
reads the account by primary key: inactive account or different
`token_version` = 401. Passwords are hashed with **Argon2id** (`pwdlib`).
Cross-site writes are refused by an `Origin` check middleware. A Bearer
header is also accepted for scripts and `/docs`.

## Alternatives considered

| Option | Why not |
|---|---|
| Server-side sessions (`sessions` table) | One more table, one write per sign-in, expired rows to clean up |
| Stateless JWT, never checked against the database | Cannot be revoked before it expires |
| Token in `localStorage` + `Authorization` header | Readable by any XSS; `<img>`/`<video>` cannot send it |
| bcrypt / PBKDF2 for passwords | Not memory-hard (cheap on GPUs); bcrypt truncates at 72 bytes |

## Consequences

- One indexed `SELECT` per request (negligible).
- An XSS cannot read the session token; CSRF needs its own defences
  (`SameSite`, `Origin` check, no simple cross-site requests accepted).
- `NUAGE_SECRET_KEY` (≥ 32 characters, no default) becomes a critical secret:
  changing it signs everyone out.
- Details and known limits: [ARCHITECTURE.md](../ARCHITECTURE.md) §4.17.
