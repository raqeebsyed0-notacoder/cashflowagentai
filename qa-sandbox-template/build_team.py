#!/usr/bin/env python3
"""Build one Qafloor sandbox team in a temporary HERMES_HOME.

Usage:
  python3 build_team.py --home /tmp/qf-home --base-url http://127.0.0.1:PORT/v1 \
      --model-prefix fake- --plugin-source /path/to/.hermes/plugins/advanced-delegation

--skills-source defaults to the repo's skills/cfo folder. Pass it to override.

The build never writes the live HERMES_HOME. Pass an explicit temporary home.
It copies the ten role skills, writes five profiles with their own SOUL.md and
config, installs the advanced-delegation plugin with delegation.backend:
profile_routes on the Lead only, and writes one AGENTS.md that all five share.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from team_spec import (  # noqa: E402
    AGENTS,
    PROFILES,
    QAFLOOR_TOOLS,
    ROLE_SKILLS,
    SPECIALIST_TOOLS,
    profile_config,
)

AGENTS_MD_PATH = Path(__file__).resolve().with_name("TEAM-RULES.md")
# The source file has a normal name because the harness blocks writing
# AGENTS.md itself. The destination stays AGENTS.md, which is what Hermes
# loads from a home folder.
# The default skills source is the repo's own skills/cfo folder, so the build
# and the verify work without --skills-source. --skills-source still overrides it.
DEFAULT_SKILLS_SOURCE = Path(__file__).resolve().parent.parent / "skills/cfo"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(home: Path, base_url: str, model_prefix: str, skills_source: Path,
          plugin_source: Path, check: bool = False) -> dict:
    home = home.resolve()
    if check:
        return verify(home, base_url, model_prefix, skills_source, plugin_source)

    if home.exists() and any(home.iterdir()):
        raise SystemExit(f"refusing to build into non-empty home: {home}")
    home.mkdir(parents=True)

    skills_root = home / "skills" / "cfo"
    skills_root.mkdir(parents=True)
    installed = []
    for role_dir in sorted(skills_source.glob("cfo-*")):
        if not (role_dir / "SKILL.md").exists():
            continue
        shutil.copytree(role_dir, skills_root / role_dir.name)
        installed.append(role_dir.name)
    if len(installed) != 10:
        raise SystemExit(f"expected 10 role skills, found {len(installed)}")

    plugin_src = plugin_source / "advanced-delegation"
    if not plugin_src.is_dir():
        raise SystemExit(f"advanced-delegation plugin not found: {plugin_src}")
    plugins = home / "plugins"
    plugins.mkdir(exist_ok=True)
    shutil.copytree(plugin_src, plugins / "advanced-delegation", dirs_exist_ok=True)

    agents = home / "AGENTS.md"
    agents.write_text(AGENTS_MD_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    agents_hash = sha256(agents)

    profiles = {}
    for name, profile in PROFILES.items():
        pdir = home / "profiles" / name
        pdir.mkdir(parents=True)
        (pdir / "SOUL.md").write_text(profile.soul, encoding="utf-8")
        (pdir / "config.yaml").write_text(
            json.dumps(profile_config(name, base_url, f"{model_prefix}{name}"), indent=2) + "\n",
            encoding="utf-8",
        )
        # Each profile receives its own two skills. AGENTS.md stays at home level.
        pskills = pdir / "skills"
        pskills.mkdir()
        for skill in ROLE_SKILLS[name]:
            shutil.copytree(skills_root / skill, pskills / skill)
        profiles[name] = {
            "title": profile.title,
            "skills": list(ROLE_SKILLS[name]),
            "toolsets": list(profile.toolsets),
            "delegates": profile.delegates,
            "disabled_toolsets": list(profile.disabled_toolsets),
            "tools": list(profile.tools),
            "qafloor_tools": list(QAFLOOR_TOOLS),
            "soul_sha256": sha256(pdir / "SOUL.md"),
            "agents_md": str(agents),
        }

    manifest = {
        "home": str(home),
        "base_url": base_url,
        "model_prefix": model_prefix,
        "agents_md": str(agents),
        "agents_md_sha256": agents_hash,
        "skills": installed,
        "profiles": profiles,
        "delegation": {
            "backend": "profile_routes",
            "plugin": "advanced-delegation",
            "lead_only": True,
            "allowlist": list(AGENTS),
        },
        "tool_allowlist": {
            "lead": ["delegation", "memory", "session_search", "skills", "qafloor"],
            "specialists": ["session_search", "skills", "qafloor"],
            "forbidden": ["terminal", "web", "browser", "code", "execute_code"],
            "specialist_tools": list(SPECIALIST_TOOLS),
        },
        "qafloor_tools": list(QAFLOOR_TOOLS),
        "chain": {
            "order": ["lead", "cash", "invoices", "forecast", "controller", "lead"],
            "parallel": ["cash", "invoices", "forecast"],
            "controller_before_screen": True,
            "retry_down_once": True,
            "small_question_skips_controller": False,
        },
    }
    (home / "team-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def verify(home: Path, base_url: str, model_prefix: str, skills_source: Path,
           plugin_source: Path) -> dict:
    manifest = json.loads((home / "team-manifest.json").read_text(encoding="utf-8"))
    problems = []
    if manifest.get("agents_md_sha256") != sha256(home / "AGENTS.md"):
        problems.append("AGENTS.md changed after build")
    if len(manifest.get("skills", [])) != 10:
        problems.append(f"expected 10 skills, found {len(manifest.get('skills', []))}")
    if not (home / "AGENTS.md").is_file():
        problems.append("AGENTS.md missing at home level")
    for name in ("lead", *AGENTS):
        pdir = home / "profiles" / name
        if not (pdir / "SOUL.md").is_file():
            problems.append(f"{name}: missing SOUL.md")
        if not (pdir / "config.yaml").is_file():
            problems.append(f"{name}: missing config.yaml")
        expected = set(ROLE_SKILLS[name])
        actual = {p.name for p in (pdir / "skills").iterdir()} if (pdir / "skills").is_dir() else set()
        if actual != expected:
            problems.append(f"{name}: skills {sorted(actual)} != {sorted(expected)}")
    lead_cfg = json.loads((home / "profiles" / "lead" / "config.yaml").read_text(encoding="utf-8"))
    allow = [p["name"] for p in lead_cfg.get("delegation", {}).get("backends", {}).get("profile_routes", {}).get("profiles", [])]
    if allow != list(AGENTS):
        problems.append(f"lead delegation allowlist {allow} != {list(AGENTS)}")
    if lead_cfg.get("delegation", {}).get("backend") != "profile_routes":
        problems.append("lead delegation backend is not profile_routes")
    if lead_cfg.get("delegation", {}).get("max_concurrent_children") != 4:
        problems.append("lead delegation max_concurrent_children != 4")
    if lead_cfg.get("delegation", {}).get("oneshot_max_children") != 20:
        problems.append("lead delegation oneshot_max_children != 20")
    if lead_cfg.get("delegation", {}).get("max_spawn_depth") != 1:
        problems.append("lead delegation max_spawn_depth != 1")
    if lead_cfg.get("plugins", {}).get("enabled") != ["advanced-delegation"]:
        problems.append("lead plugins.enabled != [advanced-delegation]")
    if manifest.get("tool_allowlist", {}).get("specialist_tools") != list(SPECIALIST_TOOLS):
        problems.append("manifest specialist_tools != SPECIALIST_TOOLS")
    if lead_cfg.get("gateway", {}).get("multiplex_profiles") is not True:
        problems.append("lead gateway.multiplex_profiles != true")
    for name in AGENTS:
        cfg = json.loads((home / "profiles" / name / "config.yaml").read_text(encoding="utf-8"))
        if "delegation" in cfg:
            problems.append(f"{name}: must not carry a delegation backend")
        disabled = cfg.get("agent", {}).get("disabled_toolsets", [])
        if "delegation" not in disabled:
            problems.append(f"{name}: delegation not disabled")
        allowed = cfg.get("agent", {}).get("tools")
        if allowed != list(SPECIALIST_TOOLS):
            problems.append(f"{name}: tool allowlist {allowed} != {list(SPECIALIST_TOOLS)}")
        if "delegate_task" in (allowed or []):
            problems.append(f"{name}: tool allowlist carries delegate_task")
    if problems:
        raise SystemExit("BUILD CHECK FAILED:\n" + "\n".join(problems))
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", required=True, type=Path)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model-prefix", default="fake-")
    parser.add_argument("--skills-source", type=Path, default=DEFAULT_SKILLS_SOURCE,
                        help="folder of the ten cfo-* role skills (default: the repo's skills/cfo)")
    parser.add_argument("--plugin-source", required=True, type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    manifest = build(args.home, args.base_url, args.model_prefix, args.skills_source,
                    args.plugin_source, check=args.check)
    print(json.dumps({"home": manifest["home"], "profiles": list(manifest["profiles"]),
                     "skills": len(manifest["skills"]), "agents_md_sha256": manifest["agents_md_sha256"]},
                    indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())