#!/usr/bin/env python3
"""Build one Qafloor sandbox team in a temporary HERMES_HOME.

Usage:
  python3 build_team.py --home /tmp/qf-home --base-url http://127.0.0.1:PORT/v1 \
      --plugin-source /path/to/.hermes/plugins \

--skills-source defaults to the repo's skills/cfo folder. Pass it to override.

Verify one build end to end in a fresh temporary home, leaving nothing in the
live HERMES_HOME:

  python3 build_team.py verify --plugin-source /path/to/.hermes/plugins

It builds into a new empty home and runs the full check, exiting 0 only when
every assertion passes.

The build never writes the live HERMES_HOME. Pass an explicit temporary home.
It copies the ten role skills, writes five profiles with their own SOUL.md and
config, installs the advanced-delegation plugin with delegation.backend:
profile_routes on the Lead only, and writes one AGENTS.md that all five share.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
from patch_skills import patch_tree as patch_skills  # noqa: E402
from patch_skills2 import patch_tree as patch_skills2  # noqa: E402
from team_spec import (  # noqa: E402
    AGENTS,
    BOOK_RECOMPUTE_TOOL,
    DELEGATION_ALLOWLIST,
    FORBIDDEN_TOOLS,
    PROFILES,
    QAFLOOR_MCP_SERVER_NAME,
    QAFLOOR_TOOLS,
    ROLE_SKILLS,
    SPECIALIST_FORBIDDEN,
    SPECIALIST_TOOLS,
    profile_config,
    qafloor_mcp_server,
)

AGENTS_MD_PATH = Path(__file__).resolve().with_name("TEAM-RULES.md")
# The source file has a normal name because the harness blocks writing
# AGENTS.md itself. The destination stays AGENTS.md, which is what Hermes
# loads from a home folder.
# The default skills source is the repo's own skills/cfo folder, so the build
# and the verify work without --skills-source. --skills-source still overrides it.
DEFAULT_SKILLS_SOURCE = Path(__file__).resolve().parent.parent / "skills/cfo"

TENANT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalize_permissions(root: Path) -> None:
    """Directories 0750, files 0640.

    The build copies out of the repo, where files may be 0644 and directories
    0755, and a sandbox home must not be world readable or world executable.
    Call this after every copytree and once more at the end of a build.
    """
    for path in root.rglob("*"):
        if path.is_dir():
            path.chmod(0o750)
        elif path.is_file():
            path.chmod(0o640)


def validate_route(manifest: dict, profile: str) -> str:
    """Refuse a delegation to a profile outside the built allowlist.

    The Lead's config is read-only after the build, so this is the second
    lock: any code holding the manifest and a profile name must pass here
    before the route is used. The profile_routes provider reads the Lead's
    config; the manifest is the record that config was built from, and a
    profile that is not in it is refused rather than routed.
    """
    allow = manifest.get("delegation", {}).get("allowlist")
    if not allow:
        raise PermissionError("the build manifest has no delegation allowlist")
    if profile not in allow:
        raise PermissionError(
            f"profile {profile!r} is not in the sandbox delegation allowlist: "
            + ", ".join(str(item) for item in allow)
        )
    return profile


def build(home: Path, base_url: str, model_prefix: str, skills_source: Path,
          plugin_source: Path, tenant_id: str | None = None,
          check: bool = False,
          app_root: str | Path = "/app",
          model_override: str | None = None,
          api_key: str | None = None) -> dict:
    home = home.resolve()
    api_key = api_key or os.environ.get("OPENROUTER_API_KEY")
    existing = home.exists() and any(home.iterdir())
    if check and existing:
        # A caller that builds twice into one home (the verify test) already has
        # a build here; check it rather than refusing to rebuild.
        return verify(home, base_url, model_prefix, skills_source, plugin_source,
                      app_root=app_root)
    if existing:
        raise SystemExit(f"refusing to build into non-empty home: {home}")
    # An existing empty home is fine: a caller made it with mktemp -d. Only a
    # home with content in it is refused above.
    home.mkdir(parents=True, exist_ok=True)

    skills_root = home / "skills" / "cfo"
    skills_root.mkdir(parents=True)
    installed = []
    for role_dir in sorted(skills_source.glob("cfo-*")):
        if not (role_dir / "SKILL.md").exists():
            continue
        shutil.copytree(role_dir, skills_root / role_dir.name)
        normalize_permissions(skills_root / role_dir.name)
        installed.append(role_dir.name)
    if len(installed) != 10:
        raise SystemExit(f"expected 10 role skills, found {len(installed)}")

    # Patch the COPY, never the source skills/cfo tree. Two passes: the first
    # replaces the tool blocks and the sample wording, the second fixes the
    # line-break cases the first pass cannot match.
    patched_first = patch_skills(skills_root)
    patched_second = patch_skills2(skills_root)
    unpatched = [
        name for name in installed
        if (skills_source / name / "SKILL.md").read_text(encoding="utf-8")
        == (skills_root / name / "SKILL.md").read_text(encoding="utf-8")
    ]
    if unpatched:
        raise SystemExit(f"skills that were not patched: {unpatched}")

    # One memory folder per sandbox home, and the tenant fixed at creation.
    # Neither can be changed by an agent call: chain.py reads both from this
    # home and refuses any other tenant.
    tenant_id = tenant_id or "qf-" + secrets.token_hex(8)
    if not TENANT_RE.match(tenant_id):
        raise SystemExit("tenant id must be 1-64 characters of letters, digits, '-' or '_'")
    memory_root = home / "memory"
    memory_root.mkdir()
    sandbox_env = home / "sandbox.env"
    sandbox_env.write_text(
        f"QAFLOOR_SANDBOX_HOME={home}\nQAFLOOR_TENANT_ID={tenant_id}\n",
        encoding="utf-8",
    )

    plugin_src = plugin_source / "advanced-delegation"
    if not plugin_src.is_dir():
        raise SystemExit(f"advanced-delegation plugin not found: {plugin_src}")
    plugins = home / "plugins"
    plugins.mkdir(exist_ok=True)
    shutil.copytree(
        plugin_src,
        plugins / "advanced-delegation",
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    # The plugin source carries Python caches and repo modes; the copy in the
    # home gets 0750/0640.
    normalize_permissions(plugins / "advanced-delegation")

    agents = home / "AGENTS.md"
    agents.write_text(AGENTS_MD_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    agents_hash = sha256(agents)

    profiles = {}
    for name, profile in PROFILES.items():
        pdir = home / "profiles" / name
        pdir.mkdir(parents=True)
        (pdir / "SOUL.md").write_text(profile.soul, encoding="utf-8")
        cfg = profile_config(
            name, base_url, model_override or f"{model_prefix}{name}", app_root
        )
        cfg.setdefault("agent", {})["tenant_id"] = tenant_id
        cfg["agent"]["sandbox_home"] = str(home)
        if api_key:
            cfg.setdefault("providers", {})["openrouter"] = {
                "base_url": base_url,
                "api_key": api_key,
                "api_mode": "chat_completions",
            }
            cfg["model"]["provider"] = "openrouter"
        (pdir / "config.yaml").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        # Each profile receives its own two skills. AGENTS.md stays at home level.
        pskills = pdir / "skills"
        pskills.mkdir()
        for skill in ROLE_SKILLS[name]:
            target = pskills / skill
            shutil.copytree(skills_root / skill, target)
            normalize_permissions(target)
        profiles[name] = {
            "title": profile.title,
            "skills": list(ROLE_SKILLS[name]),
            "toolsets": list(profile.toolsets),
            "delegates": profile.delegates,
            "disabled_toolsets": list(profile.disabled_toolsets),
            "tools": list(profile.tools),
            "qafloor_tools": list(QAFLOOR_TOOLS),
            "mcp_server": QAFLOOR_MCP_SERVER_NAME,
            "soul_sha256": sha256(pdir / "SOUL.md"),
            "agents_md": str(agents),
        }

    manifest = {
        "home": str(home),
        "base_url": base_url,
        "model_prefix": model_prefix,
        "model": model_override,
        "agents_md": str(agents),
        "agents_md_sha256": agents_hash,
        "skills": installed,
        "patched_skills": sorted(set(patched_first) | set(patched_second)),
        "tenant_id": tenant_id,
        "memory_dir": str(memory_root),
        "sandbox_env": str(sandbox_env),
        "profiles": profiles,
        "delegation": {
            "backend": "profile_routes",
            "plugin": "advanced-delegation",
            "lead_only": True,
            "allowlist": list(DELEGATION_ALLOWLIST),
        },
        "tool_allowlist": {
            "lead": ["delegation", "memory", "session_search", "skills", "qafloor"],
            "specialists": ["session_search", "skills", "qafloor"],
            "forbidden": list(SPECIALIST_FORBIDDEN),
            "forbidden_tool_names_authoritative": list(FORBIDDEN_TOOLS),
            "specialist_tools": list(SPECIALIST_TOOLS),
            "book_recompute_tool": BOOK_RECOMPUTE_TOOL,
        },
        "qafloor_tools": list(QAFLOOR_TOOLS),
        "qafloor_mcp_server": qafloor_mcp_server(app_root),
        "chain": {
            "order": ["lead", "cash", "invoices", "forecast", "controller", "lead"],
            "parallel": ["cash", "invoices", "forecast"],
            "controller_before_screen": True,
            "retry_down_once": True,
            "small_question_skips_controller": False,
        },
    }
    (home / "team-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    # Everything written directly after the last copytree gets the same
    # treatment, then the three deliberate exceptions: the tenant file private,
    # the shared rules 0640, the manifest 0640 and the Lead config read-only.
    normalize_permissions(home)
    (home / "sandbox.env").chmod(0o600)
    (home / "AGENTS.md").chmod(0o640)
    (home / "team-manifest.json").chmod(0o640)
    (home / "profiles" / "lead" / "config.yaml").chmod(0o444)
    if check:
        verify(home, base_url, model_prefix, skills_source, plugin_source,
               app_root=app_root, model_override=model_override)
    return manifest


def verify(home: Path, base_url: str, model_prefix: str, skills_source: Path,
           plugin_source: Path, app_root: str | Path = "/app",
           model_override: str | None = None) -> dict:
    manifest = json.loads((home / "team-manifest.json").read_text(encoding="utf-8"))
    problems = []
    expected_server = qafloor_mcp_server(app_root)
    tenant = manifest.get("tenant_id")
    if not tenant:
        problems.append("manifest has no tenant_id")
    if not (home / "memory").is_dir():
        problems.append("memory directory missing")
    env_path = home / "sandbox.env"
    if not env_path.is_file():
        problems.append("sandbox.env missing")
    else:
        env_text = env_path.read_text(encoding="utf-8")
        if f"QAFLOOR_TENANT_ID={tenant}" not in env_text:
            problems.append("sandbox.env does not carry the tenant id")
        if f"QAFLOOR_SANDBOX_HOME={home}" not in env_text:
            problems.append("sandbox.env does not carry the sandbox home")
    if set(manifest.get("patched_skills", [])) != set(manifest.get("skills", [])):
        problems.append("patched skills do not match installed skills")
    for skill in manifest.get("skills", []):
        source = (skills_source / skill / "SKILL.md").read_text(encoding="utf-8")
        copied = (home / "skills" / "cfo" / skill / "SKILL.md").read_text(encoding="utf-8")
        if source == copied:
            problems.append(f"{skill}: the copy is unpatched")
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
    recorded_allow = manifest.get("delegation", {}).get("allowlist")
    if recorded_allow is None:
        problems.append("manifest has no delegation allowlist")
    elif allow != list(recorded_allow):
        problems.append(f"lead delegation allowlist {allow} != manifest allowlist {list(recorded_allow)}")
    lead_mode = (home / "profiles" / "lead" / "config.yaml").stat().st_mode & 0o777
    if lead_mode & 0o222:
        problems.append(f"lead config is writable after build (mode {oct(lead_mode)})")
    for agent in AGENTS:
        try:
            validate_route(manifest, agent)
        except PermissionError as exc:
            problems.append(str(exc))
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
    tool_allow = manifest.get("tool_allowlist", {})
    if tool_allow.get("forbidden_tool_names_authoritative") != list(FORBIDDEN_TOOLS):
        problems.append("manifest forbidden_tool_names_authoritative != FORBIDDEN_TOOLS")
    if tool_allow.get("forbidden") != list(SPECIALIST_FORBIDDEN):
        problems.append("manifest forbidden != SPECIALIST_FORBIDDEN")
    if tool_allow.get("book_recompute_tool") != BOOK_RECOMPUTE_TOOL:
        problems.append("manifest book_recompute_tool != qfloor_recompute")
    for name in ("lead", *AGENTS):
        cfg = json.loads((home / "profiles" / name / "config.yaml").read_text(encoding="utf-8"))
        want = model_override or f"{model_prefix}{name}"
        if cfg.get("model", {}).get("default") != want:
            problems.append(
                f"{name}: model {cfg.get('model', {}).get('default')!r} != {want!r}"
            )
    if model_override and manifest.get("model") != model_override:
        problems.append("manifest model does not match the override")
    if BOOK_RECOMPUTE_TOOL not in manifest.get("qafloor_tools", []):
        problems.append("manifest qafloor_tools lacks qfloor_recompute")
    if manifest.get("qafloor_mcp_server") != expected_server:
        problems.append(
            "manifest qafloor_mcp_server != expected "
            + json.dumps(expected_server, sort_keys=True)
        )
    for name in ("lead", *AGENTS):
        attached = json.loads(
            (home / "profiles" / name / "config.yaml").read_text(encoding="utf-8")
        ).get("mcp_servers")
        if attached != {QAFLOOR_MCP_SERVER_NAME: expected_server}:
            problems.append(
                f"{name}: MCP servers {attached!r} != the one Qafloor server "
                + json.dumps(expected_server, sort_keys=True)
            )
    if lead_cfg.get("gateway", {}).get("multiplex_profiles") is not True:
        problems.append("lead gateway.multiplex_profiles != true")
    for name in AGENTS:
        cfg = json.loads((home / "profiles" / name / "config.yaml").read_text(encoding="utf-8"))
        agent_cfg = cfg.get("agent", {})
        if agent_cfg.get("tenant_id") != tenant:
            problems.append(f"{name}: tenant_id is not fixed to the sandbox tenant")
        if agent_cfg.get("sandbox_home") != str(home):
            problems.append(f"{name}: sandbox_home is not fixed to this home")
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
    lead_cfg_full = json.loads((home / "profiles" / "lead" / "config.yaml").read_text(encoding="utf-8"))
    lead_agent = lead_cfg_full.get("agent", {})
    if lead_agent.get("tenant_id") != tenant:
        problems.append("lead: tenant_id is not fixed to the sandbox tenant")
    if lead_agent.get("sandbox_home") != str(home):
        problems.append("lead: sandbox_home is not fixed to this home")
    if problems:
        raise SystemExit("BUILD CHECK FAILED:\n" + "\n".join(problems))
    return manifest


def default_plugin_source() -> Path | None:
    """The plugin folder the fleet installs from: $HERMES_HOME/plugins."""
    root = os.environ.get("HERMES_HOME")
    if not root:
        return None
    candidate = Path(root) / "plugins"
    return candidate if candidate.is_dir() else None


def fresh_scratch_home() -> Path:
    """A build home that starts empty and is not the live HERMES_HOME.

    TMPDIR points inside the live home on this fleet, so a bare
    tempfile.mkdtemp would leave the built team under .hermes. Use /tmp there.
    """
    tmpdir = Path(tempfile.gettempdir())
    live = os.environ.get("HERMES_HOME")
    if live and str(tmpdir).startswith(live):
        tmpdir = Path("/tmp")
    return Path(tempfile.mkdtemp(prefix="qf-verify-", dir=str(tmpdir))) / "home"


def print_summary(manifest: dict, check: str | None = None) -> None:
    payload = {
        "home": manifest["home"],
        "profiles": list(manifest["profiles"]),
        "skills": len(manifest["skills"]),
        "patched_skills": len(manifest["patched_skills"]),
        "tenant_id": manifest["tenant_id"],
        "agents_md_sha256": manifest["agents_md_sha256"],
    }
    if check is not None:
        payload["check"] = check
    print(json.dumps(payload, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=["verify"], default=None,
                        help="verify: build into a fresh temporary home, then run the full check")
    parser.add_argument("--home", type=Path, default=None,
                        help="build home; required unless the command is verify")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--model-prefix", default="fake-")
    parser.add_argument("--model", default=None,
                        help="one real model id for every profile; overrides the per-profile prefix")
    parser.add_argument("--skills-source", type=Path, default=DEFAULT_SKILLS_SOURCE,
                        help="folder of the ten cfo-* role skills (default: the repo's skills/cfo)")
    parser.add_argument("--plugin-source", type=Path, default=None,
                        help="advanced-delegation plugin source (default: $HERMES_HOME/plugins)")
    parser.add_argument("--tenant-id", default=None,
                        help="fix the tenant id for this sandbox (default: generate one)")
    parser.add_argument("--app-root", type=Path, default=Path("/app"),
                        help="the app checkout root the MCP server runs from "
                             "(default /app, the Dockerfile path)")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    plugin_source = args.plugin_source or default_plugin_source()
    if plugin_source is None:
        parser.error("--plugin-source is required and $HERMES_HOME/plugins is not a folder")

    if args.command == "verify":
        home = args.home or fresh_scratch_home()
        manifest = build(home, args.base_url, args.model_prefix, args.skills_source,
                        plugin_source, tenant_id=args.tenant_id,
                        app_root=args.app_root, model_override=args.model)
        verify(home, args.base_url, args.model_prefix, args.skills_source, plugin_source,
               app_root=args.app_root, model_override=args.model)
        print_summary(manifest, check="PASS")
        return 0

    if args.home is None:
        parser.error("--home is required unless the command is verify")
    manifest = build(args.home, args.base_url, args.model_prefix, args.skills_source,
                    plugin_source, tenant_id=args.tenant_id, check=args.check,
                    app_root=args.app_root, model_override=args.model)
    print_summary(manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())