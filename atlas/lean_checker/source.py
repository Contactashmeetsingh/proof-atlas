"""Build a fixed theorem and translate Lean diagnostics back to the request."""

import re

BANNED = re.compile(
    r"sorry|admit|native_decide|skipKernelTC|implemented_by|atlas_|#|@\[|0x|0X|"
    r"(?<![A-Za-z_])(?:axiom|unsafe|extern|opaque|theorem|lemma|def|abbrev|example|"
    r"instance|structure|class|inductive|coinductive|mutual|notation3?|infix[lr]?|"
    r"prefix|postfix|syntax|macro|macro_rules|elab|elab_rules|simproc|declare_syntax_cat|"
    r"namespace|section|end|open|export|universe|variable|include|omit|attribute|"
    r"set_option|local|scoped|private|protected|noncomputable|partial|initialize|"
    r"import|deriving|run_tac|run_cmd|run_elab|run_meta|by_elab)(?![A-Za-z0-9_])"
)
ALLOWED = {"propext", "Classical.choice", "Quot.sound"}


def banned_text(query: dict) -> str | None:
    """Inspect caller text before inserting the checker-owned sorry."""
    for item in [query, *query.get("dependencies", [])]:
        for key in ("name", "statement", "proof_body"):
            text = item.get(key, "")
            if match := BANNED.search(text):
                return match.group()
            if key != "proof_body" and (match := re.search(":=|--|/-|-/", text)):
                return match.group()
    return None


class Source:
    """Record the origin of every supplied line as the file is assembled."""

    def __init__(self, query: dict) -> None:
        self.lines = [f"import {m}" for m in query.get("imports", ["Mathlib"])]
        self.origins: dict[int, tuple] = {}
        self.lines += ["set_option autoImplicit false", "def atlas_statement : Prop :="]
        self._block(query, "statement", 4)
        self.lines.append("  )")
        for item in [*query.get("dependencies", []), query]:
            dep = None if item is query else item["name"]
            self.lines.append(f"theorem {item['name']} :")
            self._block(item, "statement", 4, dep)
            self.lines.append("  ) := by")
            if "proof_body" in item:
                self._block(item, "proof_body", 2, dep)
            else:
                self.lines.append("  sorry")
        self.report = None
        if query["mode"] == "proof":
            self.lines.append(
                f"theorem atlas_guard : atlas_statement := {query['name']}"
            )
            self.lines.append("#print axioms atlas_guard")
            self.report = {"line": len(self.lines), "column": 0}
        self.text = "\n".join(self.lines) + "\n"

    def _block(self, item: dict, key: str, indent: int, dep: str | None = None) -> None:
        if key == "statement":
            self.lines.append("  (")
        for index, line in enumerate(item[key].split("\n"), 1):
            self.lines.append(" " * indent + line)
            self.origins[len(self.lines)] = (index, indent, dep, key)

    def message(self, raw: dict) -> dict:
        """Remove generated line and column offsets, keeping checker positions."""
        pos = raw["pos"]
        line, col = pos["line"], pos["column"]
        part, dep = "checker", None
        if line in self.origins:
            line, indent, dep, part = self.origins[line]
            col = max(0, col - indent)
        return dict(
            severity=raw["severity"],
            text=raw["data"][:4000],
            line=line,
            col=col,
            part="dependency" if dep else part,
            dependency=dep,
        )


def _axioms(report: str) -> list[str]:
    if report == "'atlas_guard' does not depend on any axioms":
        return []
    match = re.fullmatch(r"'atlas_guard' depends on axioms:\s*\[(.+)\]", report, re.S)
    if not match:
        raise RuntimeError("Malformed axiom report")
    return [name.strip() for name in match[1].split(",")]


def verdict(source: Source, raw: list[dict], code: int) -> dict:
    """Distinguish compiler failures from diagnostics before judging the proof."""
    raw.sort(key=lambda m: m["severity"] != "error")
    errors = raw and raw[0]["severity"] == "error"
    if code not in (0, 1) or (code and not errors):
        raise RuntimeError(f"Lean exited with code {code}")
    messages = [source.message(m) for m in raw[:50]]
    if errors or not source.report:
        return dict(status="error" if errors else "statement_ok", messages=messages)
    reports = [
        m["data"]
        for m in raw
        if m["pos"] == source.report and m["severity"] == "information"
    ]
    if len(reports) != 1:
        raise RuntimeError("Expected one guard axiom report")
    axioms = _axioms(reports[0])
    for name in axioms:
        if name not in ALLOWED:
            return dict(
                status="rejected",
                messages=messages,
                axioms=axioms,
                rejected_reason="axiom_not_allowed",
                rejected_detail=name,
            )
    return dict(status="proved", messages=messages, axioms=axioms)
