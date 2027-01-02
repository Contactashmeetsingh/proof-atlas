"""Record each reply before interpreting it or contacting Lean."""

import json
import re
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path

from jsonschema import Draft202012Validator

from atlas.common.llm import Completion, Message

_SCHEMA = json.loads(
    (Path(__file__).parent / "contracts/lean_check.schema.json").read_text(
        encoding="utf-8"
    )
)
REQUEST = Draft202012Validator(_SCHEMA | {"$ref": "#/$defs/request"})
RESPONSE = Draft202012Validator(_SCHEMA | {"$ref": "#/$defs/response"})
_TEXT = Draft202012Validator(_SCHEMA | {"$ref": "#/$defs/text"})


def _trim_block(block: str) -> str:
    # Scan each blank line once and preserve indentation and internal line endings.
    lines = deque(block.splitlines(keepends=True))
    while lines and not lines[0].strip():
        lines.popleft()
    while lines and not lines[-1].strip():
        lines.pop()
    return "".join(lines).rstrip("\r\n")


@dataclass
class Attempt:
    number: int
    messages: list[Message]
    completion: Completion | None = None
    lean: str | None = None
    outcome: str | None = None
    check: dict | None = None
    feedback: str | None = None

    def to_dict(self) -> dict:
        """Include usage even for an interrupted check."""
        return asdict(self)

    def read(self, reply: Completion) -> None:
        """Keep the original completion even if no Lean can be extracted."""
        self.completion = reply
        if reply.finish_reason != "stop":
            self.feedback = "The model stopped before finishing its answer."
        else:
            blocks = re.findall(
                r"^[ \t]*```lean[ \t]*\r?\n(.*?)^[ \t]*```[ \t]*\r?$",
                reply.text,
                re.M | re.S,
            )
            reason = re.search(r"^CANNOT:(.*)$", reply.text, re.M)
            if not blocks and reason:
                self.outcome, self.feedback = "gave_up", reason[1].strip()
                return
            if len(blocks) != 1:
                self.feedback = "Return exactly one code block marked `lean`."
            else:
                lean = _trim_block(blocks[0])
                if _TEXT.is_valid(lean):
                    self.lean = lean
                    return
                self.feedback = (
                    "The Lean block is too long."
                    if lean.strip()
                    else "The Lean block is empty."
                )
        self.outcome = "bad_reply"

    def judge(self, answer: dict, success: str, timeout: int) -> None:
        """Keep the raw reply even if it cannot supply a verdict."""
        self.check = answer
        RESPONSE.validate(answer)
        status = answer["status"]
        if status in ("error", "timeout", "rejected"):
            self.feedback = _feedback(answer, timeout)
        elif status != success:
            raise RuntimeError(f"Unexpected checker verdict: {status}")
        self.outcome = status


def _feedback(answer: dict, timeout: int) -> str:
    if answer["status"] == "timeout":
        return f"Lean did not finish within {timeout} seconds."
    if answer["status"] == "rejected":
        detail = answer["rejected_detail"]
        return {
            "banned_text": f"The text `{detail}` is not allowed.",
            "axiom_not_allowed": (
                f"The proof depends on the axiom `{detail}`, which is not allowed."
            ),
            "kernel_recheck": f"The kernel refused the compiled proof: {detail[:2000]}",
        }[answer["rejected_reason"]]
    errors = [m for m in answer["messages"] if m["severity"] == "error"]
    for error in errors:
        if error["part"] == "dependency":
            raise RuntimeError(error["text"])
    lines = []
    for m in errors[:5]:
        prefix = (
            "" if m["part"] == "checker" else f"line {m['line']}, column {m['col']}: "
        )
        lines.append(prefix + m["text"][:2000])
    return "\n".join(lines)
