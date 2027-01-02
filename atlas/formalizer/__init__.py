"""Translate a lemma, then prove the caller's fixed Lean statement."""

import re
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path
from typing import Literal

from jsonschema import ValidationError

from atlas.common.llm import LLM, Message

from .attempt import REQUEST, RESPONSE, Attempt
from .checker import Checker, CheckerError, Clock, Wait, retry
from .checker import SocketChecker as SocketChecker

STATEMENT_PROMPT_VERSION = "formalizer/v1-statement"
PROOF_PROMPT_VERSION = "formalizer/v1-proof"
_ROOT = Path(__file__).parent


@dataclass(frozen=True)
class Lemma:
    name: str
    text: str
    assumptions: tuple[str, ...] = ()
    context: str = ""


@dataclass(frozen=True)
class ProvedLemma:
    name: str
    text: str
    statement: str
    proof_body: str


@dataclass
class _Result:
    attempts: list[Attempt]
    versions: dict
    reason: str | None

    def to_dict(self) -> dict:
        """Return the complete run as JSON-compatible values."""
        return asdict(self)


@dataclass
class StatementResult(_Result):
    status: Literal["formalized", "unformalized"]
    statement: str | None


@dataclass
class ProofResult(_Result):
    status: Literal["proved", "failed"]
    proof_body: str | None
    axioms: list[str] | None


class FormalizerStopped(Exception):
    """A tool or prerequisite failed before a verdict was available."""

    def __init__(self, attempts: list[Attempt]) -> None:
        self.attempts = attempts
        super().__init__("Formalization interrupted")


@dataclass
class _Goal:
    lemma: Lemma
    timeout_s: int
    version: str = STATEMENT_PROMPT_VERSION
    statement: str = "True"
    dependencies: Sequence[ProvedLemma] = ()
    informal_proof: str = ""

    def requests(self) -> tuple[dict, dict]:
        """Validate even the fields omitted from the free statement check."""
        name = self.lemma.name
        base = dict(
            mode="statement",
            name=name,
            statement=self.statement,
            timeout_s=self.timeout_s,
        )
        request = base
        if self.version == PROOF_PROMPT_VERSION:
            deps = [
                dict(name=d.name, statement=d.statement, proof_body=d.proof_body)
                for d in self.dependencies
            ]
            # The schema needs a body. Replace it before sending any proof.
            request = dict(base, mode="proof", dependencies=deps, proof_body="trivial")
        if invalid := next(REQUEST.iter_errors(request), None):
            raise ValueError(invalid.message)
        names = [name, *(d.name for d in self.dependencies)]
        if len(set(names)) != len(names):
            raise ValueError("Duplicate theorem name")
        return base, request

    def messages(self, previous: Attempt | None) -> list[Message]:
        """Insert caller text once and keep only the most recent repair."""
        template = (_ROOT.parent / "prompts" / f"{self.version}.md").read_text(
            encoding="utf-8"
        )
        _, system, task, repair = re.split(
            r"^<!-- (?:system|task|retry) -->$", template, flags=re.M
        )
        values = dict(
            lemma=self.lemma.text,
            context=self.lemma.context,
            statement=self.statement,
            assumptions="\n".join(f"- {a}" for a in self.lemma.assumptions),
            informal_proof=self.informal_proof,
            dependencies="\n\n".join(
                f"theorem {d.name} : {d.statement}\n"
                + "\n".join("-- " + line for line in d.text.splitlines())
                for d in self.dependencies
            ),
        )
        values = {k: v if v.strip() else "(none)" for k, v in values.items()}

        def fill(text: str) -> str:
            return re.sub(r"{{(.*?)}}", lambda match: values[match[1]], text.strip())

        messages = [Message("system", fill(system)), Message("user", fill(task))]
        # Catch unknown retry placeholders before paying for the first reply.
        values["feedback"] = previous.feedback if previous else ""
        retry_text = fill(repair)
        if previous and previous.completion:
            messages.append(
                Message("assistant", previous.completion.text or "(no answer)")
            )
            messages.append(Message("user", retry_text))
        return messages


def _run(
    goal: _Goal,
    llm: LLM,
    checker: Checker,
    limit: int,
    tokens: int,
    sleep: Wait,
    clock: Clock,
) -> tuple[list[Attempt], dict]:
    if limit < 1:
        raise ValueError("Expected at least one attempt")
    base, request = goal.requests()
    proving = request["mode"] == "proof"
    key = "proof_body" if proving else "statement"
    success = "proved" if proving else "statement_ok"
    attempts: list[Attempt] = []
    try:
        versions = dict(
            retry(checker.version, sleep, clock),
            model=llm.model,
            prompt_version=goal.version,
        )
        preflight = retry(partial(checker.check, base), sleep, clock)
        RESPONSE.validate(preflight)
        if preflight["status"] != "statement_ok":
            raise RuntimeError(f"Statement preflight failed: {preflight}")
    except (CheckerError, RuntimeError, ValidationError) as error:
        raise FormalizerStopped(attempts) from error

    # Template errors are caller-visible until a model call may have been billed.
    messages = goal.messages(None)
    try:
        for number in range(1, limit + 1):
            if attempts:
                messages = goal.messages(attempts[-1])
            attempt = Attempt(number, messages)
            attempts.append(attempt)
            attempt.read(llm.complete(messages, max_output_tokens=tokens))
            if attempt.outcome == "gave_up":
                break
            if attempt.lean is None:
                continue
            check = partial(checker.check, request | {key: attempt.lean})
            attempt.judge(retry(check, sleep, clock), success, goal.timeout_s)
            if attempt.outcome == success:
                break
    except Exception as error:
        raise FormalizerStopped(attempts) from error
    return attempts, versions


def formalize_statement(
    lemma: Lemma,
    *,
    llm: LLM,
    checker: Checker,
    max_attempts: int = 3,
    max_output_tokens: int = 32000,
    timeout_s: int = 60,
    sleep: Wait = time.sleep,
    clock: Clock = time.monotonic,
) -> StatementResult:
    """Translate the claim and check that Lean accepts it as a proposition."""
    goal = _Goal(lemma, timeout_s)
    attempts, versions = _run(
        goal, llm, checker, max_attempts, max_output_tokens, sleep, clock
    )
    last = attempts[-1]
    if last.outcome == "statement_ok":
        return StatementResult(attempts, versions, None, "formalized", last.lean)
    return StatementResult(attempts, versions, last.feedback, "unformalized", None)


def prove(
    lemma: Lemma,
    statement: str,
    *,
    informal_proof: str,
    dependencies: Sequence[ProvedLemma],
    llm: LLM,
    checker: Checker,
    max_attempts: int = 4,
    max_output_tokens: int = 32000,
    timeout_s: int = 60,
    sleep: Wait = time.sleep,
    clock: Clock = time.monotonic,
) -> ProofResult:
    """Repair only the tactics, keeping the caller's statement fixed."""
    goal = _Goal(
        lemma, timeout_s, PROOF_PROMPT_VERSION, statement, dependencies, informal_proof
    )
    attempts, versions = _run(
        goal, llm, checker, max_attempts, max_output_tokens, sleep, clock
    )
    last = attempts[-1]
    if last.outcome == "proved" and last.check:
        return ProofResult(
            attempts, versions, None, "proved", last.lean, last.check["axioms"]
        )
    return ProofResult(attempts, versions, last.feedback, "failed", None, None)
