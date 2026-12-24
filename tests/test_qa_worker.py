import json
from cashflow import qa_worker
from cashflow.web import room

class Resp:
    def __init__(self, obj): self.obj=obj
    def read(self): return json.dumps(self.obj).encode()
    def __enter__(self): return self
    def __exit__(self,*a): pass

def test_qa_run_once_bridge_sequence_no_approve():
    calls=[]
    def opener(req, timeout=0):
        calls.append(req.full_url)
        if req.full_url.endswith('/actions'):
            return Resp({"ok":True,"actions":[{"action_id":"confirm_payment_date"}]})
        if req.full_url.endswith('/prepare'):
            return Resp({"ok":True,"pack_id":"pack-x","content_hash":"abc"})
        return Resp({"ok":True,"lowest":"AED 14,000.00"})
    out=qa_worker.run_once("https://example.test","tok",opener=opener)
    assert [c.rsplit('/',1)[-1] for c in calls]==["forecast","forecast","actions","prepare"]
    assert out["pack"]["pack_id"]=="pack-x"
    assert not any("approve" in c for c in calls)

def test_demo_room_shows_agent_activity(monkeypatch, tmp_path):
    monkeypatch.setenv("CASHFLOW_MCP_STATE_FILE", str(tmp_path/"s.json"))
    from cashflow import mcp_server
    mcp_server.record_agent_activity("prepare", {"ok":True,"pack_id":"pack-x","content_hash":"abc"})
    body=room.room_body("", read_only=True)
    assert "Qa agent connected" in body and "pack-x" in body
    assert "Hermes/Nous model lane not connected yet" in body
