"""Vercel test entry. Portal plus agent bridge, sample data only.

State and audit default to /tmp: ephemeral per serverless instance, test
only, not the championship host. Director and agent tokens come from env.
"""
import os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("CASHFLOW_MCP_STATE_FILE", "/tmp/qafloor_mcp_state.json")
os.environ.setdefault("CASHFLOW_AUDIT_FILE", "/tmp/qafloor_audit.jsonl")
os.environ.setdefault("CASHFLOW_COOKIE_SECURE", "1")
from cashflow.web.app import Handler, AppraisalSession
Handler.session = AppraisalSession(Path("/tmp/qafloor_approvals.json"))
from urllib.parse import urlparse, parse_qs
class handler(Handler):
    def _restore_path(self):
        q=parse_qs(urlparse(self.path).query)
        if "path" in q: self.path="/"+q["path"][0].lstrip("/")
    def do_GET(self): self._restore_path(); super().do_GET()
    def do_POST(self): self._restore_path(); super().do_POST()
