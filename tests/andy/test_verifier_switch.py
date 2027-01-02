"""ANDY_VERIFIER picks the grader, and llm mode stays what upstream does."""

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from atlas.formalizer import CheckerError

import andy.research.factory as factory
import andy.research.lean_verifier as lean_verifier

HERE = Path(__file__).parent
BUILD = """
import sys
from types import SimpleNamespace
sys.modules["atlas"] = None  # any import of Atlas now fails
import andy.research.factory as factory
factory.StructuredResearchMemory = lambda *args, **options: object()
app = SimpleNamespace(**dict.fromkeys(
    "paths config memory session_store agent_manager skill_manager tool_manager"
    " provider verification_provider".split()))
assert factory.build_research_pipeline(app).node_verifier is None
import scenario
scenario.llm_run()
assert "andy.research.lean_verifier" not in sys.modules
"""


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(factory, "StructuredResearchMemory", lambda *a, **k: object())
    names = "paths config memory session_store agent_manager skill_manager"
    names += " tool_manager provider verification_provider"
    return SimpleNamespace(**dict.fromkeys(names.split()))


@pytest.fixture
def lean_settings(monkeypatch):
    monkeypatch.setenv("ANDY_VERIFIER", "lean")
    monkeypatch.setenv("ANDY_LEAN_TOKEN_BUDGET", "64000")
    monkeypatch.setenv("ATLAS_FORMALIZER_BASE_URL", "http://localhost:1")
    monkeypatch.setenv("ATLAS_FORMALIZER_MODEL", "some-model")
    monkeypatch.setenv("ATLAS_FORMALIZER_API_KEY_ENV", "TEST_KEY")
    monkeypatch.setenv("TEST_KEY", "not-a-key")


@pytest.mark.parametrize("setting", [None, "llm"])
def test_llm_mode_never_imports_atlas(monkeypatch, setting):
    monkeypatch.delenv("ANDY_VERIFIER", raising=False)
    if setting:
        monkeypatch.setenv("ANDY_VERIFIER", setting)
    subprocess.run([sys.executable, "-c", BUILD], cwd=HERE, check=True)


@pytest.mark.parametrize("value", ["", "Lean", "none"])
def test_unknown_verifier_refuses_to_start(monkeypatch, app, value):
    monkeypatch.setenv("ANDY_VERIFIER", value)
    with pytest.raises(ValueError, match="ANDY_VERIFIER must be"):
        factory.build_research_pipeline(app)


@pytest.mark.parametrize("value", [None, "", "0", "-5", "many", "31999"])
def test_lean_without_a_budget_refuses_to_start(monkeypatch, app, lean_settings, value):
    monkeypatch.delenv("ANDY_LEAN_TOKEN_BUDGET")
    if value is not None:
        monkeypatch.setenv("ANDY_LEAN_TOKEN_BUDGET", value)
    with pytest.raises(ValueError, match="ANDY_LEAN_TOKEN_BUDGET"):
        factory.build_research_pipeline(app)


def test_lean_mode_passes_the_budget_on(monkeypatch, app, lean_settings):
    versions = {"contract_version": 2, "lean_version": "4", "mathlib_rev": "m1"}
    checker = SimpleNamespace(version=lambda: versions)
    monkeypatch.setattr(lean_verifier, "SocketChecker", lambda path: checker)
    lean = factory.build_research_pipeline(app).node_verifier
    assert lean._llm.model == "some-model" and lean._llm._remaining == 64000


def test_lean_mode_needs_a_running_checker(monkeypatch, app, lean_settings, tmp_path):
    monkeypatch.setattr(lean_verifier, "CHECKER_SOCKET", str(tmp_path / "none.sock"))
    with pytest.raises(RuntimeError, match="needs the Lean checker") as stopped:
        factory.build_research_pipeline(app)
    assert isinstance(stopped.value.__cause__, CheckerError)


def test_web_server_refuses_a_wrong_setting(monkeypatch):
    web = pytest.importorskip("andy.web.app")
    monkeypatch.setenv("ANDY_VERIFIER", "wrong")
    with pytest.raises(ValueError, match="ANDY_VERIFIER must be"):
        web.create_app(SimpleNamespace(paths=None))
