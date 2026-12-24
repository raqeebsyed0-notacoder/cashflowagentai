import json, os
os.environ.setdefault("CASHFLOW_DIRECTOR_TOKEN", "test-director")
os.environ.setdefault("CASHFLOW_AGENT_TOKEN", "test-agent")
# Bridge contract: no approval action exists in source routing.
def test_no_agent_approve_route():
    src = open("src/cashflow/web/app.py").read()
    assert "No approval route exists for agents" in src
    assert 'action == "approve"' not in src.split("handle_agent_post")[1].split("# -- auth")[0]
def test_vercel_entry_exists():
    assert open("api/index.py").read().count("qafloor_mcp_state") == 1
    assert json.load(open("vercel.json"))["rewrites"]
