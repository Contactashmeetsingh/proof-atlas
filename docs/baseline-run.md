# The baseline run (YOU-02)

This runs Andy unchanged on x³ − x and saves the result. Later we compare the
Lean version against it, and tests replay it for free.

**It spends real money.** Upstream's own run of this problem took 38 minutes and
about 55 model calls, 27 of them to the grader (`docs/X3_DAG_BENCHMARK.md`). It
recorded no token counts, so there is no reliable cost estimate. Set a spending
limit on both API accounts before you start.

## 1. Set up

Install Andy as shown in the README. Then:

```bash
cp .env.example .env        # fill in DEEPSEEK_API_KEY and ANTHROPIC_API_KEY
set -a; . ./.env; set +a
test -n "$DEEPSEEK_API_KEY" && test -n "$ANTHROPIC_API_KEY" && echo "both keys set"
```

Don't continue without `both keys set`. If the grader's key is missing, Andy
lets the solver grade its own work and says nothing.

```bash
.venv/bin/python -m andy --home ./runtime provider --target main \
  --openai-compatible --base-url https://api.deepseek.com \
  --model deepseek-v4-pro --api-key-env DEEPSEEK_API_KEY \
  --structured-output-format json_object --max-context-tokens 1000000

.venv/bin/python -m andy --home ./runtime provider --target verification \
  --dedicated --openai-compatible --base-url https://api.anthropic.com/v1 \
  --model claude-sonnet-5 --api-key-env ANTHROPIC_API_KEY \
  --clear-temperature --structured-output-format prompt
```

The grader is the same model upstream uses, reached directly instead of through
a relay, so the baseline stays close to the original.

## 2. Run it

```bash
.venv/bin/python -m andy --home ./runtime solve \
  --project x3-baseline \
  --problem "Find all real zeros of f(x) = x^3 - x and determine the intervals on which f is increasing or decreasing. Give a rigorous proof." \
  --instructions "Do not use Tavily or any external search." \
  --question-direction "Ask one question about the zeros, sign or monotonicity of an explicit real cubic polynomial with at most one real parameter. Every lemma must be an equation, an inequality, or a monotonicity claim on an explicit interval. Avoid limits, asymptotics, bifurcation language and numerical approximation. Use only standard single-variable real analysis." \
  --target-question-difficulty simple \
  --max-simplifications 1
```

The question direction matters because the lemma graph is built for the new
question Andy invents, not for x³ − x. These limits keep it to statements Lean's
library can express.

If the grader fails in the first few minutes, stop with Ctrl-C and check the
settings. The direct connection has been tested only against a local mock.

## 3. Check it

`andy solve` can exit normally after a failed run, so read the record:

```bash
RECORD=$(ls -t runtime/projects/x3-baseline/research_runs/*.json | head -1)
python3 - "$RECORD" <<'PY'
import json, sys
text = open(sys.argv[1], encoding="utf-8").read()
run = json.loads(text)
print("status:", run["status"])
print("original answer passed:", run["initial"]["verification"].get("passed"))
print("solver graded itself:", "verification_handoffs" in text)
for plan in run["proof_plans"]:
    print("plan:", plan["status"])
    for node in plan["nodes"]:
        print("  ", node["node_id"], node["status"], "frozen" if node["is_frozen"] else "")
PY
```

You want `completed`, `True`, `False`, a plan that is `verified`, and at least
two frozen nodes. Other results are still worth keeping; tell Claude what you got.

## 4. Save it

Copy only the run record. Never copy `runtime/config/`, which can hold keys.

```bash
mkdir -p fixtures/andy-runs/x3-baseline
sed "s#$PWD#.#g" "$RECORD" > fixtures/andy-runs/x3-baseline/run.json
grep -nEo 'sk-[A-Za-z0-9_-]{12,}|/Users/[^"/]+|/home/[^"/]+' \
  fixtures/andy-runs/x3-baseline/run.json || echo "no keys or home paths found"
```

The record contains your prompts and may contain model reasoning, and the repo is
public. Skim it before you commit it.
