# How Andy works

This is a map of the upstream code Proof Atlas builds on, written for CL-01 at
upstream commit `8d2db73`. Line numbers refer to that version. `P:` means
`src/andy/research/pipeline.py`.

Facts marked **[ran]** were checked by running Andy's code locally, with fake or
mock models. Everything else comes from reading the code. No paid model was called.

```
 your problem ──▶ solve it ──▶ grade it ──▶ invent ONE new question ──▶ score it
                               (LLM)                                      │
        ┌─────────────────────────────────────────────────────────────────┘
        ▼
   plan lemma DAG ──▶ prove lemma ──▶ grade lemma ──▶ freeze ──▶ assemble ──▶ grade all ──▶ report
                          ▲            (LLM)  │                                (LLM)
                          └──── repair ◀──────┘
```

**The lemma DAG belongs to the new question, not to your problem.** For x³ − x,
Andy writes one ordinary solution and grades it whole. Only the follow-up
question it invents is split into lemmas. This affects what we can check with
Lean, and it is why the baseline run needs a careful `--question-direction`.

## 1. How does a run flow, from problem to report?

`andy solve` (`src/andy/research/cli.py:115`) and the web form
(`src/andy/web/app.py:317`) both end up in `AndyResearchPipeline.run` (`P:7497`).

| Step | Where | Stops the run if |
|---|---|---|
| Classify the problem as simple or standard (no LLM) | `P:7702`, `complexity.py` | |
| Solve and grade the original problem | light `P:2756`, standard `P:2855` | the answer is not verified (`P:8052`) |
| Invent a new question | `P:8143` | |
| Score it for importance, originality, feasibility, coherence | `P:3015` | no version passes (`P:8463`) |
| Prove it with the DAG | `P:7046`, section 2 | |
| If unproved, invent an easier question and repeat | `P:8518`, `P:8583` | the easier question fails scoring (`P:8673`) |
| Save the report and record | `P:7466` | |

Output goes to `<home>/projects/<project>/`: `research_runs/<run_id>.json` is the
full record and `reports/<run_id>-andy-research-report.md` is the readable one.

Two surprises:

- `andy solve` exits 0 even when the run's status is `failed` (`src/andy/research/cli.py:226-229`).
  Read the status in the JSON; don't trust the exit code.
- If a grader or model outage stops the proof in a first run, the run is saved
  as `completed` (`P:8576-8580`, `P:8702`).

## 2. Where are DAG nodes created, verified, frozen and repaired?

| Event | Where | Rule |
|---|---|---|
| Created | `_plan_proof_graph`, `P:4179` | 1-12 nodes, up to 3 branches, no cycles (`proof_graph.py:255`). One replan, then the legacy executor. |
| Run in order | `_execute_proof_branch`, `P:5547` | Topological order. Stops at the first failed node. |
| Verified | `P:5308` → `P:4520` → `P:4557` → `self.verifier` at `P:2677` | Three LLM reviews: assumptions, computation, logic. |
| Frozen | `P:5337-5343` | The certificate passed and the prover called its own work proved. |
| Repaired | `P:4926`, `P:5181` | Up to 3 versions of the proof. Then the LLM may **rewrite the statement** once and try again (`P:4769`, `P:5390`). |
| Descendants reset | `invalidate_descendants`, `P:4875` and `P:5028` | Only when a statement changes. A new proof of the same statement leaves children frozen. |
| Final failure traced to a node | `_map_final_error_to_node`, `P:5997` | Text search for a node id or statement; falls back to the target node. |

### Where Lean plugs in

`self.verifier` is a constructor argument (`P:171`) that is called in exactly one
place (`P:2677`). `src/andy/research/factory.py:54` builds the pipeline and does
not pass it, so the default `verify_overall` is used. Passing our own function
there reaches every grading step inside the pipeline.

What that does not solve, for ADR-002:

1. **Andy can overrule Lean.** If every branch of the DAG fails, the legacy
   executor writes one long prose proof and grades that instead (`P:6739-6782`).
   With an LLM grader there, a question whose lemmas Lean rejected could still
   end as `legacy_verified`.
2. **Only one of the nine grading calls checks a lemma** (`P:4557`). The others
   grade prose for a whole problem. The original answer is one of them, and it
   must pass before any DAG exists (`P:8052`), so a Lean-only grader would stop
   every run at that point.
3. **The function gets text, not structure.** Dependencies arrive as JSON inside
   a context string (`P:4537`). Lean needs them as Lean code. The caller that has
   them is `_verify_proof_node_revision` (`P:4520`).
4. **Statement rewriting breaks "freeze the statement first".** The rewrite path
   must go back through the statement check.
5. **The certificate would name the wrong grader.** Its `verifier` fields are
   filled from the LLM settings, not from the function that ran (`P:3980-4020`).
6. **Some paths skip the seam.** The legacy proof stage can call the LLM grading
   tools directly (`stage_agent.py:238-246`, `tools/registry.py:112-116`), and so
   can chat mode.

## 3. What do a proof node and a review look like?

All in `src/andy/research/models.py`. Statuses are plain strings, not enums.

```
ProofPlan (911)
 ├─ branches: ProofBranchPlan (789)      node_ids, target_node_id, role
 └─ nodes: ProofNode (730)               node_id, statement, depends_on, assumptions,
     │                                   status, is_frozen
     └─ revisions: ProofNodeRevision (678)   proof, interface_hash, proof_hash
         └─ verification_certificate (593)   passed, verdict, dimensions, errors,
                                             repair_targets, verifier, verifier_model
```

| Object | Statuses the pipeline sets |
|---|---|
| Node | `pending`, `running`, `verified`, `failed`, `invalidated`, `skipped` |
| Certificate | `passed`, `failed`, `error`, `invalidated` |

Andy has no `blocked` status: a node whose dependency is not frozen is marked
`failed` (`P:4994`). Our importer has to derive `blocked` itself.

A review result (`verify_overall`, `src/andy/tools/verification_tools.py:1277`),
cut down to the keys the pipeline depends on:

```json
{
  "status": "completed",
  "passed": false,
  "overall_verdict": "incorrect",
  "assumption_result":  {"passed": true,  "errors": []},
  "computation_result": {"passed": false, "errors": ["sign error in step 2"]},
  "logic_result":       {"passed": true,  "errors": []},
  "repair_targets": ["sign error in step 2", "calculation"],
  "summary": "..."
}
```

- Every `passed` must be a real boolean and all three dimensions must be present,
  or the result counts as an outage (`P:2436-2535`).
- **A rejected proof and a broken grader are different things.** A rejection has
  `status: "completed"` and triggers a repair. An exception, or a status or
  verdict of `error` or `timeout`, stops the question (`P:2471-2501`). A Lean
  error in the proof must therefore be reported as a rejection.
- The grader's advice to the next attempt is read from the top-level
  `repair_targets`, `critical_errors`, `gaps` and `errors` (`P:2726`). Lean
  messages placed only inside a dimension would not reach it.

## 4. Where is the verification cache, and what is its key?

`RunExecutionCache` (`src/andy/research/execution_cache.py:255`) is a dictionary
in memory, rebuilt for each run. The key is a SHA-256 over the statement, proof,
context, sources, instructions, scope, dimensions, model settings and three
version strings (`execution_cache.py:288`, filled at `P:2608`). Passing and
failing results are both stored; errors are not.

**Nothing in the key says which grader ran.** Two consequences:

- Swapping the grader inside one run returned the old LLM pass from the cache,
  and the new grader was never called. **[ran]**
- Frozen nodes are worse, because they are saved to disk. A node frozen by the
  LLM, reloaded and resumed under a different grader, was accepted without a new
  check. **[ran]** The reuse test (`P:4934-5066`) never compares the grader, even
  though the certificate records it.

So invariant 7 in `CLAUDE.md` needs a grader identity in the cache key, in the
certificate **and** in the frozen-node test. ADR-002 will specify it.

## 5. How are models configured, and how do we skip the relay?

`<home>/config/settings.json` holds the settings, normally edited with
`andy provider`. Keys come from environment variables first, then
`<home>/config/credentials.json`.

| Role | Default (`src/andy/andy_constants.py:92-175`) |
|---|---|
| Main solver | **offline**: `andy solve` fails until one is configured **[ran]** |
| Grader | `anthropic/claude-sonnet-5` through the OFOX relay |
| Question scorer | same as the main solver |

The class named `AnthropicMessagesProvider` is an empty placeholder
(`src/andy/providers.py:2505`). Anthropic also offers an
[OpenAI-compatible endpoint](https://platform.claude.com/docs/en/cli-sdks-libraries/libraries/openai-sdk),
which Andy can use with no code change:

```bash
python -m andy --home ./runtime provider --target verification --dedicated \
  --openai-compatible --base-url https://api.anthropic.com/v1 \
  --model claude-sonnet-5 --api-key-env ANTHROPIC_API_KEY \
  --clear-temperature --structured-output-format prompt
```

The last two flags are required. Andy's defaults send `temperature: 0.2` and
`response_format: json_object`, and Anthropic documents a 400 error for each on
this model. A local mock that enforces those two rules rejected the defaults and
accepted this setup. **[ran]** The real endpoint has not been tried yet.

**The grader can silently become the solver.** If the grader's key is missing, or
the grader fails in a way Andy considers temporary, the main model grades
instead (`src/andy/andy_cli/runtime_provider.py:84-94`). With no grader key, all
three reviews went to the solver's model and the proof passed. **[ran]** The
result carries a `verification_handoffs` list, but node certificates have no
field for it, so a fallback on a single lemma leaves no trace in the saved run.

## 6. How do you run Andy without PowerShell?

Needs Python 3.10+ and Node 20.19+ or 22.12+. From the repo root:

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -e .
.venv/bin/python -m andy --home ./runtime init --check-deps
(cd frontend && npm ci && npm run build)
.venv/bin/python -m andy --home ./runtime web    # http://127.0.0.1:8765
```

On Linux without `uv`, `python -m venv .venv` and `.venv/bin/pip install -e .` do
the same job. Tested on macOS (arm64) and in `python:3.11-slim` and
`node:24-slim` containers (Linux arm64). **[ran]**

| Variable | Used for |
|---|---|
| `DEEPSEEK_API_KEY`, `ANTHROPIC_API_KEY` | whichever names `--api-key-env` was given |
| `TAVILY_API_KEY` | optional web search |
| `ANDY_MCP_FILESYSTEM_ROOT` | optional file tools |

- `--home` goes before the subcommand.
- `andy web` accepts only loopback addresses, and requests whose `Host` is not
  loopback get a 400. **[ran]** For a container, start `create_app` with uvicorn
  as ADR-001 describes. **[ran]**
- `GET /api/health` answers 200 with no keys set. **[ran]** It shows the process
  is up, not that Andy can solve anything.
- `solve` never writes PDFs. The web app makes them on request.

## Where the upstream docs are wrong

| They say | The code does |
|---|---|
| Put keys at the top level of `credentials.json` (`docs/upstream/README.zh.md`, `config/credentials.example.json`) | Reads only keys nested under `"secrets"`; others are ignored silently **[ran]** |
| DeepSeek is the default solver | The default is offline |
| Frozen nodes are reused only if the grader model matches (`PROOF_DAG_EXECUTION.md` §7.3) | The grader is never compared |
| A node gets at most 3 versions (§4.4) | The statement can be rewritten once, with 3 more versions |
| Python and frontend tests exist (§10) | Neither test folder is in the repo |

Our own `CLAUDE.md` §8 had one error too: the grading prompts Andy uses are
Python strings in `verification_tools.py:745-781`, not the files under
`assets/skills/builtin/`.
