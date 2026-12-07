# Instructions for AI coding agents

These rules apply to any AI assistant (Claude, Roo Code, Cline, Aider...) working on this repository.

## Rules

1. **Complete code (no lazy coding):** never use ellipses (`...`) or placeholder
   comments to shorten code. Always write complete, working changes.
2. **Respect the layered architecture** (see `docs/ARCHITECTURE.md`):
   - `app/routers/`: HTTP only (validation, status codes). No SQL, no business logic.
   - `app/services/`: business logic. No SQL strings, no HTTP response objects.
   - `app/repositories/`: the only place that queries the database (and, in
     `file_storage.py`, the only code that touches the storage folder). Never
     commits: transactions are decided by the service layer.
   - **Ownership:** every route gets the caller with
     `user_id = Depends(get_current_user_id)` (`app/auth.py`), and every query on
     user-owned data (conversations, files, folders) filters on it. Another user's
     resource answers 404, for administrators too. Never read `GHOST_USER_ID`
     outside `auth.py`, `main.py` (initial administrator) and the tests.
   - **Authentication and roles (v0.6):** a new route touching data depends on
     `get_current_user_id` or `get_current_user` (401 without a session); an
     administration route depends on `require_admin` (403). Only `/api/health`
     and the sign-in routes are public. Passwords are only ever hashed through
     `app/security.py` (Argon2id, in a worker thread); never log a password or a
     token. Tests use real tokens (`client`, `act_as`), never a bypass.
3. **Local only:** never add a library or API that sends data to the internet.
   All AI and file processing stays on the Bazzite machine.
4. **Database changes go through Alembic:** edit `app/models.py`, then
   `uv run alembic revision --autogenerate -m "..."`, review the generated
   file, back up the real database (`scripts/backup.sh`), then
   `uv run alembic upgrade head`. Never edit the schema by hand.
5. **Dependencies are managed by uv only:** add one with `uv add <package>`
   (or `uv add --dev` for a tool), which updates `pyproject.toml` and
   `uv.lock` together; commit both. Never `pip install` into `.venv`.
   Every new dependency must respect rule 3 and be justified in its comment.
6. **Security:** parameterised queries only; never build a disk path from user
   input (only from server-generated UUIDs, see `docs/CLOUD_STORAGE.md` §4.2);
   insert untrusted text in the UI with `textContent`. The only `innerHTML` allowed is `renderMarkdown()` in
   `static/js/app.js`, which sanitises with DOMPurify. Front-end libraries and
   fonts are vendored in `static/vendor/` and `static/fonts/` (no CDN, checked by
   test T-SEC-04). Never commit `.env`.
7. **Front-end styling:** use the design tokens of `static/css/themes.css`
   (`var(--...)`), never raw colours in components, so the three themes keep
   working. Respect `prefers-reduced-motion` for any new animation.
8. **Document in English:** detailed code comments and docstrings explaining the
   *why*, so the project owner can understand and present every line.
9. **Tests must pass before finishing:**
   ```bash
   uv run pytest -q && uv run ruff check . && uv run ruff format --check .
   ```

## Commands

```bash
uv run podman-compose up -d                                            # start PostgreSQL
uv run alembic upgrade head                                            # apply migrations
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload      # run the app
```
