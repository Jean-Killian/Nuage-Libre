# Mapping to the CDA professional skills (RNCP 37873)

This table links the work done in the repository to the 11 professional skills
(*Compétences Professionnelles*, CP) of the *Concepteur Développeur d'Applications*
certification. It is a working index to build the *Dossier Professionnel* and the
project report: for each skill, where the evidence is and what is still missing.

Status: ✅ evidence exists · 🟡 partial · ❌ not started

## AT1 — Développer une application sécurisée

| CP | Evidence in this repository | Status | Missing |
|---|---|---|---|
| **CP1** Installer et configurer son environnement de travail | uv (dependencies in `pyproject.toml`, exact versions in `uv.lock`, Python pinned by `.python-version`), backup script (`scripts/backup.sh`, restore tested), Podman + `compose.yaml`, `.env` config, Ruff, VS Code Remote-SSH over Tailscale, Bazzite server setup | ✅ | Screenshot/description of the dev setup in the report |
| **CP2** Développer des interfaces utilisateur | `static/` (HTML + 4 CSS + 5 JS files): own visual identity (mascot, cloud bubbles), 3 themes built on design tokens, Canvas animation, **split-screen workspace** (file manager + chat, 3 view modes animated with CSS grid, **container queries**, `inert` hidden panel), **drag & drop upload** with progress bars, cancel and keyboard alternative, **folders** (breadcrumb, browser history, focus management, inline creation form, whole-folder upload with the File System Entry API), **chat that follows the answer without stealing the scroll** (intent read from wheel / touch / keys), soft glows (`overflow-clip-margin`), responsive (phone fallback), streaming display, model menu, Markdown rendering, ARIA (radio group, `role="switch"`, `progressbar`, `aria-disabled`, `aria-live`), keyboard support, `prefers-reduced-motion`, contrast-checked colours, XSS-safe rendering, no CDN (`docs/ARCHITECTURE.md` §4.10, `docs/CLOUD_STORAGE.md` §6); **v0.6**: login screen (three themes, show/hide password, password-manager friendly), account menu (disclosure pattern), native `<dialog>` for "Manage users" and "Change password", one `data-auth` attribute switching the screens, a single `fetch()` interception point for ended sessions | ✅ | Figma mock-ups of the 3 themes, full RGAA audit |
| **CP3** Développer des composants métier | `app/modules/chat/service.py` (orchestration, transaction), `app/adapters/ollama/client.py` (protocol, typed errors), `files/service.py` (upload rules, disk-then-database consistency with compensation, download policy), `files/policy.py` and `folders/policy.py` (pure, unit-tested rules: names, MIME types, safe preview), `folders/service.py` (ownership, depth, name conflicts settled by the database on a race), `users/current_user.py` (identity seam), Pydantic validation, defensive error handling; **v0.6**: `users/service.py` (sign-in in constant time, password change with revocation, RBAC rules, no self lock-out, initial administrator claiming the existing data), `users/policy.py` (pure, NIST-based password policy), `core/security/` (Argon2id in a worker thread, JWT HS256); **v0.7**: services depending on ports only (`typing.Protocol`), domain errors carrying their HTTP status, unit-tested with in-memory fakes (no database, no GPU) | ✅ | Authentication module (v0.6) |
| **CP4** Contribuer à la gestion d'un projet informatique | VS Code Kanban board (`.vscode/vscode-kanban.json`), Git history, roadmap in README | 🟡 | Regular small commits, sprint/iteration notes, retrospective |

## AT2 — Concevoir et développer une application sécurisée organisée en couches

| CP | Evidence | Status | Missing |
|---|---|---|---|
| **CP5** Analyser les besoins et maquetter une application | Persona & empathy map, functional tree, user flow (`01_Project_Management/`), HTML prototype (`04_UI_Mockup/`) | 🟡 | Use-case diagram, Figma screens, user stories with acceptance criteria |
| **CP6** Définir l'architecture logicielle | **v0.7**: modular monolith organised by feature (`app/modules/*`), light hexagonal architecture (ports and adapters, Dependency Inversion), Unit of Work, composition root, rules between modules checked by import-linter (9 contracts), ADRs 0007–0010; `docs/ARCHITECTURE.md`: modules, dependency injection, sequence diagrams, design decisions; `docs/CLOUD_STORAGE.md`: storage architecture (bytes on disk / index in PostgreSQL), streaming upload justified by a measurement (tmpfs), "seam" pattern for future authentication, eco-design (constant memory, no double write) | ✅ | Deployment diagram (v0.9) |
| **CP7** Concevoir et mettre en place une base de données relationnelle | `docs/DATABASE.md`: business rules R1–R19, MCD (with a reflexive association), MLD, MPD with `users`, `files` and `folders` (tree as an adjacency list, **composite foreign keys** keeping a tree within one owner, `UNIQUE NULLS NOT DISTINCT`); FK with deliberate `CASCADE` vs `RESTRICT`, `UNIQUE`, `CHECK` constraints (path traversal stopped in the database), composite indexes matching the queries; roles with least privilege; verified rights (as `nuage_app`); **v0.6**: rules R20–R24, `users` extended (role `CHECK`, lower-case username `CHECK`, `token_version`), hand-written data migration `a1f4c2e9b7d3` (nullable → backfill → NOT NULL) applied to the real database with zero data loss | ✅ | Test data set (seed script) |
| **CP8** Développer des composants d'accès aux données SQL et NoSQL | `app/modules/*/repository.py`: parameterised queries scoped by owner, eager loading, transactions grouped by a Unit of Work (`app/core/db.py`, SQL errors translated); `files/storage.py`: file-system data access (atomic write, `fsync`, containment check); `folders/repository.py`: bounded recursive query (`WITH RECURSIVE`) for the path of a folder, aggregate query with `FILTER` for the totals; Alembic migrations including two data migrations (`UPDATE … FROM` backfill; Ghost User seed + nullable → backfill → NOT NULL), tested on a non-empty database and for reversibility; **v0.6**: `users/repository.py`; tests with real signed tokens instead of bypassing authentication | 🟡 | NoSQL/vector part: pgvector embeddings for RAG (v0.9) |

## AT3 — Préparer le déploiement d'une application sécurisée

| CP | Evidence | Status | Missing |
|---|---|---|---|
| **CP9** Préparer et exécuter les plans de tests | `docs/TEST_PLAN.md`: 233 automated tests (unit, integration, **v0.7**: services tested alone with in-memory fakes of their ports, security: path traversal, stored XSS, IDOR, CSRF, bounded recursion), isolated test DB and storage folder, impersonation of a second user, manual mutation checks (13 injected bugs including one in a **migration**: 12 caught, 1 equivalent mutant explained; v0.7: 2 more on the new unit tests and 2 architecture violations, all caught), scripted end-to-end browser tests with real input events (17 steps for v0.5, 36 for v0.5.1, with a deterministic fake LLM), pixel measurements of a visual fix | ✅ | Automated browser tests in CI, load test |
| **CP10** Préparer et documenter le déploiement | README "Getting started", `compose.yaml`, `db/init/` bootstrap, backup/restore procedure | 🟡 | Containerfile for the app, systemd/Quadlet service, production checklist |
| **CP11** Contribuer à la mise en production dans une démarche DevOps | Ruff + pytest commands ready to automate | ❌ | CI pipeline (GitHub Actions: lint, tests with a PostgreSQL service, image build) |

## Talking points for the jury

- **Why a transaction at the end of generation?** Atomicity: a failed generation
  leaves no half-saved exchange (`T-CHAT-05` proves it).
- **Why two database roles?** Least privilege: even a compromised app cannot drop tables
  (verified: `ERROR: must be owner of table messages`).
- **Why Q4_K_M?** Q6_K weights (22.7 GB) + KV cache exceeded 24 GB of VRAM → OOM.
  Q4_K_M = 17 GB, 100 % on GPU, ~34 tok/s; `num_ctx` set explicitly.
- **How do you know your tests are useful?** Two bugs were injected on purpose; both
  were caught.
- **What did a real browser test find that unit tests did not?** A closing script
  tag inside a JS comment broke the whole page.
- **Why not just put the model's answer in `innerHTML`?** It is untrusted output:
  `<img onerror=…>` would run JavaScript. DOMPurify strips it (test T-SEC-03).
- **Why validate the model name if Ollama would refuse it anyway?** Defence in
  depth: never forward an unchecked client value to an internal service (allow-list).
- **What is not secure yet?** Sign-in attempts are not rate-limited (each one
  costs an Argon2 hash, and only Tailscale peers reach the server), and the
  server owner can read every account's files on disk (self-hosting without
  per-user encryption). Authentication itself (v0.6) is done: ARCHITECTURE §4.17.
- **Why a JWT in a cookie and not in `localStorage`?** `HttpOnly`: JavaScript
  cannot read it, so an XSS flaw cannot steal the session (checked in a real
  browser: `document.cookie` is empty). And the browser sends it by itself with
  `<a>`, `<img>`, PDF and video requests, which cannot carry a JavaScript header.
- **A JWT cannot be revoked: how do you sign someone out?** Every request
  re-reads the account (one primary-key lookup): a deactivated account is
  refused at once, and a password change increments `token_version`, which
  every older token carries in its `ver` claim (tests T-AUTH-09/12, T-ADM-06).
- **Why 401, 403 and 404?** 401 = not signed in; 403 = signed in but not an
  administrator; 404 = someone else's resource, answered exactly like a missing
  one so that an id is never confirmed (IDOR).
- **How did you migrate the existing data to the first account?** The admin of
  `.env` *claims* the Ghost User's row at startup: same UUID, so 18
  conversations, 68 files and 11 folders became theirs without moving a row.
- **Why three themes?** Design tokens: components only use CSS variables, a
  theme is one block of values. The *Mode Pro* exists for a technical audience;
  the creative themes show the product's identity.
- **Your brand pink and blue are pastel: is the text readable?** They fail the
  4.5:1 contrast ratio on white (~1.9:1), so they are only used for surfaces and
  decoration; text uses darker "ink" variants of the same hue (5.6:1).
- **How do you display maths safely?** KaTeX typesets the LaTeX, then its HTML
  goes through DOMPurify like any other answer; KaTeX itself runs with
  `trust: false` and expansion limits (a macro bomb is stopped). Test T-SEC-05.
- **Is the animated sky wasteful?** One canvas, animated only while the night
  theme is visible and the tab is active; disabled with "reduce motion".
- **Why was there a `user_id` everywhere before any login?** The "Ghost User"
  strategy (v0.5): the data model and every query were multi-user first; only
  `get_current_user_id()` changed for JWT in v0.6 (the *seam*), and no data table
  had to change.
- **Why not FastAPI's `UploadFile`?** Measured: `/tmp` is a tmpfs (RAM) on this
  server, and Starlette spools every upload there first. Streaming the raw body
  writes once, straight to the data disk, in constant memory; and it makes uploads
  CSRF-proof by construction (custom header → CORS preflight).
- **How can't someone download `/etc/passwd`?** Five layers: paths built only from
  UUIDs, typed route parameter, ownership filter, `CHECK` constraint in the database,
  containment check after `resolve()`. Removing the last one in a mutation test
  really leaked `/etc/passwd` through a symlink: it is not redundant.
- **Why `RESTRICT` for files but `CASCADE` for conversations?** A file row points to
  bytes PostgreSQL cannot delete; a cascade would silently lose track of them.
- **What if the database fails after the file is written?** The bytes are deleted
  again (compensating action); disk first, row last, so no row ever points to
  missing bytes (T-FILE-11).
- **Why can't I view an SVG or an HTML file?** Stored XSS: rendered from our origin,
  its JavaScript would act as the app. Only script-free types are shown inline;
  text is shown as plain text, and `nosniff` + CSP `sandbox` protect the rest.
- **Why container queries?** In split-screen, the chat panel's width, not the
  screen's, decides its layout (history as a column or a drawer).
- **Why are folders not real directories on the disk?** A folder only exists in
  the database: no user-chosen name ever reaches the file system (the path
  traversal defence is unchanged), and renaming or moving a folder will be one
  `UPDATE` instead of moving gigabytes.
- **How can't a file end up in someone else's folder?** Composite foreign keys:
  `(folder_id, user_id)` references `folders (id, user_id)`, so PostgreSQL itself
  checks that the folder has the same owner, even for a direct SQL `INSERT`
  (T-SEC-11).
- **Why `NULLS NOT DISTINCT`?** In SQL `NULL = NULL` is not true, so a plain
  `UNIQUE (user_id, parent_id, name)` lets two "Photos" folders coexist at the
  root. The option (PostgreSQL 15+) treats the root as one place. Removing it
  from the migration made two tests fail.
- **Your service already checks duplicate names: why the constraint too?** Two
  requests can pass the check at the same time (race condition). The constraint
  settles it and the service turns the error into a 409 (T-FOLD-18).
- **What is an equivalent mutant?** A mutation that does not change behaviour:
  `folder_id == None` instead of `IS NULL` survived because SQLAlchemy already
  translates it. It is not a missing test; I documented it instead of writing a
  useless one.
- **Why not upload a folder as a zip?** The server would have to extract it:
  zip bombs (tiny archive, terabytes once extracted) and zip slip (an entry named
  `../../.ssh/authorized_keys`). The browser recreates the folders and sends each
  file through the normal streamed upload: those attacks simply do not exist.
- **Why did scrolling up not work while the model was writing?** The code reacted
  to the `scroll` event, which arrives *after* the browser has scrolled; at
  50 tokens/s the next token had already pulled the view back down. `wheel`,
  `touchmove` and `keydown` arrive *before*, so following stops at the first
  notch. Verified with real wheel events in Firefox.
- **Where did the straight lines around the glows come from?** The panels clipped
  their content with `overflow: hidden` exactly at their border, so a glow near
  the border was cut. `overflow: clip` + `overflow-clip-margin: 40px` clips
  40 px further out; the fix was measured on the pixels (a jump from 29 to 47 in
  luminance became a smooth gradient).
- **Why `Cache-Control: no-cache` on static files?** Without it, a browser may
  reuse yesterday's CSS with today's JavaScript after an update. `no-cache` still
  caches, but revalidates with the ETag: an unchanged file costs a 304.
