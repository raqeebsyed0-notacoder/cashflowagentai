"""Lane A fixes part 1: sandbox memory scope, figure-only answers, copied skills.

- C3: memory lives inside the sandbox home; the tenant is fixed at build time
  and another tenant is refused.
- H4/L2: the answer is composed from verified figures only, never from a
  specialist summary, and the lead_text hook is gone.
- O4: build_team patches the copied skills and leaves skills/cfo untouched.
- Regression guard: the C1/C2 properties from the previous cards still hold.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = Path(os.environ.get("QF_TEMPLATE_DIR", REPO / "qa-sandbox-template"))
sys.path.insert(0, str(TEMPLATE))
sys.path.insert(0, str(TEMPLATE / "tools"))

import chain  # noqa: E402
from build_team import build  # noqa: E402
from team_spec import AGENTS, SPECIALIST_TOOLS  # noqa: E402

def _plugin_parent() -> Path:
    for candidate in (REPO.parents[i] for i in range(1, 8)):
        plugins = candidate / ".hermes" / "plugins"
        if (plugins / "advanced-delegation").is_dir():
            return plugins
    raise RuntimeError("advanced-delegation plugin not found")


PLUGIN_PARENT = _plugin_parent()
BASE_URL = "http://127.0.0.1:1/v1"
SKILLS = REPO / "skills" / "cfo"
FORBIDDEN_TOOLS = ("terminal", "web", "browser", "code", "execute_code")


def build_home(home: Path, tenant: str) -> dict:
    return build(home, BASE_URL, "fake-", SKILLS, PLUGIN_PARENT, tenant_id=tenant)


def allowed_block(skill_text: str) -> str:
    start = skill_text.index("## Allowed tools")
    end = skill_text.index("## Permission boundary", start)
    return skill_text[start:end]


def _agents(summary: str, figures) -> dict:
    def make(name: str):
        fig = figures(name) if callable(figures) else figures

        def run(question: str):
            return chain.Work(name, summary, fig)

        return run

    return {name: make(name) for name in chain.SPECIALISTS}


@pytest.fixture()
def built(tmp_path):
    homes = {}
    for name, tenant in (("home-a", "tenant-a"), ("home-b", "tenant-b")):
        home = tmp_path / name
        build_home(home, tenant)
        homes[name] = (home, tenant)
    return homes


def test_memory_is_scoped_to_the_sandbox_home(tmp_path, monkeypatch):
    home_a = tmp_path / "home-a"
    home_b = tmp_path / "home-b"
    build_home(home_a, "tenant-a")
    build_home(home_b, "tenant-b")

    monkeypatch.setenv("QAFLOOR_SANDBOX_HOME", str(home_a))
    monkeypatch.setenv("QAFLOOR_TENANT_ID", "tenant-a")
    assert chain.memory_dir() == (home_a / "memory").resolve()
    chain.remember("tenant-a", "note from home A")
    assert "note from home A" in chain.memory_for()["notes"]
    assert (home_a / "memory" / "tenant-a.json").is_file()

    monkeypatch.setenv("QAFLOOR_SANDBOX_HOME", str(home_b))
    monkeypatch.setenv("QAFLOOR_TENANT_ID", "tenant-b")
    assert chain.memory_dir() == (home_b / "memory").resolve()
    assert "note from home A" not in chain.memory_for()["notes"]
    assert not (home_b / "memory" / "tenant-a.json").exists()

    with pytest.raises(PermissionError):
        chain.memory_for("tenant-a")
    with pytest.raises(PermissionError):
        chain.remember("tenant-a", "poison for A")


def test_memory_refuses_to_use_a_shared_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("QAFLOOR_SANDBOX_HOME", raising=False)
    monkeypatch.delenv("HERMES_HOME", raising=False)
    with pytest.raises(RuntimeError):
        chain.memory_dir()


def test_tenant_id_is_fixed_at_build_time(built):
    home, tenant = built["home-a"]
    manifest = json.loads((home / "team-manifest.json").read_text(encoding="utf-8"))
    assert manifest["tenant_id"] == tenant
    assert manifest["patched_skills"] == manifest["skills"]
    for name in ("lead", "cash", "invoices", "forecast", "controller"):
        cfg = json.loads((home / "profiles" / name / "config.yaml").read_text(encoding="utf-8"))
        assert cfg["agent"]["tenant_id"] == tenant
        assert cfg["agent"]["sandbox_home"] == str(home.resolve())
    env = (home / "sandbox.env").read_text(encoding="utf-8")
    assert f"QAFLOOR_TENANT_ID={tenant}" in env
    assert f"QAFLOOR_SANDBOX_HOME={home.resolve()}" in env


def test_build_patches_copies_and_leaves_the_source_tree_clean(tmp_path):
    def tree_state() -> str:
        done = subprocess.run(
            ["git", "status", "--porcelain", "--", "skills/cfo"],
            cwd=REPO, check=False, capture_output=True, text=True,
        )
        return done.stdout

    before = tree_state()
    assert before == "", f"the source skills tree must start clean: {before!r}"

    home = tmp_path / "home-o4"
    build_home(home, "tenant-o4")

    after = tree_state()
    assert after == "", f"the build changed the source skills/cfo tree: {after!r}"

    lead = (home / "skills" / "cfo" / "cfo-lead" / "SKILL.md").read_text(encoding="utf-8")
    cash = (home / "skills" / "cfo" / "cfo-cash-flow-analyst" / "SKILL.md").read_text(encoding="utf-8")
    assert "In a customer sandbox the tools are Qafloor's own" in lead
    assert "delegate_task" in allowed_block(lead)
    for tool in FORBIDDEN_TOOLS:
        assert f"- `{tool}`" not in allowed_block(lead)
    assert "In a customer sandbox the tools are Qafloor's own" in cash
    assert "delegate_task" not in allowed_block(cash)
    for tool in FORBIDDEN_TOOLS:
        assert f"- `{tool}`" not in allowed_block(cash)

    profile_lead = (home / "profiles" / "lead" / "skills" / "cfo-lead" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert profile_lead == lead

    source_lead = (SKILLS / "cfo-lead" / "SKILL.md").read_text(encoding="utf-8")
    assert "delegate_task" in allowed_block(source_lead)


def test_answer_uses_the_figures_not_the_specialist_summary():
    agents = _agents(
        "Cash closes at AED 100,000.",
        lambda name: {"closing_fils": 5_000_000} if name == "cash"
        else {"receivables_fils": 2_000_000},
    )
    answer = chain.run("what is closing cash?", agents, lambda work: dict(work.figures))
    assert answer.status == "delivered"
    assert "AED 50,000" in answer.text
    assert "AED 100,000" not in answer.text


def test_small_question_answer_uses_the_figures_not_the_summary():
    agents = _agents("AED 100,000", {"closing_fils": 5_000_000})
    answer = chain.small_question_answer("q", agents, lambda work: dict(work.figures))
    assert answer.status == "delivered"
    assert "AED 50,000" in answer.text
    assert "AED 100,000" not in answer.text


def test_the_lead_text_hook_is_gone():
    agents = _agents("ignored", {"closing_fils": 5_000_000})
    with pytest.raises(TypeError):
        chain.run("q", agents, lambda work: dict(work.figures),
                  lead_text=lambda question, work: "AED 100,000")
    with pytest.raises(TypeError):
        chain.small_question_answer("q", agents, lambda work: dict(work.figures),
                                   lead_text=lambda question, work: "AED 100,000")


def test_specialists_cannot_delegate_and_share_one_agents_md(built):
    home, _ = built["home-a"]
    assert (home / "AGENTS.md").is_file()
    for name in ("cash", "invoices", "forecast", "controller"):
        cfg = json.loads((home / "profiles" / name / "config.yaml").read_text(encoding="utf-8"))
        assert cfg["agent"]["tools"] == list(SPECIALIST_TOOLS)
        assert "delegate_task" not in cfg["agent"]["tools"]
        assert "delegation" in cfg["agent"]["disabled_toolsets"]
    lead_cfg = json.loads((home / "profiles" / "lead" / "config.yaml").read_text(encoding="utf-8"))
    assert lead_cfg["delegation"]["backend"] == "profile_routes"
    assert set(AGENTS) == {"cash", "invoices", "forecast", "controller"}