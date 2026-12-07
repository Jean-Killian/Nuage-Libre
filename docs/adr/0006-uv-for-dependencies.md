# 0006. Manage Python and dependencies with uv and a lock file

- Status: Accepted
- Date: 2026-12-07

## Context

Until v0.6, dependencies were listed in `requirements.txt` and
`requirements-dev.txt` with exact versions of the **direct** dependencies only,
and installed with `pip` into `venv/`, built from the system Python
(Fedora's, which the OS can update at any time). Three environments coexisted
(`venv/`, an empty `.venv/`, an unused `aider_venv/`), and an outdated
`uv.lock` listed no dependency at all. The real `venv/` had drifted: about
thirty packages that no file declared (including `sentry-sdk` and OpenTelemetry
exporters, made to send data to remote services). Nothing guaranteed that the
future container or CI would install what the tests had run with.

## Decision

Use **uv** for the interpreter, the environment and the dependencies:

- direct dependencies in `pyproject.toml` (`[project.dependencies]`, PEP 621),
  development tools in `[dependency-groups] dev` (PEP 735), with **lower
  bounds** (`>=`) expressing compatibility;
- **`uv.lock`** records the exact version and SHA-256 hash of every package,
  transitive ones included, and is committed;
- `.python-version` pins the development interpreter (3.15), downloaded and
  managed by uv rather than taken from the OS;
- one environment, `.venv/`, always rebuilt with `uv sync` (which also removes
  undeclared packages); commands run through `uv run`.

## Alternatives considered

| Option | Why not |
|---|---|
| Keep `pip` + `requirements.txt` | No lock of transitive dependencies, no hashes, environment drift undetected |
| `pip-tools` (`pip-compile`) | Locks correctly, but a second tool next to pip and venv, slower, does not manage Python itself |
| Poetry | Locks too, but its own non-standard metadata for dependencies (before Poetry 2) and slower; uv follows the PEP standards |
| Conda | Made for scientific binary stacks; heavy and unnecessary here |

## Consequences

- Reproducible installs: same versions and checksums on the server, in CI and
  in the container (v0.12: `uv sync --no-dev --locked`, which fails if the lock no longer matches `pyproject.toml`). A tampered package
  fails its hash check.
- Upgrades become explicit (`uv lock --upgrade`) and visible in the diff of `uv.lock`.
- Adopting the lock moved a few packages to newer patch/minor versions (FastAPI
  0.162 → 0.165, pwdlib 0.3 → 0.4, httpx 0.28 → 0.29...); the 215 tests pass
  with them.
- One more tool to learn; `requires-python` stays `>=3.12` but only 3.15 is
  tested until CI adds a version matrix.
- Commands: [OPERATIONS.md](../OPERATIONS.md) §1.
