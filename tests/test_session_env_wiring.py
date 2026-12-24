"""Hosted session isolation wiring: MCP and portal share env key."""
from cashflow import mcp_server
from cashflow.web import room as portal_room

def test_env_session_key(monkeypatch):
    monkeypatch.delenv("CASHFLOW_SESSION_KEY", raising=False)
    assert mcp_server.env_session_key() is None
    monkeypatch.setenv("CASHFLOW_SESSION_KEY", "judge-a")
    assert mcp_server.env_session_key() == "judge-a"
    assert "judge-a" in str(mcp_server.state_path())

def test_prepare_pack_writes_session_state(monkeypatch, tmp_path):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path/"mcp_state.json"))
    monkeypatch.setenv("CASHFLOW_SESSION_KEY", "judge-a")
    pack = mcp_server.prepare_pack("confirm_payment_date")
    assert pack["ok"]
    assert pack["pack_id"] in mcp_server.load_state("judge-a")["packs"]
    assert mcp_server.load_state("judge-b")["packs"] == {}
    assert mcp_server.load_state()["packs"] == {}
    body = portal_room.room_body("csrf", session_key="judge-a")
    assert pack["pack_id"] in body
    ok, _ = portal_room.approve_pack(pack["pack_id"], session_key="judge-a")
    assert ok
    sent = mcp_server.simulate_send(pack["pack_id"])
    assert sent["ok"], sent
