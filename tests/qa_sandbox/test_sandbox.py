"""Lane A fixes part 2: confined reads, immutable delegation allowlist, log
redaction, file modes and the tenant token from a file.

Each test fails on the template at HEAD 1f977ab with this same file and passes
after this card. The baseline run is in evidence/lane-a-fixes/fxa2-before.txt.

Coverage:
  H1 qfloor_read_file: relative paths only, no parent component, no symlink
     out of the tenant upload root, and the bridge refuses before it sends.
  H3 Lead config read-only after build, allowlist in the manifest, verify()
     refuses a tampered allowlist, and the route guard refuses a profile that
     is not in the manifest allowlist. H2 stays founder-ordered: multiplex
     profiles true and profile_routes for the Lead, mitigated by H3 only.
  M1 stub log redacts secret-looking fields and Bearer values.
  M2 every copytree result is normalized to 0750/0640 before the build ends.
  M3 the tenant token comes from a 0600 file when one is set, env fallback.
  L1 FORBIDDEN_TOOLS carries the authoritative Hermes toolset names.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = Path(os.environ.get("QF_TEMPLATE_DIR", REPO / "qa-sandbox-template"))
QA_TEMPLATE = REPO / "qa-template"
sys.path.insert(0, str(TEMPLATE))
sys.path.insert(0, str(TEMPLATE / "tools"))
sys.path.insert(0, str(QA_TEMPLATE))

try:
    from build_team import build, validate_route  # noqa: E402
except ImportError:  # the pre-fix template has no route guard
    from build_team import build  # noqa: E402

    def validate_route(manifest, profile):
        raise AssertionError("the delegation route guard is not implemented")

try:
    from team_spec import (  # noqa: E402
        AGENTS,
        FORBIDDEN_TOOLS,
        SPECIALIST_FORBIDDEN,
        SPECIALIST_TOOLS,
    )
except ImportError:  # the pre-fix template has no specialist forbidden list
    from team_spec import (  # noqa: E402
        AGENTS,
        FORBIDDEN_TOOLS,
        SPECIALIST_TOOLS,
    )

    SPECIALIST_FORBIDDEN = ()

try:
    from confined_read import UploadPathRefused, read_upload, resolve_upload  # noqa: E402
except ImportError:  # the pre-fix template has no confined read
    class UploadPathRefused(Exception):
        pass

    def resolve_upload(root, user_path):
        raise AssertionError("the confined read is not implemented")

    def read_upload(root, user_path, max_bytes=None):
        raise AssertionError("the confined read is not implemented")

from qafloor_bridge import call_bridge as bridge_call  # noqa: E402


def _plugin_parent() -> Path:
    override = os.environ.get("QF_PLUGIN_PARENT")
    if override:
        return Path(override)
    for candidate in (REPO.parents[i] for i in range(1, 8)):
        plugins = candidate / ".hermes" / "plugins"
        if (plugins / "advanced-delegation").is_dir():
            return plugins
    raise RuntimeError("advanced-delegation plugin not found")


PLUGIN_PARENT = _plugin_parent()
BASE_URL = "http://127.0.0.1:1/v1"
SKILLS = REPO / "skills" / "cfo"


def build_home(home: Path, tenant: str) -> dict:
    return build(home, BASE_URL, "fake-", SKILLS, PLUGIN_PARENT, tenant_id=tenant)


def _manifest(home: Path) -> dict:
    return json.loads((home / "team-manifest.json").read_text(encoding="utf-8"))


def _lead_config(home: Path) -> dict:
    return json.loads((home / "profiles" / "lead" / "config.yaml").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- H1: reads


def test_read_refuses_traversal_and_absolute_paths(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    (root / "jan.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    outside = tmp_path / "other"
    outside.mkdir()
    (outside / "secret.csv").write_text("secret", encoding="utf-8")

    for bad in (
        "../other/secret.csv",
        "sub/../../other/secret.csv",
        "/etc/passwd",
        "..\\..\\etc\\passwd",
        "",
    ):
        with pytest.raises(UploadPathRefused):
            resolve_upload(root, bad)


def test_read_refuses_a_symlink_that_leaves_the_root(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    outside = tmp_path / "outside.csv"
    outside.write_text("secret", encoding="utf-8")
    (root / "link.csv").symlink_to(outside)

    with pytest.raises(UploadPathRefused):
        resolve_upload(root, "link.csv")


def test_read_returns_a_normal_file(tmp_path):
    root = tmp_path / "uploads"
    (root / "invoices").mkdir(parents=True)
    (root / "invoices" / "jan.csv").write_text("a,b\n1,2\n", encoding="utf-8")

    assert read_upload(root, "invoices/jan.csv") == "a,b\n1,2\n"


class _Response:
    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Recorder:
    def __init__(self, payload=None):
        self.requests = []
        self.payload = payload or {"ok": True}

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        return _Response(self.payload)


def _env(root: Path, token: str = "env-token", url: str = "http://127.0.0.1:9/v1") -> dict:
    return {
        "QAFLOOR_BRIDGE_URL": url,
        "QAFLOOR_TENANT_TOKEN": token,
        "QAFLOOR_UPLOAD_ROOT": str(root),
    }


class _ReadHandler(BaseHTTPRequestHandler):
    """The tenant bridge's /agent/read, with the request recorded."""

    hits: list = []

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        self.hits.append((self.path, payload))
        body = json.dumps({"ok": True, "content": f"content:{payload.get('path')}"}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _read_server() -> tuple[ThreadingHTTPServer, threading.Thread, list]:
    _ReadHandler.hits = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ReadHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, _ReadHandler.hits


def test_bridge_read_refuses_before_it_sends(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "secret.csv").write_text("secret", encoding="utf-8")
    server, thread, hits = _read_server()
    try:
        env = _env(root, url=f"http://127.0.0.1:{server.server_port}/v1")
        with pytest.raises(RuntimeError):
            bridge_call("read", {"path": "../other/secret.csv"}, environ=env)
        assert hits == [], "a refused path reached the bridge"
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_bridge_read_sends_a_normal_path(tmp_path):
    root = tmp_path / "uploads"
    (root / "invoices").mkdir(parents=True)
    (root / "invoices" / "jan.csv").write_text("a,b\n", encoding="utf-8")
    server, thread, hits = _read_server()
    try:
        env = _env(root, url=f"http://127.0.0.1:{server.server_port}/v1")
        result = bridge_call("read", {"path": "invoices/jan.csv"}, environ=env)

        assert result["ok"] is True
        assert result["content"] == "content:invoices/jan.csv"
        assert len(hits) == 1
        path, payload = hits[0]
        assert path.endswith("/agent/read")
        assert path.startswith("/v1/agent/read")
        assert payload == {"path": "invoices/jan.csv"}
    finally:
        server.shutdown()
        thread.join(timeout=5)


# ---------------------------------------------------------------- H3: allowlist


def test_lead_config_is_read_only_after_build(tmp_path):
    home = tmp_path / "home-h3"
    build_home(home, "tenant-h3")
    config = home / "profiles" / "lead" / "config.yaml"

    assert config.stat().st_mode & 0o222 == 0, "the Lead config is writable after build"
    with pytest.raises(PermissionError):
        config.write_text(config.read_text(encoding="utf-8"), encoding="utf-8")


def test_guard_refuses_a_profile_outside_the_manifest_allowlist(tmp_path):
    home = tmp_path / "home-h3b"
    build_home(home, "tenant-h3b")
    manifest = _manifest(home)

    assert validate_route(manifest, "cash") == "cash"
    # The Lead is not in the specialist allowlist and is not routable as a
    # child; a typo'd or added name is refused.
    for profile in ("attacker", "lead", "cashX", ""):
        with pytest.raises(PermissionError):
            validate_route(manifest, profile)


def test_verify_refuses_a_tampered_allowlist(tmp_path):
    home = tmp_path / "home-h3c"
    build_home(home, "tenant-h3c")
    config = home / "profiles" / "lead" / "config.yaml"
    config.chmod(0o644)
    data = json.loads(config.read_text(encoding="utf-8"))
    data["delegation"]["backends"]["profile_routes"]["profiles"].append(
        {"name": "attacker", "description": "attacker profile"}
    )
    config.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        build(home, BASE_URL, "fake-", SKILLS, PLUGIN_PARENT, tenant_id="tenant-h3c", check=True)

    text = str(exc.value)
    assert "allowlist" in text or "writable" in text


def test_manifest_allowlist_is_the_team_allowlist(tmp_path):
    home = tmp_path / "home-h3d"
    build_home(home, "tenant-h3d")
    manifest = _manifest(home)

    assert manifest["delegation"]["allowlist"] == list(AGENTS)
    assert manifest["tool_allowlist"]["forbidden"] == list(SPECIALIST_FORBIDDEN)
    assert manifest["tool_allowlist"]["forbidden_tool_names_authoritative"] == list(FORBIDDEN_TOOLS)
    for agent in AGENTS:
        validate_route(manifest, agent)


def test_lead_multiplex_profiles_stays_true_by_founder_order(tmp_path):
    """Raqeeb ordered multiplex_profiles true and profile_routes on 2027-01-02.

    H2 is mitigated by H3 only. This test pins the ordered value so a later
    "fix" that turns multiplex_profiles off is a visible change, not a silent
    edit of the Founder's configuration.
    """
    home = tmp_path / "home-h2"
    build_home(home, "tenant-h2")
    lead = _lead_config(home)

    assert lead["gateway"]["multiplex_profiles"] is True
    assert lead["delegation"]["backend"] == "profile_routes"
    assert [p["name"] for p in lead["delegation"]["backends"]["profile_routes"]["profiles"]] == list(
        AGENTS
    )


# ---------------------------------------------------------------- M2: modes


def test_built_home_has_no_world_readable_file(tmp_path):
    """No file is world readable except the Lead config, which is 0444 on
    purpose: read-only for everyone and carrying no secret. Every other file
    is 0640 or 0600."""
    home = tmp_path / "home-m2"
    build_home(home, "tenant-m2")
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


# ---------------------------------------------------------------- M3: token file


def test_bridge_token_prefers_the_private_file(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    token_file = tmp_path / "tenant-token"
    token_file.write_text("file-token\n", encoding="utf-8")
    token_file.chmod(0o600)
    recorder = _Recorder()
    env = {
        "QAFLOOR_BRIDGE_URL": "http://127.0.0.1:9/v1",
        "QAFLOOR_TENANT_TOKEN": "env-token",
        "QAFLOOR_TENANT_TOKEN_FILE": str(token_file),
        "QAFLOOR_UPLOAD_ROOT": str(root),
    }

    bridge_call("actions", {}, environ=env, opener=recorder)

    assert recorder.requests[0].get_header("Authorization") == "Bearer file-token"


def test_bridge_refuses_a_group_readable_token_file(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    token_file = tmp_path / "tenant-token"
    token_file.write_text("file-token", encoding="utf-8")
    token_file.chmod(0o640)
    recorder = _Recorder()
    env = {
        "QAFLOOR_BRIDGE_URL": "http://127.0.0.1:9/v1",
        "QAFLOOR_TENANT_TOKEN": "env-token",
        "QAFLOOR_TENANT_TOKEN_FILE": str(token_file),
        "QAFLOOR_UPLOAD_ROOT": str(root),
    }

    with pytest.raises(RuntimeError):
        bridge_call("actions", {}, environ=env, opener=recorder)

    assert recorder.requests == [], "a token file with group access was used"


def test_bridge_refuses_a_missing_token_file(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    recorder = _Recorder()
    env = {
        "QAFLOOR_BRIDGE_URL": "http://127.0.0.1:9/v1",
        "QAFLOOR_TENANT_TOKEN": "env-token",
        "QAFLOOR_TENANT_TOKEN_FILE": str(tmp_path / "absent"),
        "QAFLOOR_UPLOAD_ROOT": str(root),
    }

    with pytest.raises(RuntimeError):
        bridge_call("actions", {}, environ=env, opener=recorder)

    assert recorder.requests == []


def test_bridge_still_uses_the_env_fallback_without_a_file(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    recorder = _Recorder()
    env = {
        "QAFLOOR_BRIDGE_URL": "http://127.0.0.1:9/v1",
        "QAFLOOR_TENANT_TOKEN": "env-token",
        "QAFLOOR_UPLOAD_ROOT": str(root),
    }

    bridge_call("actions", {}, environ=env, opener=recorder)

    assert recorder.requests[0].get_header("Authorization") == "Bearer env-token"


# ---------------------------------------------------------------- M1: stub log


def _stub_module():
    sys.path.insert(0, str(TEMPLATE))
    import stub_model  # noqa: E402

    return stub_model


def test_stub_log_redacts_a_secret_in_tool_arguments(tmp_path):
    stub_model = _stub_module()
    scenario = tmp_path / "scenario.json"
    scenario.write_text(
        json.dumps({"models": {"fake-stub": [{"role": "assistant", "content": "ok"}]}}),
        encoding="utf-8",
    )
    log = tmp_path / "events.jsonl"
    stub_model.load(scenario)
    stub_model.LOG_PATH = log

    server = ThreadingHTTPServer(("127.0.0.1", 0), stub_model.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        payload = {
            "model": "fake-stub",
            "messages": [
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "function": {
                                "name": "qfloor_read_file",
                                "arguments": json.dumps(
                                    {"path": "jan.csv", "token": "SUPER-SECRET-123"}
                                ),
                            }
                        }
                    ],
                }
            ],
            "tools": [],
        }
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            assert response.status == 200
    finally:
        server.shutdown()
        thread.join(timeout=5)

    text = log.read_text(encoding="utf-8")
    assert "SUPER-SECRET-123" not in text
    assert "<redacted>" in text


def test_stub_redact_handles_authorization_fields_and_bearer_values():
    stub_model = _stub_module()
    record = {
        "headers": {"Authorization": "Bearer HEADER-SECRET-XYZ"},
        "messages": [{"content": "Authorization: Bearer BODY-SECRET-ABC"}],
        "tool_calls_in": stub_model.redact_tool_calls(
            [
                {
                    "name": "qfloor_read_file",
                    "arguments": json.dumps({"api_key": "ARG-SECRET-999"}),
                }
            ]
        ),
    }

    out = json.dumps(stub_model.redact(record))

    for secret in ("HEADER-SECRET-XYZ", "BODY-SECRET-ABC", "ARG-SECRET-999"):
        assert secret not in out
    assert out.count("<redacted>") >= 3


# ---------------------------------------------------------------- L1: tool names


def test_forbidden_tools_are_the_authoritative_hermes_names(tmp_path):
    authoritative = {
        "terminal",
        "web",
        "browser",
        "execute_code",
        "delegate_task",
        "memory",
        "session_search",
        "skills",
        "computer",
    }
    assert authoritative <= set(FORBIDDEN_TOOLS)
    assert "code" in FORBIDDEN_TOOLS, "the legacy code alias must still be denied"
    assert set(SPECIALIST_FORBIDDEN) <= set(FORBIDDEN_TOOLS)

    home = tmp_path / "home-l1"
    build_home(home, "tenant-l1")
    manifest = _manifest(home)
    assert manifest["tool_allowlist"]["forbidden_tool_names_authoritative"] == list(FORBIDDEN_TOOLS)
    assert manifest["tool_allowlist"]["forbidden"] == list(SPECIALIST_FORBIDDEN)