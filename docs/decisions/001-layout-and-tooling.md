# ADR-001: Repository layout and tooling

Status: accepted when the CL-01 pull request is merged (2026-12)

## Context

This repo is a fork of Andy with a second system, Proof Atlas, growing beside
it. Andy has its own `pyproject.toml`, loose dependency ranges, no tests in the
repo and Windows-only scripts. We need to keep pulling upstream changes, give
Atlas pinned versions and strict linting, and let two agents work without
editing the same files.

## Decision

1. **Andy's files stay where upstream put them.** The root `pyproject.toml`
   remains Andy's. We edit `src/andy/` only for the verifier swap (CL-03).
2. **One Python project for all of Atlas:** `atlas/pyproject.toml` with one
   `atlas/uv.lock`. The import name is `atlas`; Hatchling builds the package and
   maps the project folder to that name. Each service's own dependencies go in an
   optional extra (`api`, `worker`, ...), so an image installs only what it needs.
3. **Python 3.11**, managed by `uv`. **`ruff`** lints and formats, **`pytest`**
   tests. Both cover `atlas/` only; reformatting Andy would make every upstream
   merge a conflict.
4. **Node 24 LTS and TypeScript** for `atlas/web`. The same Node version builds
   Andy's frontend, whose locked Vite plugin needs Node 20.19+ or 22.12+.
5. **Configuration comes from environment variables.** `.env` holds keys
   locally. Andy does not read `.env`, so compose passes it with `env_file` and
   a shell loads it with `set -a; . ./.env; set +a`.
6. **Andy's web container starts through `create_app`, not `andy web`.** The CLI
   refuses any bind address except loopback, so a published port could not reach
   it. Calling uvicorn on `andy.web.app:create_app` needs no change to Andy. The
   app has no login, so compose must publish it as `127.0.0.1:8765:8765`.
7. **`make` is the one entry point.** Targets: `up down andy-help lean-hello
   lint test test-lean test-int e2e chaos-test chaos-demo sandbox-test label
   eval-checker gate promote rollback`.

## Options considered

| Question | Rejected option | Why not |
|---|---|---|
| Python projects | One per service | A lockfile per service to keep in step, and shared code in `atlas/common` would need publishing or path tricks. Revisit if two services need conflicting versions. |
| Python projects | Add Atlas to Andy's root project | Every upstream change to `pyproject.toml` would conflict, and Atlas would inherit unpinned ranges. |
| Build tool | setuptools, the first choice here | With a fixed package list it left new services out of the built package. With discovery it also picked up tests and old build output (CX-01). |
| Python version | 3.13 | Nothing here needs it. 3.11 satisfies Andy's `>=3.10` and is the version CL-01 tested. |
| Andy in a container | Patch the loopback check | A permanent difference from upstream for a problem that configuration solves. |
| Andy in a container | A TCP forwarder beside `andy web` | Works, but adds a package and a second process to supervise. |

## Consequences

- CX-01 creates `atlas/pyproject.toml` and `atlas/uv.lock`, with exact versions.
- Only Python files go into the Atlas package. A service that reads other files
  at run time, such as prompts, must add them to `atlas/pyproject.toml`.
- Andy must be installed in editable mode from a full checkout. It finds its web
  files at `<repo>/frontend/dist`, so a normal wheel install has no UI.
- A request to Andy from another container must send `Host: localhost`, or Andy
  answers 400.
- A dependency conflict between two Atlas services would force a split of the
  project. That is the main risk of decision 2.
