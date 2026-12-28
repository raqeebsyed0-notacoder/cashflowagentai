import hashlib
import json

from cashflow import qa_model, qa_worker
from cashflow.web import app as web


class Resp:
    def __init__(self, obj):
        self.obj = obj
    def read(self):
        return json.dumps(self.obj).encode()
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass


ACTIONS = {"ok": True, "actions": [
    {"action_id": "confirm_payment_date", "title": "Confirm"},
    {"action_id": "offer_discount", "title": "Discount"},
]}


def model_resp(action="offer_discount", reasoning="Protect the floor with the least disruptive listed move.",
               draft="Please confirm the payment timing so we can plan payroll with confidence."):
    content = json.dumps({"action_id": action, "reasoning": reasoning, "draft": draft})
    return Resp({"choices": [{"message": {"content": content}}]})


def test_no_key_is_deterministic_not_connected(monkeypatch):
    monkeypatch.delenv("NOUS_PORTAL_API_KEY", raising=False)
    out = qa_model.choose_action({}, {}, ACTIONS)
    assert out["connected"] is False
    assert out["action_id"] == "confirm_payment_date"
    assert "not connected" in out["lane"]


def test_mock_solar_call_connected_and_request_contract():
    seen = {}
    def opener(req, timeout=0):
        seen["url"] = req.full_url
        seen["auth"] = req.headers.get("Authorization")
        seen["payload"] = json.loads(req.data.decode())
        return model_resp()
    out = qa_model.choose_action({"lowest": "AED 14,000.00"}, {"lowest": "AED -82,000.00"},
                                 ACTIONS, opener=opener, api_key="test-key-not-real")
    assert seen["url"] == "https://inference-api.nousresearch.com/v1/chat/completions"
    assert seen["payload"]["model"] == "upstage/solar-mini-4-5:free"
    assert seen["auth"] == "Bearer test-key-not-real"
    assert out["connected"] is True and out["action_id"] == "offer_discount"
    assert "test-key-not-real" not in json.dumps(out)


def test_model_numbers_or_unknown_action_rejected():
    bad_number = qa_model.choose_action({}, {}, ACTIONS,
        opener=lambda req, timeout=0: model_resp(draft="Pay AED 96000 tomorrow."),
        api_key="x")
    assert bad_number["connected"] is False
    assert bad_number["action_id"] == "confirm_payment_date"
    bad_action = qa_model.choose_action({}, {}, ACTIONS,
        opener=lambda req, timeout=0: model_resp(action="approve"),
        api_key="x")
    assert bad_action["connected"] is False


def test_worker_uses_model_choice_no_approve_no_simulate(monkeypatch):
    monkeypatch.setenv("NOUS_PORTAL_API_KEY", "host-canary-must-not-leave")
    calls, prepare_payload, model_seen = [], {}, {}

    def bridge(req, timeout=0):
        calls.append(req.full_url)
        if req.full_url.endswith("/actions"):
            return Resp(ACTIONS)
        if req.full_url.endswith("/prepare"):
            prepare_payload.update(json.loads(req.data.decode()))
            return Resp({"ok": True, "pack_id": "pack-x", "content_hash": "abc"})
        return Resp({"ok": True, "lowest": "AED 14,000.00"})

    def model(req, timeout=0):
        model_seen["url"] = req.full_url
        model_seen["auth"] = req.headers.get("Authorization")
        model_seen["payload"] = json.loads(req.data.decode())
        return model_resp()

    out = qa_worker.run_once("https://example.test", "agent-token", opener=bridge,
                             model_opener=model, model_key="tenant-brain-key")
    assert [c.rsplit("/", 1)[-1] for c in calls] == ["forecast", "forecast", "actions", "prepare"]
    assert prepare_payload["action_id"] == "offer_discount"
    assert prepare_payload["qa_model"]["connected"] is True
    assert prepare_payload["qa_model"]["model"] == "upstage/solar-mini-4-5:free"
    assert out["model"]["connected"] is True and out["model"]["mock"] is False
    assert model_seen["auth"] == "Bearer tenant-brain-key"
    assert model_seen["url"] == "https://inference-api.nousresearch.com/v1/chat/completions"
    assert "host-canary-must-not-leave" not in json.dumps(prepare_payload)
    assert not any("approve" in c or "simulate" in c for c in calls)


def test_worker_without_key_is_deterministic_and_never_uses_host_key(monkeypatch):
    monkeypatch.setenv("NOUS_PORTAL_API_KEY", "host-canary-must-not-leave")
    calls = []

    def bridge(req, timeout=0):
        calls.append(req.full_url)
        if req.full_url.endswith("/actions"):
            return Resp(ACTIONS)
        if req.full_url.endswith("/prepare"):
            return Resp({"ok": True, "pack_id": "pack-x", "content_hash": "abc"})
        return Resp({"ok": True, "lowest": "AED 14,000.00"})

    def forbidden_model(req, timeout=0):
        raise AssertionError("a model call was made without a tenant brain key")

    out = qa_worker.run_once("https://example.test", "agent-token", opener=bridge,
                             model_opener=forbidden_model)
    assert out["model"]["connected"] is False
    assert out["model"]["mock"] is False
    assert "No tenant model brain key supplied" in out["model"]["reason"]
    assert out["pack"]["pack_id"] == "pack-x"
    assert not any("host-canary" in c for c in calls)


def test_hash_only_director_and_agent_credentials(monkeypatch):
    director = "muse-test-director-credential"
    agent = "muse-test-agent-credential"
    monkeypatch.setattr(web, "CASHFLOW_DIRECTOR_TOKEN", "")
    monkeypatch.setenv("CASHFLOW_DIRECTOR_TOKEN_HASH", hashlib.sha256(director.encode()).hexdigest())
    monkeypatch.delenv("CASHFLOW_AGENT_TOKEN", raising=False)
    monkeypatch.setenv("CASHFLOW_AGENT_TOKEN_HASH", hashlib.sha256(agent.encode()).hexdigest())
    assert web.verify_director_credential(director)
    assert not web.verify_director_credential("wrong")
    assert web.verify_agent_credential(f"Bearer {agent}")
    assert not web.verify_agent_credential("Bearer wrong")


def compose_resp(prose):
    return Resp({"choices": [{"message": {"content": json.dumps({"prose": prose})}}]})


COMPOSE_FACTS = {"opening": "AED 100,000.00", "base_lowest": "AED 14,000.00"}


def test_compose_fills_placeholders_from_facts_only():
    seen = {}

    def opener(req, timeout=0):
        seen["auth"] = req.headers.get("Authorization")
        return compose_resp("Opening is {{opening}} and the lowest is {{base_lowest}}.")

    out = qa_model.compose(
        COMPOSE_FACTS, api_key="tenant-key-1234",
        base_url="http://127.0.0.1:1/v1", opener=opener,
    )
    assert out["connected"] is True
    assert out["prose"] == ("Opening is AED 100,000.00 and the lowest is "
                           "AED 14,000.00.")
    assert seen["auth"] == "Bearer tenant-key-1234"
    assert "tenant-key-1234" not in json.dumps(out)


def test_compose_rejects_numbers_unknown_placeholders_and_missing_required():
    base = {"api_key": "x", "base_url": "http://127.0.0.1:1/v1"}
    invented = qa_model.compose(
        COMPOSE_FACTS, opener=lambda req, timeout=0: compose_resp("Pay AED 96000."), **base)
    assert invented["connected"] is False
    assert "number" in invented["reason"]
    spelled = qa_model.compose(
        COMPOSE_FACTS, opener=lambda req, timeout=0: compose_resp("Thirty days later."), **base)
    assert spelled["connected"] is False
    unknown = qa_model.compose(
        COMPOSE_FACTS, opener=lambda req, timeout=0: compose_resp("Use {{nope}}."), **base)
    assert unknown["connected"] is False
    missing = qa_model.compose(
        COMPOSE_FACTS, required_placeholders={"opening"},
        opener=lambda req, timeout=0: compose_resp("The lowest is {{base_lowest}}."), **base)
    assert missing["connected"] is False
    assert "left a required value out" in missing["reason"]


def test_compose_hides_numbers_in_the_tenant_question():
    seen = {}

    def opener(req, timeout=0):
        seen["payload"] = json.loads(req.data.decode())
        return compose_resp("The lowest is {{base_lowest}}.")

    qa_model.compose(
        COMPOSE_FACTS, question="what if it pays 96000 late?", api_key="x",
        base_url="http://127.0.0.1:1/v1", opener=opener,
    )
    content = seen["payload"]["messages"][1]["content"]
    assert "96000" not in content
    assert "pays # late" in content


def test_compose_without_key_is_not_connected():
    out = qa_model.compose(
        COMPOSE_FACTS, api_key=None, base_url="http://127.0.0.1:1/v1")
    assert out["connected"] is False
    assert "No tenant model brain key supplied" in out["reason"]
