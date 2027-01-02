"""L7-R3: the approval screen's real HTTP lifecycle and the durability of a decision.

Every test here starts the actual server from ``cashflow.web.app`` (``Server``
plus ``Handler``, a ``ThreadingHTTPServer`` on a real loopback socket), speaks
HTTP to it with ``http.client``, stops it, and (where the scenario calls for
it) starts a second instance over the same receipt file. No test calls the
request handler in process, so each claim below is made of status codes and
page bodies that a browser would see.

What is pinned:

* an approval posted over HTTP is written to the receipt file and rendered
  back at 200 with the saved status and the approver's name;
* the decision survives a full stop and start: the new process-wide engine
  rebuilds PENDING_APPROVAL from the sample invoice, restores APPROVED from
  the receipt, and the page still returns 200 with the saved decision;
* a second approve is refused with 409 after the restart, because the engine
  will not re-approve an invoice that is already APPROVED. This is the engine
  gate, not the in-memory double-submit flag, which is false on a fresh
  session;
* eight simultaneous approve and reject requests produce exactly one 200,
  seven 409 refusals, one receipt record, one decision entry in the engine's
  audit trail, and a live invoice status equal to the status in the receipt.

On reading the CSRF token from a page: the token is derived per session and
rendered only into the unsaved form. Once a decision is saved the form is
replaced by the saved note, so a restarted page has no token to scrape for
that invoice. The restarted test therefore scrapes a fresh token from the
signed-in room page (same session) and posts it, which keeps the claim under
test: the engine, not the CSRF gate, is what refuses the second decision.

Isolation: each test gets its own receipt file under ``tmp_path``. The audit
trail follows the suite-wide CASHFLOW_AUDIT_FILE fixture in ``conftest.py``,
so nothing is written into the working tree.
"""

from __future__ import annotations

import http.client
import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

import pytest

import cashflow.web.app as web

DIRECTOR_TOKEN = "lifecycle-director-token-4b19"
APPROVER = "Layla Haddad"
OTHER_APPROVER = "Omar Saleh"

DECISION_STATUS = {"approve": "APPROVED", "reject": "REJECTED"}
SAVED_NOTE = "Decision saved:"
CSRF_MARKER = 'name="csrf_token" value="'


@dataclass(frozen=True)
class Response:
    status: int
    body: str
    headers: dict[str, str]
    set_cookies: tuple[str, ...] = ()


class Client:
    """One connection per request, no redirect following, bounded timeout."""

    def __init__(self, port: int, timeout: float = 10.0) -> None:
        self._port = port
        self._timeout = timeout
        self.cookies: dict[str, str] = {}

    def _cookie_header(self) -> str:
        return "; ".join(f"{name}={value}" for name, value in self.cookies.items())

    def _store_cookies(self, response: Response) -> None:
        for raw in response.set_cookies:
            name, _, value = raw.partition("=")
            self.cookies[name.strip()] = value.split(";", 1)[0]

    def request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> Response:
        merged = dict(headers or {})
        if "Cookie" not in merged:
            cookie = self._cookie_header()
            if cookie:
                merged["Cookie"] = cookie
        connection = http.client.HTTPConnection("127.0.0.1", self._port, timeout=self._timeout)
        try:
            connection.request(method, path, body=body, headers=merged)
            raw = connection.getresponse()
            text = raw.read().decode("utf-8", errors="replace")
            response = Response(
                status=raw.status,
                body=text,
                headers={key.lower(): value for key, value in raw.getheaders()},
                set_cookies=tuple(
                    value for key, value in raw.getheaders() if key.lower() == "set-cookie"
                ),
            )
            self._store_cookies(response)
            return response
        finally:
            connection.close()

    def form(
        self,
        method: str,
        path: str,
        fields: dict[str, str],
        headers: dict[str, str] | None = None,
    ) -> Response:
        merged = {"Content-Type": "application/x-www-form-urlencoded"}
        merged.update(headers or {})
        return self.request(method, path, urlencode(fields).encode("ascii"), merged)

    # -- session helpers ---------------------------------------------------- #

    def login(self) -> str:
        """Authenticate and return the ``Cookie`` header value.

        The pre-session cookie from GET /login and the session cookie from
        the POST are both kept, because the login POST is bound to the
        visitor's pre-session cookie and later pages to the session.
        """
        page = self.request("GET", "/login")
        assert page.status == 200, f"sign-in page unavailable: {page.status}"
        token = login_csrf(page.body)
        response = self.form(
            "POST", "/login",
            {"director_token": DIRECTOR_TOKEN, "csrf_token": token},
        )
        assert response.status == 302, f"login failed: {response.status} {response.body[:120]}"
        set_cookie = response.headers.get("set-cookie", "")
        assert set_cookie.startswith(f"{web.DIRECTOR_COOKIE}="), f"login set no session cookie: {set_cookie!r}"
        return self._cookie_header()

    def page(self, invoice_id: str, cookie: str) -> Response:
        return self.request("GET", f"/approval/{invoice_id}", headers={"Cookie": cookie})

    def decide(self, invoice_id: str, cookie: str, csrf: str, decision: str, by: str) -> Response:
        return self.form(
            "POST",
            f"/approval/{invoice_id}",
            {"decision": decision, "by": by, "csrf_token": csrf},
            {"Cookie": cookie},
        )


def csrf_from(body: str) -> str:
    """Pull the hidden CSRF token out of a rendered page."""
    marker = 'name="csrf_token" value="'
    start = body.find(marker)
    assert start != -1, "the form must carry a csrf_token field"
    start += len(marker)
    end = body.find('"', start)
    token = body[start:end]
    assert token, "the csrf_token field must not be empty"
    return token


def login_csrf(body: str) -> str:
    """Pull the hidden CSRF token out of the sign-in page."""
    return csrf_from(body)


def receipt_records(path: Path) -> dict:
    assert path.is_file(), "a saved decision must be persisted to the receipt file"
    return json.loads(path.read_text(encoding="utf-8"))


class LiveServer:
    """The real approval server, serving on a real ephemeral loopback port."""

    def __init__(self, receipt: Path) -> None:
        self.session = web.AppraisalSession(receipt)
        web.Handler.session = self.session
        self.server = web.Server(web.Handler, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "LiveServer":
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    def stop(self) -> None:
        """Stop accepting, drain the loop, close the socket, join the thread."""
        if self._thread.is_alive():
            self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=10)
        assert not self._thread.is_alive(), "the server thread survived shutdown()"
        assert self.server.socket.fileno() == -1, "the listening socket is still open after stop()"


@pytest.fixture(autouse=True)
def _director_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the single Director credential for the module's live servers."""
    monkeypatch.setattr(web, "CASHFLOW_DIRECTOR_TOKEN", DIRECTOR_TOKEN)


# --------------------------------------------------------------------------- #
# restart and durability
# --------------------------------------------------------------------------- #
def test_approval_survives_a_full_restart(tmp_path: Path) -> None:
    """POST approve, stop the server, start it again, read the saved decision."""
    receipt = tmp_path / "approvals.json"

    with LiveServer(receipt) as first:
        invoice_id = first.session.invoice.id
        client = Client(first.port)
        cookie = client.login()

        page = client.page(invoice_id, cookie)
        assert page.status == 200, "an authenticated Director must get the approval page"
        assert CSRF_MARKER in page.body
        csrf = csrf_from(page.body)

        saved = client.decide(invoice_id, cookie, csrf, "approve", APPROVER)
        assert saved.status == 200, f"the approval was not saved: {saved.status}"
        assert SAVED_NOTE in saved.body
        assert "APPROVED" in saved.body
        assert APPROVER in saved.body, "the saved decision must name the approver"
        assert first.session.invoice.status == "APPROVED"

        duplicate = client.decide(invoice_id, cookie, csrf, "reject", OTHER_APPROVER)
        assert duplicate.status == 409, f"a second decision in the same run was not refused: {duplicate.status}"
        assert first.session.invoice.status == "APPROVED", "the duplicate overwrote the first decision"

    persisted = receipt_records(receipt)
    assert list(persisted) == [invoice_id]
    assert persisted[invoice_id]["status"] == "APPROVED"
    assert persisted[invoice_id]["approved_by"] == APPROVER

    # -- restart: a new session, a new engine, the same receipt file -------- #
    with LiveServer(receipt) as again:
        assert again.session.invoice.id == invoice_id
        assert second_session_is_fresh(again)
        assert again.session.invoice.status == "APPROVED", "the restarted engine did not restore the decision"

        client = Client(again.port)
        cookie = client.login()
        shown = client.page(invoice_id, cookie)
        assert shown.status == 200, f"the restarted server did not serve the page: {shown.status}"
        assert SAVED_NOTE in shown.body, "the page must show the decision saved by the previous process"
        assert "APPROVED" in shown.body
        assert APPROVER in shown.body, "the restored page must still name the approver"
        assert CSRF_MARKER not in shown.body, "a saved invoice must not offer the decision form again"

        before = receipt.read_text(encoding="utf-8")
        # Scraped from the restarted server's own signed-in room page, not
        # from the old process: the token is bound to the session that owns
        # the request, and the old process's token must not work here.
        room = client.request("GET", "/room", headers={"Cookie": cookie})
        assert room.status == 200, f"the restarted server did not serve the room: {room.status}"
        fresh = csrf_from(room.body)
        second_approve = client.decide(
            invoice_id, cookie, fresh, "approve", OTHER_APPROVER
        )
        assert second_approve.status == 409, (
            f"the restarted server re-approved an APPROVED invoice: {second_approve.status}"
        )
        assert again.session.invoice.status == "APPROVED"
        assert receipt.read_text(encoding="utf-8") == before, "the refused second approval rewrote the receipt"

    final = receipt_records(receipt)
    assert len(persisted) == 1
    assert final[invoice_id] == persisted[invoice_id]


def second_session_is_fresh(live: LiveServer) -> bool:
    """True when the restarted session is a new object with an open decision gate."""
    return live.session._decided is False


def test_restart_without_a_decision_serves_a_pending_form(tmp_path: Path) -> None:
    """A stop and start with no saved decision comes back open, with a new token."""
    receipt = tmp_path / "approvals.json"
    assert not receipt.exists()

    with LiveServer(receipt) as first:
        invoice_id = first.session.invoice.id
        client = Client(first.port)
        cookie = client.login()
        first_page = client.page(invoice_id, cookie)
        assert first_page.status == 200
        assert "PENDING_APPROVAL" in first_page.body
        first_token = csrf_from(first_page.body)

    with LiveServer(receipt) as again:
        client = Client(again.port)
        cookie = client.login()
        page = client.page(invoice_id, cookie)
        assert page.status == 200, f"the restarted server did not serve the page: {page.status}"
        assert "PENDING_APPROVAL" in page.body, "an undecided invoice must come back pending"
        assert SAVED_NOTE not in page.body
        token = csrf_from(page.body)
        assert token != first_token, "the restarted session must mint its own CSRF token"

        result = client.decide(invoice_id, cookie, token, "reject", OTHER_APPROVER)
        assert result.status == 200, f"the restarted server refused a first decision: {result.status}"
        assert "REJECTED" in result.body
        assert again.session.invoice.status == "REJECTED"

    stored = receipt_records(receipt)
    assert stored[invoice_id]["decision"] == "reject"
    assert stored[invoice_id]["status"] == "REJECTED"


# --------------------------------------------------------------------------- #
# concurrent decisions
# --------------------------------------------------------------------------- #
def test_concurrent_approve_and_reject_agree_with_the_receipt(tmp_path: Path) -> None:
    """Eight simultaneous decisions: one winner, one receipt, matching status."""
    receipt = tmp_path / "approvals.json"
    burst = [("approve" if index % 2 == 0 else "reject", f"manager-{index}") for index in range(8)]

    with LiveServer(receipt) as live:
        invoice_id = live.session.invoice.id
        client = Client(live.port)
        cookie = client.login()
        csrf = csrf_from(client.page(invoice_id, cookie).body)

        barrier = threading.Barrier(len(burst), timeout=15)

        def fire(decision: str, by: str) -> Response:
            barrier.wait()
            return client.decide(invoice_id, cookie, csrf, decision, by)

        with ThreadPoolExecutor(max_workers=len(burst)) as pool:
            futures = [pool.submit(fire, decision, by) for decision, by in burst]
            responses = [future.result() for future in futures]

        statuses = sorted(response.status for response in responses)
        assert set(statuses) <= {200, 409}, f"unexpected status codes under contention: {statuses}"
        winners = [response for response in responses if response.status == 200]
        assert len(winners) == 1, f"exactly one decision may win, saw {len(winners)}: {statuses}"
        assert statuses.count(409) == len(burst) - 1, f"the losers must be refused, saw {statuses}"

        stored = receipt_records(receipt)
        assert invoice_id in stored, "the winning decision was not persisted"
        record = stored[invoice_id]
        assert record["decision"] in DECISION_STATUS
        assert record["status"] == DECISION_STATUS[record["decision"]], record
        # The persisted receipt and the live invoice status must agree.
        assert live.session.invoice.status == record["status"], (
            f"live status {live.session.invoice.status} disagrees with the receipt {record['status']}"
        )
        assert record["status"] in winners[0].body, "the winner must render the status it persisted"

        # One decision reached the engine's audit trail, not eight.
        decisions = [entry for entry in live.session.engine.audit if entry["to"] in DECISION_STATUS.values()]
        assert len(decisions) == 1, f"exactly one decision transition may be audited: {decisions}"
        assert decisions[0]["to"] == record["status"]

        # The gate stays latched for a later submit.
        late = client.decide(invoice_id, cookie, csrf, "approve", "manager-late")
        assert late.status == 409, f"a later submit was accepted: {late.status}"
        assert receipt_records(receipt)[invoice_id] == record, "the refused late submit rewrote the receipt"
        assert live.session.invoice.status == record["status"]


# --------------------------------------------------------------------------- #
# startup gate: the strict build boots without a pinned CSRF secret
# --------------------------------------------------------------------------- #

REPO_ROOT = Path(__file__).resolve().parents[1]

_BOOT_PROBE = (
    "import json, logging\n"
    "messages = []\n"
    "class _Collect(logging.Handler):\n"
    "    def emit(self, record):\n"
    "        messages.append(record.getMessage())\n"
    "logging.getLogger().addHandler(_Collect())\n"
    "logging.getLogger().setLevel(logging.WARNING)\n"
    "import cashflow.web.app as web\n"
    "web._check_csrf_secret_at_startup()\n"
    "print('RESULT ' + json.dumps({\n"
    "    'length': len(web._CSRF_SECRET),\n"
    "    'hex': all(c in '0123456789abcdef' for c in web._CSRF_SECRET),\n"
    "    'warnings': [message for message in messages if 'qafloor startup:' in message],\n"
    "}))\n"
)


def _boot_with_csrf_env(secret: str | None) -> dict:
    """Import the app in a fresh interpreter and return its boot facts.

    A fresh process is the only way to see the per-process secret the app
    generates at boot: the module-level value is fixed when the module loads.
    The probe collects log records instead of parsing formatted output, so a
    formatter that wraps long lines cannot hide or duplicate the warning.
    """
    env = {
        key: value
        for key, value in os.environ.items()
        if key != "CASHFLOW_CSRF_SECRET"
    }
    env.pop("CASHFLOW_TEST_MODE", None)
    if secret is not None:
        env["CASHFLOW_CSRF_SECRET"] = secret
    src = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = src + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    result = subprocess.run(
        [sys.executable, "-c", _BOOT_PROBE],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
        cwd=str(REPO_ROOT),
    )
    assert result.returncode == 0, result.stderr
    line = next(
        (line for line in result.stdout.splitlines() if line.startswith("RESULT ")),
        None,
    )
    assert line is not None, result.stdout
    return json.loads(line[len("RESULT "):])


@pytest.mark.parametrize(
    "secret, expected_length, warns",
    [
        (None, 64, True),
        ("short-secret", 64, True),
        ("x" * 32, 32, False),
    ],
)
def test_strict_build_boots_without_a_pinned_secret(secret, expected_length, warns):
    """The strict build boots with no CASHFLOW_CSRF_SECRET, warns once, and
    keeps a 32+ value.

    A missing or short value yields a 64-hex per-process secret and exactly
    one startup warning. A 32+ value is used as is, is not hex, and boots
    with no warning. CASHFLOW_TEST_MODE is not set, so the gate is the real
    strict path.
    """
    payload = _boot_with_csrf_env(secret)
    assert payload["length"] == expected_length, payload
    if expected_length == 64:
        assert payload["hex"] is True, payload
    else:
        assert payload["hex"] is False, payload

    warnings = payload["warnings"]
    if warns:
        assert len(warnings) == 1, warnings
        assert "CASHFLOW_CSRF_SECRET" in warnings[0]
        if secret is None:
            assert "is not set" in warnings[0]
        else:
            assert f"{len(secret)} characters" in warnings[0]
    else:
        assert warnings == [], warnings
