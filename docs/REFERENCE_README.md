# Andy

**Andy is an autonomous mathematical research agent whose central objective
is to produce verified solutions and proofs suitable for research writing.**

Andy can check a supplied answer, solve a problem that has no supplied answer,
derive a genuinely new research question from the resulting structure, and
attempt to solve that question. A failed research target is not promoted as a
result: Andy records the exact obstruction, creates a meaningful but strictly
easier successor, and continues the solve-and-verify loop.

Andy can also run as a normal chat assistant, but its main strength is
research mode: a persistent project workspace where the agent can explore a
problem across many turns and sessions while keeping a traceable research
record.

## Highlights

- Independent checking of supplied answers and proofs.
- Research-backed solving when the input has no answer.
- Separate multi-paper reference corpora with per-paper analysis, cross-paper comparison, and source-level question derivation.
- New-problem generation followed by explicit quality assessment.
- Proof construction, pessimistic verification, repair, and controlled problem simplification.
- Bridge building between problems, methods, concepts, and examples.
- Obstacle identification through failed paths and counterexample search.
- A local Web workbench, the `andy solve` structured-research CLI, and a
  separate conversational shell.
- Persistent projects, sessions, memory, and knowledge.
- Bounded stage, repair, branch, and simplification budgets in the structured
  pipeline; configurable iteration limits in the conversational shell.
- Project research logs with typed records and by-type Markdown views.
- Verification tools for assumptions, computations, logic, and final results.
- Independent provider slots for main generation, correctness verification,
  research-question evaluation, evaluation fallback, and research-log archival.
- OpenAI-compatible chat-completions, OpenAI Responses, Azure OpenAI, and offline mode.
- `reasoning_effort` settings for compatible chat-completions, Azure, and
  Responses providers, plus Responses-specific `reasoning_summary` settings.
- Session continuation with raw messages, provider rounds, tool events, visible
  assistant content, and any provider-returned `reasoning_content`.
- Unified session retrieval for messages, internal conversation events, and
  non-retrieval tool interactions.
- Indexed non-retrieval tool-event search, with complete tool payloads and
  provider-round snapshots retained in recoverable gzip archives.
- Markdown-defined agents, skills, tools, and MCP server descriptors.
- Optional Tavily MCP integration for web search and extraction.
- Bounded project-local Python execution and guarded package installation for
  the general Agent; controlled structured-research stages disable executable tools.
- Exposure controls for selecting which skills and tools are visible.

## Latest Updates

### 2026-07

- Added the solution-first structured research pipeline used by the Web
  application and the `andy solve` CLI command, with bounded stage-level ReAct
  loops and stage-specific Skill loading.
- Added on-demand Tavily exposure: search is available only when configured and
  is called only when a stage decides that the current evidence is insufficient.
- Added lemma-DAG proof execution with local verification and frozen checkpoints.
  Backup branches are lazy; deep-research mode first explores routes at low cost,
  then converts the strongest route into a strict DAG proof.
- Added one-main-document plus up-to-eight-reference-paper intake. Reference
  papers remain isolated from source-answer verification, then support
  per-paper analysis, cross-paper synthesis, question generation, and reports.
- Versioned question scoring: `v1` keeps importance 30%, originality 30%,
  feasibility 25%, and coherence 15%; `v2-literature` uses importance 25%,
  originality 25%, feasibility 20%, coherence 15%, and literature grounding
  15%. Every active dimension has a written reason and deterministic hard gates.
- Added traceable literature links from the single active corpus-backed draft to the
  exact source result, method, limitation, or gap and Andy's substantive
  modification; keyword similarity alone is rejected.
- Added an optional interactive score checkpoint. Researcher feedback is stored as a
  separate long-term scoring preference and can re-score the current draft
  in place without re-running solving, retrieval, or question generation.
- Added cooperative pause/resume, research-session persistence, and safe
  provenance events for stages, Skills, tools, sources, branches, and
  verification outcomes. Provider-supplied `reasoning_content` and verification
  progress can be displayed; unobservable hidden chain-of-thought is never invented.
- Added continuous structured-run checkpoints under
  `projects/<project>/research_runs/`, plus Markdown, JSON, complete-PDF, and
  concise-PDF report delivery. Failed Web runs can continue from their saved
  stage without repeating completed work.
- Retained a separate conversational-shell report workflow: after
  `verify_overall(scope="final")` passes, it writes non-overwriting project
  Markdown reports, can summarize the previous report, includes pending
  cross-session windows, and supports bounded retry and enable/disable settings.

## Contents

- [Latest Updates](#latest-updates)
- [Requirements](#requirements)
- [From Install to First Run](#from-install-to-first-run)
- [Runtime Home](#runtime-home)
- [Provider Setup](#provider-setup)
- [Daily Use After Setup](#daily-use-after-setup)
- [Chat Mode](#chat-mode)
- [Research Mode](#research-mode)
- [Sessions](#sessions)
- [Memory and Retrieval](#memory-and-retrieval)
- [Verification](#verification)
- [Files and Paths](#files-and-paths)
- [Skills, Tools, Agents, and MCP](#skills-tools-agents-and-mcp)
- [Python Tools](#python-tools)
- [Exposure Config](#exposure-config)
- [Runtime Layout](#runtime-layout)
- [Troubleshooting](#troubleshooting)

## Requirements

- Python 3.10+
- A terminal environment
- An LLM provider for live model calls
- Node.js and npm when building the local Web frontend from source or using the
  bundled Tavily MCP descriptor, which launches through `npx`
- A Chromium-family browser is recommended for the highest-quality KaTeX PDF
  rendering; report generation has a non-browser fallback

Offline mode is available for inspecting the CLI and runtime layout without an
API key, but it cannot solve or verify live mathematical tasks.

## From Install to First Run

This is the recommended path from a fresh checkout to a working Andy run.
For detailed options, see [Runtime Home](#runtime-home),
[Provider Setup](#provider-setup), [Research Mode](#research-mode), and
[Memory and Retrieval](#memory-and-retrieval) after this first-run path.

### 1. Install Andy

For the complete Windows application, including the Web frontend, run from the
repository root:

```powershell
.\scripts\setup-andy.ps1
```

For a CLI-only editable installation:

```bash
python -m pip install -e . --no-build-isolation
```

If installation fails with a build-tool error such as missing `wheel` or
`bdist_wheel`, update the local build tools and retry:

```bash
python -m pip install -U pip setuptools wheel
python -m pip install -e . --no-build-isolation
```

### 2. Initialize a runtime home

The Windows setup script initializes `<repository>/runtime` automatically. For a
CLI-only installation, initialize the default runtime home:

```bash
python -m andy init
```

Or choose one explicitly:

```bash
python -m andy --home /home/ubuntu/.andy init
```

Use the same `--home` value for later commands that should share the same
projects, sessions, credentials, memory, skills, tools, and agents.

### 3. Configure the main provider

You must configure a live provider before expecting chat or research mode to
make real LLM calls.

Andy has five provider slots:

- `main`: normal chat and research-agent calls
- `verification`: mathematical correctness review, with a main-model fallback
  after dedicated-verifier quota exhaustion or a retryable provider failure
- `evaluation`: new-question research-value scoring; normally inherits `main`
- `evaluation_fallback`: quota-only continuation for an interrupted independent evaluator
- `archival`: project research-log archival calls

By default, research-value scoring and archival calls inherit `main`. The local
Andy setup uses dedicated Claude correctness verification. See
[Verification Provider](#verification-provider) and
[Archival Provider](#archival-provider).

For the local OFOX Claude correctness verifier, configure:

```powershell
python -m andy --home ./runtime provider --target verification --openai-compatible --dedicated --base-url "https://api.ofox.ai/v1" --model "anthropic/claude-sonnet-5" --api-key-env "OFOX_EVALUATION_API_KEY" --structured-output-format json_object --stream --set-api-key
```

Use the exact model identifier shown by the selected gateway. The key is stored
in `<home>/config/credentials.json`; model and endpoint settings are stored in
`<home>/config/settings.json`.

Choose one main provider family:

OpenAI-compatible chat completions:

```bash
python -m andy --home /home/ubuntu/.andy provider --target main --openai-compatible
python -m andy --home /home/ubuntu/.andy provider --target main --base-url "https://api.openai.com/v1"
python -m andy --home /home/ubuntu/.andy provider --target main --model "your-model"
python -m andy --home /home/ubuntu/.andy provider --target main --api-key-env "OPENAI_API_KEY"
python -m andy --home /home/ubuntu/.andy provider --target main --set-api-key
```

OpenAI Responses:

```bash
python -m andy --home /home/ubuntu/.andy provider --target main --openai-responses
python -m andy --home /home/ubuntu/.andy provider --target main --base-url "https://api.openai.com/v1"
python -m andy --home /home/ubuntu/.andy provider --target main --model "your-model"
python -m andy --home /home/ubuntu/.andy provider --target main --api-key-env "OPENAI_API_KEY"
python -m andy --home /home/ubuntu/.andy provider --target main --set-api-key
```

Azure OpenAI:

```bash
python -m andy --home /home/ubuntu/.andy provider --target main --azure-openai
python -m andy --home /home/ubuntu/.andy provider --target main --endpoint "https://your-resource.openai.azure.com/"
python -m andy --home /home/ubuntu/.andy provider --target main --deployment "your-deployment"
python -m andy --home /home/ubuntu/.andy provider --target main --api-version "2024-12-01-preview"
python -m andy --home /home/ubuntu/.andy provider --target main --api-key-env "AZURE_OPENAI_API_KEY"
python -m andy --home /home/ubuntu/.andy provider --target main --set-api-key
```

### 4. Check the provider

```bash
python -m andy --home /home/ubuntu/.andy provider --show
```

Confirm that:

- `main` is not `offline`
- the model name is correct
- the base URL or Azure endpoint is correct
- the API key environment name is correct

### 5. Start a structured research run

Research mode is Andy's main mode. It creates a persistent project workspace
for answer checking, problem solving, new-problem design, proof verification,
failure analysis, controlled simplification, and long-running mathematical
research. For details, see
[Research Mode](#research-mode).

On Windows, start the local Web interface:

```powershell
.\scripts\start-andy-web.ps1
```

Then open <http://127.0.0.1:8765/>. The server accepts loopback addresses only.

The same solution-first pipeline is available without the Web interface through
`andy solve`:

```bash
python -m andy --home /home/ubuntu/.andy solve \
  --problem "State and prove the target theorem." \
  --project my_research_project \
  --target-question-difficulty research
```

Or use a main document instead of a problem string:

```bash
python -m andy --home /home/ubuntu/.andy solve \
  --project my_research_project \
  --file /path/to/problem-or-paper.pdf
```

### 6. Use chat mode when needed

Chat mode is for ordinary assistant turns, lightweight explanations, and
general work that does not need the full research workflow. For details, see
[Chat Mode](#chat-mode).

```bash
python -m andy --home /home/ubuntu/.andy shell --mode chat --project general
```

One-shot chat call:

```bash
python -m andy --home /home/ubuntu/.andy ask --mode chat --project general "Explain Nakayama's lemma."
```

### 7. Optional checks

Check the optional PDF text-extraction dependency used by the CLI:

```bash
python -m andy --home /home/ubuntu/.andy init --check-deps
```

Install that missing PDF extraction dependency from the CLI:

```bash
python -m andy --home /home/ubuntu/.andy init --install-deps
```

## Runtime Home

Andy stores runtime data under a runtime home.

The general CLI default is:

```text
~/.andy
```

The repository's Windows setup and Web start scripts deliberately use
`<repository>/runtime` instead. Configure credentials under the same home that
starts the service; otherwise the Web server and a default CLI command will read
different settings.

Use `--home` when you want a specific runtime directory:

```bash
python -m andy --home /home/ubuntu/.andy init
python -m andy --home /home/ubuntu/.andy provider --show
```

On Windows:

```powershell
python -m andy --home D:/andy-home init
python -m andy --home D:/andy-home provider --show
```

Use the same `--home` for commands that should share projects, sessions,
credentials, memory, skills, tools, and agents.

Important files under the runtime home:

```text
config/settings.json       # provider, memory, context, and exposure config
config/credentials.json    # locally stored API keys
projects/                  # project workspaces and research memory
projects/<slug>/references/     # uploaded and indexed reference material
projects/<slug>/research_runs/  # authoritative structured-run checkpoints
projects/<slug>/reports/        # Markdown and rendered research reports
sessions/                  # raw session traces
databases/sessions.sqlite3 # unified session index
knowledge/                 # reusable verified conclusions
memory/                    # dynamic memory
agents/                    # agent definitions
skills/                    # skill definitions
tools/                     # tool and MCP definitions
```

## Provider Setup

The examples in this reference section omit `--home`. Add the same `--home`
value you used during initialization when you are not using the default
`~/.andy` runtime home. For the repository's Windows Web application, use
`--home ./runtime`.

For first-time setup, configure `main` first. Every secondary role can either
inherit `main` or use a dedicated provider. The shipped settings use a dedicated
correctness verifier, while evaluation, evaluation fallback, and archival inherit
`main` until explicitly changed.

Show current provider settings:

```bash
python -m andy provider --show
```

Andy has five provider slots:

- `main`: normal assistant and research-agent calls
- `verification`: assumption, computation, and logic review
- `evaluation`: research-value scoring for Andy's new question
- `evaluation_fallback`: quota-only continuation for interrupted scoring
- `archival`: project research-log archival calls

Provider roles are deliberately separate: a correctness verdict is not the same
task as research-value scoring.

### OpenAI-Compatible Chat Completions

Use this for OpenAI-compatible `/chat/completions` APIs:

```bash
python -m andy provider --target main --openai-compatible
python -m andy provider --target main --base-url "https://api.openai.com/v1"
python -m andy provider --target main --model "your-model"
python -m andy provider --target main --api-key-env "OPENAI_API_KEY"
python -m andy provider --target main --set-api-key
```

### OpenAI Responses

Use this for Responses-compatible APIs:

```bash
python -m andy provider --target main --openai-responses
python -m andy provider --target main --base-url "https://api.openai.com/v1"
python -m andy provider --target main --model "your-model"
python -m andy provider --target main --api-key-env "OPENAI_API_KEY"
python -m andy provider --target main --set-api-key
```

Set reasoning options for compatible providers. `reasoning_effort` is passed to
OpenAI-compatible chat, Azure OpenAI, and Responses providers;
`reasoning_summary` is Responses-specific:

```bash
python -m andy provider --target main --reasoning-effort high
python -m andy provider --target main --reasoning-summary detailed
```

Supported `--reasoning-effort` values:

```text
minimal, low, medium, high, xhigh
```

Supported `--reasoning-summary` values:

```text
auto, concise, detailed
```

Clear either setting by passing an empty value:

```bash
python -m andy provider --target main --reasoning-effort ""
python -m andy provider --target main --reasoning-summary ""
```

### Azure OpenAI

```bash
python -m andy provider --target main --azure-openai
python -m andy provider --target main --endpoint "https://your-resource.openai.azure.com/"
python -m andy provider --target main --deployment "your-deployment"
python -m andy provider --target main --api-version "2024-12-01-preview"
python -m andy provider --target main --api-key-env "AZURE_OPENAI_API_KEY"
python -m andy provider --target main --set-api-key
```

### Verification Provider

Use the main provider for verification:

```bash
python -m andy provider --target verification --inherit-main
```

Use a dedicated verifier:

```bash
python -m andy provider --target verification --dedicated
python -m andy provider --target verification --openai-compatible
python -m andy provider --target verification --base-url "https://api.openai.com/v1"
python -m andy provider --target verification --model "your-verifier-model"
python -m andy provider --target verification --api-key-env "VERIFY_API_KEY"
python -m andy provider --target verification --set-api-key
```

Verification calls use structured output. If verification inherits `main`, it
uses the same provider type and settings as `main`, including Responses and
reasoning settings when configured.

### Research-Question Evaluation Providers

Use the main provider for research-value scoring:

```bash
python -m andy provider --target evaluation --inherit-main
python -m andy provider --target evaluation_fallback --inherit-main
```

Or configure an independent evaluator and keep the main provider as its
quota-only continuation:

```bash
python -m andy provider --target evaluation --dedicated
python -m andy provider --target evaluation --openai-compatible
python -m andy provider --target evaluation --base-url "https://your-gateway.example/v1"
python -m andy provider --target evaluation --model "your-evaluator-model"
python -m andy provider --target evaluation --api-key-env "EVALUATION_API_KEY"
python -m andy provider --target evaluation --set-api-key
python -m andy provider --target evaluation_fallback --inherit-main
```

The fallback is used only for quota exhaustion. Any partial evaluator opinion is
preserved and supplied to the fallback as continuation context instead of
restarting the score from a blank prompt.

### Archival Provider

Use the main provider for project research-log archival:

```bash
python -m andy provider --target archival --inherit-main
```

Use a dedicated project research-log archival provider:

```bash
python -m andy provider --target archival --dedicated
python -m andy provider --target archival --openai-responses
python -m andy provider --target archival --base-url "https://api.openai.com/v1"
python -m andy provider --target archival --model "your-archive-model"
python -m andy provider --target archival --api-key-env "ARCHIVE_API_KEY"
python -m andy provider --target archival --set-api-key
```

If a dedicated archival provider fails, Andy retries the archival call with
the main provider. If both fail, research autopilot stops and reports the error.

### Useful Provider Commands

```bash
python -m andy provider --show
python -m andy provider --target main --stream
python -m andy provider --target main --no-stream
python -m andy provider --target main --temperature 0.2
python -m andy provider --target main --clear-temperature
python -m andy provider --target main --structured-output-format json_schema
python -m andy provider --target main --max-context-tokens 0
```

## Daily Use After Setup

After installation and provider setup, the common commands are:

Start the local Web application:

```powershell
.\scripts\start-andy-web.ps1
```

Run the structured pipeline directly from the CLI:

```bash
python -m andy solve \
  --problem "Your mathematical problem" \
  --project my_research_project
```

Start the broader conversational research shell:

The shell is for persistent, multi-turn project work with the general Agent. The
strict solution-first stage contract belongs to the Web application and
`andy solve`. See [Research Mode](#research-mode) for the distinction.

```bash
python -m andy shell --mode research --project my_research_project
```

Run one autonomous research prompt:

```bash
python -m andy ask --mode research --project my_research_project \
  "Study the current problem and continue the research."
```

Start research mode from an input file:

```bash
python -m andy shell --mode research \
  --project my_research_project \
  --input-file /path/to/problem-or-notes.md
```

Use chat mode for ordinary assistant work:

Chat mode is for general conversation, explanations, and tasks that do not need
project research automation. See [Chat Mode](#chat-mode) for details.

```bash
python -m andy shell --mode chat --project general
```

Ask one chat question and exit:

```bash
python -m andy ask --mode chat --project general "Explain Nakayama's lemma."
```

For session continuation, see [Sessions](#sessions). For research memory and
retrieval, see [Memory and Retrieval](#memory-and-retrieval).

## Chat Mode

Chat mode is for ordinary assistant work with persistent session history.

```bash
python -m andy shell --mode chat --project general
```

Useful shell commands:

```text
/help
/mode chat
/project general
/sessions
/knowledge search <query>
/skills
/tools
/mcp
/exit
```

## Research Mode

Andy exposes two related research interfaces.

The structured solution-first pipeline is the default Web workflow and is also
available through `andy solve`. It supports:

- reading project notes and input files
- detecting whether the input already contains an answer or proof
- independently checking a supplied answer
- researching and solving an unanswered input problem
- refining candidate problems
- checking problem quality
- extracting structural patterns from known problems
- formulating new research problems and rejecting cosmetic restatements
- identifying bridges to related methods or domains
- trying proofs, reductions, examples, and counterexamples
- recording obstacles and failed paths
- simplifying blocked targets without erasing their failure history
- running verification tools on important claims
- producing a final report that distinguishes verified results from unresolved targets
- preserving research progress in project memory
- retrieving prior project work
- resuming a project later

Run it from a problem string:

```bash
python -m andy solve \
  --problem "Your mathematical problem" \
  --answer "Optional supplied answer or proof" \
  --project my_research_project \
  --instructions "Requirements for solving the original problem" \
  --question-direction "Direction for Andy's new question" \
  --target-question-difficulty research
```

Use `--file` for one PDF, Markdown, TeX, or text main document. Repeat
`--reference-file` up to eight times for papers used only in literature analysis
and new-question generation. Scanned PDFs without a text layer require OCR text.

The Web interface additionally exposes per-run DAG or deep-research proof modes,
optional interactive score review, pause/resume, live guidance, checkpoint retry,
and downloadable reports.

The conversational research shell is a separate, broader Agent loop. It can use
the general tool registry over many turns and archive typed project progress, but
it does not impose every structured-pipeline stage contract.

Start a research shell:

```bash
python -m andy shell --mode research --project my_research_project
```

Run with a maximum autonomous iteration count:

```bash
python -m andy shell --mode research \
  --project my_research_project \
  --max-iterations 50
```

Run one Agent turn for each shell input instead of autonomous iteration:

```bash
python -m andy shell --mode research \
  --project my_research_project \
  --interactive
```

One-shot research command with a limit:

```bash
python -m andy ask --mode research \
  --project my_research_project \
  --max-iterations 20 \
  "Continue from the current project memory and advance the research."
```

Research autopilot stops when it reaches its iteration limit, completes a final
verified result, detects provider failure, or hits configured safety limits.

### Final research reports

Structured runs checkpoint a Markdown report and a complete JSON record under:

```text
projects/<project-slug>/reports/
projects/<project-slug>/research_runs/
```

Each run has a distinct run ID, so another run is not overwritten. The Web API
serves the Markdown and JSON records and renders both a complete PDF and a concise
PDF. The concise report removes workflow audit material but retains the complete
answer and proof for both the original problem and Andy's generated problem.

The conversational research shell has an additional project-level report path.
When `verify_overall(scope="final")` passes, it can generate a non-overwriting
Markdown report. When a previous report exists, the next report uses it as a
summary of prior progress and focuses on the new verified reporting window.

Conversational report generation is project-level. If multiple sessions have contributed to the
same project and some progress has not yet been included in a report, the next
successful final report includes the pending project research log plus the
relevant pending session messages and tool events. After the report is written,
the pending report offsets for that project are cleared so the same window is not
reported again.

### Research progress types

Research mode preserves project progress as small research-report records. Each
record has exactly one type:

- `problem`: the research problem itself, including revisions, hypothesis
  changes, object definitions, or target changes.
- `verified_conclusion`: reusable verified mathematics such as lemmas,
  propositions, theorems, constructions, or classifications. This type is about
  the conclusion itself.
- `verification`: a review/checking record. This type is about what was checked,
  whether it passed, what defects were found, and what should be repaired.
- `project_result`: the project-level final result only. Use this for the final
  answer, theorem, construction, classification, or negative result after final
  verification has passed. Ordinary verified lemmas or intermediate theorems go
  under `verified_conclusion`.
- `counterexample`: a counterexample or negative construction refuting a claim.
  Even verified counterexamples stay in this type when the record centers on the
  refutation.
- `failed_path`: a failed route, method, proof strategy, or technical approach.
  It can coexist with a counterexample, but focuses on why the route failed.
- `research_note`: other stage-level research progress, such as unverified
  derivations, calculations, observations, reductions, plans, or next steps.

## Sessions

Resume an existing session:

```bash
python -m andy shell --mode research \
  --project my_research_project \
  --session session-xxxxxxxxxx
```

Resume a session with one command:

```bash
python -m andy ask --mode research \
  --project my_research_project \
  --session session-xxxxxxxxxx \
  --max-iterations 20 \
  "Continue the previous session."
```

List sessions:

```bash
python -m andy sessions
```

Search sessions:

```bash
python -m andy sessions --search "keyword"
```

Session records include messages, internal conversation events, tool-event
manifests, provider rounds, transcripts, context summaries, and compressed tool
and provider-round archives. `sessions --search` searches message content; use
`query_session_records` inside the Agent for the broader unified index.

## Memory and Retrieval

Andy has four main retrieval surfaces:

- project research memory
- raw session history
- dynamic memory
- global knowledge

### Project Research Memory

Research mode writes project progress into:

```text
projects/<project>/memory/research_log.jsonl
projects/<project>/memory/research_log.md
projects/<project>/memory/by_type/
projects/<project>/memory/research_log_index.sqlite
```

Research-log record types:

```text
problem
verified_conclusion
verification
project_result
counterexample
failed_path
research_note
```

`research_log.jsonl` is the canonical source of truth. `research_log.md` and
`memory/by_type/*.md` are readable views, while the SQLite index is rebuildable.

See [Research progress types](#research-progress-types) for the meaning and
boundary of each type.

Search project memory:

```text
query_memory(query="phase mismatch lemma")
```

Search a specific type:

```text
query_memory(query="phase mismatch lemma", types=["verified_conclusion"])
```

Search across projects:

```text
query_memory(query="polynomial reduction", all_projects=true)
```

### Raw Session History

Use session-record search when exact wording, tool interactions, or source
locations matter:

```text
query_session_records(query="failed path", session_id="session-xxxxxxxxxx")
```

The tool returns bounded local context plus source file or archive locations for
follow-up recovery. Large results may be truncated to the tool's token budget;
the referenced local archive remains the complete source. Legacy session files
are backfilled into the current index at query time when needed.

Relevant raw files:

```text
sessions/<session-id>/messages.jsonl
sessions/<session-id>/tool_events.jsonl
sessions/<session-id>/provider_rounds.jsonl
sessions/<session-id>/transcript.md
sessions/<session-id>/tool_events/*.json.gz
sessions/<session-id>/turns/*.json.gz
sessions/<session-id>/artifacts/context_summaries.jsonl
```

The unified session index is stored at:

```text
databases/sessions.sqlite3
```

### Global Knowledge

Search reusable conclusions:

```text
search_knowledge(query="commensurate slope polynomial reduction")
```

Global knowledge files:

```text
knowledge/KNOWLEDGE.md
knowledge/conclusions.sqlite3
knowledge/entries/
knowledge/vectors/
```

Verified research conclusions can be stored in global knowledge for reuse
across projects.

## Verification

Available verification tools:

```text
assess_problem_quality
verify_correctness_assumption
verify_correctness_computation
verify_correctness_logic
verify_overall
```

The general Agent can call `assess_problem_quality`. The structured pipeline uses
its versioned, difficulty-aware scorer and records every active dimension's
reason, hard-gate result, and revision instruction before proof execution.

Use intermediate verification for lemmas, reductions, computations, and partial
claims.

Use final verification for project-level results:

```text
verify_overall(scope="final")
```

`verify_overall` checks assumption use, computation, and logic. The review count
per dimension is configurable in:

```text
config/settings.json
```

```json
{
  "agent": {
    "verification_dimension_review_count": 1
  }
}
```

Verification input is bounded. Any trimming or incomplete input is recorded and
must not be silently interpreted as a mathematical rejection or a passing
certificate.

## Files and Paths

Each project lives under:

```text
projects/<project-slug>/
```

Common project files:

```text
workspace/problem.md
workspace/blueprint.md
workspace/blueprint_verified.md
references/notes/
references/papers/
references/surveys/
memory/research_log.jsonl
memory/research_log.md
memory/by_type/
```

Read runtime files:

```text
read_runtime_file(relative_path="workspace/problem.md")
read_runtime_file(relative_path="memory/research_log.md")
read_runtime_file(relative_path="knowledge/KNOWLEDGE.md")
read_runtime_file(relative_path="sessions/<session-id>/messages.jsonl")
```

When a project is active, project-relative paths are preferred:

```text
workspace/problem.md
memory/research_log.md
references/notes/source.md
```

The project filesystem MCP is scoped to the active project by default:

```text
mcp_filesystem_read_file(path="workspace/problem.md")
mcp_filesystem_write_file(path="workspace/notes.md", content="...")
```

## Skills, Tools, Agents, and MCP

### Skills

List skills:

```bash
python -m andy skills
```

Shell commands:

```text
/skills
/skills show <skill-slug>
```

Runtime skill folders:

```text
skills/builtin/
skills/installed/
```

Each skill is defined by a `SKILL.md` file. Andy loads the skill metadata,
description, allowed tools, file references, and `Usage Hint` section for model
selection.

### Tools

List tools:

```bash
python -m andy tools
```

Shell commands:

```text
/tools
/tools show <tool-name>
```

Tool definitions live under:

```text
tools/definitions/
```

Each tool definition can include a `Usage Hint` section. The active model sees
the exposed tool schemas and concise usage guidance.

### Agents

List agents:

```bash
python -m andy agent
```

Inspect an agent:

```bash
python -m andy agent --show research-control-loop
```

Run with an explicit agent:

```bash
python -m andy shell --mode research \
  --project my_research_project \
  --agent research-control-loop
```

Runtime agent folders:

```text
agents/builtin/
agents/installed/
```

### MCP

MCP descriptors connect external tools to Andy. The built-in filesystem
descriptor gives project-scoped file access. Tavily adds live web search and
page extraction, useful for recent references, literature checks, and reading
web pages during research.

Tavily is an external search API for agentic web search, retrieval, and page
extraction. Its website is <https://www.tavily.com/>. To use Tavily with
Andy, create a Tavily API key from the Tavily website or dashboard, then
store it with Andy using the setup command below.

Enabling Tavily makes search available; it does not force every stage to search.
The structured pipeline exposes Tavily only to stages whose policy permits it,
and a stage calls it only when the current evidence is insufficient.

List MCP descriptors:

```bash
python -m andy mcp
```

Inspect one descriptor:

```bash
python -m andy mcp --show filesystem
python -m andy mcp --show tavily
```

Enable Tavily web search:

```bash
python -m andy mcp --set-tavily-key
python -m andy mcp --enable-tavily
```

After enabling Tavily, restart Andy so the Tavily MCP tools can be
registered for new sessions.

Shell commands:

```text
/mcp
/mcp show filesystem
/mcp tavily set-key <api-key>
/mcp tavily enable
/mcp tavily disable
```

## Python Tools

The general Agent includes project-local Python tools for reproducible checks.

Run a Python script inside the active project:

```text
run_python_script(path="workspace/check.py", args=["--case", "small"])
```

Install a missing package into the current Andy Python environment:

```text
install_python_package(packages=["sympy"])
```

The Python runner is bounded by timeout and project path checks. Package
installation accepts package requirement strings and uses the same Python
interpreter that runs Andy. Raw pip flags, URLs, VCS installs, and filesystem
paths are rejected. These executable tools are intentionally disabled inside
the controlled structured-research stages; their mathematics must be supported
through the stage's permitted evidence and verification interfaces instead.

## Exposure Config

Control which tools and skills are exposed:

```text
config/settings.json
```

```json
{
  "exposure": {
    "tools_include": [],
    "tools_exclude": [],
    "skills_include": [],
    "skills_exclude": []
  }
}
```

Rules:

- Empty `*_include` means all discovered items of that kind are eligible.
- Non-empty `*_include` means only those names are eligible.
- `*_exclude` removes names from the eligible set.
- Tool names are callable names such as `query_memory` or `verify_overall`.
- Skill names are skill slugs such as `quality-assessor`.
- Exposure settings can narrow the discoverable catalog, but they cannot bypass
  hard stage policies. Controlled structured-research stages continue to deny
  executable and mutating tools such as package installation and arbitrary
  Python execution.

Example:

```json
{
  "exposure": {
    "tools_include": [
      "query_memory",
      "query_session_records",
      "read_runtime_file",
      "assess_problem_quality",
      "verify_overall"
    ],
    "tools_exclude": [],
    "skills_include": [],
    "skills_exclude": []
  }
}
```

Start a new command or shell after editing exposure settings.

## Runtime Layout

Typical runtime home:

```text
ANDY_HOME/
  AGENTS.md
  CLAUDE.md
  config/
    settings.json
    credentials.json
  memory/
    MEMORY.md
    audit/events.jsonl
    feedback/
    projects/
    references/
    user/
  knowledge/
    KNOWLEDGE.md
    conclusions.sqlite3
    entries/
    vectors/
  databases/
    sessions.sqlite3
  sessions/
    <session-id>/
      session.json
      messages.jsonl
      transcript.md
      tool_events.jsonl
      provider_rounds.jsonl
      provider_trace.md
      turn_events.jsonl
      tool_events/
      turns/
      artifacts/context_summaries.jsonl
  agents/
  skills/
  tools/
  projects/
    <project-slug>/
      AGENTS.md
      rules.md
      workspace/
      references/
        index.jsonl
      memory/
      research_runs/
        <run-id>.json
      reports/
        <run-id>-andy-research-report.md
```

## Troubleshooting

The commands below assume the repository-local Web runtime. For a CLI-only
installation, replace `./runtime` with the home selected during `andy init`.

Show all five provider roles:

```bash
python -m andy --home ./runtime provider --show
```

List sessions:

```bash
python -m andy --home ./runtime sessions
```

Search sessions:

```bash
python -m andy --home ./runtime sessions --search "keyword"
```

List tools:

```bash
python -m andy --home ./runtime tools
```

List skills:

```bash
python -m andy --home ./runtime skills
```

List MCP descriptors:

```bash
python -m andy --home ./runtime mcp
```

Check the PDF extraction dependency:

```bash
python -m andy --home ./runtime init --check-deps
```

If a provider call fails, run:

```bash
python -m andy --home ./runtime provider --show
```

Then check:

- provider type
- model name
- base URL or Azure endpoint
- API key environment name
- whether the key was stored with `--set-api-key`
- whether the model supports the configured reasoning or structured-output mode
- the `main`, `verification`, `evaluation`, and `evaluation_fallback` roles
  separately, because solving, correctness review, and scoring may use different
  providers

Check the local Web service:

```powershell
Invoke-RestMethod http://127.0.0.1:8765/api/health
```

If a structured run stops, inspect its saved failure stage in the Web history
and use the run's retry action. The retry reuses the same
`projects/<slug>/research_runs/<run-id>.json` checkpoint instead of starting the
mathematical task from scratch.

## Status

Andy is experimental software for local, inspectable, project-based workflows
in autonomous mathematical problem solving, proof verification, and
long-running research development. The Web server binds only to a loopback
address and currently uses one research worker, so simultaneous runs are queued
rather than executed in parallel. Mathematical outputs still require expert
review before publication or operational use.
