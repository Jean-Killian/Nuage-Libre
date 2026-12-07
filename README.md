# ☁️ Nuage Libre

**Nuage Libre** ("Free Cloud") is a self-hosted personal cloud and private AI assistant.
It turns a gaming PC (AMD RX 7900 XTX, 24 GB VRAM) into a 24/7 server that I can
reach from any of my devices (MacBook, Android phone) through a private
Tailscale network. Large language models run **locally on the GPU**: no prompt,
document or answer ever leaves the machine.

> School project — Bachelor *Concepteur Développeur d'Applications* (RNCP 37873), 2026‑2027.

---

## Table of contents

1. [Features](#features)
2. [Architecture](#architecture)
3. [Tech stack](#tech-stack)
4. [Getting started](#getting-started)
5. [Configuration](#configuration)
6. [API reference](#api-reference)
7. [Tests](#tests)
8. [Project structure](#project-structure)
9. [Security](#security)
10. [Roadmap](#roadmap)
11. [Detailed documentation](#detailed-documentation)

---

## Features

**Available (v0.6)**

- 🔐 **Accounts and sign-in**: each person has their own account and only ever
  sees their own conversations, files and folders (administrators included).
  Login screen in the sky (three themes), session in an `HttpOnly` cookie (JWT),
  passwords hashed with Argon2id, "Change password" from the account menu. No
  public sign-up: an **administrator** creates accounts (temporary password,
  role *Member* or *Admin*) and can deactivate them, from a "Manage users"
  dialog. The first administrator comes from `.env` and inherits all the data
  created before v0.6. Details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) §4.17.

- 🗂️ **Private cloud**: drag & drop files (or pick them) into the file manager;
  they are streamed straight to the server's 2 TB disk, listed, viewable in the
  browser (images, PDF, audio, video, text) and downloadable. Progress bar and
  cancel per file; size limit and free-disk reserve. Details in
  [docs/CLOUD_STORAGE.md](docs/CLOUD_STORAGE.md).
- 📁 **Folders**: create folders, open them (breadcrumb, browser Back button,
  address kept on reload), upload into them, and upload **whole folders** from the
  computer (drag & drop or folder picker), sub-folders included, with one global
  progress bar. A folder with the same name is kept as "Photos (2)", never merged.
- 🪟 **Split-screen workspace**: file manager on the left, chat on the right, and
  three views (*Split* 50/50, *Chat* full screen, *Files* full screen) with an
  animated transition; the choice is remembered. On a phone, one panel at a time.
- 👥 **Multi-user from the database up**: every conversation, file and folder
  has an owner and every query is filtered by it (since v0.5, with a built-in
  "Ghost User"); authentication (v0.6) plugged into that design without
  changing a single data table.
- 🧠 **RAG preparation**: uploading only *stores* a file (`is_vectorized = false`);
  an "Add to AI memory" button (inactive until v0.9) and a "RAG context" switch in
  the chat prepare the next step.
- 💬 **Chat with a local LLM** (default: Qwen 3.8 27B, Q4_K_M quantization) with the
  answer streamed token by token. The view **follows the answer** while you are at
  the bottom, and stops as soon as you scroll up to read (the reasoning panel too);
  a "Latest" button brings you back.
- 🔀 **Model menu**: switch between every installed model (e.g. `qwen3:4b` for fast
  answers, 27B for quality), even in the middle of a conversation. The choice is
  remembered, and each answer records which model wrote it.
- 📝 **Markdown rendering**: headings, lists, tables, links, inline code and code
  blocks with syntax highlighting and a *Copy* button. Sanitised against XSS.
- ➗ **Math formulas**: LaTeX (`$…$`, `$$…$$`, `\(…\)`, `\[…\]`) typeset with KaTeX.
- 🧠 **Reasoning display**: the model's "thinking" is shown live in a collapsible
  panel, then folded away when the final answer starts.
- 💾 **Persistent conversations** stored in PostgreSQL: list, reopen, continue and
  delete past chats from a sidebar.
- 🔁 **Conversation memory**: the recent history is sent back to the model at
  each turn (bounded, to stay inside the context window).
- 📊 **Generation metrics** saved per answer (tokens, duration, tokens/s).
- 🩺 **Health check** of the AI engine and the database (status dot in the UI).
- 📱 **Responsive UI**: the conversation history is a column or a drawer depending
  on the width of the chat panel (CSS container queries).
- ☁️ **Own visual identity**: a kawaii cloud mascot, cloud-shaped chat bubbles and
  **three themes**: *Ciel de Jour* (living dawn sky with drifting clouds),
  *Ciel de Nuit* (twinkling star field with parallax and shooting stars) and
  *Mode Pro* (clean, minimal). Switch with a circular reveal animation; the
  choice is remembered. Respects the OS "reduce motion" setting.
- 🔒 **Zero third-party request**: libraries and fonts are served locally.

**Planned**: RAG (the model answers using my own files), accessibility audit,
deployment pipeline. See the [Roadmap](#roadmap).

---

## Architecture

The backend is a **modular monolith organised by feature** (since v0.7): one
application, one database, but one package per feature in `app/modules/`,
each containing its own layers (router → service → repository). Inside a
module, the business code depends on **ports** (interfaces) and never on
FastAPI, SQLAlchemy or httpx; the adapters that talk to the outside world
fulfil those ports (*light hexagonal architecture*).

```
 Browser (MacBook / phone, via Tailscale)
   │  HTTP + JSON / NDJSON stream
   ▼
┌─────────────────────────── app/main.py (composition root) ─────────────────────┐
│                                                                                 │
│  app/modules/   users      folders     files       chat        health           │
│                 ───────    ───────     ───────     ───────     ───────          │
│  router.py      /api/auth  /api/       /api/files  /api/chat   /api/health      │
│                 /api/users  folders                /api/models                  │
│  service.py     business rules, transactions (units of work), domain errors     │
│  ports.py       interfaces the service needs (typing.Protocol)                  │
│  repository.py  SQL adapter of the ports        storage.py: disk adapter        │
│                                                                                 │
│  app/core/      config · db (engine, Unit of Work) · errors · security          │
│  app/adapters/  ollama (implements the chat module's ChatModel port)            │
└─────────────────────────────────────────────────────────────────────────────────┘
   │ asyncpg (pool)          │ files                │ HTTP (NDJSON)
   ▼                         ▼                      ▼
 PostgreSQL 18 + pgvector   cloud_storage/         Ollama (ROCm, GPU)
 container "nuage-postgres" (2 TB NVMe)            container "ollama"
```

Dependencies between modules go one way (`files` → `folders` → `users`,
`chat` → `users`, `health` → `chat`), through each module's public API
(`__init__.py`). These rules are **checked automatically** by import-linter
(`uv run lint-imports`, 9 contracts in `pyproject.toml`).

The identity of the caller (`user_id`) is provided to every route by one
dependency, `get_current_user_id()` (public API of the users module): it
verifies the session token (cookie or `Authorization: Bearer`) and re-reads
the account on every request (deactivated or revoked → 401). Services report
expected failures as domain errors (`app/core/errors.py`), turned into HTTP
answers by one handler.

How one chat message flows through the system:

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as Router (chat/router_chat.py)
    participant S as ChatService
    participant DB as PostgreSQL
    participant O as Ollama (GPU)

    B->>R: POST /api/chat {conversation_id?, message}
    R->>R: validate (Pydantic)
    R->>S: prepare()
    S->>S: length limit (413)
    S->>DB: unit of work: SELECT conversation + last N messages
    S-->>R: ChatContext (prompt = history + new message)
    R-->>B: 200, start NDJSON stream
    S->>O: POST /api/chat (stream)
    loop each generated token
        O-->>S: {thinking|content}
        S-->>B: {"type":"thinking"|"content", "text":...}
    end
    S->>DB: one unit of work: INSERT user msg + answer, then COMMIT
    S-->>B: {"type":"done", token_count, generation_ms}
```

Design decisions (why feature modules, why ports, why NDJSON streaming, why
one transaction at the end, why UUIDs...) are explained in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and in the
[Architecture Decision Records](docs/adr/README.md).

---

## Tech stack

| Layer | Technology | Why |
|---|---|---|
| Web framework | **FastAPI** 0.165 (Python 3.15) | Async, automatic validation and OpenAPI docs |
| ASGI server | Uvicorn | Runs the async app |
| ORM / SQL | **SQLAlchemy 2** (async) + asyncpg | Parameterised queries, Python models |
| Migrations | **Alembic** | Versioned, reversible database schema changes |
| Database | **PostgreSQL 18** + pgvector | Relational integrity; vector search for future RAG |
| File storage | Local disk (2 TB NVMe), streamed writes with `anyio` | Files never leave the machine; constant memory, atomic writes |
| AI engine | **Ollama** (ROCm container) | Runs GGUF models on the AMD GPU |
| Front-end | HTML + vanilla JS + hand-written CSS (design tokens, 3 themes), Canvas 2D | No build step, no framework, no CDN |
| Font | Nunito (variable, vendored in `static/fonts/`) | Rounded and friendly, matches the cloud identity |
| Markdown | marked 15 + DOMPurify 3 + highlight.js 11 + KaTeX 0.16 (vendored in `static/vendor/`) | Formatted answers, XSS-safe, no CDN |
| Containers | Podman + podman-compose | Rootless containers on an immutable OS |
| Tests | pytest, pytest-asyncio, httpx | Integration tests against a real test database |
| Quality | Ruff | Linter (incl. security rules) and formatter |
| Architecture checks | import-linter | The rules between modules and layers fail the build when broken |
| Dependencies | **uv** (`pyproject.toml` + `uv.lock`) | One tool for Python, the virtual environment and reproducible, checksummed installs |
| Host | Bazzite (Fedora Atomic), Tailscale VPN | Stable 24/7 server, private remote access |

---

## Getting started

### Prerequisites

- [uv](https://docs.astral.sh/uv/) (Python package and project manager; it downloads
  the Python version written in `.python-version` by itself), Podman
- Ollama running on `127.0.0.1:11434` with the model pulled:
  ```bash
  podman exec ollama ollama pull hf.co/0bserverx/Qwen3.8-27B-Heretic-Abliterated-Uncensored-GGUF:Q4_K_M
  ```

### 1. Install the Python dependencies

```bash
cd 05_Source_Code/NuageLibre
uv sync              # creates .venv with the exact versions of uv.lock (dev tools included)
```

`uv run <command>` then runs any tool inside that environment, without
activating it. Dependencies are declared in `pyproject.toml`; `uv.lock` pins
the exact version and checksum of every package (see
[docs/adr/0006](docs/adr/0006-uv-for-dependencies.md)).

### 2. Create the secrets file

```bash
cp .env.example .env
# Replace every "change-me" with a strong random password:
python3 -c "import secrets; print(secrets.token_urlsafe(24))"
# NUAGE_SECRET_KEY (signs the sessions, at least 32 characters):
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
# Then choose NUAGE_ADMIN_USERNAME and NUAGE_ADMIN_PASSWORD (12+ characters):
# the first administrator, created at the first start.
chmod 600 .env
```

### 3. Start PostgreSQL

```bash
uv run podman-compose up -d            # first start runs db/init/01-create-roles.sh
podman logs nuage-postgres | tail      # should end with "ready to accept connections"
```

### 4. Create the tables

```bash
uv run alembic upgrade head
```

### 5. Run the application

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- Web UI: <http://127.0.0.1:8000>: sign in with `NUAGE_ADMIN_USERNAME` /
  `NUAGE_ADMIN_PASSWORD`, change the password from the account menu, then
  remove `NUAGE_ADMIN_PASSWORD` from `.env` (it is only read while no
  administrator exists).
- Interactive API docs (Swagger): <http://127.0.0.1:8000/docs> (call
  `POST /api/auth/login` there first: the browser then keeps the session cookie).

To reach it from another device over Tailscale, listen on the Tailscale
interface only (not `0.0.0.0`, which would also expose it to the local network):

```bash
uv run uvicorn app.main:app --host 100.67.50.109 --port 8000
```

---

## Configuration

All settings are environment variables (or lines in `.env`), read and
validated by [`app/config.py`](app/config.py).

| Variable | Default | Description |
|---|---|---|
| `NUAGE_DATABASE_URL` | – | App connection string (restricted `nuage_app` role) |
| `NUAGE_MIGRATION_DATABASE_URL` | – | Alembic connection string (`nuage_owner` role) |
| `NUAGE_OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama server |
| `NUAGE_MODEL` | Qwen3.8 27B Q4_K_M | Default model (pre-selected in the menu, used when none is sent) |
| `NUAGE_NUM_CTX` | `16384` | Context window in tokens (drives VRAM usage) |
| `NUAGE_MAX_HISTORY_MESSAGES` | `50` | Max messages re-sent to the model |
| `NUAGE_MAX_MESSAGE_LENGTH` | `100000` | Max characters per user message |
| `NUAGE_STORAGE_DIR` | `/var/mnt/Lexar2To/data_nuage_libre/cloud_storage` | Where uploaded files are stored (absolute path) |
| `NUAGE_MAX_UPLOAD_BYTES` | `2147483648` (2 GiB) | Largest accepted upload |
| `NUAGE_MIN_FREE_DISK_BYTES` | `2147483648` (2 GiB) | Free space that must remain on the disk after an upload |
| `NUAGE_OLLAMA_READ_TIMEOUT` | `300` | Seconds to wait between two tokens |
| `NUAGE_SQL_ECHO` | `false` | Log every SQL statement (learning/debugging) |
| `NUAGE_SECRET_KEY` | **required** | Signs the session tokens (HS256); ≥ 32 characters; changing it signs everybody out |
| `NUAGE_ACCESS_TOKEN_TTL_MINUTES` | `720` (12 h) | Lifetime of a session |
| `NUAGE_COOKIE_SECURE` | `false` | Send the session cookie over HTTPS only (turn on behind HTTPS) |
| `NUAGE_ADMIN_USERNAME` | `admin` | Initial administrator (only used while no administrator can sign in) |
| `NUAGE_ADMIN_DISPLAY_NAME` | the username | Name shown for the initial administrator |
| `NUAGE_ADMIN_PASSWORD` | – | Its password (12+ characters); remove it from `.env` after the first sign-in |

### Why the Q4_K_M model?

The previous Q6_K version of the model (22.7 GB of weights) left almost no room for
the KV cache on a 24 GB GPU and crashed with *out of memory* errors.
Measurements on the RX 7900 XTX with the Q4_K_M version:

| Context (`num_ctx`) | VRAM used by the model | Placement | Speed |
|---|---|---|---|
| 8 192 | 17.1 GB | 100 % GPU | ~34 tok/s |
| 16 384 (default) | ~18 GB | 100 % GPU | ~30–34 tok/s |
| 32 768 | 18.6 GB | 100 % GPU | — |

Other installed models appear in the menu, smallest first, with their size so the
user can judge whether a model fits in VRAM (e.g. `qwen3:4b`: 2.5 GB, ~150 tok/s).
Models whose weights alone approach 24 GB (e.g. the Q6_K variant) will be partly
offloaded to the CPU and become much slower.

---

## API reference

Full interactive documentation is generated by FastAPI at `/docs`.

| Method | Route | Description | Success |
|---|---|---|---|
| `GET` | `/api/health` | Status of Ollama and PostgreSQL (public) | 200 |
| `POST` | `/api/auth/login` | Sign in (`username`, `password`): sets the `HttpOnly` session cookie (public) | 200 / 401 / 422 |
| `POST` | `/api/auth/token` | Sign in for API clients: returns a Bearer token, no cookie (public) | 200 / 401 / 422 |
| `POST` | `/api/auth/logout` | Delete the session cookie | 204 |
| `GET` | `/api/auth/me` | The signed-in account (`id`, `username`, `display_name`, `role`) | 200 / 401 |
| `POST` | `/api/auth/password` | Change my password (other sessions are signed out) | 204 / 400 / 422 |
| `GET` | `/api/users` | All accounts (**admin**) | 200 / 403 |
| `POST` | `/api/users` | Create an account: `username`, `display_name`, temporary `password`, `role` (**admin**) | 201 / 403 / 409 / 422 |
| `PATCH` | `/api/users/{id}` | Rename, change role, (de)activate, reset password (**admin**; not on oneself for role / active) | 200 / 403 / 404 / 409 / 422 |
| `GET` | `/api/models` | Installed chat models (smallest first, default flagged) | 200 / 503 |
| `POST` | `/api/chat` | Send a message, receive an NDJSON stream | 200 / 404 / 422 / 503 |
| `GET` | `/api/conversations?limit=50` | List conversations, most recent first | 200 |
| `GET` | `/api/conversations/{id}` | One conversation with its messages | 200 / 404 |
| `DELETE` | `/api/conversations/{id}` | Delete a conversation and its messages | 204 / 404 |
| `POST` | `/api/files?folder_id=…` | Upload one file into a folder (root if absent): raw bytes as the body, name in `X-File-Name` | 201 / 404 / 411 / 413 / 415 / 422 / 507 |
| `GET` | `/api/files?folder_id=…&limit=200` | Files of one folder (root if absent), newest first | 200 / 404 |
| `GET` | `/api/files/summary` | Totals of my whole cloud (files, folders, bytes, files in the AI memory) | 200 |
| `GET` | `/api/files/{id}/download` | Download a file (`?inline=true` to view it, safe types only) | 200 / 404 |
| `POST` | `/api/folders` | Create a folder (`name`, `parent_id`, `on_conflict`: `fail` → 409 / `rename` → "Name (2)") | 201 / 404 / 409 / 422 |
| `GET` | `/api/folders?parent_id=…` | Sub-folders of a folder (root if absent), by name | 200 / 404 |
| `GET` | `/api/folders/{id}` | One folder and its path from the root (breadcrumb) | 200 / 404 |

Every route except `/api/health`, `/api/auth/login`, `/api/auth/token` and
`/api/auth/logout` requires a session (**401** otherwise); `/api/users`
requires the admin role (**403** otherwise). All routes act on behalf of the
caller: another user's conversation, file or folder answers **404**, for
administrators too. `POST`, `PATCH` and `DELETE` requests coming from another
origin are refused (**403**, `Origin` check).

`POST /api/chat` body:

```json
{ "conversation_id": null, "message": "Hello!", "model": "qwen3:4b" }
```

`model` is optional: without it, an existing conversation continues with the model
of its latest answer, and a new one uses `NUAGE_MODEL`. A model that is not
installed is rejected with **422** (allow-list).

```
```

Response (`application/x-ndjson`, one event per line):

```json
{"type": "conversation", "id": "0b6c…", "title": "Hello!", "is_new": true, "model": "qwen3:4b"}
{"type": "thinking", "text": "The user greets me…"}
{"type": "content", "text": "Hello"}
{"type": "content", "text": "! How can I help?"}
{"type": "done", "message_id": "9f1e…", "model": "qwen3:4b", "token_count": 42, "generation_ms": 1530}
```

If something fails, an `{"type": "error", "text": "..."}` event ends the stream
and nothing is saved.

---

## Tests

```bash
uv run pytest -v             # 233 tests, ~6 seconds, no GPU needed
uv run ruff check .          # lint (incl. security rules)
uv run ruff format --check .
uv run lint-imports          # architecture rules (9 contracts)
```

The tests run against a dedicated `nuage_libre_test` database (never the real
one), store uploads in a temporary folder (never the real storage) and replace
Ollama with a fake, deterministic model. Authentication is not bypassed: the
tests send real signed tokens, and real Argon2id hashes for the sign-in tests.
The services are also tested alone, with in-memory fakes of their ports (no
database, no GPU). The test folders mirror the application
(`tests/modules/<module>/`, `tests/core/`, `tests/adapters/`). The full test
plan, with the requirement covered by each test, is in
[docs/TEST_PLAN.md](docs/TEST_PLAN.md).

---

## Project structure

```
NuageLibre/
├── app/
│   ├── main.py                 # composition root: modules' routers, error handler, Origin check,
│   │                           # initial admin at startup, static files (no business logic)
│   ├── core/                   # shared foundation, knows no feature
│   │   ├── config.py           # typed settings from env / .env
│   │   ├── db.py               # engine, sessions, Base, SqlUnitOfWork, PersistenceError
│   │   ├── errors.py           # DomainError hierarchy (HTTP status + user message)
│   │   ├── error_handlers.py   # the single DomainError → HTTP translation
│   │   ├── text.py             # invisible-character removal (names)
│   │   └── security/           # passwords.py (Argon2id), tokens.py (JWT), csrf.py (Origin check)
│   ├── adapters/
│   │   └── ollama/client.py    # Ollama HTTP protocol (implements chat.ports.ChatModel)
│   └── modules/                # one package per feature, same files in each:
│       │                       # router, schemas, service, policy, errors, ports,
│       │                       # repository, models, deps, __init__ (public API)
│       ├── users/              # sign-in, accounts, roles, current_user.py, bootstrap.py
│       ├── folders/            # folders: create, list, path (the reference module)
│       ├── files/              # private cloud: upload, list, summary, download; storage.py (disk)
│       ├── chat/               # streamed chat, conversations, model menu (catalog.py)
│       └── health/             # database and AI engine up or down
├── static/
│   ├── index.html              # web UI structure (single page)
│   ├── css/                    # themes.css (tokens + 3 themes), app.css (layout, chat), files.css,
│   │                           # auth.css (login, account menu, dialogs), markdown.css
│   ├── js/                     # app.js (chat), files.js (file manager), layout.js (split-screen),
│   │                           # auth.js (session, login), admin.js (manage users),
│   │                           # theme.js (switcher), sky.js (animated skies)
│   ├── fonts/                  # Nunito woff2, served locally (+ licence, SHA256SUMS)
│   └── vendor/                 # pinned third-party JS/CSS (+ README, SHA256SUMS)
├── migrations/                 # Alembic: versioned schema changes
├── db/init/01-create-roles.sh  # PostgreSQL roles & privileges bootstrap
├── tests/                      # pytest suite: core/, adapters/, modules/<module>/ (mirrors app/)
├── docs/                       # architecture, cloud storage, database, operations, test plan, skills map
│   └── adr/                    # Architecture Decision Records: one file per decision
├── scripts/backup.sh           # manual backup: database dump + stored files (docs/OPERATIONS.md)
├── compose.yaml                # PostgreSQL container
├── alembic.ini
├── pyproject.toml              # dependencies + pytest, ruff & import-linter configuration
├── uv.lock                     # exact versions and checksums of every dependency
├── .python-version             # Python version used for development (uv)
├── CHANGELOG.md                # what changed in each version
└── .env.example                # configuration template (real .env is git-ignored)
```

---

## Security

Measures implemented so far (details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#security)):

| Threat | Mitigation |
|---|---|
| Anyone reaching the server | Sign-in required on every data route (401); sessions in an `HttpOnly`, `SameSite=Lax` cookie (JWT HS256, 12 h, revocable at once); Tailscale VPN in front |
| Stolen password database | Argon2id hashes (salted, 64 MiB memory-hard), never the passwords |
| Guessing which usernames exist | Same message and same duration for every failed sign-in (dummy Argon2 hash) |
| A member managing accounts | Role-based access control: `/api/users` is admin-only (403) |
| SQL injection | Only parameterised queries (SQLAlchemy); tested by `T-SEC-01` |
| Compromised app destroying data | App DB role `nuage_app` limited to SELECT/INSERT/UPDATE/DELETE: no DROP, no ALTER, no CREATE |
| Database exposed on the network | PostgreSQL port bound to `127.0.0.1` only |
| Secrets leaked in Git | Passwords only in `.env` (git-ignored, `chmod 600`); `.env.example` template |
| XSS via model output | Markdown converted by marked then sanitised by DOMPurify (scripts, event handlers, `javascript:` links removed); every other text inserted with `textContent` |
| Arbitrary model name sent by the client | Allow-list: the model must be installed and able to chat, else 422 |
| Access to another user's data (IDOR) | Every query filtered by `user_id`; foreign keys (composite for folders: a file or folder can only go into a folder of the same owner); 404 (not 403) for someone else's id; tested with a second user |
| Path traversal (`../../etc/passwd`) | Disk paths built only from server UUIDs; typed ids; `CHECK` constraint in the database; containment check after `resolve()` (symlinks included) |
| Stored XSS via an uploaded HTML/SVG file | Inline display only for script-free types, text shown as `text/plain`, `nosniff`, CSP `sandbox`; everything else downloaded |
| Cross-site requests (CSRF) | `SameSite=Lax` cookie; `Origin` check on every POST / PATCH / DELETE (other sites and other ports of the machine refused); raw-body upload with a custom header and JSON-only bodies → CORS preflight, never granted; multipart refused |
| Malicious archive (zip bomb, zip slip) | Not applicable by design: folders are recreated by the browser and each file uploaded on its own; the server never extracts an archive |
| Disk / RAM exhaustion by uploads | Size limit checked before reading, `Content-Length` required, free-disk reserve, streaming in constant memory |
| Compromised CDN / supply chain | Front-end libraries and fonts vendored and pinned, with SHA-256 checksums |
| Tracking by third-party servers | The UI loads nothing from the internet (no CDN, no Google Fonts); enforced by `T-SEC-04` |
| Reverse tabnabbing via links in answers | Links forced to `target="_blank" rel="noopener noreferrer"` |
| Malformed / oversized input | Pydantic validation (types, UUID format, lengths), 413 on oversize |
| Id enumeration | Random UUIDv4 primary keys instead of sequential integers |
| Internal details leaked in errors | Generic messages to the client, full stack traces only in server logs |
| Data inconsistency | Foreign key + `ON DELETE CASCADE`, `CHECK` constraint, atomic transactions |
| GPU out-of-memory | Q4_K_M model + explicit `num_ctx` + bounded history |

Known gaps: no rate limiting of sign-in attempts (each one costs an Argon2
hash, and only Tailscale peers can reach the server); the storage folder sits
inside the owner's Samba share, so the server owner can see every account's
(opaque) files on disk: move `NUAGE_STORAGE_DIR` out of the share for a
stricter separation. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) §4.17 and §5.1.

---

## Roadmap

- [x] v0.1 — Minimal chat with Ollama, streaming
- [x] v0.2 — Layered architecture, PostgreSQL persistence, migrations, tests
- [x] v0.3 — Model selector, Markdown rendering with syntax highlighting
- [x] v0.4 — Visual identity: mascot, cloud bubbles, 3 themes (day / night / pro), no CDN
- [x] v0.4.1 — LaTeX math rendering (KaTeX)
- [x] v0.5 — Private cloud (file storage, split-screen UI) + multi-user foundation (Ghost User)
- [x] v0.5.1 — Folders (create, browse, upload whole folders), chat that follows the answer without
  stealing the scroll, softer glows, interface always revalidated after an update
- [x] v0.6 — Accounts: sign-in (JWT in an `HttpOnly` cookie, Argon2id), roles admin / member,
  account management, login screen; the Ghost User's data handed over to the first administrator
- [x] v0.6.1 — Foundations: dependencies managed by uv (`pyproject.toml` + `uv.lock`), backup
  script with a tested restore, Architecture Decision Records, changelog
- [x] v0.7 — Feature-based modular architecture (refactoring, no new feature): one package per
  feature, ports & adapters, unit of work, domain errors, architecture rules checked automatically
- [ ] v0.7.1 — Front-end split into ES modules (one per feature, like the back-end)
- [ ] v0.8 — Complete file manager: rename, move, trash, quotas, file-type registry (previews,
  thumbnails, text extraction)
- [ ] v0.9 — RAG: "Add to AI memory" (background indexing, embeddings in pgvector, hybrid search,
  sources cited)
- [ ] v0.10 — AI agent: tool calling over the user's documents and files, opt-in web search
  through a self-hosted SearXNG, confirmation before any change
- [ ] v0.11 — Optional: vision or voice (local models)
- [ ] v0.12 — Containerised app, CI/CD (GitHub Actions: lint, tests, image build), automated
  encrypted backups, HTTPS
- [ ] v0.13 — Accessibility audit (RGAA), installable web app (PWA), GDPR (export, account deletion)
- [ ] v1.0 — Feature freeze, documentation, demonstration

---

## Detailed documentation

| Document | Content |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Feature modules, ports & adapters, unit of work, rules between modules, request lifecycle, design decisions, security |
| [docs/CLOUD_STORAGE.md](docs/CLOUD_STORAGE.md) | Private cloud: `files` table, Ghost User strategy, life cycle of a file, path traversal and XSS defences, split-screen UI, RAG preparation, folders (§11) |
| [docs/DATABASE.md](docs/DATABASE.md) | Conceptual / logical / physical data models, roles & privileges, migrations |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Development environment (uv), backup and restore procedure |
| [docs/adr/](docs/adr/README.md) | Architecture Decision Records: context, decision, alternatives, consequences |
| [docs/TEST_PLAN.md](docs/TEST_PLAN.md) | Test strategy, test cases and results |
| [docs/SKILLS_MAPPING.md](docs/SKILLS_MAPPING.md) | Mapping of this work to the CDA professional skills (CP 1–11) |
| [AGENTS.md](AGENTS.md) | Instructions for AI coding assistants working on this repository |
