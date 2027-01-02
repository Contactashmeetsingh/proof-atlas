"""Check input policy, generated Lean and diagnostics without a compiler."""

import pytest
from atlas.lean_checker.source import Source, banned_text, verdict

PROOF = dict(mode="proof", name="answer", statement="True", proof_body="trivial")
DEP = dict(name="first", statement="True", proof_body="trivial")


def test_layout() -> None:
    """Keep the original claim ahead of every caller-supplied proof."""
    assert (
        Source(dict(PROOF, dependencies=[DEP])).text
        == """import Mathlib
set_option autoImplicit false
def atlas_statement : Prop :=
  (
    True
  )
theorem first :
  (
    True
  ) := by
  trivial
theorem answer :
  (
    True
  ) := by
  trivial
theorem atlas_guard : atlas_statement := answer
#print axioms atlas_guard
"""
    )
    query = dict(
        mode="statement", name="a", statement="True", imports=["Mathlib.Logic"]
    )
    statement = Source(query).text
    assert statement.startswith("import Mathlib.Logic\n")
    assert statement.endswith("  ) := by\n  sorry\n")


@pytest.mark.parametrize(
    "token",
    [
        "sorry",
        "admit",
        "@[",
        "#",
        "lemma",
        "run_meta",
        "dsimproc",
        "register_try?_tactic",
    ],
)
def test_policy(token: str) -> None:
    """Comments and dependencies have the same restrictions as the main proof."""
    dep = dict(DEP, proof_body=f"-- {token}")
    assert banned_text(dict(PROOF, dependencies=[dep])) == token


@pytest.mark.parametrize(
    ("body", "token"),
    [
        ("1notation", "notation"),
        ("1⁻¹macro_rules", "macro_rules"),
        ("0xfnotation", "0x"),
        ("0XFnotation", "0X"),
        ("h.prefix", "prefix"),
        ("my_atlas_guard", "atlas_"),
    ],
)
def test_hidden_commands(body: str, token: str) -> None:
    """Lean can start a command where a regex word boundary would miss it."""
    dep = dict(DEP, proof_body=body)
    assert banned_text(dict(PROOF, dependencies=[dep])) == token


def test_context() -> None:
    """ASCII identifiers and tactic assignments are allowed."""
    assert banned_text(dict(PROOF, proof_body="have mydef := lemma2")) is None
    assert banned_text(dict(PROOF, statement="True /-")) == "/-"
    assert banned_text(dict(PROOF, name="sorry_suffix")) == "sorry"
    assert banned_text(dict(PROOF, proof_body="exact sorryAx True false")) == "sorry"
    assert banned_text(dict(PROOF, proof_body="register_try_tactic")) is None


def test_sorry_axiom() -> None:
    """Refuse sorryAx even if it only appears in the compiler's report."""
    source = Source(PROOF)
    report = dict(
        pos=source.report,
        severity="information",
        data="'atlas_guard' depends on axioms: [propext, sorryAx]",
    )
    result = verdict(source, [report], 0)
    assert result["status"] == "rejected"
    assert result["rejected_reason"] == "axiom_not_allowed"
    assert result["rejected_detail"] == "sorryAx"


def test_report_position() -> None:
    """Only the guard's own report counts, even beyond the display limit."""
    source = Source(PROOF)
    fake = dict(
        severity="information",
        data="'atlas_guard' does not depend on any axioms",
        pos=dict(line=11, column=2),
    )
    real = dict(
        fake,
        data="'atlas_guard' depends on axioms: [propext, bad]",
        pos=dict(line=13, column=0),
    )
    with pytest.raises(RuntimeError):
        verdict(source, [fake], 0)
    result = verdict(source, [fake] * 51 + [real], 0)
    assert result["status"] == "rejected"
    assert result["rejected_detail"] == "bad"
    error = dict(fake, severity="error", data="x" * 5000)
    result = verdict(source, [fake] * 51 + [error], 1)
    assert len(result["messages"]) == 50
    assert result["messages"][0]["text"] == "x" * 4000
    assert result["status"] == "error"
    with pytest.raises(RuntimeError):
        verdict(source, [error], -9)
