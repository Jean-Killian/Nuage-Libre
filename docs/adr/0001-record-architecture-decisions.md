# 0001. Record architecture decisions

- Status: Accepted
- Date: 2026-12-07

## Context

Nuage Libre is defended before a jury that expects every technical choice to
be justified. The reasons were written down, but scattered through
`docs/ARCHITECTURE.md` §4, `docs/CLOUD_STORAGE.md`, code comments and commit
messages. The project is also about to change shape (feature-based modules in
v0.7), which will replace some earlier decisions: the reasons for the old
design must not disappear with it.

## Decision

Record each significant architecture decision as an ADR in `docs/adr/`,
following the template of `docs/adr/README.md`. "Significant" means: hard to
reverse, affecting several parts of the code, or likely to be questioned.
The first ADRs (0002 to 0005) record, after the fact, decisions already
implemented and explained in `ARCHITECTURE.md`.

## Alternatives considered

| Option | Why not |
|---|---|
| Keep everything in `ARCHITECTURE.md` | It describes the current state; a replaced decision would be rewritten and its history lost |
| Rely on commit messages | Hard to find, no place for the rejected alternatives |
| A wiki outside the repository | Drifts away from the code; not versioned with it |

## Consequences

- Each new decision costs a page of writing, written while the reasons are fresh.
- Code reviews and the defense can point to one short file per question.
- `ARCHITECTURE.md` stays the description of the present; ADRs hold the history.
