# Proof Atlas

Proof Atlas is a learning project about running AI-written mathematics like a
production system. It starts from [Andy](https://github.com/mowaiwaim/Andy), an
open-source agent that splits a proof into a graph of small lemmas and proves
them one at a time.

Andy grades its proofs with a second language model, and two models can share
the same blind spot. The plan is to have [Lean 4](https://lean-lang.org/), a
proof checker, do that job, then show the checked proof as a map you can click
through, with an explanation and a short animation for each lemma.

```
math problem --> Andy finds a proof --> Lean checks each lemma --> clickable proof map
                        ^                        |
                        +---- repair lemma <-----+
```

## Status

| Part | State |
|---|---|
| Andy, unmodified, run from the command line or its web page | works, needs your own API keys |
| Map of Andy's code ([docs/architecture.md](docs/architecture.md)) | done |
| Andy and Lean in containers ([deploy/README.md](deploy/README.md)) | works on Apple Silicon, not tested elsewhere |
| Lint and unit tests in CI | works, does not build the containers |
| Lean checker ([atlas/lean_checker/README.md](atlas/lean_checker/README.md)) | works on its own, tested on Apple Silicon only |
| Lean checker used inside Andy | not started |
| Check that a Lean statement matches the English lemma | not started |
| Database, API, proof map, explanations, animations | not started |
| Layout checker with monitoring and rollback | not started |

The checker passes its 26 test cases, but Andy doesn't use it yet. It has not
checked any of Andy's proofs, so treat every proof Andy produces as unverified.

## Run Andy

You need [uv](https://docs.astral.sh/uv/), Node 24 and git. This installs Andy
and opens its web page without any API key:

```bash
git clone https://github.com/Contactashmeetsingh/proof-atlas.git
cd proof-atlas
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -e .
.venv/bin/python -m andy --home ./runtime init --check-deps
(cd frontend && npm ci && npm run build)
.venv/bin/python -m andy --home ./runtime web    # http://127.0.0.1:8765
```

Solving a problem calls paid model APIs.
[docs/baseline-run.md](docs/baseline-run.md) has the setup and the exact command.

## How the project is run

Two coding agents write most of the code, and the owner decides what gets built
and what gets spent. Each agent reviews the other's pull requests. The head
agent, Claude, merges one only when the other agent approves it and the checks
pass. `HUMAN.md` is the owner's guide, `CLAUDE.md` and `AGENTS.md` are the
agents' instructions, and `docs/decisions/` records why things are the way they
are.

To contribute commits, turn on the identity hooks first:
`git config core.hooksPath .githooks`.

## Credit and license

Andy was written by [mowaiwaim](https://github.com/mowaiwaim) and is MIT
licensed; see [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md). Its original
Chinese README is at [docs/upstream/README.zh.md](docs/upstream/README.zh.md).
