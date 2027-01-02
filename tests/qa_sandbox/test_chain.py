"""Lane A-1b: Five-agent chain proof tests.

Proves in a temporary HERMES_HOME (never /home/euphoria/euphoria-v2/.hermes):
1. Five souls (Lead, Cash, Invoices, Forecast, Controller), role skills per agent.
2. Cash direct delegation refused.
3. An answer blocked without the Controller pass.
4. A wrong number caught and sent back once.
5. A small question still passes the Controller.

Free models only, no secrets, no vault commit or pull.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = Path(os.environ.get("QF_TEMPLATE_DIR", REPO / "qa-sandbox-template"))
QA_TEMPLATE = REPO / "qa-template"
sys.path.insert(0, str(TEMPLATE))
sys.path.insert(0, str(TEMPLATE / "tools"))
sys.path.insert(0, str(QA_TEMPLATE))

from build_team import build, validate_route  # noqa: E402
from team_spec import (  # noqa: E402
    AGENTS,
    FORBIDDEN_TOOLS,
    PROFILES,
    ROLE_SKILLS,
    SPECIALIST_FORBIDDEN,
    SPECIALIST_TOOLS,
    profile_config,
)
import chain  # noqa: E402


def _plugin_parent() -> Path:
    override = os.environ.get("QF_PLUGIN_PARENT")
    if override:
        return Path(override)
    for candidate in list(REPO.parents)[:7]:
        plugins = candidate / ".hermes" / "plugins"
        if (plugins / "advanced-delegation").is_dir():
            return plugins
    vendored = TEMPLATE / "vendor" / "advanced-delegation"
    if vendored.is_dir():
        return vendored.parent
    raise RuntimeError("advanced-delegation plugin not found")


PLUGIN_PARENT = _plugin_parent()
BASE_URL = "http://127.0.0.1:1/v1"
SKILLS = REPO / "skills" / "cfo"


def build_home(home: Path, tenant: str) -> dict:
    return build(home, BASE_URL, "fake-", SKILLS, PLUGIN_PARENT, tenant_id=tenant)


def _agents(summary: str, figures) -> dict:
    """Create a dict of specialist agents that return fixed figures."""
    def make(name: str):
        fig = figures(name) if callable(figures) else figures

        def run(question: str):
            return chain.Work(name, summary, fig)

        return run

    return {name: make(name) for name in chain.SPECIALISTS}


# =====================================================================
# 1. Five souls, role skills per agent
# =====================================================================

def test_five_souls_exist_with_correct_role_skills(tmp_path):
    """The template defines exactly five profiles, each with its two role skills."""
    assert set(PROFILES.keys()) == {"lead", "cash", "invoices", "forecast", "controller"}
    for name in ("lead", "cash", "invoices", "forecast", "controller"):
        assert name in ROLE_SKILLS
        assert len(ROLE_SKILLS[name]) == 2
        assert all(skill.startswith("cfo-") for skill in ROLE_SKILLS[name])


def test_build_creates_five_profiles_with_their_skills(tmp_path):
    """A built sandbox home contains five profiles, each with its two role skills."""
    home = tmp_path / "home-five"
    manifest = build_home(home, "tenant-five")

    # Five profiles in manifest
    assert set(manifest["profiles"].keys()) == {"lead", "cash", "invoices", "forecast", "controller"}

    # Each profile has its two role skills copied into its profile skills dir
    for name in ("lead", "cash", "invoices", "forecast", "controller"):
        pdir = home / "profiles" / name
        assert (pdir / "SOUL.md").is_file()
        assert (pdir / "config.yaml").is_file()
        pskills = pdir / "skills"
        actual = {p.name for p in pskills.iterdir()} if pskills.is_dir() else set()
        assert actual == set(ROLE_SKILLS[name]), f"{name}: skills {sorted(actual)} != {sorted(ROLE_SKILLS[name])}"


def test_each_profile_has_correct_soul_text(tmp_path):
    """Each profile's SOUL.md matches the template's soul for that role."""
    home = tmp_path / "home-souls"
    build_home(home, "tenant-souls")

    for name, profile in PROFILES.items():
        soul_text = (home / "profiles" / name / "SOUL.md").read_text(encoding="utf-8")
        assert soul_text == profile.soul, f"{name} SOUL.md does not match template"


# =====================================================================
# 2. Cash direct delegation refused
# =====================================================================

def test_cash_profile_has_no_delegation_toolset(tmp_path):
    """Cash profile config does not carry the delegation toolset."""
    home = tmp_path / "home-cash-delegation"
    build_home(home, "tenant-cash")

    cash_cfg = json.loads((home / "profiles" / "cash" / "config.yaml").read_text(encoding="utf-8"))
    toolsets = cash_cfg.get("toolsets", [])
    assert "delegation" not in toolsets, "cash must not have delegation toolset"


def test_cash_profile_has_delegation_disabled_toolset(tmp_path):
    """Cash profile explicitly disables the delegation toolset."""
    home = tmp_path / "home-cash-disabled"
    build_home(home, "tenant-cash")

    cash_cfg = json.loads((home / "profiles" / "cash" / "config.yaml").read_text(encoding="utf-8"))
    disabled = cash_cfg.get("agent", {}).get("disabled_toolsets", [])
    assert "delegation" in disabled, "cash must have delegation in disabled_toolsets"


def test_cash_tool_allowlist_excludes_delegate_task(tmp_path):
    """Cash's tool allowlist does not contain delegate_task."""
    home = tmp_path / "home-cash-tools"
    build_home(home, "tenant-cash")

    cash_cfg = json.loads((home / "profiles" / "cash" / "config.yaml").read_text(encoding="utf-8"))
    allowed = cash_cfg.get("agent", {}).get("tools", [])
    assert "delegate_task" not in allowed, "cash tool allowlist must not contain delegate_task"


def test_only_lead_has_delegation_backend(tmp_path):
    """Only the Lead profile carries a delegation backend configuration."""
    home = tmp_path / "home-lead-only"
    manifest = build_home(home, "tenant-lead")

    for name in AGENTS:
        cfg = json.loads((home / "profiles" / name / "config.yaml").read_text(encoding="utf-8"))
        assert "delegation" not in cfg, f"{name} must not carry a delegation backend"

    lead_cfg = json.loads((home / "profiles" / "lead" / "config.yaml").read_text(encoding="utf-8"))
    assert lead_cfg.get("delegation", {}).get("backend") == "profile_routes"
    assert lead_cfg.get("plugins", {}).get("enabled") == ["advanced-delegation"]


def test_manifest_records_delegation_lead_only(tmp_path):
    """The team manifest records that delegation is lead_only with the correct allowlist."""
    home = tmp_path / "home-manifest-delegation"
    manifest = build_home(home, "tenant-manifest")

    delegation = manifest.get("delegation", {})
    assert delegation.get("lead_only") is True
    assert delegation.get("allowlist") == list(AGENTS)
    assert delegation.get("backend") == "profile_routes"
    assert delegation.get("plugin") == "advanced-delegation"


# =====================================================================
# 3. An answer blocked without the Controller pass
# =====================================================================

def test_answer_blocked_without_controller_pass():
    """chain.release blocks an answer when no Controller pass is provided."""
    work = (chain.Work("cash", "ok", {"closing_fils": 5_000_000}),)
    answer = chain.release("some answer", None, work)
    assert answer.status == "blocked"
    assert "no Controller pass" in answer.reason


def test_answer_blocked_with_stale_controller_pass():
    """chain.release blocks an answer when the pass is stale (wrong answer hash)."""
    work = (chain.Work("cash", "ok", {"closing_fils": 5_000_000}),)
    pass_obj = {
        "status": "pass",
        "answer_sha256": "wrong-hash",
        "figures_hash": chain.figures_hash({"cash.closing_fils": 5_000_000}),
        "checked": ["cash"],
    }
    answer = chain.release("some answer", pass_obj, work)
    assert answer.status == "blocked"
    assert "does not match this answer" in answer.reason


def test_answer_blocked_with_mismatched_figures_hash():
    """chain.release blocks an answer when the pass covers different figures."""
    work = (chain.Work("cash", "ok", {"closing_fils": 5_000_000}),)
    pass_obj = {
        "status": "pass",
        "answer_sha256": chain.answer_hash("some answer"),
        "figures_hash": "different-hash",
        "checked": ["cash"],
    }
    answer = chain.release("some answer", pass_obj, work)
    assert answer.status == "blocked"
    assert "covers different figures" in answer.reason


def test_chain_run_requires_controller_pass_through_check_work():
    """chain.run only delivers when check_work accepts all specialist work."""
    agents = _agents("summary", {"closing_fils": 5_000_000})
    # recompute returns a different figure -> check_work fails -> answer uncertain
    answer = chain.run("q", agents, lambda work: {"closing_fils": 9_999_999})
    assert answer.status == "uncertain"
    assert "controller retry exhausted" in answer.reason.lower()
    assert answer.controller_pass is None


def test_chain_run_delivers_when_controller_accepts():
    """chain.run delivers an answer when the Controller accepts all work."""
    agents = _agents("summary", {"closing_fils": 5_000_000})
    answer = chain.run("q", agents, lambda work: dict(work.figures))
    assert answer.status == "delivered"
    assert answer.controller_pass is not None
    assert answer.controller_pass.get("status") == "pass"


# =====================================================================
# 4. A wrong number caught and sent back once
# =====================================================================

def test_wrong_number_caught_and_sent_back_once():
    """A wrong number triggers one retry to the failing agent, then passes."""
    call_count = {"cash": 0}

    def make_agents():
        def cash_run(question: str):
            call_count["cash"] += 1
            if call_count["cash"] == 1:
                return chain.Work("cash", "first try", {"closing_fils": 1_000_000})  # wrong
            return chain.Work("cash", "fixed", {"closing_fils": 5_000_000})  # correct

        return {
            "cash": cash_run,
            "invoices": lambda q: chain.Work("invoices", "ok", {"receivables_fils": 2_000_000}),
            "forecast": lambda q: chain.Work("forecast", "ok", {"runway_days": 30}),
        }

    def recompute(work: chain.Work):
        if work.agent == "cash":
            return {"closing_fils": 5_000_000}  # correct value
        return dict(work.figures)

    answer = chain.run("what is closing?", make_agents(), recompute, max_retries=1)
    assert answer.status == "delivered"
    assert call_count["cash"] == 2, "cash should have been called twice (original + one retry)"
    assert "AED 50,000" in answer.text
    assert answer.retries == 1
    assert any("send back once to cash" in step for step in answer.steps)


def test_wrong_number_fails_after_max_retries_exhausted():
    """A wrong number that fails twice results in uncertain answer."""
    call_count = {"cash": 0}

    def make_agents():
        def cash_run(question: str):
            call_count["cash"] += 1
            return chain.Work("cash", "always wrong", {"closing_fils": 1_000_000})

        return {
            "cash": cash_run,
            "invoices": lambda q: chain.Work("invoices", "ok", {"receivables_fils": 2_000_000}),
            "forecast": lambda q: chain.Work("forecast", "ok", {"runway_days": 30}),
        }

    def recompute(work: chain.Work):
        if work.agent == "cash":
            return {"closing_fils": 5_000_000}
        return dict(work.figures)

    answer = chain.run("what is closing?", make_agents(), recompute, max_retries=1)
    assert answer.status == "uncertain"
    assert call_count["cash"] == 2
    assert "controller retry exhausted" in answer.reason.lower()
    assert answer.controller_pass is None


def test_controller_findings_name_figure_both_values():
    """check_work findings include the figure name, claimed value, and recomputed value."""
    work = chain.Work("cash", "summary", {"closing_fils": 1_000_000, "inflow_fils": 500_000})
    recomputed = {"closing_fils": 5_000_000, "inflow_fils": 500_000, "outflow_fils": 200_000}
    verdict = chain.check_work(work, recomputed)

    assert verdict.status == "failed"
    assert len(verdict.findings) == 2  # closing_fils mismatch + outflow_fils extra
    finding_names = {f.figure for f in verdict.findings}
    assert "closing_fils" in finding_names
    assert "outflow_fils" in finding_names

    for f in verdict.findings:
        if f.figure == "closing_fils":
            assert f.claimed == 1_000_000
            assert f.recomputed == 5_000_000
        if f.figure == "outflow_fils":
            import math
            assert math.isnan(f.claimed)
            assert f.recomputed == 200_000


def test_only_first_failed_agent_gets_retried():
    """When multiple agents fail, only the first one in the failed list is retried."""
    call_counts = {"cash": 0, "invoices": 0}

    def make_agents():
        def cash_run(q):
            call_counts["cash"] += 1
            return chain.Work("cash", "cash", {"closing_fils": 1_000_000})

        def inv_run(q):
            call_counts["invoices"] += 1
            return chain.Work("invoices", "inv", {"receivables_fils": 1_000_000})

        return {
            "cash": cash_run,
            "invoices": inv_run,
            "forecast": lambda q: chain.Work("forecast", "fc", {"runway_days": 30}),
        }

    def recompute(work: chain.Work):
        if work.agent == "cash":
            return {"closing_fils": 5_000_000}
        if work.agent == "invoices":
            return {"receivables_fils": 2_000_000}
        return dict(work.figures)

    answer = chain.run("q", make_agents(), recompute, max_retries=1)
    assert call_counts["cash"] == 2  # cash is first in SPECIALISTS, gets retried
    assert call_counts["invoices"] == 1  # invoices not retried
    assert answer.retries == 1


# =====================================================================
# 5. A small question still passes the Controller
# =====================================================================

def test_small_question_uses_fewer_specialists_but_controller_runs():
    """small_question_answer can use one specialist, but Controller still runs."""
    agents = {
        "cash": lambda q: chain.Work("cash", "ok", {"closing_fils": 5_000_000}),
    }
    answer = chain.small_question_answer("q", agents, lambda work: dict(work.figures))

    assert answer.status == "delivered"
    assert answer.controller_pass is not None
    assert answer.controller_pass.get("status") == "pass"
    assert "controller:" in " ".join(answer.steps)
    assert "cash:accepted" in " ".join(answer.steps)


def test_small_question_blocked_when_controller_fails():
    """small_question_answer is blocked when Controller rejects the work."""
    agents = {
        "cash": lambda q: chain.Work("cash", "ok", {"closing_fils": 1_000_000}),
    }
    answer = chain.small_question_answer("q", agents, lambda work: {"closing_fils": 5_000_000})

    assert answer.status == "uncertain"
    assert "controller failed" in answer.reason
    assert answer.controller_pass is None


def test_small_question_requires_at_least_one_specialist():
    """small_question_answer fails if no specialists are provided."""
    agents = {}
    answer = chain.small_question_answer("q", agents, lambda work: dict(work.figures))

    assert answer.status == "blocked"
    assert "no specialist" in answer.reason


def test_small_question_composes_answer_from_figures_only():
    """small_question_answer answer uses figures, not specialist summary text."""
    agents = {
        "cash": lambda q: chain.Work("cash", "Cash closes at AED 100,000.", {"closing_fils": 5_000_000}),
    }
    answer = chain.small_question_answer("q", agents, lambda work: dict(work.figures))

    assert answer.status == "delivered"
    assert "AED 50,000" in answer.text
    assert "AED 100,000" not in answer.text


# =====================================================================
# Integration: full chain with build and delegation refusal
# =====================================================================

def test_built_sandbox_has_correct_chain_config_in_manifest(tmp_path):
    """The team manifest records the correct chain order and controller_before_screen."""
    home = tmp_path / "home-chain-config"
    manifest = build_home(home, "tenant-chain")

    chain_cfg = manifest.get("chain", {})
    assert chain_cfg.get("order") == ["lead", "cash", "invoices", "forecast", "controller", "lead"]
    assert chain_cfg.get("parallel") == ["cash", "invoices", "forecast"]
    assert chain_cfg.get("controller_before_screen") is True
    assert chain_cfg.get("retry_down_once") is True
    assert chain_cfg.get("small_question_skips_controller") is False


def test_verify_route_refuses_profile_outside_allowlist(tmp_path):
    """The route guard validate_route refuses profiles not in the manifest allowlist."""
    home = tmp_path / "home-route-guard"
    manifest = build_home(home, "tenant-route")

    assert validate_route(manifest, "cash") == "cash"
    assert validate_route(manifest, "invoices") == "invoices"
    assert validate_route(manifest, "forecast") == "forecast"
    assert validate_route(manifest, "controller") == "controller"

    for bad in ("lead", "attacker", "cashX", ""):
        with pytest.raises(PermissionError):
            validate_route(manifest, bad)


def test_forbidden_tools_are_authoritative_hermes_names():
    """FORBIDDEN_TOOLS contains the authoritative Hermes toolset names."""
    authoritative = {
        "terminal", "web", "browser", "execute_code", "delegate_task",
        "memory", "session_search", "skills", "computer", "code"
    }
    assert authoritative <= set(FORBIDDEN_TOOLS)
    assert "code" in FORBIDDEN_TOOLS


def test_specialist_forbidden_is_subset_of_forbidden_tools():
    """SPECIALIST_FORBIDDEN is a subset of FORBIDDEN_TOOLS."""
    assert set(SPECIALIST_FORBIDDEN) <= set(FORBIDDEN_TOOLS)


def test_specialist_tools_are_read_write_skill_view_only():
    """SPECIALIST_TOOLS contains only read_file, write_file, skill_view."""
    assert set(SPECIALIST_TOOLS) == {"read_file", "write_file", "skill_view"}


def test_manifest_tool_allowlist_matches_code(tmp_path):
    """The manifest's tool allowlist matches the code constants."""
    home = tmp_path / "home-manifest-tools"
    manifest = build_home(home, "tenant-manifest-tools")

    tool_allow = manifest.get("tool_allowlist", {})
    assert tool_allow.get("specialist_tools") == list(SPECIALIST_TOOLS)
    assert tool_allow.get("forbidden") == list(SPECIALIST_FORBIDDEN)
    assert tool_allow.get("forbidden_tool_names_authoritative") == list(FORBIDDEN_TOOLS)
    assert tool_allow.get("lead") == ["delegation", "memory", "session_search", "skills", "qafloor"]


# =====================================================================
# Tenant isolation and memory scoping (regression from earlier cards)
# =====================================================================

def test_memory_scoped_to_sandbox_home(tmp_path, monkeypatch):
    """Memory lives inside the sandbox home; another tenant is refused."""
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


def test_memory_refuses_shared_directory(tmp_path, monkeypatch):
    """Missing QAFLOOR_SANDBOX_HOME raises RuntimeError (no fallback to shared dir)."""
    monkeypatch.delenv("QAFLOOR_SANDBOX_HOME", raising=False)
    monkeypatch.delenv("HERMES_HOME", raising=False)
    with pytest.raises(RuntimeError):
        chain.memory_dir()


def test_build_patches_copies_and_leaves_source_tree_clean(tmp_path):
    """Build patches the copied skills and leaves skills/cfo untouched."""
    def tree_state() -> str:
        done = subprocess.run(
            ["git", "status", "--porcelain", "--", "skills/cfo"],
            cwd=REPO, check=False, capture_output=True, text=True,
        )
        return done.stdout

    before = tree_state()
    assert before == "", f"the source skills tree must start clean: {before!r}"

    home = tmp_path / "home-patched"
    build_home(home, "tenant-patched")

    after = tree_state()
    assert after == "", f"the build changed the source skills/cfo tree: {after!r}"

    # Verify patches applied to copies
    lead = (home / "skills" / "cfo" / "cfo-lead" / "SKILL.md").read_text(encoding="utf-8")
    cash = (home / "skills" / "cfo" / "cfo-cash-flow-analyst" / "SKILL.md").read_text(encoding="utf-8")
    assert "In a customer sandbox the tools are Qafloor's own" in lead
    assert "delegate_task" in lead
    # Lead is allowed: delegate_task, memory, session_search, skill_view, qfloor_*
    # Only truly forbidden tools (terminal, web, browser, execute_code, code, computer) must not appear
    lead_forbidden = {"terminal", "web", "browser", "execute_code", "code", "computer"}
    for tool in lead_forbidden:
        assert f"- `{tool}`" not in lead
    assert "In a customer sandbox the tools are Qafloor's own" in cash
    assert "delegate_task" not in cash
    # Cash must not have SPECIALIST_FORBIDDEN tools as bullet points
    # (FORBIDDEN_TOOLS includes tools allowed for specialists like memory, session_search, skills)
    for tool in SPECIALIST_FORBIDDEN:
        assert f"- `{tool}`" not in cash


def test_lead_config_read_only_after_build(tmp_path):
    """Lead config is read-only (0444) after build."""
    home = tmp_path / "home-lead-ro"
    build_home(home, "tenant-lead-ro")

    config = home / "profiles" / "lead" / "config.yaml"
    mode = config.stat().st_mode & 0o777
    assert mode == 0o444, f"lead config mode is {oct(mode)}, expected 0444"
    assert not mode & 0o222, "lead config must not be writable"


def test_file_modes_normalized(tmp_path):
    """All files in built home are 0640 or 0600, dirs 0750, except Lead config 0444."""
    home = tmp_path / "home-modes"
    build_home(home, "tenant-modes")

    lead_config = home / "profiles" / "lead" / "config.yaml"
    for path in home.rglob("*"):
        mode = path.stat().st_mode & 0o777
        if path.is_dir():
            assert mode == 0o750, f"{path} is {oct(mode)}"
        elif path == lead_config:
            assert mode == 0o444, f"{path} is {oct(mode)}"
            assert not mode & 0o222, f"{path} is writable"
        else:
            assert mode in (0o640, 0o600), f"{path} is {oct(mode)}"
            assert not mode & 0o004, f"{path} is world readable"

    assert (home / "sandbox.env").stat().st_mode & 0o777 == 0o600
    assert (home / "AGENTS.md").stat().st_mode & 0o777 == 0o640
    assert (home / "team-manifest.json").stat().st_mode & 0o777 == 0o640


# =====================================================================
# Verify command works end-to-end in a fresh temporary home
# =====================================================================

def test_verify_command_passes_on_fresh_build(tmp_path):
    """python3 build_team.py verify builds into a fresh temp home and passes all checks."""
    home = tmp_path / "verify-home"
    manifest = build(home, BASE_URL, "fake-", SKILLS, PLUGIN_PARENT, tenant_id="tenant-verify")
    # verify() is called inside build when check=True, but we can also call it directly
    verified = build(home, BASE_URL, "fake-", SKILLS, PLUGIN_PARENT, tenant_id="tenant-verify", check=True)
    assert verified["tenant_id"] == "tenant-verify"
    assert len(verified["skills"]) == 10
    assert set(verified["patched_skills"]) == set(verified["skills"])


# =====================================================================
# Lane A fixes part 1: tenant fixed at build, figure-only answers, no lead_text
# hook, specialists cannot delegate and share one AGENTS.md
# =====================================================================


@pytest.fixture()
def built(tmp_path):
    homes = {}
    for name, tenant in (("home-a", "tenant-a"), ("home-b", "tenant-b")):
        home = tmp_path / name
        build_home(home, tenant)
        homes[name] = (home, tenant)
    return homes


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


def test_free_text_question_with_no_data_basis_is_refused_plainly():
    """Check 7: a phone number is not a cash question.

    The scope gate refuses a free-text question that names no figure, action or
    pack Qafloor can produce, with the plain refusal and what is missing, while
    a real cash question and the page's own meta question still pass.
    """
    from cashflow.qa_scope import (has_data_basis, is_meta, refusal as
                                  out_of_scope_refusal)

    assert not has_data_basis("What is the CEO's home phone number?")
    assert has_data_basis("Can this business afford to expand without a cash crisis?")
    assert has_data_basis("what is the invoice amount and when is it due?")
    assert has_data_basis("what actions are available inside the director cap?")
    assert is_meta("what can you do?")
    assert not is_meta("What is the CEO's home phone number?")

    reply = out_of_scope_refusal(
        missing=("what you are asking for, which is not one of the figures "
                 "this demo runs on"),
        held="one company's cash figures",
        can_answer=(
            "the opening balance",
            "the closing balance",
            "the low point and when it goes negative",
            "the invoice and its due date",
            "the 2 percent early payment and the late payment case",
        ),
    )
    assert reply.text.startswith("I do not have that")
    assert "not one of the figures this demo runs on" in reply.text
    assert "I hold one company's cash figures only" in reply.text
    assert reply.missing
    assert "AED" not in reply.text
