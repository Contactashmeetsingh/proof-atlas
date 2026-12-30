# HUMAN.md: Proof Atlas, explained for you

> **How to read this.** Read **Part 1** now (about 15 minutes). Read each **Part 2** chapter only when that phase starts. Each chapter ends with *Check yourself*. If you can't answer those questions, don't start the next phase. Ask Claude, or run `/teach <topic>`.

```
You are here:   Phase  0   1   2   3   4   5   6   7   8
                       ●   ○   ○   ○   ○   ○   ○   ○   ○      ← move the ● as you go
```

Live task status is in the **Task board** in `CLAUDE.md`. Short lessons from each finished task are in `docs/learning-log.md`.

---

# Part 1: The big picture

## 1. The whole project in one picture

```
   a math problem ("study the zeros and monotonicity of x³ − x")
          │
          ▼
   ┌─────────────┐   lemma graph    ┌──────────────┐   Lean code   ┌──────────┐
   │    Andy     │ ───────────────▶ │ translate to │ ────────────▶ │   Lean   │
   │  (solver)   │                  │    Lean 4    │               │  checks  │
   └─────────────┘                  └──────────────┘               └────┬─────┘
          ▲                                                             │
          │        "lemma 4 has an error, fix only lemma 4"              │
          └─────────────────────────────────────────────────────────────┤
                                                                        │ proved
                                                                        ▼
                                    ┌───────────────────────────────────────────┐
                                    │  Proof Atlas (web app)                    │
                                    │  clickable map · plain-English · Manim    │
                                    └───────────────────────────────────────────┘
```

**One sentence:** Andy finds the proof, Lean checks every step, and Proof Atlas shows the proof as a map you can click, with an explanation and a short animation for each lemma.

## 2. Why this is worth building

- **Andy's weak spot.** Andy (an open-source math agent, [paper](https://arxiv.org/abs/2608.15052)) grades its own proofs with a *second LLM*. Two LLMs can make the same mistake and agree with each other. The paper's own author lists this as a limitation.
- **Lean is a strict referee.** Lean is a programming language for proofs. It accepts a proof only if every step follows from the rules. It has no opinions and can't be talked into anything.
- **Checked proofs are unreadable.** The 2026 AI Navier–Stokes results came with Lean files of roughly 230,000 to 600,000 lines. Nobody reads those. Proof Atlas makes a checked proof understandable.
- **Why it's good practice for you.** It has a real backend, a job queue, a sandbox, CI, and an AI service run like production. Every task ends in a check that passes or fails, so you always know whether the agents' code actually works.

## 3. Three ideas to keep in your head

### Idea A: a proof is a graph (a "lemma DAG")

Here's a graph Andy might produce for x³ − x. Each arrow means "this lemma is used by".

```
   L1  x³ − x = x(x − 1)(x + 1)            L3  f′(x) = 3x² − 1
        │                                       │
        ▼                                       ▼
   L2  the zeros are −1, 0, 1              L4  f′ > 0 when |x| > 1/√3,
        │                                      f′ < 0 when |x| < 1/√3
        │                                       │
        │                                       ▼
        │                                  L5  f rises, falls, then rises
        │                                       │
        └──────────────────┬────────────────────┘
                           ▼
                MAIN  zeros and monotonicity of x³ − x
```

- **DAG** stands for directed acyclic graph: arrows point one way and nothing loops back.
- **Topological order** is any order that proves a lemma only after the lemmas it uses, for example L1, L3, L2, L4, L5, MAIN.
- **Local repair:** if L4 is wrong, only L4 and the lemmas *below* it (L5, MAIN) need redoing. L1, L2 and L3 stay frozen.

### Idea B: Lean checks the proof, not the question

| What happens | Lean says | Can you trust it? |
|---|---|---|
| Right statement, right proof | proved | yes |
| Right statement, **wrong proof** | error | yes. Lean always catches a bad proof |
| **Wrong statement** (bad translation), valid proof of it | proved | **no. This is Lean's blind spot** |

Example. Andy claims *"f is increasing for x ≥ 1/√3"*, and the LLM translates it into Lean:

```lean
-- faithful translation of Andy's claim
theorem L5_right : StrictMonoOn (fun x : ℝ => x^3 - x) (Set.Ici (1 / Real.sqrt 3)) := by
  sorry

-- bad translation: still true and provable, but it says "x ≥ 1", not "x ≥ 1/√3"
theorem L5_right_bad : StrictMonoOn (fun x : ℝ => x^3 - x) (Set.Ici 1) := by
  sorry
```

Lean will happily prove the bad one. Catching that kind of mismatch is the job of **Phase 3 (statement check)**.

(`sorry` is Lean's "skip this, trust me" placeholder. Our checker rejects any proof that contains it.)

### Idea C: tests decide

When agents write the code, "it looks right" is worth nothing. Every task in this project has a **Done when** line that is a command you can run, and it either passes or fails. If you're unsure whether something works, run its check.

## 4. The team

| Who | Role | What they do |
|---|---|---|
| **You** | Product owner, reviewer, learner | Decide, run the live experiments, label data, review and **merge** every PR, do the drills |
| **Claude Code** (head agent) | Architect and lead | Writes the contracts (the agreements between parts), does the delicate surgery inside Andy, writes all the prompts, reviews Codex's work, writes your learning log |
| **Codex** (second agent) | Builder | Builds well-specified pieces: Docker, services, database, queue, sandbox, web app, CI, monitoring |

**How work moves:**

```
 you ──"plan phase 2"──────▶ Claude ──contracts + task specs──────────▶ repo
 you ──"do task CX-03"─────▶ Codex  ──branch → PR + test output───────▶ GitHub
 you ──"review PR for CX-03"▶ Claude ──review comments──▶ you: merge, or send back
 Claude ──5-line lesson──────▶ docs/learning-log.md ──▶ you read it
```

Why split the work? Two agents working in parallel go faster, but only when they agree on **contracts** first. A contract is a written agreement such as "the Lean checker takes *this* JSON and returns *that* JSON". With the contract fixed, Claude and Codex can build the two sides at the same time without stepping on each other. Real engineering teams work the same way.

## 5. The three files

| File | Who reads it | Holds |
|---|---|---|
| `HUMAN.md` | you | this guide |
| `CLAUDE.md` | Claude Code loads it automatically at every start | the rules, the **Task board** and Claude's task specs |
| `AGENTS.md` | Codex loads it automatically | the rules and Codex's task specs |

The names must be exact (`CLAUDE.md`, `AGENTS.md`), because that's what each tool looks for.

## 6. A working session, step by step

**One-time setup:** Codex gets its own folder, so the two agents never edit the same files at the same moment. Claude creates it at the end of CL-00:

```
~/proof-atlas          ← Claude works here (and you)
~/proof-atlas-codex    ← Codex works here (a "worktree": same repo, second folder, own branch)
```

**The loop:**

1. **Plan.** In `~/proof-atlas`, start Claude Code (`claude`) and type:
   > We're starting Phase N. Read the Task board, write any contracts this phase needs, and tell me which tasks are ready.
2. **Build, in parallel:**
   - Claude: `Do task CL-0X.`
   - Codex (in `~/proof-atlas-codex`, run `codex`): `Do task CX-0X from AGENTS.md.`
3. **Review.** Tell Claude: `Review the PR for CX-0X.` To have Claude's own PRs checked, tell Codex: `Review the PR for CL-0X.`
4. **Merge.** You read the review and the green CI checks, then merge on GitHub. *Never merge while CI is red.*
5. **Learn.** Claude adds a 5-line lesson to `docs/learning-log.md`. Read it. If anything is fuzzy, run `/teach <that thing>`.

## 7. The rules you enforce

- **Never merge red.** If CI fails, the PR goes back.
- **Ask "why?" about anything you don't understand in a diff.** That's where the learning is.
- **Money:** agents never make paid API calls without your OK. Live runs are your tasks (marked YOU).
- **Commits are yours.** No AI co-author lines and no "generated with" lines.
- **PRs go to *your* fork,** never to the original Andy repo.
- **Secrets live in `.env`,** which is never committed.
- **Judge the quality, not just the result.** Look for small PRs, clean commit messages like `feat(lean): add axiom whitelist (CX-02)`, tests in the same PR, and no emoji, filler comments or hype words. If a PR looks like a dump of generated code, send it back. The full list is in `CLAUDE.md` §3a.

### How we make sure everything on GitHub is under your account

Rules in a prompt aren't enough, because an agent can forget them. So there are three checks, each catching what the one before it missed:

```
 agent runs "git commit"
   │
   ├─ 1. commit-msg hook (your Mac)    wrong name/email?  "Co-Authored-By: Claude"?  → commit refused
   │
 agent runs "git push"
   │
   ├─ 2. pre-push hook (your Mac)      any commit not yours?  pushing to original Andy? → push refused
   │
 PR opened on GitHub (by your gh login)
   │
   └─ 3. authorship check (GitHub CI)  re-checks every commit on GitHub's servers      → merge blocked
         + branch protection (YOU-06)   makes check 3 required, so nobody can skip it
```

- Your identity is stored once, in `.github/owner-identity`. It uses your **GitHub noreply email**, so your real address never appears in public history.
- Agents are forbidden to bypass the hooks (`--no-verify`) or edit them. Even if one did, check 3 runs on GitHub, where agents can't reach.
- All three checks were tested before you started: good commits pass; a Co-Authored-By line, a wrong email, a sneaked-in bad commit and a push to the original Andy all get blocked.

## 8. Your task list (the YOU tasks)

| ID | Phase | Task |
|---|---|---|
| YOU-01 | 0 | Get ready for Claude to create the repo under your account (steps below) |
| YOU-06 | 0 | Turn on branch protection on GitHub (after CX-01) |
| YOU-02 | 0 | Run Andy unchanged on x³ − x (live, costs money) and save the run |
| YOU-03 | 1 | Write 3 tiny Lean proofs yourself |
| YOU-04 | 2 | Audit the Lean statements for x³ − x: does each one match the English? |
| YOU-05 | 3 | Invent 5 sneaky mistranslations and see if the checker catches them |
| YOU-07 | 5 | Grade 10 explanations and compare your grades with the LLM judge's |
| YOU-08 | 6 | Run the kill-the-worker drill |
| YOU-09 | 7 | Label about 200 animation frames |
| YOU-10 | 8 | The bad-deploy drill, plus a one-paragraph postmortem |

### YOU-01: get ready (do this first)

Claude creates the repo in **CL-00**, but entirely through *your* GitHub login. Before starting it:

1. In a terminal, run `gh auth status`. It must say you're logged in as **your** GitHub account. If not, run `gh auth login`.
2. Optional but recommended, on GitHub → Settings → Emails: turn on **Keep my email addresses private** and **Block command line pushes that expose my email**.
3. Get API keys for **DeepSeek** (Andy's solver) and **Anthropic** (the Lean translator, explanations and checker). Keep them somewhere safe; they go into `.env` after CL-01 creates `.env.example`.
4. Fill in **Open decisions** at the bottom of this file.
5. Start Claude in `~/proof-atlas-planning` and paste the **Claude kickoff prompt** from `PROMPTS.md`.

During CL-00, Claude stops and asks you to confirm four things: that the account is yours, the identity line, turning on GitHub Actions on the fork (forks start with it off), and the first push. Read each one before you say yes. The fork is **public**, as every fork of a public repo is.

### YOU-06: branch protection (after CX-01 is merged)

GitHub → your repo → Settings → Branches (or Rules) → add a rule for `main`:
- require a pull request before merging
- require status checks to pass: **`authorship`** and **`ci`**
- block force pushes and deletion
- apply the rule to administrators too, so even you go through PRs

From then on, nothing reaches `main` without passing the identity check on GitHub's servers.

---

# Part 2: Phase by phase

Every chapter has the same shape: **the point → a picture → the ideas → who builds what → your job → done when → check yourself.**

---

## Phase 0: get Andy and Lean running

**The point:** nothing else matters until one command starts everything.

```
 your Mac
 └── Docker
     ├── andy  container   (Python 3.11 + Andy)
     └── lean  container   (Lean 4 + Mathlib, several GB)
```

**Ideas**
- **Container** is a sealed box holding an operating system, the code and everything it needs. The **image** is the recipe; a **container** is a running copy. **docker compose** starts several containers together.
- **Why Docker here:** Andy ships only Windows scripts, and Lean plus Mathlib is big and fussy to install. Docker gives you, Claude, Codex and CI the exact same environment.
- **Mathlib cache:** download the prebuilt library (`lake exe cache get`) instead of compiling it, which would take hours.
- **origin vs upstream:** `origin` is your fork, the only place you push. `upstream` is the original Andy, which you only read from.
- **Fixture:** a saved real run used as test data, so tests don't spend money or wait an hour.

**Who builds what:** YOU-01 → **CL-00** (Claude creates the repo under your account and installs the identity checks) → **CL-01** (Claude maps Andy's code, writes the README and skeleton) → **CX-01** (Codex builds the containers, Makefile and a first CI) → YOU-06 (branch protection) and YOU-02 (your baseline run).

**Your job:** YOU-01, confirm each CL-00 checkpoint, then YOU-06 and YOU-02. YOU-02 runs Andy *unchanged*, so it still uses its LLM grader. That gives you a **baseline** to compare with the Lean version later. The paper's x³ − x run took about 40–80 minutes.

**Done when:** `make lean-hello` passes, `make andy-help` prints Andy's help, `main` is protected with `authorship` + `ci` required, and your x³ − x run is saved under `fixtures/andy-runs/x3-baseline/`.

**Check yourself**
1. Why save the x³ − x run as a fixture?
2. You run `git push upstream`. What happens, and why did we set it up that way?

<details><summary>Answers</summary>

1. Later tests can replay it for free and instantly, with no API cost and no 40+ minute wait, and the result is always the same.
2. It fails, because the push URL is `DISABLE`. That keeps you from accidentally sending anything to the original author's repo.
</details>

---

## Phase 1: the Lean checker service

**The point:** build the referee before anyone plays.

```
 request ─▶ build the Lean file ─▶ run Lean ─▶ read errors ─▶ #print axioms ─▶ verdict
 (statement     (our code writes the      (time      (line, column,   (any "trust me"     proved /
  + proof body)  theorem line itself)      limit)     message)         axioms?)            error / rejected
```

**Ideas**
- **Tactic proof:** you write `by` and then commands that change the goal until nothing is left.
  ```lean
  import Mathlib
  example : (2 : ℝ) + 2 = 4 := by norm_num        -- accepted
  ```
- **Cheats the checker must reject:** `sorry`, `admit`, and new **axioms** (assumptions added without proof). Normal math in Lean uses only three standard axioms: `propext`, `Classical.choice` and `Quot.sound`. Anything else means someone slipped in a "trust me".
- **The statement is frozen, and the LLM writes only the proof body.** Our code writes the `theorem ... :` line itself, so the LLM can't quietly swap in an easier statement.
- **Time limits,** because some proof attempts never finish.

**Who builds what:** **CL-02** (Claude writes the contract: what goes in, what comes out, what counts as cheating) → **CX-02** (Codex builds the service and its tests).

**Your job (YOU-03):** run `/teach Lean 4 basics` with Claude, then write these three proofs and add them to the checker's tests:
1. `(2 : ℝ) + 2 = 4` (hint: `norm_num`)
2. `0 ≤ x^2` for real x (hint: `positivity`)
3. `x^3 - x = x * (x - 1) * (x + 1)` (hint: `ring`)

**Done when:** `make test-lean` passes every test case: good proof, wrong proof, `sorry`, `admit`, extra axiom, timeout, and a sneaky injected command.

**Check yourself**
1. Why does our code write the theorem line instead of accepting a whole file from the LLM?
2. A file compiles with no errors, but `#print axioms` shows `sorryAx`. Accept it?

<details><summary>Answers</summary>

1. If the LLM wrote the whole file, it could change the statement to something easier, and Lean would prove that instead.
2. No. `sorryAx` means a `sorry` is hiding somewhere, perhaps in a helper, so nothing was really proved.
</details>

---

## Phase 2: Lean replaces Andy's grader

**The point:** this is the core change of the project.

```
 BEFORE:  Andy writes lemma ──▶ LLM grader ──"looks fine"──▶ freeze lemma

 AFTER:   Andy writes lemma ──▶ translate to Lean ──▶ Lean ──proved──▶ freeze lemma
                                        ▲                 │
                                        │               error
                                        └── Andy repairs ◀┘   (only this lemma + the ones below it)
```

**Ideas**
- **Adapter:** our Lean code returns results in *exactly the format Andy's old grader used*, so Andy's huge pipeline doesn't need to change. We swap one part and leave the rest alone.
- **Feature flag:** `ANDY_VERIFIER=lean` or `llm`. One setting switches between old and new, which gives you an instant way back and lets you compare the two.
- **Order matters:** lemmas are checked in topological order. When L5 is checked, the already-proved L4 is included so L5 can use it. If L4 failed, L5 is **blocked** rather than checked.
- **Lemma statuses** used across the whole system: `proved`, `statement_flagged`, `failed`, `blocked`, and `unformalized` (Lean couldn't express it, so it falls back to the LLM grader and is labeled "LLM-only").
- **Cache trap:** Andy saves grading results. The cache key must say *which* grader produced a result, or an old LLM "looks fine" could be reused as if Lean had proved it.

**Who builds what:** **CL-03** (Claude: the surgery inside Andy, plus the contract) and **CX-03** (Codex: the reusable "translate → check → fix → retry" loop) are built in parallel.

**Your job (YOU-04):** read the Lean statements generated for x³ − x. For each one, write *match* or *mismatch* (with the reason) in `docs/audits/x3-statements.md`. Your answers become the answer key for Phase 3.

**Done when:** the x³ − x run with `ANDY_VERIFIER=lean` ends with every lemma in a clear status and none waved through silently; a lemma broken on purpose triggers a repair; and with `ANDY_VERIFIER=llm`, Andy behaves exactly like the original.

**Check yourself**
1. L4 fails. Which lemmas must be checked again?
2. Why keep the flag instead of deleting the LLM grader?

<details><summary>Answers</summary>

1. L4 itself and everything below it: L5 and MAIN. L1, L2 and L3 stay frozen.
2. You keep an instant rollback, you can run both on the same problem to compare, and problems Lean can't express still have a fallback.
</details>

---

## Phase 3: the statement check

**The point:** Lean can't tell you whether you asked the right question.

```
 Andy's English lemma ──▶ Lean statement ──▶ back to English ──▶ compare with the original
                                           (a DIFFERENT model)         │
                                                                 match / flagged
```

**Ideas**
- **The specification problem** exists in all software, not just Lean. Tests show the code matches the spec; they can't show the spec is right.
- **Back-translation by a different model family.** If the same model translated both ways, it could repeat its own mistake. Andy's paper makes the same point about correlated errors.
- **Contradictory assumptions:** from `x > 2 ∧ x < 1` you can prove *anything*, because the claim is vacuously true. So we also ask Lean to try proving `False` from the assumptions. If it succeeds, the statement is flagged.
- **Mutation testing:** plant mistakes on purpose (weaker bound, dropped assumption, flipped inequality, ∀ swapped with ∃) and measure how many the checker catches.

**Who builds what:** **CL-04** (design and prompts) → **CX-04** (the checker and a planted-mistake test set).

**Your job (YOU-05):** invent 5 sneaky mistranslations of your own and see which ones get through.

**Done when:** the planted "x ≥ 1 instead of x ≥ 1/√3" gets flagged, and the catch rate on 20 or more planted mistakes is written in `reports/statement_check.md`.

**Check yourself**
1. With assumptions `x > 2 ∧ x < 1`, what can Lean prove?
2. Why measure with planted mistakes instead of waiting for real ones?

<details><summary>Answers</summary>

1. Anything. False assumptions make every conclusion follow.
2. With planted mistakes you know the right answer, so you can score the checker. Real mistranslations are rare and nobody has labeled them.
</details>

---

## Phase 4: database, API and CI

**The point:** turn a pile of JSON files into something you can query.

```
 Andy run files ──▶ importer ──▶ Postgres ──▶ FastAPI ──▶ browser
                    (safe to run twice)    proofs · lemmas · lean_results · jobs
```

**Ideas**
- **Tables, rows and keys.** A lemma row points to its proof row (a *foreign key*).
- **Migrations:** numbered, reversible changes to the table layout, handled by a tool called Alembic. Never edit the database by hand.
- **Idempotent import:** running it twice gives the same result as running it once. Lemmas are matched by their content hash.
- **API:** URLs that return JSON, such as `GET /proofs/{id}/lemmas`.
- **CI** (continuous integration): GitHub runs the tests on every push. **Branch protection** means you can't merge unless they pass.

**Who builds what:** **CL-05** (table design and API contract) → **CX-05** (database, importer, API) and **CX-06** (fuller CI).

**Your job:** add CX-06's new CI jobs to the required checks in the branch rule you made in YOU-06.

**Done when:** importing the same run twice gives identical row counts, and a PR with a failing test can't be merged.

**Check yourself**
1. Why is "import twice, no duplicates" written as a test instead of just trusted?
2. What does a migration give you that editing a table by hand doesn't?

<details><summary>Answers</summary>

1. Imports will be re-run (retries, crashes, re-imports). A test proves it's safe, and it keeps proving it after future changes.
2. A record of every change, the same change applied everywhere (your Mac, CI, production), and a way to undo it.
</details>

---

## Phase 5: the proof map and explanations

**The point:** the first time you see the actual product.

```
 ┌─────────────── proof map ───────────────┐ ┌──── side panel ─────────────┐
 │   [L1]✓      [L3]✓                       │ │ L4  proved by Lean          │
 │    │          │                          │ │ English: f′ > 0 when ...    │
 │   [L2]✓      [L4]✓  ◀── you clicked      │ │ Lean:    ...                │
 │    │          │                          │ │ Why it's true: ...          │
 │    └──[MAIN]──[L5]✓                      │ │ [ animation ]               │
 └──────────────────────────────────────────┘ └─────────────────────────────┘
```

**Ideas**
- **Graph layout:** a library (dagre) works out where to place nodes so arrows flow top to bottom.
- **Caching by content hash:** the same lemma text gives the same hash, which maps to the saved explanation, so you never pay twice.
- **LLM-as-judge:** an LLM scores explanations against a rubric. **Calibration** means you grade some yourself and check that the judge agrees with you.

**Who builds what:** **CX-07** (the web app) and **CL-06** (explanation prompts, cache, judge) in parallel.

**Your job (YOU-07):** grade 10 explanations with the rubric and compare your scores with the judge's.

**Done when:** a browser test clicks a lemma and sees its status badge and explanation, and the second visit makes zero Claude calls.

**Check yourself**
1. A lemma's text changes by one character. Does the cache hit?

<details><summary>Answers</summary>

1. No. The hash is different, so a new explanation is written. That's on purpose: changed text could mean a changed lemma.
</details>

---

## Phase 6: the render pipeline

**The point:** slow work happens in the background.

```
 API ──enqueue(job_key)──▶ [ Redis queue ] ──▶ worker A   (holds a 60s lease, renews it every 10s)
                                         └──▶ worker B
 worker A crashes ──▶ stops renewing ──▶ lease expires ──▶ worker B takes the job
 job_key is UNIQUE in Postgres ──▶ finishing twice changes nothing
```

**Ideas**
- **Why a queue:** a render takes tens of seconds or more, and a web request must answer in milliseconds. So the request drops a job on the queue and returns immediately.
- **"Exactly once" in practice:** queues deliver *at least once*, so a job may run twice after a crash. If running twice has the same effect as running once (same key, same output path, a second "done" changes nothing), the job is **effectively exactly once**.
- **Lease and heartbeat:** a worker *borrows* a job for a limited time and keeps renewing the loan. If it dies, the loan runs out and another worker takes over.
- **Sandbox:** LLM-written Manim code is untrusted. It runs with no network, limited memory and time, as a non-root user, on a read-only disk, and only approved imports are allowed.

**Who builds what:** **CL-07** (design plus the reasoning for why it's effectively once) → **CX-08** (queue and workers), **CX-09** (sandbox), **CL-08** (prompts that write Manim scenes).

**Your job (YOU-08):** run `make chaos-demo`. Watch a worker get killed in the middle of a job and the job still finish once.

**Done when:** in the automated chaos test, every job finishes exactly once; and in the sandbox tests, network access fails, infinite loops are killed and forbidden imports are refused.

**Check yourself**
1. Worker A crashes *after* rendering but *before* marking the job done. Worker B renders it again. Why is nothing duplicated?
2. Name two things the sandbox stops LLM-written code from doing.

<details><summary>Answers</summary>

1. Both renders use the same job key: they write to the same output and update the same unique row, so the second "done" changes nothing.
2. Any two of: reaching the internet, running forever, using all the memory, reading or writing your files, running as root, importing `os` or `subprocess`.
</details>

---

## Phase 7: the layout checker

**The point:** give the system a sense of whether a frame is a mess.

```
                      really cluttered    really clean
   flagged                 TP                 FP   (false alarm)
   not flagged             FN  (missed)       TN

   precision = TP / (TP + FP)    "when it flags something, is it right?"
   recall    = TP / (TP + FN)    "does it catch the messy frames?"
```

**Ideas**
- **Frames:** ffmpeg pulls still images out of each animation, and a vision LLM looks at them.
- **Dev/test split:** tune prompts on about 100 **dev** frames. The other ~100 **test** frames stay locked and are used only for scoring. If you tune on the test set you fool yourself.
- **Labeling guide:** write down what "cluttered" means before labeling, so your labels are consistent.
- **Cost and latency are metrics too.** A slightly better checker that costs 10× more may be the worse choice.

**Who builds what:** **CX-10** (frame extraction, checker client, labeling tool, scoring script) and **CL-09** (checker prompt, labeling guide, the redo loop).

**Your job (YOU-09):** label about 200 frames with the labeling tool (`make label`).

**Done when:** `make eval-checker` prints a precision / recall / cost / latency table, and running it again makes zero API calls (everything is cached).

**Check yourself**
1. The checker flags *every* frame. What are its recall and precision?
2. Why keep the test split locked?

<details><summary>Answers</summary>

1. Recall is 100%, since it misses nothing. Precision is just the fraction of frames that really are cluttered, so the checker is useless.
2. Scores on data you tuned against come out too high. The locked set shows how the checker does on frames it has never seen.
</details>

---

## Phase 8: run it like production

**The point:** ship it, watch it, break it on purpose and recover.

```
 new checker config ──▶ CI gate: score on locked test frames ──worse──▶ BLOCKED
                                   │ as good or better
                                   ▼
                     MLflow: "champion" label moves to the new version
                                   ▼
                     Ray Serve loads it ──▶ Prometheus ──▶ Grafana dashboard
                                   ▲                              │ alarm
                                   └──── make rollback ◀──────────┘  (label moves back)
```

**Ideas**
- **Serving:** Ray Serve runs the checker as a service, and Kubernetes restarts it if it dies. You're shipping a *config* (model, prompt, threshold), not a trained model.
- **MLflow:** a logbook of every config and its scores. The **champion** label marks the live one.
- **Release gate:** CI refuses to promote a config that scores worse than the champion.
- **Observability:** metrics are numbers over time; logs are events. The four numbers to watch are latency, errors, cost, and the share of frames flagged.
- **Rollback first, debug second.** Restore service, then investigate.
- **Postmortem:** what happened, how you noticed, how you fixed it, and what stops it happening again. It's about the system, not about blaming anyone.

**Who builds what:** **CL-10** (ops design and runbook) → **CX-11** (Ray Serve + Kubernetes), **CX-12** (MLflow, gate, rollback), **CX-13** (metrics, dashboards, alerts).

**Your job (YOU-10):** ship a bad config on purpose, for example a prompt that says "always answer clean". Watch the gate or the dashboard catch it, roll back with one command, and write a one-paragraph postmortem in `docs/postmortems/`.

**Done when:** the drill is done and the postmortem is written.

**Check yourself**
1. The gate *passed* a bad config, because the test set didn't cover that failure. What catches it next?
2. Why roll back before debugging?

<details><summary>Answers</summary>

1. The live dashboards: the flagged share jumps or drops sharply and an alert fires.
2. Users get a working system back in seconds, and you can debug calmly without pressure.
</details>

---

# Glossary

| Word | Plain meaning |
|---|---|
| Lean 4 | A programming language for proofs; its checker accepts only valid steps |
| Mathlib | Lean's big shared library of already-proved math. Topics it lacks are very hard to work on in Lean |
| Autoformalization | An LLM translating English math into Lean |
| `sorry` | Lean's "skip this" placeholder. A proof containing it proves nothing |
| Axiom | An assumption accepted without proof |
| Statement check | Making sure the Lean statement says what Andy's English lemma says |
| Lemma DAG | A proof as a graph of lemmas, arrows one way, no loops |
| Topological order | An order that proves each lemma after the ones it uses |
| Content hash | A fingerprint of some text: same text, same fingerprint |
| Contract | A written agreement on the inputs and outputs between two parts |
| Adapter | Code that makes a new part look like the old part to the rest of the system |
| Feature flag | A setting that turns new behavior on or off without changing code |
| Fixture | Saved real data used in tests |
| Cassette | A recording of an API call that tests replay for free |
| Postgres | The database |
| Migration | A versioned, reversible change to the database layout |
| Idempotent | Doing it twice equals doing it once |
| FastAPI | The Python web framework for the APIs |
| Redis queue | A waiting line for slow jobs |
| Worker | A background program that takes jobs off the queue |
| Lease / heartbeat | A time-limited claim on a job, kept alive by regular renewals |
| Sandbox | A sealed box for running untrusted code |
| Manim | The Python animation library 3Blue1Brown made for math videos |
| CI | Tests that run automatically on every push |
| Branch protection | A GitHub rule: no merging unless the checks pass |
| Playwright | A tool that drives a real browser in tests |
| Precision / recall | "When it flags, is it right?" / "Does it catch them all?" |
| Ray Serve | A way to run a model or AI step as a scalable service |
| Kubernetes | Runs containers and restarts them when they die |
| MLflow | A logbook and registry for model or config versions and their scores |
| Release gate | An automatic check that blocks a worse version from shipping |
| Prometheus / Grafana | Collects live numbers / draws them as dashboards |
| Rollback | Going back to the last good version in one step |
| Postmortem | A short write-up of an incident and how to prevent it |

---

# Open decisions (fill these in)

- **Monthly API spending cap:** ______
- **Path to your Ray Serve + Kubernetes project** (reused in Phase 8): ______
- **Fork name:** `proof-atlas` (or ______)
- **Git identity set for this repo (YOU-01 step 3):** yes / no

# Not in this project

- Training your own model
- Research-level problems that Mathlib can't express (such as Andy's control-theory example)
- Replacing Andy's LLM score for how *interesting* a new problem is (Lean can't judge that)
- Users, logins, public hosting
