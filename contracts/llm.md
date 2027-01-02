# Contract: calling a language model (version 1)

Every model call in Atlas goes through this interface, in `atlas/common/llm`.
It exists so that tests cost nothing and a live run cannot spend without limit.
CX-03 builds it.

## Interface

```python
@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str

@dataclass(frozen=True)
class Completion:
    text: str                 # the answer only, never the model's reasoning
    finish_reason: Literal["stop", "length", "other"]
    model: str                # as the provider reports it
    input_tokens: int
    cached_input_tokens: int  # part of input_tokens, 0 if not reported
    output_tokens: int        # includes reasoning tokens

class LLM(Protocol):
    model: str                # as configured
    def complete(self, messages: Sequence[Message], *, max_output_tokens: int) -> Completion: ...
```

An empty `text` is a normal result, for example when reasoning used up the limit.
A `null` answer counts as empty.

## Implementations

| Name | Does |
|---|---|
| `ChatCompletionsLLM` | Calls any service with the OpenAI chat completions format. DeepSeek is one. Changing model or company is a settings change, not a code change. |
| `FakeLLM` | Returns scripted completions in order, keeps the messages it received, and fails if it runs out of replies. |
| `CassetteLLM` | Replays recorded calls. Opens no connection. |
| `RecordingLLM` | Wraps another `LLM` and writes a cassette. It is given the key's value, only to make sure it is never written. |

`open_llm(role, *, live=False, output_token_budget=None)` builds a
`ChatCompletionsLLM` from settings. It raises `ValueError` unless `live` is true
and a budget is given. No setting or environment variable can turn `live` on; a
script passes it only when the person typed `--live`. The one exception is Andy's
`lean` mode, described in ADR-002.

## Settings

For each role, such as `FORMALIZER`:

| Variable | Example |
|---|---|
| `ATLAS_FORMALIZER_BASE_URL` | `https://api.deepseek.com` |
| `ATLAS_FORMALIZER_MODEL` | `deepseek-v4-pro` |
| `ATLAS_FORMALIZER_API_KEY_ENV` | `DEEPSEEK_API_KEY`, the name of the variable that holds the key |
| `ATLAS_FORMALIZER_OPTIONS` | `{"reasoning_effort": "high"}`, optional JSON added to the request body |

A missing value is an error that names the variable. There is no fallback to
another model. `OPTIONS` may not set `model`, `messages`, `max_tokens`,
`max_completion_tokens`, `n` or `stream`, because some of them could get around
the budget. The base URL must use `https`, except for `localhost` and `127.0.0.1`,
so that the key is never sent in the clear.

## Errors

All are subclasses of `LLMError`. None may contain the key.

| Error | When | Retried first? |
|---|---|---|
| `LLMUnavailable` | could not connect, 429 or 5xx | yes, twice, after 2 and 8 seconds |
| `LLMUnavailable` | no complete answer within 600 s of sending the request, even if the service keeps sending blank lines to hold the connection open, an answer that can't be parsed or has no token counts, or a finish reason that means the service stopped early, such as DeepSeek's `insufficient_system_resource` or `aborted` | no, because the call may already have been charged |
| `LLMRefused` | any other 4xx, such as a bad key or no credit left | no |
| `BudgetExceeded` | see below | no |
| `CassetteMiss` | no recorded call matches | no |

**Budget.** `output_token_budget` limits one `LLM` object over its whole life.
Before every HTTP request, retries included, raise `BudgetExceeded` and send
nothing if `max_output_tokens` is more than what is left.
A `max_output_tokens` below 1 raises `ValueError`. Afterwards subtract:

- after an answer, the `output_tokens` it used;
- after a failed connection or any 4xx or 5xx, nothing;
- after any other failure, all of `max_output_tokens`.

## Cassettes

A JSON file with a list of `{"request": ..., "response": ...}`. The request holds
the configured `model`, the messages and `max_output_tokens`. The response holds
the `Completion` fields. Recording fails if the key's value appears anywhere in
the text to be written. It also refuses a file that already exists, because a
recording costs money to make again.

Replay matches the whole request. Equal requests are answered in the order they
were recorded, each once.
