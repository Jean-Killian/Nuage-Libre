# Software architecture

This document describes how the Nuage Libre application is organised, how a
request travels through it, and **why** each technical choice was made.

## 1. Context

```
 ┌──────────── Tailscale private network (WireGuard, Zero-Trust) ────────────┐
 │                                                                           │
 │  MacBook ─┐                                                               │
 │           ├── HTTPS/HTTP ──▶  Bazzite server (RX 7900 XTX, 32 GB RAM)     │
 │  Android ─┘                    ├── FastAPI app         (uv, port 8000)    │
 │                                ├── PostgreSQL 18       (container, 5432)  │
 │                                ├── Ollama + ROCm       (container, 11434) │
 │                                ├── Cloud storage folder (2 TB NVMe)       │
 │                                └── Samba file share    (2 TB NVMe)        │
 └───────────────────────────────────────────────────────────────────────────┘
```

The FastAPI application is the single entry point for the browser. It is the
only component allowed to talk to the database, to the AI engine and to the
cloud storage folder; none of them is meant to be reached directly by client
devices.

## 2. Feature modules (modular monolith, since v0.7)

Nuage Libre is **one application** (one process, one database, one
deployment) organised in **feature modules**: one folder per thing the
application does, each containing all the layers of that feature. This is a
*modular monolith* (or "package by feature", "vertical slices"). Until v0.6
the code was organised by technical layer (`routers/`, `services/`,
`repositories/` side by side), so one feature was spread over five folders,
and nothing stopped a module from reaching into another one's internals.
The reasons and alternatives are recorded in
[ADR 0007](adr/0007-feature-modules.md).

```
app/
├── main.py              composition root: assembles the modules (no logic)
├── core/                shared technical foundation, knows no feature
│   ├── config.py        settings from .env (pydantic-settings)
│   ├── db.py            engine, Base, SqlUnitOfWork, PersistenceError
│   ├── errors.py        DomainError hierarchy (status + user message)
│   ├── error_handlers.py  the single DomainError → HTTP translation
│   ├── text.py          invisible-character removal (names)
│   └── security/        passwords.py (Argon2), tokens.py (JWT), csrf.py
├── adapters/            implementations of ports talking to the outside
│   └── ollama/client.py the AI engine (implements chat.ports.ChatModel)
└── modules/
    ├── users/           accounts, sign-in, roles, identity of the caller
    ├── folders/         logical folders of the cloud
    ├── files/           upload, list, summary, download
    ├── chat/            streamed chat, conversations, model menu
    └── health/          GET /api/health
```

### Inside a module

Every module has the same files, so a reader who knows one knows them all
(`folders` is the reference: the smallest complete one).

| File | Layer | Responsibility | Must NOT |
|---|---|---|---|
| `router*.py` | Presentation | Parse and validate HTTP, call the service, shape the answer | Contain SQL, business rules, or `try/except` for business errors |
| `schemas.py` | Presentation | Pydantic DTOs: what goes in and out of the API | Be used by the service |
| `service.py` | Business | Use cases, rules, transaction boundaries (one unit of work per step) | Import FastAPI, SQLAlchemy or httpx (checked, §2.3) |
| `policy.py` | Business | Pure rules (name cleaning, limits): no I/O at all | Do any I/O |
| `errors.py` | Business | Domain errors of the module (each knows its HTTP status) | Build HTTP responses |
| `ports.py` | Business | `Protocol`s: what the service needs from the outside (repository, unit of work, engine) | Contain an implementation |
| `repository.py` | Data access | SQL adapter of the ports: queries + `Sql<Module>UnitOfWork` | Commit, or contain business rules |
| `models.py` | Data access | SQLAlchemy ORM classes of the module's tables | Import another module's models (foreign keys by table name) |
| `deps.py` | Wiring | FastAPI `Depends()` providers: chooses the adapters | Contain logic |
| `__init__.py` | Public API | The only names other modules may import | Expose internals |

### 2.1 Ports and adapters (light hexagonal architecture)

A service never receives a database session or an HTTP client. It receives
**ports**: interfaces written from its own point of view with
`typing.Protocol` ("something that can find a folder by id"). The concrete
classes that fulfil them are **adapters**: `SqlFolderRepository` (SQL),
`FileStorage` (disk), `OllamaClient` (HTTP to Ollama). This is the
*Dependency Inversion Principle* (the "D" of SOLID): business code and
infrastructure both depend on the abstraction, and the dependency points
**into** the business code (`app/adapters/ollama` imports
`app/modules/chat/ports.py`, never the reverse).

Consequences:

- a service is unit-tested with in-memory fakes, without PostgreSQL nor GPU
  (`tests/modules/folders/test_service.py`, `tests/modules/chat/test_service.py`);
- situations that are hard to provoke for real (two requests racing for a
  name, PostgreSQL refusing a COMMIT after a successful generation) are
  reproduced exactly;
- replacing Ollama by another engine means writing one adapter and changing
  one line of `app/modules/chat/deps.py`.

"Light" because only what varies or must be faked is behind a port: ORM
models are still the objects services handle and return (no separate
domain classes mapped by hand), which would double the code for no gain at
this size. Decision: [ADR 0008](adr/0008-ports-adapters-unit-of-work.md).

### 2.2 Unit of Work: one business operation, one transaction

`app/core/db.py: SqlUnitOfWork` opens a session and a transaction; each
module subclass creates its repositories on it (`SqlFoldersUnitOfWork` →
`uow.folders`). The service writes:

```python
async with self.uow_factory() as uow:  # BEGIN
    parent = await uow.folders.lineage(...)
    uow.folders.add(...)
# block ended normally → COMMIT; block raised → ROLLBACK, the error goes on
```

SQLAlchemy errors are translated at that boundary into `PersistenceError` /
`UniqueViolationError`, so services react to "this name is already taken"
without importing SQLAlchemy. Units of work are deliberately **short**: a
slow step (Argon2 hashing, streaming a 2 GB upload, waiting for the model)
always happens *between* two units of work, never inside one, so it never
holds one of the pooled database connections.

### 2.3 Domain errors, translated once

Services raise domain errors (`app/core/errors.py`): `NotFoundError` (404),
`ConflictError` (409), `InvalidInputError` (422)... each module subclasses
them with its own message (`FolderNameTakenError`). One FastAPI handler
(`app/core/error_handlers.py`) turns any of them into
`{"detail": "<message>"}` with the right status, exactly the shape the
interface already read. The 22 `except XxxError: raise HTTPException(...)`
blocks of the v0.6 routers are gone. Decision:
[ADR 0009](adr/0009-domain-errors-translated-once.md).

### 2.4 Rules between modules, checked automatically

| Module | May use | Through |
|---|---|---|
| `users` | nothing (bottom module) | — |
| `folders` | `users` | `get_current_user_id` |
| `files` | `users`, `folders` | `FolderService.exists/count` (fits the `FolderLookup` port of files) |
| `chat` | `users` | `get_current_user_id` |
| `health` | `chat` | the `ChatModel` port (`get_chat_model`) |

Dependencies go one way, so there is no cycle: `folders` never imports
`files` (the cloud summary, which needs both, belongs to `files`). A module
imports another one's public API (`__init__.py`) only, never its service
file or repository. Tables reference each other by name in foreign keys
(`ForeignKey("users.id")`) so no module imports another one's models.

These rules are not just written here: `uv run lint-imports`
(import-linter, contracts in `pyproject.toml`) fails if one is broken, and
it is part of the final check of every change (an *architecture fitness
function*, [ADR 0010](adr/0010-import-linter-contracts.md)). Nine
contracts: core independent of modules, only `main.py` wires everything,
services/ports/rules free of FastAPI/SQLAlchemy/httpx, adapters reached only
from `deps.py`, public APIs only, one-way dependencies.

### 2.5 Dependency injection and the composition root

Each module's `deps.py` builds its service with its adapters
(`FolderService(uow_factory=SqlFoldersUnitOfWork)`); routes receive them
with `Depends()`, and the tests replace any of them with
`app.dependency_overrides` (e.g. `get_chat_model` → `FakeOllama`).
`app/main.py` is the *composition root*: the only file that knows every
module. It includes their routers, registers the error handler and the CSRF
middleware, and runs the startup code (`users/bootstrap.py`: initial
administrator).

The identity of the caller is injected the same way:
`user_id = Depends(get_current_user_id)`, the public API of the users
module. It reads and verifies the session token, then asks
`UserService.find_session_user` whether the account may still use it
(§4.11, §4.17).

**Why this organisation?**

- **Cohesion**: everything about folders is in `app/modules/folders/`; a
  change to a feature touches one folder.
- **Testability**: each service is tested in isolation with fakes; the API
  tests still cover the whole chain with the real database.
- **Security**: validation at the boundary (schemas), ownership in every
  query (repositories), and the rules between modules are enforced, not
  hoped for.
- **Growth**: RAG (v0.9) and the agent (v0.10) arrive as new modules, using
  `files` and `chat` through their public API.

## 3. Request lifecycle: sending a chat message

1. The browser sends `POST /api/chat` with `{conversation_id, message}`.
2. **Authentication** (`get_current_user_id`): token verified, account
   re-read in a short unit of work (**401** otherwise).
3. **Validation** (`chat/schemas.py: ChatRequest`): the message must be a
   non-blank string; `conversation_id` must be a valid UUID or `null`.
   Otherwise FastAPI answers **422** automatically.
4. **`ChatService.prepare()`** (read-only):
   - the configurable maximum length is checked (**413**,
     `MessageTooLongError`);
   - new conversation → a UUID is generated in Python and the title is derived
     from the first line of the message;
   - existing conversation → it is loaded in a short unit of work (**404** if
     unknown or someone else's) together with its last *N* messages
     (`NUAGE_MAX_HISTORY_MESSAGES`);
   - the requested model is checked against the installed ones (**422**; the
     engine unreachable → **503**), after the unit of work is closed;
   - the prompt is built: history (final answers only, without the stored
     reasoning) + the new message.
   Any of these errors is a domain error, answered by the single handler.
5. The router returns a `StreamingResponse`; HTTP 200 and headers are sent
   immediately.
6. **`ChatService.stream_reply()`** relays the stream of the AI engine (the
   `ChatModel` port), converting each chunk into a typed event (`thinking` /
   `content`).
7. When the model is done, **one unit of work** inserts the conversation (if
   new), the user message and the assistant answer (ids generated in
   Python), then a `done` event is sent with the generation statistics.

### Uploading a file (summary)

1. The browser sends `POST /api/files` with the **raw bytes** as the body,
   `Content-Type: application/octet-stream` and the name in `X-File-Name`.
2. The router checks the protocol (415 / 411 / 422); the service checks the
   rules (name, size limit 413, free space 507, destination folder 404,
   asked to the folders module) **before reading the body**.
3. `FileStorage` streams the body to `<root>/<user_id>/.<file_id>.part`,
   `fsync`s it, renames it atomically to `<file_id>`.
4. Only then is the `files` row inserted (one short unit of work); if that
   fails, the bytes are deleted.

Full life cycle, failure table and diagrams: [CLOUD_STORAGE.md](CLOUD_STORAGE.md) §3.

## 4. Design decisions

### 4.1 FastAPI (async) rather than a synchronous framework

LLM answers take seconds to minutes. With a synchronous server, each waiting
request would block a worker thread. FastAPI runs on an event loop: while one
request waits for tokens from the GPU, the same process keeps serving other
requests (conversation list, health checks). This is why the whole chain is
async: `httpx.AsyncClient` for Ollama, `asyncpg` + SQLAlchemy async for
PostgreSQL.

### 4.2 Streaming with NDJSON

| Option | Pros | Cons |
|---|---|---|
| Wait for the full answer | Simplest | User stares at a spinner for 30+ s |
| WebSocket | Bidirectional | Extra protocol, connection state, overkill for request/response |
| Server-Sent Events | Standard for push | `EventSource` only supports GET, so the message would go in the URL |
| **NDJSON over a POST response** ✅ | Plain HTTP, works with `fetch()`, same format Ollama uses | Client must split lines itself (10 lines of JS) |

Each line is a JSON object with a `type` field. Typed events let the UI tell
reasoning from answer from errors, which the first version (raw text) could not.

### 4.3 One atomic transaction at the end of generation

The question and its answer are saved together, after generation, in a single
transaction (one unit of work, `async with self.uow_factory() as uow`, §2.2).

- If Ollama fails (down, out of memory, timeout) → nothing is written. The
  database never contains a question without an answer.
- If the database write fails → automatic rollback, no partial exchange
  (checked without a database by T-CSRV-02, with a unit of work whose
  COMMIT fails on purpose).

Trade-off accepted: if the user closes the tab mid-answer, the exchange is lost.

The streaming generator runs *after* the route function has returned, so it does
not reuse the request's database session: it opens its own short-lived session
from `SessionLocal` just for this final write.

### 4.4 Explicit timestamps

PostgreSQL's `now()` returns the start time of the *transaction*. Since the user
message and the answer are inserted in the same transaction, both would get the
same `created_at` and their order would be undefined. The service therefore sets
`created_at` explicitly: the request time for the question, the end of generation
for the answer.

### 4.5 UUID primary keys

Ids appear in URLs (`/api/conversations/{id}`, `/api/files/{id}/download`).
Sequential integers would reveal how many conversations exist and let anyone try
`1, 2, 3…`. Random UUIDv4s are not guessable. Combined with the ownership filter
of every query (§4.11), knowing an id is never enough to reach someone else's data.

### 4.6 PostgreSQL rather than SQLite

- Real concurrent access and a client/server model that mirrors production setups.
- Role-based privileges (least privilege, see `docs/DATABASE.md`).
- **pgvector** extension: the future RAG feature will store document embeddings
  in the same database and query them by vector similarity, so relational data
  and vector data live in one place with one backup.

### 4.7 Bounded history and explicit context size (eco-design & stability)

Every token in the prompt costs GPU time and VRAM. The application:

- re-sends at most `NUAGE_MAX_HISTORY_MESSAGES` messages;
- never re-sends the stored reasoning of previous turns (often longer than the
  answer itself);
- fixes `num_ctx` explicitly, so VRAM use is predictable (≈ 18 GB at 16k tokens
  with the Q4_K_M model) and out-of-memory crashes are avoided;
- records `token_count` and `generation_ms` for each answer, which makes it
  possible to measure usage (and, combined with a power meter, energy per answer).

### 4.8 Model selection

`GET /api/models` reads the installed models from Ollama (`/api/tags`) and keeps
only those with the `completion` capability (embedding-only models cannot chat).
They are sorted by size so the fast models come first, and the menu shows
parameter count, size on disk and whether the model exposes its reasoning (🧠).

The model name sent by the browser is **untrusted input**. `ModelCatalog.validate()`
checks it against the installed models (allow-list) before use: an unknown name
is rejected with 422 and never reaches Ollama.

Resolution order for each message:

1. the model explicitly chosen in the menu (validated);
2. otherwise, for an existing conversation, the model of its latest answer;
3. otherwise the default model (`NUAGE_MODEL`).

Each assistant message stores its own `model`, because a conversation can mix
several models; `conversations.model` holds the most recent one.

### 4.9 Markdown rendering

Models answer in Markdown. The UI converts it to HTML with **marked**, then
sanitises that HTML with **DOMPurify** before inserting it, and colours code blocks
with **highlight.js**.

- *Why sanitise?* The model's output is untrusted: it can contain raw HTML (by
  mistake, or because a prompt or — later — a document asked it to). Without
  DOMPurify, `<img src=x onerror=...>` in an answer would execute JavaScript in
  the user's browser. DOMPurify removes scripts, event handlers, iframes and
  `javascript:` URLs while keeping formatting. Verified in the end-to-end test
  (`docs/TEST_PLAN.md`, T-SEC-03).
- *Why vendor the libraries?* They are stored in `static/vendor/` with pinned
  versions and SHA-256 checksums instead of being loaded from a CDN: no request
  leaves the machine, the UI works offline, and a compromised CDN cannot inject code.
- *Streaming performance*: re-rendering on every token would be wasteful (up to
  150 tokens/s with small models). Rendering is throttled to at most one per
  screen frame with `requestAnimationFrame`, and syntax highlighting runs only once
  the answer is complete.
- User messages are never interpreted as Markdown: they stay plain text.

**Mathematics (KaTeX).** Formulas written in LaTeX are typeset with KaTeX
(vendored). The four notations models use are recognised: `$…$` and `\(…\)`
inline, `$$…$$` and `\[…\]` displayed.

- *Integration*: a small **marked extension** (custom tokenizers in
  `static/js/app.js`) detects formulas *before* Markdown rules apply, otherwise
  `a_1 * b_1` would become italics and `\(` would lose its backslash (Markdown
  escape). The extension calls `katex.renderToString()`.
- *Pipeline unchanged*: Markdown → marked (+ math) → **DOMPurify** → `innerHTML`.
  KaTeX's HTML is sanitised like everything else (defence in depth); DOMPurify
  keeps what KaTeX needs (`span` + `class`/`style`, MathML, SVG paths).
- *KaTeX hardening*: `trust: false` refuses `\href`, `\url`, `\htmlClass`,
  `\includegraphics`…; `maxExpand` and `maxSize` stop recursive macros and giant
  sizes (a "macro bomb" `\def\a{\a\a}\a` is reported as an error instead of
  freezing the tab); invalid formulas are shown in the theme's error colour with
  their source (`throwOnError: false`) instead of breaking the answer.
- *Accessibility*: output is HTML (visual) + MathML (read by screen readers).
  DOMPurify forbids MathML `<semantics>`/`<annotation>` but keeps their text; a
  DOMPurify hook empties `<annotation>` first so the raw TeX is not read aloud.
- *Dollar ambiguity*: `$5 and $10` must stay text. Rule from Pandoc: no space
  just inside the dollars, and no digit right after the closing one. Exception
  added after the end-to-end test: `$ x^2 $` (space on **both** sides), a form
  the real model writes.
- *Streaming*: a formula is rendered once its closing delimiter has arrived;
  rendered HTML is cached (bounded `Map`), so 60 re-renders per second do not
  re-typeset the same formula.

### 4.10 Front-end: visual identity and themes

The UI has its own visual identity, built around the logo (a small *kawaii*
cloud): "organic and fluid", no rectangular cards, chat bubbles shaped like
soft asymmetric clouds floating over a living sky.

**Files and how they are linked.** No build step: FastAPI serves the files as
they are. `GET /` returns `static/index.html` (route in `app/main.py`), and
every other file is served by the `StaticFiles` mount at `/static/...`.

```
static/
├── index.html          structure only; links everything below
├── css/
│   ├── themes.css      design tokens (CSS custom properties) + the 3 themes
│   ├── app.css         layout (app bar, split-screen), chat, cloud bubbles, sky
│   ├── files.css       file manager panel (private cloud)
│   └── markdown.css    typography of the model's answers
├── js/
│   ├── theme.js        theme switcher, circular reveal, "themechange" event
│   ├── layout.js       view switcher (split / chat / files), "viewchange" event
│   ├── sky.js          drifting clouds (day), star canvas (night)
│   ├── files.js        file manager (list, drag & drop upload, download)
│   └── app.js          chat logic (API, streaming, conversations, models, RAG switch)
├── fonts/              Nunito variable font (woff2), SIL Open Font License
└── vendor/             marked, DOMPurify, highlight.js (pinned)
```

```html
<link rel="stylesheet" href="/static/css/themes.css" />   <!-- tokens first -->
<link rel="stylesheet" href="/static/css/app.css" />      <!-- then components -->
<script defer src="/static/js/app.js"></script>            <!-- defer: runs after parsing, in order -->
```

**Design tokens.** Components never use a raw colour: they use variables such
as `var(--bubble-ai-bg)` or `var(--accent-ink)`. A theme is only a set of
values for these variables, selected by `<html data-theme="day|night|pro">`.
Switching theme changes one attribute; the browser recomputes every colour.
Adding a fourth theme would mean adding one block of variables, no component
change. This is the same principle as the design tokens of design systems
(Material, Carbon...).

| Theme | Intent | Background | Specific effects |
|---|---|---|---|
| **Ciel de Jour** | Creative, light | Dawn gradient, drifting blurred colour blobs ("aurora"), 7 soft clouds crossing the sky | White fluffy bubbles with "puffs", indigo text `#1E293B` |
| **Ciel de Nuit** | Creative, dark | `#0F172A`, two breathing nebulae, star field on `<canvas>` | Twinkling, mouse parallax, shooting stars, glowing accents |
| **Mode Pro** | Jury / technical audience | Pearl grey with a faint dot grid, nothing moves | Pure white surfaces, 1px borders, near-black primary buttons, discreet rounded bubbles |

**Main techniques**

- *Cloud bubbles*: asymmetric `border-radius` (8 values: horizontal / vertical
  radius of each corner) plus two circles drawn with `::before` / `::after`
  overlapping the top edge, which turns the rounded shape into a cloud. The
  pointed corner shows who is speaking.
- *Star field*: a single `<canvas>` redrawn with `requestAnimationFrame`
  (hundreds of DOM elements would be much heavier). Each star has a depth: near
  stars move more with the mouse (parallax). Drawn at `devicePixelRatio` for
  sharpness on high-density screens.
- *Theme reveal*: the View Transitions API snapshots the page, the theme
  changes, and the new snapshot is revealed by a growing `clip-path` circle
  from the clicked button. Browsers without the API simply switch instantly.
- *No flash of the wrong theme*: a 10-line inline script in `<head>` applies
  the saved theme before the first paint (first visit: follows the OS light/dark
  preference).
- *Mascot*: an SVG (three circles + a rounded rectangle = cloud) defined once in
  a `<template>` and cloned where needed. CSS makes it blink, float, and bounce
  while the model is generating.

**Accessibility (RGAA / WCAG)**

- The pastel brand colours (`#5BCEFA`, `#F5A9B8`) have a contrast of ~1.9:1 on
  white, below the 4.5:1 minimum for text. They are used for surfaces and
  decoration only; text and links use darker "ink" variants of the same hue
  (`--accent-ink`, 5.6:1 in the day theme).
- `prefers-reduced-motion`: all animations are disabled and the sky is drawn
  once, without twinkling or shooting stars (RGAA 13.8).
- The theme switcher follows the WAI-ARIA *radio group* pattern
  (`role="radio"`, `aria-checked`, arrow keys, roving `tabindex`).
- Visible keyboard focus everywhere (`:focus-visible`); Escape closes the
  mobile menu; decorative layers are `aria-hidden`.

**Eco-design and performance**

- No framework, no CSS library: 3 hand-written stylesheets.
- The star animation runs only while the night theme is shown *and* the tab is
  visible (`visibilitychange`); inactive sky layers are `visibility: hidden`
  so their CSS animations are not painted.
- Animations use `transform` and `opacity` only, which the GPU composites
  without recalculating the layout.

**Sovereignty.** The previous version loaded Tailwind CSS from a public CDN.
It is gone: fonts are served locally too (`static/fonts/`), so opening the UI
makes no request outside the machine. An automated test enforces it
(`T-SEC-04`).

### 4.11 Multi-user foundation: the "Ghost User" (v0.5)

*Historical design, completed by authentication in v0.6 (§4.17): the seam
worked as planned, only `app/auth.py` (now `app/modules/users/current_user.py`) changed among the layers that read or
write user data.*

Authentication came in v0.6, but the data model was multi-user **from v0.5**: a
minimal `users` table, `conversations.user_id` and `files.user_id` as NOT NULL
foreign keys, and every repository query filtered by `user_id`. Until login
exists, that id is always the **Ghost User**, a real row seeded by migration
`c3e9a1d4b7f2` with a hard-coded UUID (`GHOST_USER_ID`, now in `app/modules/users/current_user.py`).

The caller's identity comes from one FastAPI dependency,
`get_current_user_id()` (the *seam*). In v0.6 only its body changes (verify a
JWT); routers, services, repositories and tables stay as they are. The tests
already impersonate a second user through that seam and prove the isolation
(T-USER-03/04). Another user's resource answers 404, not 403, so the API never
confirms that an id exists. Details and alternatives considered:
[CLOUD_STORAGE.md](CLOUD_STORAGE.md) §2.3.

### 4.12 Private cloud storage

- **Bytes on disk, index in PostgreSQL.** Files are stored under
  `NUAGE_STORAGE_DIR` (2 TB NVMe) as `<user_id>/<file_id>`; the `files` table
  holds the display name, type, size, owner and a *relative* path.
- **Raw-body upload streamed to disk** rather than FastAPI's multipart
  `UploadFile`: on this server `/tmp` is a tmpfs (RAM shared with the LLM), where
  Starlette would first copy every upload. Streaming writes once, in constant
  memory, and the size limit is checked before reading.
- **Disk first, database last**, with a compensating delete if the `INSERT`
  fails: a row never points to missing bytes.
- **Two storage technologies, two adapters**: `SqlFileRepository` (SQL,
  through the files unit of work) and `FileStorage` (disk, the `FileStore`
  port), coordinated by `FileService`.
- **Folders are logical** (v0.5.1): a `folders` table (adjacency list,
  `parent_id`), never directories on disk. Composite foreign keys keep every
  tree within one user; `UNIQUE … NULLS NOT DISTINCT` forbids duplicate names,
  at the root too. A folder dropped from the computer is recreated by the
  browser (folders first, then each file through the normal streamed upload):
  the server never extracts an archive (no zip bomb, no zip slip).

Full rationale: [CLOUD_STORAGE.md](CLOUD_STORAGE.md) §5 and §11.

### 4.13 Split-screen workspace

The main screen is a CSS grid with two panels (file manager, chat) whose column
widths follow `<html data-view="split|chat|files">` (`1fr 1fr`, `0fr 1fr`,
`1fr 0fr`, animated). `js/layout.js` only sets the attribute and makes the hidden
panel `inert`. Inside the panels, layout decisions use **container queries**
(the width of the panel, not of the screen): e.g. the conversation history is a
column beside the chat when the chat panel is wide, a drawer otherwise. Below
900 px, "split" falls back to the chat. Details: [CLOUD_STORAGE.md](CLOUD_STORAGE.md) §6.

### 4.14 Following the answer while it is written (v0.5.1)

While the model writes, the chat (and the reasoning box) keeps the latest
line in view, **as long as the reader is at the bottom**. As soon as they
scroll up, the view stays where they put it, so they can read while the model
keeps writing; scrolling back to the bottom, or the "Latest" button that
appears above the composer, resumes following. `followScroll()` in
`js/app.js` implements this once and is used for both boxes.

- **Why watch the wheel, touch and keys, not only `scroll`.** A model writes
  30 to 50 tokens per second, so new content arrives between two frames. The
  `scroll` event is delivered *after* the browser has scrolled, and by then
  the next token may already have put the view back at the bottom: the user's
  gesture was undone before the code could see it (the reported bug). `wheel`,
  `touchmove` and `keydown` (↑, Page Up, Home) are delivered *before* the
  browser scrolls, so following stops at the first notch. The `scroll` event
  still catches everything else (scrollbar, find in page, screen readers).
- **One scroll per frame**: the follow-up scroll runs in
  `requestAnimationFrame`, after that frame's Markdown rendering, and checks
  again that the user did not scroll up meanwhile.
- **Nested boxes**: a wheel turn inside the reasoning box scrolls that box
  only; the chat keeps following (`innerBoxScrolls()`).
- **A click in an empty area** of the history (or on its scrollbar) pauses
  following while the button is down and resumes it on release if the view
  did not move.
- **Accessibility**: the history and the reasoning box are focusable
  (`tabindex="0"`), so they can be scrolled with the keyboard; activating
  "Latest" moves the focus to the message field (or the history while the
  model writes) instead of losing it; the smooth scroll is replaced by an
  instant jump under `prefers-reduced-motion`.

Tested in a real browser with real wheel and keyboard events
([TEST_PLAN.md](TEST_PLAN.md) §9).

### 4.15 Soft glows: clipping a little further out (v0.5.1)

A closing panel must clip its content (it slides away instead of spilling
over its neighbour), so the panels had `overflow: hidden`. That also cut the
glows of the buttons near their edges (New chat, RAG switch, composer) along
the panel's border: a straight line where the light should fade. The panels
now use `overflow: clip` with `overflow-clip-margin: var(--glow-room)` (40 px):
the clipping happens 40 px further out, where every glow has already faded.
While a panel closes, the margin returns to 0. The history drawer, which slid
in from the panel's edge, now clips itself with an animated `clip-path` that
moves exactly with it. The glows themselves were redrawn as two offset halos
(blue on the left, pink on the right, like the brand gradient) with a negative
spread, which fades from inside the shape instead of drawing an outline.

Measured on screenshots: above the RAG switch, the luminance jumped from 29 to
47 in one pixel row before the fix; it now rises smoothly. Browsers without
`overflow-clip-margin` clip at the border, as before (no regression).

### 4.16 HTTP caching of the interface (v0.5.1)

Static files were served without `Cache-Control`, so browsers reused them for a
"heuristic" period (about 10 % of the file's age) without asking the server:
after an update, a browser could combine yesterday's `app.css` with today's
`files.js` (seen during the end-to-end tests). The page and `/static` now send
`Cache-Control: no-cache`: the browser keeps its copy but revalidates it with
its ETag; an unchanged file costs a `304 Not Modified` of a few bytes
(test T-UI-03). On a local network this costs nothing noticeable, and an
update is always seen whole.

### 4.17 Authentication and access control (v0.6)

Nuage Libre now has real accounts: each person signs in, sees only their own
conversations, files and folders, and only an administrator manages the
accounts. It closes the risk "Broken access control" of §5 (OWASP A01, the
first risk of the OWASP Top 10 2021).

```
 Browser                         FastAPI                                  PostgreSQL
    │ POST /api/auth/login          │                                          │
    │ {"username","password"} ─────▶│ UserService.authenticate                 │
    │                               │   SELECT user WHERE username = ? ───────▶│
    │                               │   Argon2id verify (worker thread)        │
    │◀── 200 + Set-Cookie:          │   create_access_token(sub, ver) HS256    │
    │    nuage_session=<JWT>;       │                                          │
    │    HttpOnly; SameSite=Lax     │                                          │
    │                               │                                          │
    │ GET /api/conversations        │                                          │
    │ Cookie: nuage_session=… ─────▶│ SameOriginMiddleware (unsafe methods)    │
    │                               │ get_current_user: verify signature, exp  │
    │                               │   SELECT user WHERE id = sub ───────────▶│
    │                               │   active? token_version == ver?          │
    │                               │ route → service → repository             │
    │                               │   … WHERE user_id = <caller> ───────────▶│
    │◀── 200 [only the caller's]    │                                          │
```

**Status codes, and why they differ.**

| Situation | Answer | Reason |
|---|---|---|
| No session, or an invalid / expired / revoked token | **401** + `WWW-Authenticate: Bearer` | "Who are you?": the interface shows the login screen |
| Signed in, but the route needs the admin role (`/api/users`) | **403** | The caller is known and simply not allowed; hiding the existence of the admin routes would protect nothing (they are in the public source code) |
| Signed in, but the conversation / file / folder belongs to someone else | **404** | Same answer as an id that does not exist: the API never confirms that someone else's id is valid (IDOR prevention, unchanged since v0.5) |

**Decision 1: a signed JWT, re-checked against the database.** Alternatives:

| Option | Pros | Cons |
|---|---|---|
| Server-side sessions (random id in a cookie, `sessions` table) | Trivial revocation | One more table, one write per login, a clean-up job for expired rows |
| Pure stateless JWT (trust the token until it expires) | No database access to authenticate | **Cannot be revoked**: a deactivated account or a changed password would keep working for hours |
| **JWT + one primary-key lookup per request** ✅ | Signed, standard (RFC 7519), no session table; revocable at once through `users.is_active` and `users.token_version` | One indexed `SELECT` per request (negligible next to the request's own queries) |

The token carries `sub` (user id), `ver` (token version), `iss`, `iat`, `exp`
(12 h by default). Verification accepts **only** HS256 (never the algorithm
written in the token: no `alg: none`, no algorithm confusion) and requires
every claim. `NUAGE_SECRET_KEY` has no default value: the server refuses to
start without a key of at least 32 characters ("fail closed").

**Decision 2: where the browser keeps the token: an HttpOnly cookie.**

| Option | Readable by JavaScript (stolen by an XSS) | Sent by `<a>`, `<img>`, `<iframe>`, `<video>` | CSRF exposure |
|---|---|---|---|
| `localStorage` + `Authorization` header | **Yes**: one XSS flaw exfiltrates the session | **No**: native requests cannot carry a custom header; downloads and previews would have to go through `fetch()` + `Blob` (whole file in memory, no Range requests for videos) | None |
| **`HttpOnly; SameSite=Lax` cookie** ✅ | **No**: `document.cookie` does not show it (checked in the E2E test) | **Yes**: download links, image and PDF previews, video seeking just work, still streamed by the server | Handled: decision 5 |

The `Authorization: Bearer` header is still accepted (scripts, API tests, the
"Authorize" button of `/docs`), with a token from `POST /api/auth/token`.
`Secure` is off by default because the app is reached over plain HTTP *inside*
Tailscale (WireGuard already encrypts the traffic); `NUAGE_COOKIE_SECURE=true`
turns it on behind HTTPS (e.g. `tailscale serve`).

**Decision 3: Argon2id through `pwdlib`.** Argon2id (RFC 9106, winner of the
Password Hashing Competition, first choice of the OWASP Password Storage Cheat
Sheet) is *memory-hard*: each hash takes 64 MiB of RAM, which is exactly what
the graphics cards used to crack passwords lack. bcrypt (no memory cost,
passwords truncated at 72 bytes) and PBKDF2 (fast on GPUs) were the
alternatives. `passlib` is unmaintained since 2020 and relies on the `crypt`
module removed from Python 3.13; `pwdlib` is its maintained successor. The
hash is stored in the PHC format (`$argon2id$v=19$m=65536,t=3,p=4$salt$hash`),
so the parameters can be raised later: an older hash is re-computed at the next
login (test T-AUTH-14). Hashing runs in a worker thread (it would freeze the
event loop for every user otherwise), at most 4 at a time (RAM shared with the
LLM).

**Decision 4: sign-in leaks nothing.** One message ("Invalid username or
password.") for an unknown user, a wrong password, a deactivated or a locked
account; and an unknown username still pays for one Argon2 verification
against a dummy hash, so the response time does not reveal which usernames
exist (CWE-208, test T-AUTH-04). Password policy (NIST SP 800-63B, ANSSI):
12 to 128 characters, any character, no composition rules.

**Decision 5: CSRF.** A cookie is attached by the browser even to requests
triggered by another page. Three layers: `SameSite=Lax` (other sites cannot
send it with a POST); a JSON or raw-bytes API that another page cannot call
without a CORS preflight, never granted; and an `Origin` check
(`app/core/security/csrf.py`) refusing any unsafe method coming from another origin. The
last one covers what SameSite cannot: every **port** of the same machine is
the *same site*, so another web service of the Bazzite server would otherwise
get the cookie attached (test T-AUTH-15).

**Decision 6: RBAC with two roles, and data isolation for everyone.**
`admin` manages accounts (create, list, deactivate, reset a password);
`user` does not. Being an administrator gives **no** access to other people's
conversations or files: ownership filters apply to every account (test
T-SEC-21). There is no public sign-up and no account deletion (deactivation
is immediate, reversible and keeps the data; deletion must first delete the
bytes on disk, `files.user_id` is `ON DELETE RESTRICT`). An administrator
cannot deactivate or demote themselves, so one always remains.

**Decision 7: the upgrade from v0.5 loses nothing.** Migration `a1f4c2e9b7d3`
gives existing accounts a *locked* password (`!`, as in `/etc/shadow`) and
makes the Ghost User an administrator. At startup, if no administrator can
sign in, the account of `.env` (`NUAGE_ADMIN_USERNAME` / `NUAGE_ADMIN_PASSWORD`)
**claims** the Ghost User's row: same UUID, so every conversation, file and
folder created before v0.6 belongs to the administrator without moving a single
row (verified on the real database: 18 conversations, 68 files, 11 folders).
Once an administrator exists, `.env` is ignored, so editing it can never reset
a password.

**Known limits.** No rate limiting or lock-out after failed sign-ins (each
attempt costs Argon2 time, and only Tailscale peers can reach the server; a
lock-out would also let anyone block an account); no "forgot password" e-mail
(an administrator resets it); a token stolen *despite* HttpOnly stays valid
until a password change or deactivation; `/api/health` and `/docs` stay
public (health check of the future container; the API schema is in the public
source code anyway).

## 5. Security

| # | Risk (OWASP reference) | Mitigation in Nuage Libre | Where |
|---|---|---|---|
| 1 | Injection – SQL | SQLAlchemy expressions → always parameterised statements; no string concatenation | `repositories/`, test `T-SEC-01` |
| 2 | Injection – XSS | Markdown answers (including KaTeX output) sanitised by DOMPurify before `innerHTML`; KaTeX `trust: false`; all other text via `textContent` | `static/js/app.js` (`renderMarkdown`), T-SEC-03, T-SEC-05 |
| 2b | Untrusted parameter (model name) | Allow-list of installed chat models, 422 otherwise | `chat/catalog.py`, T-SEC-02 |
| 2c | Software supply chain | Front-end libraries and fonts vendored, pinned, checksummed; no CDN (enforced by a test) | `static/vendor/`, `static/fonts/`, T-SEC-04 |
| 3 | Broken access control (A01) | ✅ Defence in depth, see below: authentication on every data route (401), RBAC for account management (403), every query scoped by `user_id` with 404 for someone else's resource (IDOR), composite foreign keys keeping folder trees within one user even for direct SQL, one disk folder per user | `users/current_user.py`, `users/router_admin.py`, `*/repository.py`, T-AUTH-06, T-ADM-05, T-SEC-14, T-SEC-20/21/22, T-USER-03/04, T-FOLD-09, T-SEC-11 |
| 3f | Identification and authentication failures (A07) | Argon2id hashes (salted, memory-hard); same message and same duration for every failed sign-in; length-based password policy; HS256 only, all claims required, 12 h expiry; immediate revocation (deactivation, `token_version`) | `core/security/`, `users/service.py`, T-AUTH-03/04/08/09/12/13, T-ADM-06/08 |
| 3b | Path traversal (file download) | Paths built only from server UUIDs; typed `uuid` route parameter; ownership filter; `CHECK` constraint on `files.file_path`; containment check after `resolve()` (symlinks included) | `files/storage.py`, T-SEC-07/08, [CLOUD_STORAGE.md](CLOUD_STORAGE.md) §4.2 |
| 3c | Stored XSS through uploaded files | Inline display only for script-free types; text shown as `text/plain`; `nosniff`; `CSP: sandbox`; HTML/SVG always downloaded | `files/policy.py`, T-SEC-06 |
| 3d | CSRF (cross-site requests carrying the session cookie) | `SameSite=Lax` cookie; `Origin` check on every unsafe method (refuses other sites **and** other ports of the same machine); upload requires a custom header and `application/octet-stream` → CORS preflight, never granted; multipart refused (415); JSON-only bodies (a `text/plain` body is refused, 422); `Cross-Origin-Resource-Policy: same-origin` on downloads | `core/security/csrf.py`, `files/router.py`, `folders/router.py`, T-AUTH-15, T-FILE-07, T-SEC-13 |
| 3e | Unbounded recursion | Folder depth limited to 32; the recursive path query is bounded, even on a cycle made by hand | `folders/repository.py`, T-FOLD-07, T-SEC-12 |
| 4 | Security misconfiguration | DB port bound to localhost; restricted DB role; secrets outside Git | `compose.yaml`, `db/init/` |
| 5 | Cryptographic failures / secrets (A02) | Random passwords and the JWT signing key (`NUAGE_SECRET_KEY`, no default, ≥ 32 characters) in `.env` (`chmod 600`, git-ignored); `SecretStr` keeps them out of logs; the tests sign with their own random key | `.env.example`, `core/config.py` |
| 6 | Insecure design – data integrity | FK, CHECK constraint, atomic transactions | `*/models.py`, `chat/service.py`, T-CSRV-02 |
| 7 | Information disclosure | Generic error messages to clients, details only in logs; domain error messages written for users, SQL errors translated before reaching a service | `chat/service.py`, `core/db.py`, T-CORE-04 |
| 8 | Resource exhaustion (LLM10 *Unbounded Consumption*) | Max message length, bounded history, `limit` validated, fixed context size; uploads: size limit checked before reading (413), `Content-Length` required (411), free-disk reserve (507), streaming in constant memory | `core/config.py`, `chat/service.py`, `files/router.py`, `files/service.py` |
| 8b | Header injection / spoofed file names | Names cleaned: control characters (CR/LF), bidirectional overrides (RTLO), path parts removed; NFC | `file_policy.clean_filename`, T-POL-01 |
| 9 | Prompt injection (LLM01) | Not exploitable yet (files are stored, not read by the model; no tools). Will be addressed with RAG: documents treated as untrusted data, no tool execution from document content | Roadmap v0.9 |

### 5.1 Broken access control: defence in depth

Each layer below stops an attacker on its own; they do not rely on each other.

| Layer | Who it stops | Mechanism |
|---|---|---|
| 1. Network: **Tailscale VPN** | Anyone on the Internet or the local Wi-Fi | The app is reached only through the WireGuard tailnet (device keys, Zero-Trust ACLs); PostgreSQL and Ollama listen on `127.0.0.1` only |
| 2. Application authentication: **JWT + Argon2id** | A tailnet device without an account (a shared tablet, a guest) | Every data route answers 401 without a valid, non-revoked session (§4.17) |
| 3. Authorisation: **RBAC** | A signed-in member trying to manage accounts | `require_admin` → 403 on `/api/users` |
| 4. Ownership: **SQL scoping** | A signed-in user guessing or stealing another user's ids (IDOR) | `WHERE user_id = <caller>` in every repository query → 404; composite foreign keys forbid cross-user folder trees in the database itself |
| 5. **Disk** | A bug or a tampered row trying to reach another user's bytes | `<storage>/<user_id>/<file_id>` (folders mode 700, files 600), paths built only from server UUIDs, containment check after `resolve()` |
| 6. **Separate administrative channels (SSH / SMB)** | App accounts reaching the server's files directly | App accounts are rows of `users`, **not** operating-system accounts: they have no SSH login and no Samba access. The Samba share is restricted to the server owner (`valid users = killian`) and the database to `127.0.0.1` |

**Trust boundary, stated honestly.** The server owner is trusted: through SSH
or the `NuageLibre` Samba share (which contains the storage folder) they can
read every account's files on disk. That is inherent to self-hosting without
per-user encryption. Recommended now that several people use the cloud: move
`NUAGE_STORAGE_DIR` out of the share, or hide it with Samba's `veto files`
(`docs/CLOUD_STORAGE.md` §9).

References: OWASP Top 10, OWASP Top 10 for LLM Applications (2025),
OWASP ASVS 4.0 (V2 authentication, V3 session management, V4 access control),
OWASP Password Storage and CSRF Prevention cheat sheets, NIST SP 800-63B,
ANSSI recommendations for PostgreSQL deployments.
