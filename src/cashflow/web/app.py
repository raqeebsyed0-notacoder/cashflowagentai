"""CashFlowEngine approval screen.

A stdlib-only web surface over the in-process invoice lifecycle engine
(`src/cashflow`). The page shows the sample draft and the dynamic discount;
the manager approves or rejects; the decision is **saved** (persisted to
`data/approvals.json`) and **shown back** on the next render of the screen.

Routes
------
GET  /approval/<invoice_id>    show the sample draft + discount + approve/reject form
POST /approval/<invoice_id>    decision=approve|reject  (saved; state re-rendered)
GET  /static/style.css         the page stylesheet

The engine keeps everything in memory (no DB, no network). The only on-disk
state is the approvals receipt written by this page.

Run
---
    python3 src/cashflow/web/app.py            # http://127.0.0.1:8123
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlparse, unquote, parse_qs

# --- repository layout (this file sits at src/cashflow/web/app.py) -------------
APP_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"
REPO_ROOT = APP_DIR.parent.parent.parent          # repo/
SRC_ROOT = REPO_ROOT / "src"
sys.path.insert(0, str(SRC_ROOT))

from cashflow import CashFlowEngine, PaymentGuardError, sample_invoice  # noqa: E402
from cashflow import telegram as telegram_mod  # noqa: E402
from cashflow.models import InvariantError  # noqa: E402
from cashflow.discount import compute_dynamic_discount  # noqa: E402
from cashflow.gulf import render_draft  # noqa: E402
from cashflow.models import Status  # noqa: E402
from cashflow.web.review import (  # noqa: E402
    DIRECTOR_NAME,
    ReviewError,
    ReviewSession,
    page_context as review_page_context,
)
from cashflow.web import room as portal_room  # noqa: E402
from cashflow.web import chain_demo as chain_demo_mod  # noqa: E402
from cashflow import preflight, qa_chat, tenant_brain, telegram_bot  # noqa: E402
from cashflow.qa_scope import REFUSAL_PREFIX  # noqa: E402
from cashflow.tenancy import (  # noqa: E402
    Expired,
    InvalidToken,
    NotFound,
    PermissionDenied,
    QuotaExceeded,
    TenantInactive,
    TenancyError,
)
from cashflow.notify import HireNotifier  # noqa: E402
from cashflow.audit import AuditTrail, default_audit_path  # noqa: E402
from cashflow.health import liveness_response, prepare_storage, readiness_response  # noqa: E402
from cashflow.paths import tenant_db_path  # noqa: E402
from cashflow.import_csv import DATA_LABELS, preview_csv  # noqa: E402
from cashflow.files import files_basis  # noqa: E402
from cashflow.files.reader import read_bytes, sample_offer  # noqa: E402
from cashflow.web import admin_invites  # noqa: E402
from cashflow.web import agent as agent_ui  # noqa: E402
from cashflow.web import asset_version  # noqa: E402
from cashflow.web import chat as chat_ui  # noqa: E402
from cashflow.web import hire as hire_ui  # noqa: E402
from cashflow.web import birth as birth_ui  # noqa: E402
from cashflow.web import onboarding as onboarding_ui  # noqa: E402
from cashflow import billing  # noqa: E402
from cashflow.web import settings as settings_ui  # noqa: E402
from cashflow.web import dashboard as dashboard_ui  # noqa: E402
from cashflow.web import login as login_ui, qf_demo  # noqa: E402
from cashflow.web import voice as voice_ui  # noqa: E402
from cashflow.web import manager_voice  # noqa: E402
from cashflow.web import voice_usage  # noqa: E402

logger = logging.getLogger("qafloor.web")

ALLOWED_DECISIONS = ("approve", "reject")
REVIEW_PREFIX = "/review"
DASHBOARD_PREFIX = "/static/qafloor-dashboard"
DASHBOARD_DIR = STATIC_DIR / "qafloor-dashboard"
# The Aurora dashboard page uses inline style attributes for its stagger
# delays and one first-party script for the Ask Qafloor panel, which posts
# same-origin JSON to /chat. Nothing loads cross-origin.
DASHBOARD_CSP = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; "
    "img-src 'self' data:; media-src 'self'; font-src 'self'; connect-src 'self'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)
# The read-only sample dashboard is rendered from cashflow.demo_case and
# the sample director pack. It is served at /demo and as the signed-in demo
# tenant's /room. The page's only relative asset URL is rewritten to the
# static mount so both entry points load the same file without editing the
# build. See cashflow.web.qf_demo for the data and rendering.
AURORA_DEMO_CSP = (
    "default-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data: https://images.unsplash.com; "
        "media-src 'self' blob:; connect-src 'self'; form-action 'self'; "
        "frame-ancestors 'none'; base-uri 'none'"
)
# The Agent page is server-rendered from the aurora design with one local
# stylesheet and no script. Its only cross-origin request is the Google Fonts
# stylesheet and the font files, so the CSP stays strict and no inline style
# or script is allowed.
AGENT_CSP = (
    "default-src 'self'; "
    "style-src 'self' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data:; media-src 'self'; connect-src 'self'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)
# The judge front door is a separate Vite build. Its CSP has to allow the
# Google Fonts stylesheet and the Spline runtime/scene hosts, or the page
# would render the fallback without the type and the 3D layer. The rest of
# the surface keeps the strict CSP above.
LANDING_DIST = Path(os.environ.get("QAFLOOR_LANDING_DIST", REPO_ROOT / "frontend" / "dist"))
LANDING_INDEX = LANDING_DIST / "index.html"
LANDING_ASSETS = LANDING_DIST / "assets"
# Root-level files of the built landing page. They are not hashed into
# /assets/, so /assets/ cannot reach them. The list is explicit: a build must
# never expose a root file the front door does not need (source maps, local
# state, anything the build happens to drop beside the page).
LANDING_ROOT_FILES = {
    "hero-loop.mp4": "video/mp4",
    "hero-poster.webp": "image/webp",
    "scene.splinecode": "application/octet-stream",
    "favicon.svg": "image/svg+xml",
    "apple-touch-icon.png": "image/png",
    "apple-touch-icon.svg": "image/svg+xml",
}
# Root files carry no content hash in the URL, so they must not be immutable
# after a rebuild: a new build at the same URL has to replace the old bytes.
LANDING_ROOT_CACHE = "public, max-age=3600, must-revalidate"
LANDING_CSP = (
    "default-src 'self'; "
    "script-src 'self' https://prod.spline.design https://static.spline.design; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "img-src 'self' data: https://prod.spline.design https://static.spline.design; "
    "font-src 'self' https://fonts.gstatic.com; "
    "connect-src 'self' https://prod.spline.design https://static.spline.design; "
    "frame-src 'self' https://prod.spline.design https://static.spline.design; "
    "worker-src 'self' blob:; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)
STATIC_CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ttf": "font/ttf",
    ".woff2": "font/woff2",
    ".wasm": "application/wasm",
    ".mp4": "video/mp4",
    ".webp": "image/webp",
}
DEFAULT_PORT = 8123


def _cookie_secure() -> bool:
    """HTTPS-only cookies by default.

    The host sets CASHFLOW_COOKIE_SECURE=0 (or COOKIE_SECURE=0) only for a
    deliberate plain-HTTP local run.  Unset must mean Secure: a session cookie
    that travels over plain HTTP is the finding this default closes.
    """
    for name in ("CASHFLOW_COOKIE_SECURE", "COOKIE_SECURE"):
        raw = os.environ.get(name, "").strip().lower()
        if raw in ("0", "false", "no", "off"):
            return False
    return True


def _director_session_ttl() -> int:
    """Absolute director session lifetime in seconds (default one hour).

    Read per issue so an operator can shorten it for a demo without a restart;
    0 means the session expires as soon as it is issued.
    """
    raw = os.environ.get("CASHFLOW_DIRECTOR_SESSION_SECONDS", "").strip()
    if not raw:
        return _DIRECTOR_SESSION_TTL_SECONDS
    try:
        return max(0, int(raw))
    except ValueError:
        return _DIRECTOR_SESSION_TTL_SECONDS


def _prune_director_sessions() -> None:
    now = time.time()
    for sid, expires in list(_DIRECTOR_SESSIONS.items()):
        if expires <= now:
            _DIRECTOR_SESSIONS.pop(sid, None)

# --- DEF-3: Director authentication ----------
# The single shared Director credential is read from the environment variable
# CASHFLOW_DIRECTOR_TOKEN.  It is verified with constant-time comparison and
# carried in an HTTP-only, SameSite=Strict session cookie.  This is a
# championship prototype with one human director — a single-operator credential,
# NOT a multi-user identity system.
CASHFLOW_DIRECTOR_TOKEN = os.environ.get("CASHFLOW_DIRECTOR_TOKEN", "")

# CSRF tokens are derived, never stored: HMAC of the session that owns the
# request with a per-process secret. The subject is the tenant session token,
# the director session id or the anonymous visitor cookie, so the same secret
# yields a different token for every session and a token never validates
# against another session's cookies. All requests are served by one
# ThreadingHTTPServer process (see Server), so one secret covers every thread.
# A deployment can pin CASHFLOW_CSRF_SECRET (32+ chars) to keep tokens stable
# across restarts; unset means a fresh random secret per process, which only
# invalidates tokens already sitting in a page the visitor has open.
def _load_csrf_secret() -> str:
    """Read the pinned CSRF secret, or empty when it is not set/short."""
    raw = os.environ.get("CASHFLOW_CSRF_SECRET", "")
    return raw.strip() if raw.strip() else ""


def _csrf_secret_startup_problem() -> str | None:
    """Return why the CSRF secret is not pinned, or None when it is.

    A missing secret or a value under 32 characters is not fatal: the server
    starts with a random 64-hex per-process secret. It is a warning, not a
    refusal, so a deploy target that has not set the secret can still boot.
    """
    raw = os.environ.get("CASHFLOW_CSRF_SECRET", "")
    secret = raw.strip()
    if not secret:
        return "CASHFLOW_CSRF_SECRET is not set"
    if len(secret) < 32:
        return (f"CASHFLOW_CSRF_SECRET is {len(secret)} characters; "
                "it needs at least 32")
    return None


def _is_test_mode() -> bool:
    """True when this process is a test run and may skip the startup gate."""
    return os.environ.get("CASHFLOW_TEST_MODE", "").strip().lower() in (
        "1", "true", "yes", "on")


def _check_csrf_secret_at_startup() -> None:
    """Log one warning when the CSRF secret is not pinned, or return quietly.

    The strict build boots without CASHFLOW_CSRF_SECRET by generating a random
    64-hex per-process secret. A pinned 32+ value is used as is with no
    warning. A short value is ignored and replaced by the per-process secret,
    and both cases warn once, here, so a boot logs at most one warning.
    """
    if _is_test_mode():
        return
    problem = _csrf_secret_startup_problem()
    if problem is not None:
        logging.getLogger(__name__).warning(
            f"qafloor startup: {problem}. Generating a random 64-hex "
            "per-process secret; set CASHFLOW_CSRF_SECRET to at least 32 "
            "characters to keep tokens stable across restarts."
        )


_CSRF_ENV_SECRET = _load_csrf_secret()
if len(_CSRF_ENV_SECRET) < 32:
    _CSRF_ENV_SECRET = ""
_CSRF_SECRET = _CSRF_ENV_SECRET or os.urandom(32).hex()

# Anonymous pre-session cookie: anchors the /login token to the visitor that
# fetched the form, so a token read from one visitor's /login is not usable
# with another visitor's cookies and cannot drive a login CSRF.
VISITOR_COOKIE = "qafloor_visit"
_VISITOR_COOKIE_SECONDS = 3600


def _csrf_token_for_subject(subject: str) -> str:
    """HMAC the session subject into that session's CSRF token."""
    return hmac.new(
        _CSRF_SECRET.encode("utf-8"),
        b"qafloor-csrf-v1:" + subject.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _visitor_set_cookie(visitor: str) -> str:
    """Set-Cookie for the anonymous pre-session cookie."""
    secure = "; Secure" if _cookie_secure() else ""
    return (
        f"{VISITOR_COOKIE}={visitor}; HttpOnly; SameSite=Strict; Path=/; "
        f"Max-Age={_VISITOR_COOKIE_SECONDS}{secure}"
    )


DIRECTOR_COOKIE = "cashflow_director"
_LOGIN_FAILS: dict[str, list[float]] = {}
# A separate per-IP budget for brute force. It has a much higher limit than
# the account budget so one account's failures cannot lock a shared proxy IP
# or every other account behind it.
_LOGIN_IP_FAILS: dict[str, list[float]] = {}
_LOGIN_IP_FAIL_LIMIT = 50
# Director sessions are records, not a bare membership set: each carries the
# absolute expiry the cookie's Max-Age advertises, so a cookie stops working
# even if the browser keeps it. Expired entries are pruned on every use.
_DIRECTOR_SESSIONS: dict[str, float] = {}
_DIRECTOR_SESSION_TTL_SECONDS = 3600
_LOGIN_FAIL_LIMIT = 10
_LOGIN_WINDOW_SECONDS = 300
_RATE_HITS: dict[str, list[float]] = {}
TENANT_COOKIE = "qafloor_tenant_session"
TENANT_ID_COOKIE = "qafloor_tenant_id"

def _rate_limited(key: str, limit: int = 60, window: float = 60.0) -> bool:
    now = time.time()
    hits = [t for t in _RATE_HITS.get(key, []) if now - t < window]
    hits.append(now); _RATE_HITS[key] = hits
    return len(hits) > limit


# --- login throttle, keyed by the account that is being signed in to ---------- #
# The old key was the client IP. Behind a shared proxy every customer shared
# one bucket, so one client could lock the director out. The key is now the
# account: the tenant email, or the director credential being attempted. A
# wrong guess is its own bucket, so one account's failures cannot touch
# another's. Counters are pruned and cleared on success.
def _prune_login_fails() -> None:
    now = time.monotonic()
    for key, hits in list(_LOGIN_FAILS.items()):
        alive = [t for t in hits if now - t < _LOGIN_WINDOW_SECONDS]
        if alive:
            _LOGIN_FAILS[key] = alive
        else:
            _LOGIN_FAILS.pop(key, None)


def _login_blocked(key: str) -> bool:
    _prune_login_fails()
    return len(_LOGIN_FAILS.get(key, ())) >= _LOGIN_FAIL_LIMIT


def _login_record_failure(key: str) -> None:
    now = time.monotonic()
    hits = [t for t in _LOGIN_FAILS.get(key, ()) if now - t < _LOGIN_WINDOW_SECONDS]
    hits.append(now)
    _LOGIN_FAILS[key] = hits


def _login_clear(key: str) -> None:
    _LOGIN_FAILS.pop(key, None)


def _prune_ip_fails() -> None:
    now = time.monotonic()
    for key, hits in list(_LOGIN_IP_FAILS.items()):
        alive = [t for t in hits if now - t < _LOGIN_WINDOW_SECONDS]
        if alive:
            _LOGIN_IP_FAILS[key] = alive
        else:
            _LOGIN_IP_FAILS.pop(key, None)


def _login_ip_blocked(ip_key: str) -> bool:
    _prune_ip_fails()
    return len(_LOGIN_IP_FAILS.get(ip_key, ())) >= _LOGIN_IP_FAIL_LIMIT


def _login_record_ip_failure(ip_key: str) -> None:
    now = time.monotonic()
    hits = [t for t in _LOGIN_IP_FAILS.get(ip_key, ()) if now - t < _LOGIN_WINDOW_SECONDS]
    hits.append(now)
    _LOGIN_IP_FAILS[ip_key] = hits


def _login_ip_key(handler) -> str:
    return "ip:" + handler.client_address[0]


def _login_key_for(form: dict[str, str]) -> str:
    """Stable account key for whichever login form the POST carries."""
    if form.get("email") or form.get("password"):
        email = form.get("email", "").strip().lower()
        return "tenant:" + email
    # The director credential is the account: a wrong guess is a different
    # account attempt, so spraying guesses cannot lock the real one out.
    return "director:" + _sha256_hex(form.get("director_token", ""))[:32]

def _tenant_store():
    db = os.environ.get("QAFLOOR_TENANT_DB", "")
    if not db:
        return None
    from cashflow.tenancy import TenantStore
    # The notifier reads SMTP from the environment per call, so a missing
    # configuration records a skip instead of raising. It holds no credentials
    # itself, so building one per store is cheap and safe.
    return TenantStore(db, notifier=HireNotifier())


_SHARED_SANDBOX_MANAGER = None


def _sandbox_data_wiper(tenant_id, *, reason, actor, is_demo):
    """Delete the tenant's app data and write its deletion receipt."""
    from cashflow.web import sandbox

    data_root = os.environ.get("QAFLOOR_TENANT_DATA_DIR")
    return sandbox.wipe_tenant_data(
        tenant_id,
        reason=reason,
        actor=actor,
        is_demo=is_demo,
        store=_tenant_store(),
        data_root=data_root,
    )


def _manager_configured() -> bool:
    """True when the portal is wired to the Manager service.

    The Manager holds the Northflank token and the model key. The portal holds
    neither, so the sandbox backend is the Manager's, not a local one.
    """
    if not os.environ.get("QAFLOOR_MANAGER_URL"):
        return False
    try:
        from cashflow.web.manager_client import load_private_key

        load_private_key()
    except Exception:  # noqa: BLE001 - a missing key is not a working Manager
        return False
    return True


def _build_sandbox_manager():
    """The process-wide sandbox backend: one project, one template.

    With a Manager configured, this is the Manager adapter: every create, list
    and wipe goes over the signed HTTP API and the token stays in the Manager.
    Without one, it is the local Northflank manager, the only path that exists
    before a Manager does.
    """
    from cashflow.web import sandbox

    if _manager_configured():
        from cashflow.web.manager_client import ManagerClient
        from cashflow.web.manager_sandbox import ManagerSandboxAdapter

        return ManagerSandboxAdapter(ManagerClient())

    token = os.environ.get("QAFLOOR_NORTHFLANK_TOKEN") or sandbox.read_demo_env(
        "QAFLOOR_NORTHFLANK_TOKEN")
    if not token:
        return None
    repo_root = Path(__file__).resolve().parents[3]
    template = sandbox.load_template(repo_root)
    client = sandbox.HttpNorthflankClient(token)
    state_path = os.environ.get("QAFLOOR_SANDBOX_STATE") or None
    return sandbox.SandboxManager(
        client,
        project=os.environ.get("QAFLOOR_SANDBOX_PROJECT", sandbox.PROJECT),
        template=template,
        state_path=state_path,
        data_wiper=_sandbox_data_wiper,
    )


def _set_shared_sandbox_manager(manager) -> None:
    """Install the manager the sweep and the director routes share."""
    global _SHARED_SANDBOX_MANAGER
    _SHARED_SANDBOX_MANAGER = manager


def _tenant_memory_for(tenant_id: str) -> dict | None:
        """The tenant's memory, read with the tenant (the same row the portal
        chat and the dashboard card read). A Telegram answer uses this, not a
        thread copy, so a new bot session starts from the same memory."""
        store = _tenant_store()
        if store is None:
            return None
        try:
            return store.memory_get(tenant_id)
        finally:
            store.close()


def _answer_tenant_text(tenant_id: str, text: str) -> str:
    """Answer one tenant text through the portal thread, brain and quota.

    This is the one answer path for the portal chat and for a Telegram bot:
    the same session key, the same preflight basis, the same tenant brain and
    the same daily quota. A refusal is a returned string, never an exception,
    so a bot channel cannot crash on a bad question.

    The tenant id comes from the bot's own row, never from the message.
    """
    session_key = f"tenant-{tenant_id}"
    try:
        record = qa_chat.load_conversation(session_key)
    except qa_chat.ChatStateError:
        return "Qa could not open the thread. Nothing was answered."
    basis = record.get("basis") if record else None
    basis_obj = preflight.PreflightBasis.from_dict(basis) if basis else None
    last = record.get("last_check") if record else None
    check_obj = (preflight.PreflightBasis.from_dict(last)
                 if last else basis_obj)
    if basis_obj is None or not basis_obj.ready:
        # Same refusal the portal gives before the minimum set is complete.
        missing = list(check_obj.missing) if check_obj else list(preflight.REQUIRED_METRICS)
        sentence = preflight.lock_sentence(check_obj)
        reply = qa_chat.ChatReply(
            text=sentence + " No credit was used.",
            refused=True,
            mode="deterministic",
        )
        try:
            qa_chat.append_messages(session_key, text, reply)
        except qa_chat.ChatStateError:
            return "Qa could not save the question. Nothing was answered."
        return reply.text

    brain = tenant_brain.summary(tenant_id)
    try:
        reply = qa_chat.answer(text, session_key=session_key, brain=brain,
                              tenant_id=tenant_id,
                              memory=_tenant_memory_for(tenant_id))
    except Exception:
        logger.exception("telegram answer failed for tenant %s", tenant_id)
        return "Qa could not produce an answer. Nothing was approved, rejected or sent."
    reply.basis = basis_obj.to_dict()
    try:
        qa_chat.append_messages(session_key, text, reply)
    except qa_chat.ChatStateError:
        return "Qa could not save the answer. Nothing was approved, rejected or sent."
    store = _tenant_store()
    if store is None:
        return reply.text
    try:
        try:
            store.consume_quota(tenant_id, 1)
            # The memory belongs to the tenant, so a bot answer writes it to
            # the same row the portal chat and the dashboard read.
            try:
                store.memory_remember(tenant_id, text)
            except Exception:
                logger.exception(
                    "telegram: tenant memory write failed for tenant %s", tenant_id)
        except QuotaExceeded:
            # Roll back the answer so a refusal is never charged.
            fresh = qa_chat.load_conversation(session_key)
            if fresh is not None:
                fresh["messages"] = fresh["messages"][:-2]
                qa_chat.save_conversation(session_key, fresh)
            return ("Daily Qa quota is exhausted for today. No answer was "
                    "delivered and no extra credit was used.")
    finally:
        store.close()
    return reply.text


# Response headers applied to every reply from this surface.  They close the
# header-hygiene findings of the ZAP baseline scan (clickjacking, CSP,
# permissions policy, cacheability, cross-origin isolation) and they are cheap:
# nothing in the page loads a cross-origin resource.
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self'; img-src 'self' data:; "
        "media-src 'self' blob:; form-action 'self'; frame-ancestors 'none'; "
        "base-uri 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(self), geolocation=()",
    "Cross-Origin-Embedder-Policy": "require-corp",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}


def director_session_value(token: str) -> str:
    """Derive the session cookie value from the Director credential.

    The cookie carries an HMAC of the token, never the token itself, so a leaked
    cookie is not the login credential.  Verification recomputes the digest and
    compares it in constant time.
    """
    return hmac.new(
        token.encode("utf-8"), b"cashflow-director-session", hashlib.sha256
    ).hexdigest()


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _configured_hash(raw_value: str, hash_env: str) -> str:
    configured = os.environ.get(hash_env, "").strip().lower()
    if len(configured) == 64 and all(c in "0123456789abcdef" for c in configured):
        return configured
    return _sha256_hex(raw_value) if raw_value else ""


def director_credential_hash() -> str:
    return _configured_hash(CASHFLOW_DIRECTOR_TOKEN, "CASHFLOW_DIRECTOR_TOKEN_HASH")


def verify_director_credential(supplied: str) -> bool:
    expected = director_credential_hash()
    return bool(supplied and expected and hmac.compare_digest(_sha256_hex(supplied), expected))


def verify_agent_credential(supplied_bearer: str) -> bool:
    if not supplied_bearer.startswith("Bearer "):
        return False
    supplied = supplied_bearer[7:]
    raw = os.environ.get("CASHFLOW_AGENT_TOKEN", "")
    expected_hash = _configured_hash(raw, "CASHFLOW_AGENT_TOKEN_HASH")
    return bool(supplied and expected_hash and hmac.compare_digest(_sha256_hex(supplied), expected_hash))


def mint_director_session() -> str:
    import secrets
    _prune_director_sessions()
    sid = secrets.token_urlsafe(24)
    _DIRECTOR_SESSIONS[sid] = time.time() + _director_session_ttl()
    sig = hmac.new(director_credential_hash().encode(), sid.encode(), hashlib.sha256).hexdigest()
    return f"{sid}.{sig}"


def director_session_valid(value: str) -> bool:
    sid, dot, sig = (value or "").partition(".")
    if not dot:
        return False
    expires = _DIRECTOR_SESSIONS.get(sid)
    if expires is None:
        return False
    if expires <= time.time():
        _DIRECTOR_SESSIONS.pop(sid, None)
        return False
    expected = hmac.new(director_credential_hash().encode(), sid.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def revoke_director_session(value: str) -> None:
    _DIRECTOR_SESSIONS.pop((value or "").partition(".")[0], None)


def parse_cookie_header(header: str) -> dict[str, str]:
    """Parse a ``Cookie: a=1; b=2`` request header into a dict."""
    jar: dict[str, str] = {}
    for part in (header or "").split(";"):
        name, sep, value = part.partition("=")
        if sep:
            jar[unquote(name.strip())] = unquote(value.strip())
    return jar

# Decision form re-rendered after an approval decision is saved.
DECISION_FORM_HTML = """\
    <form class="decision-form" method="post" action="/approval/@INVOICE_ID@">
      <p class="form-text">Approve the invoice so it can be dispatched for payment, or reject it.
      The decision is saved with this screen and re-shown below.</p>

      <div class="decision-group">
        <label class="pill">
          <input type="radio" name="decision" value="approve" checked>
          <span>Approve <small>send to dispatch</small></span>
        </label>
        <label class="pill">
          <input type="radio" name="decision" value="reject">
          <span>Reject <small>never dispatched</small></span>
        </label>
      </div>

      <div class="form-actions">
        <input class="field" type="hidden" name="csrf_token" value="@CSRF_TOKEN@">
        <input class="field" type="text" name="by" value="@BY@" hidden>
        <button class="btn btn--primary" type="submit">Save decision</button>
        <p class="form-hint">Decision saved to <code>data/approvals.json</code> and shown back on the next render.</p>
      </div>
    </form>
"""

# --------------------------------------------------------------------------- #
# persistence (stdlib json, atomic write)
# --------------------------------------------------------------------------- #
class ApprovalStore:
    """Persists one receipt per invoice: the saved decision and the resulting
    approval state change, e.g. PENDING_APPROVAL -> APPROVED."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._records: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            self._records = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self._records = {}

    def save(self, invoice_id: str, record: dict) -> None:
        self._records[invoice_id] = record
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(
            dir=str(self.path.parent), prefix=".approvals-", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._records, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)  # atomic on POSIX
        except BaseException:  # noqa: BLE001
            try:
                os.unlink(tmp)
            except OSError:  # noqa: BLE001
                pass
            raise

    def get(self, invoice_id: str) -> dict | None:
        return self._records.get(invoice_id)


# --------------------------------------------------------------------------- #
# session: one engine + one sample invoice + the persistence store
# --------------------------------------------------------------------------- #
class AppraisalSession:
    def __init__(self, approvals_file: Path, review: ReviewSession | None = None) -> None:
        self.engine = CashFlowEngine()
        self.invoice = sample_invoice()
        self.store = ApprovalStore(approvals_file)
        self.review = review if review is not None else ReviewSession()
        self._ensure_base_state()
        self._restore_saved_decision()
        self._decided = False
        self._lock = threading.Lock()
        # No token is stored here. The CSRF token for a request is derived
        # from the session that owns it (see Handler._csrf_subject), so the
        # process-wide token this class used to carry is gone: a token from
        # one session cannot be accepted for another.

    # -- lifecycle ---------------------------------------------------------- #
    def _ensure_base_state(self) -> None:
        """Drive the sample invoice through ingest -> risk -> draft -> hold so
        the screen always shows a PENDING_APPROVAL invoice with a real draft,
        the dynamic discount and the net amount. Idempotent: the engine is a
        plain in-memory object and this session is created once per server
        start, so the guard only matters across restart/reload cycles."""
        if self.invoice.id in self.engine.invoices:
            return
        self.engine.ingest(self.invoice)
        self.engine.risk_score(self.invoice, today=date.today())
        self.engine.draft(self.invoice, today=date.today())
        self.engine.hold(self.invoice)

    def _restore_saved_decision(self) -> None:
        rec = self.store.get(self.invoice.id)
        if rec and rec.get("status") in (Status.APPROVED, Status.REJECTED):
            # L11: route the restore through the engine so it lands in the
            # durable audit trail (was a bare attribute write, no audit entry).
            self.engine.restore_decision(
                self.invoice,
                rec["status"],
                approved_by=rec.get("approved_by", ""),
                source=str(self.store.path),
            )

    def decide(self, decision: str, by: str, *, actor_user_id: str = "",
               actor_email: str = "") -> dict:
        """Run the approval, persist the receipt, and return the rendered record.

        ``by`` is the signed-in actor's name or email.  When the caller knows
        the user record it also passes the id and email, so the receipt names
        the person rather than a typed label.
        """
        invoice = self.invoice
        if decision == "approve":
            self.engine.approve(invoice, by=by)
        else:
            self.engine.reject(invoice, by=by)

        rec = {
            "decision": decision,
            "status": invoice.status,
            "approved_by": by,
            "approved_by_user_id": actor_user_id,
            "approved_by_email": actor_email,
            "at": _now(),
            "audit": [
                entry
                for entry in self.engine.audit
                if entry["to"] in (Status.APPROVED, Status.REJECTED)
            ],
        }
        self.store.save(invoice.id, rec)
        return rec


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def html_escape(value: str) -> str:
    """HTML-escape a value for safe insertion into template output."""
    return html.escape(value, quote=True)


# --------------------------------------------------------------------------- #
# template rendering
# --------------------------------------------------------------------------- #
_FOOTER_PARTIAL = (TEMPLATES_DIR / "_footer.html").read_text(encoding="utf-8")


def render_template(name: str, **ctx) -> str:
    raw = (TEMPLATES_DIR / name).read_text(encoding="utf-8")
    # Shared footer partial: one source of truth for every static template.
    raw = raw.replace("@FOOTER@", _FOOTER_PARTIAL)
    # Repeatedly replace @TOKEN@ patterns until stable, to handle cases where
    # a value inserted by a later key contains @EARLIER_KEY@ patterns (e.g.
    # DECISION_FORM_HTML with @INVOICE_ID@ embedded, inserted after @INVOICE_ID@
    # was already processed in a single-pass dict-order iteration).
    for _ in range(20):
        old = raw
        for key, value in ctx.items():
            if value is None:
                continue
            raw = raw.replace(f"@{key}@", str(value))
        if raw == old:
            break
    return raw


def draft_list_html(draft_text: str) -> str:
    lines = [line for line in draft_text.split("\n") if line.strip()]
    items = "".join(f"<li>{html_escape(line)}</li>" for line in lines)
    return f'<ol class="draft-list">{items}</ol>'


def audit_list_html(audit: list[dict]) -> str:
    if not audit:
        return '<p class="muted">No decision recorded yet &mdash; approval is pending.</p>'
    rows = "".join(
        f'<li><strong>{html_escape(entry["to"])}</strong>'
        f'<span class="muted"> by {html_escape(entry.get("by", ""))} &mdash; '
        f'{html_escape(entry["detail"])}</span></li>'
        for entry in audit
    )
    return f'<ul class="audit-list">{rows}</ul>'


def _history_rows_html(rows: list[dict[str, str]]) -> str:
    """Render the /history table rows, escaped, newest first already applied."""
    if not rows:
        return ('<tr><td colspan="5" class="muted">No decisions recorded yet. '
                "The audit trail is empty.</td></tr>")
    parts = []
    for row in rows:
        parts.append(
            "<tr>"
            f'<td class="mono" data-label="When">{html_escape(row["at"])}</td>'
            f'<td data-label="Subject">{html_escape(row["subject"])}</td>'
            f'<td><span class="badge" data-label="Decision">{html_escape(row["decision"])}</span></td>'
            f'<td data-label="Approved by">{html_escape(row["actor"])}</td>'
            f'<td class="muted" data-label="Detail">{html_escape(row["detail"])}</td>'
            "</tr>"
        )
    return "".join(parts)


# --------------------------------------------------------------------------- #
# HTTP handler
# --------------------------------------------------------------------------- #

def _multipart_boundary(content_type: str) -> bytes | None:
    """The boundary of a multipart/form-data content type, or None."""
    match = re.search(r'boundary\s*=\s*(?:"([^"]*)"|([^;]+))', content_type, re.I)
    if not match:
        return None
    value = match.group(1) if match.group(1) is not None else match.group(2)
    value = (value or "").strip()
    return value.encode("latin-1") if value else None


def _disposition_param(value: str, key: str) -> str | None:
    """One quoted parameter from a Content-Disposition value, or None."""
    match = re.search(
        rf'(?:^|;)\s*{re.escape(key)}\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([^;]*))',
        value, re.I,
    )
    if not match:
        return None
    if match.group(1) is not None:
        return re.sub(r"\\(.)", r"\1", match.group(1))
    return match.group(2).strip()


def _parse_multipart_body(
    raw: bytes, content_type: str
) -> tuple[dict[str, str], str, bytes, bool] | None:
    """Split a multipart body into fields, the file name, the file bytes and a flag.

    The body is split on its boundary instead of being handed to a MIME parser
    that builds a tree with one entry per line, so a large file costs a couple
    of copies of its bytes and not one object per row. That is the difference
    between an upload the live service survives and one that takes it down.
    """
    boundary = _multipart_boundary(content_type)
    if boundary is None:
        return None
    # The body may start with the delimiter itself, before any preamble.
    opening = b"--" + boundary
    started = raw.startswith(opening)
    if started:
        raw = raw[len(opening):]
        if raw.startswith(b"\r\n"):
            raw = raw[2:]
        elif raw.startswith(b"\n"):
            raw = raw[1:]
    delimiter = re.compile(rb"(?:\r\n|\n)--" + re.escape(boundary))
    segments = delimiter.split(raw)
    if not segments:
        return None
    parts = segments if started else segments[1:]

    fields: dict[str, str] = {}
    filename = ""
    payload = b""
    saw_file = False
    for segment in parts:
        if segment.startswith(b"--"):
            break  # the closing delimiter
        if segment.startswith(b"\r\n"):
            segment = segment[2:]
        elif segment.startswith(b"\n"):
            segment = segment[1:]
        head, separator, body = segment.partition(b"\r\n\r\n")
        if not separator:
            head, separator, body = segment.partition(b"\n\n")
            if not separator:
                continue
        disposition = ""
        for line in head.decode("utf-8", "replace").split("\r\n"):
            if line.lower().startswith("content-disposition:"):
                disposition = line
                break
        if not disposition:
            for line in head.decode("utf-8", "replace").split("\n"):
                if line.lower().startswith("content-disposition:"):
                    disposition = line
                    break
        name = _disposition_param(disposition, "name")
        part_filename = _disposition_param(disposition, "filename")
        if part_filename is not None:
            saw_file = True
            filename = part_filename
            payload = body
        elif name is not None:
            fields[name] = body.decode("utf-8-sig", errors="replace")
    if not saw_file:
        return fields, filename, payload, False
    return fields, filename, payload, True

class Handler(BaseHTTPRequestHandler):
    session: AppraisalSession = None  # set by Server.launch
    _tenant_principal = None
    # Do not advertise the interpreter and its patch level in the Server header.
    server_version = "CashFlowEngine"
    sys_version = ""

    # -- helpers ------------------------------------------------------------ #
    def _send(self, status: int, body: bytes | str, content_type: str = "text/html; charset=utf-8",
              csp: str | None = None, headers: dict[str, str] | None = None,
              cookies: list[str] | None = None) -> None:
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for value in cookies or []:
            self.send_header("Set-Cookie", value)
        for name, value in SECURITY_HEADERS.items():
            if name == "Content-Security-Policy" and csp is not None:
                value = csp
            self.send_header(name, value)
        if headers:
            for name, value in headers.items():
                self.send_header(name, value)
        self.end_headers()
        # HEAD mirrors GET headers (including Content-Length) with no body.
        # Without do_HEAD, BaseHTTPRequestHandler answers 501, which health
        # checkers and link unfurlers read as a dead site.
        if self.command != "HEAD":
            self.wfile.write(body)

    def _read_form(self) -> dict[str, str]:
        length = min(int(self.headers.get("Content-Length") or 0), 65536)
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""
        out: dict[str, str] = {}
        for pair in raw.split("&"):
            if "=" in pair:
                key, _, value = pair.partition("=")
                # DEF-3: percent-decode form input so Arabic names are not stored
                # as raw %D8%A7… but as proper text.
                out[key] = unquote(value.replace("+", " "))
        return out

    def _redirect(self, location: str, status: int = 302) -> None:
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()

    # -- routing ------------------------------------------------------------ #
    def do_GET(self) -> None:  # noqa: N802 (matches http.server)
        path = urlparse(self.path).path
        if path == "/health":
            # Platform liveness probe: always 200 while the process answers.
            status, body = liveness_response()
            self._send(status, body, "text/plain; charset=utf-8")
        elif path == "/ready":
            # Serving readiness: 200 while the tenant DB and audit are usable.
            # The expiry sweep is reported by /health, never this path, so a
            # sweep that cannot run does not restart the platform.
            status, body = readiness_response()
            self._send(status, body, "text/plain; charset=utf-8")
        elif path == "/import":
            # The import is a POST-only state-free preview; GET must not
            # accept a file or imply a read endpoint.
            self._send(
                405,
                "<html><body><h1>405 method not allowed</h1>"
                "<p>Import uses POST /import with a signed-in tenant session.</p>"
                "</body></html>",
                headers={"Allow": "POST"},
            )
        elif path == "/agent/status":
            auth = self._agent_status_auth()
            if auth is None:
                # No run data of any kind on an unauthenticated reply.
                self._send_json(401, {"ok": False, "reason": "Sign in to see agent status."})
                return
            mode, principal, session_key = auth
            from cashflow import mcp_server
            try:
                # The state file is the caller's own: a tenant never reads
                # the operator or another tenant's run history.
                state = mcp_server.load_state(session_key)
                activity = state.get("agent_activity", [])
            except Exception:
                activity = []
            last = activity[-1] if activity else {}
            prepare_entries = [e for e in activity if e.get("action") == "prepare"]
            model_entry = prepare_entries[-1] if prepare_entries else last
            model_connected = bool(model_entry.get("model_connected"))
            payload = {
                "ok": bool(activity),
                "actor": "Qa Nous Solar agent" if model_connected else ("Qa mock Solar, not connected" if model_entry.get("model_mock") else "Qa deterministic harness"),
                "model_lane": model_entry.get("model_lane") or "deterministic harness, Nous model lane not connected",
                "model_connected": model_connected,
                "model_mock": bool(model_entry.get("model_mock")),
                "model": model_entry.get("model", "") if (model_connected or model_entry.get("model_mock")) else "",
                "model_reasoning": model_entry.get("model_reasoning", "") if (model_connected or model_entry.get("model_mock")) else "",
                "model_draft": model_entry.get("model_draft", "") if (model_connected or model_entry.get("model_mock")) else "",
                "tools": ["forecast", "actions", "prepare", "simulate"],
                "can_approve": False,
                "run_id": last.get("run_id", ""), "last_run_at": last.get("at", ""),
                "pack_id": last.get("pack_id", ""), "content_hash": last.get("content_hash", ""),
                "activity": activity[-6:],
            }
            # With a valid tenant session, report that tenant's brain status.
            # No key, never the key.
            if mode == "tenant" and principal is not None:
                try:
                    brain = tenant_brain.summary(principal["tenant_id"])
                except Exception:
                    brain = None
                payload["tenant_brain"] = {
                    "connected": bool(brain and brain.connected),
                    "state": brain.state if brain else "not_connected",
                    "provider": brain.provider_name if brain else "",
                    "model": brain.model if brain else "",
                    "masked_key": brain.masked_key if brain else "",
                    "last_checked_at": brain.last_checked_at if brain else None,
                    "reason": ((brain.reason or brain.last_error) if brain
                               else "No tenant model brain is connected."),
                }
            self._send_json(200, payload)
        elif path == "/room":
            self.handle_room_get()
        elif path == "/room/agent":
            self.handle_agent_get()
        elif path == "/portal":
            self.handle_portal_room_get()
        elif path == "/chat":
            self.handle_chat_get()
        elif path == "/hire":
            self.handle_hire_get()
        elif path == "/signup":
            self.handle_signup_get()
        elif path == "/checkout":
            self.handle_checkout_get()
        elif path == "/hiring":
            self.handle_hiring_get()
        elif path == "/demo/birth":
            self.handle_demo_birth_get()
        elif path == "/export":
            self.handle_export_get()
        elif path == "/agent/test":
            # A GET must not run a provider call. The Test button posts.
            self._send(405, "<html><body><h1>405 method not allowed</h1>"
                           "<p>Use the Test connection button on the Agent page.</p>"
                           "</body></html>", headers={"Allow": "POST"})
        elif path == "/settings":
            self.handle_settings_get()
        elif path == "/history":
            self.handle_history_get()
        elif path == "/demo":
            self.handle_demo_get()
        elif path == "/demo/chain":
            chain_demo_mod.handle_chain_demo_get(self)
        elif path.startswith("/demo/chain/run/"):
            chain_demo_mod.handle_chain_run_get(self, path[len("/demo/chain/run/"):])
        elif path == "/terms":
            self.handle_legal_get("terms")
        elif path == "/privacy":
            self.handle_legal_get("privacy")
        elif path == "/preflight/template.csv":
            # The template is a static file. It needs a tenant session so a
            # stranger cannot enumerate the route, and it spends no credit.
            principal = self._signed_in_tenant()
            if principal is None:
                self._send_401("Sign in to continue.")
                return
            self._send(200, preflight.TEMPLATE_CSV, "text/csv; charset=utf-8",
                       headers={"Content-Disposition":
                                'attachment; filename="qafloor-preflight-template.csv"'})
            return
        elif path.startswith("/approval/"):
            self.handle_approval_get(path.split("/", 2)[2])
        elif path == REVIEW_PREFIX or path.startswith(REVIEW_PREFIX + "/"):
            self.handle_review_get(path)
        elif path == "/invite":
            self._send(200, admin_invites.invite_landing_page())
        elif path == "/invite/accept":
            self.handle_invite_accept_get()
        elif path == "/admin/invites":
            self.handle_admin_invites_get()
        elif path == "/logout":
            # GET is refused: sign out is a state change and needs the form's
            # CSRF token. The POST route is do_POST -> handle_logout_post.
            self._send(
                403,
                "<html><body><h1>403 forbidden</h1>"
                "<p>Sign out requires the confirmation form. "
                "Use the Sign out button on the page.</p>"
                "</body></html>",
            )
            return
        elif path == "/login":
            if self.command == "POST":
                self.handle_login_post()
            else:
                self.handle_login_get()
        elif path in ("/terms", "/privacy"):
            # Legal pages are static and read-only: a POST must not render them.
            self._send(405, "<html><body><h1>405 method not allowed</h1>"
                           "<p>Use GET for the terms and privacy pages.</p>"
                           "</body></html>",
                       headers={"Allow": "GET"})
        elif path == "/dashboard" or path.startswith("/dashboard/"):
            if self._signed_in_tenant() is not None:
                self._redirect("/room")
            else:
                # An anonymous deep link lands on the sign-in page, not on a
                # bare 401 shell: the page carries both forms and the demo.
                self._redirect("/login")
        elif path.lstrip("/") in LANDING_ROOT_FILES:
            self._serve_landing_root_file(path.lstrip("/"))
        elif path.startswith("/assets/"):
            self._serve_landing_asset(path[len("/assets/") :])
        elif path.startswith("/static/"):
            self.serve_static(path[len("/static/"):])
        elif path in ("/", "/index.html"):
            self._serve_landing_index()
        else:
            self._send(404, b"<html><body><h1>404 not found</h1></body></html>")

    def do_HEAD(self) -> None:  # noqa: N802 (matches http.server)
        # Same routing and headers as GET; _send suppresses the body and
        # /logout skips its side effect, so probes cannot change state.
        self.do_GET()

    def do_POST(self) -> None:  # noqa: N802 (matches http.server)
        path = urlparse(self.path).path
        if path == "/agent/telegram/save":
            self.handle_agent_telegram_save()
            return
        if path == "/agent/telegram/test":
            self.handle_agent_telegram_test()
            return
        if path == "/agent/telegram/send":
            self.handle_agent_telegram_send()
            return
        if path == "/agent/telegram/create":
            self.handle_agent_telegram_create()
            return
        if path == "/agent/telegram/create/poll":
            self.handle_agent_telegram_create_poll()
            return
        if path == "/agent/telegram/check":
            self.handle_agent_telegram_check()
            return
        if path == "/agent/test":
            self.handle_agent_test()
            return
        if path.startswith("/agent/"):
            self.handle_agent_post(path[len("/agent/"):])
        elif path == "/import":
            self.handle_import_post()
        elif path.startswith("/room/"):
            self.handle_room_post(path[len("/room/"):])
        elif path.startswith("/portal/"):
            self.handle_room_post(path[len("/portal/"):])
        elif path.startswith("/approval/"):
            self.handle_approval_post(path.split("/", 2)[2])
        elif path == REVIEW_PREFIX or path.startswith(REVIEW_PREFIX + "/"):
            self.handle_review_post(path)
        elif path == "/invite/accept":
            self.handle_invite_accept()
        elif path == "/preflight/upload":
            self.handle_preflight_upload()
        elif path == "/files/upload":
            self.handle_files_upload()
        elif path == "/files/confirm":
            self.handle_files_confirm()
        elif path == "/files/correct":
            self.handle_files_correct()
        elif path == "/files/sample":
            self.handle_files_sample()
        elif path == "/admin/invites":
            self.handle_admin_invites_post()
        elif path == "/voice/answer":
            self.handle_voice_answer()
        elif path == "/chat":
            self.handle_chat_post()
        elif path == "/chat/new-session":
            self.handle_chat_new_session()
        elif path == "/demo/chain/run":
            chain_demo_mod.handle_chain_run(self)
        elif path.startswith("/demo/chain/run/") and path.endswith("/approve"):
            chain_demo_mod.handle_chain_approve(self, path[len("/demo/chain/run/"):-len("/approve")])
        elif path == "/hire":
            self.handle_hire_post()
        elif path == "/signup":
            self.handle_signup_post()
        elif path == "/demo/clock":
            self.handle_demo_clock_post()
        elif path == "/demo/action":
            self.handle_demo_action_post()
        elif path == "/settings":
            self.handle_settings_post()
        elif path == "/settings/test":
            self.handle_settings_test()
        elif path == "/settings/remove":
            self.handle_settings_remove()
        elif path == "/login":
            self.handle_login_post()
        elif path == "/api/sandbox/create":
            self.handle_sandbox_create()
        elif path == "/api/sandbox/wipe":
            self.handle_sandbox_wipe()
        elif path == "/logout":
            self.handle_logout_post()
        elif path in ("/terms", "/privacy"):
            # Legal pages are static and read-only: a POST must not render them.
            self._send(405, "<html><body><h1>405 method not allowed</h1>"
                           "<p>Use GET for the terms and privacy pages.</p>"
                           "</body></html>",
                       headers={"Allow": "GET"})
        else:
            self._send(404, b"<html><body><h1>404 not found</h1></body></html>")


    def handle_logout_post(self) -> None:
        """POST /logout: revoke the signed-in sessions and expire the cookies."""
        form = self._read_form()
        if not self._require_csrf(form):
            return
        cookies = self._cookies()
        tenant_token = cookies.get(TENANT_COOKIE, "")
        tenant_id = cookies.get(TENANT_ID_COOKIE, "")
        if tenant_token and tenant_id:
            store = _tenant_store()
            if store is not None:
                try:
                    store.revoke_session(tenant_token)
                finally:
                    store.close()
        revoke_director_session(cookies.get(DIRECTOR_COOKIE, ""))
        # The response must start before any Set-Cookie header, or the status
        # line lands after the headers and browsers see a malformed reply.
        self.send_response(303)
        self.send_header("Location", "/login")
        self.send_header("Content-Length", "0")
        self._clear_session_cookies()
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()

    # -- agent HTTP bridge (test deployment) ------------------------------ #
    def _send_json(self, status, obj):
        self._send(status, json.dumps(obj), "application/json; charset=utf-8")

    def handle_agent_post(self, action):
        """Authenticated agent bridge sharing portal state. No approval route.

        Bearer CASHFLOW_AGENT_TOKEN required. Actions mirror the four MCP
        tools only: forecast, actions, prepare, simulate. Director approval
        stays portal only. State is the same file the room reads, so on a
        persistent host agent and portal share it; on serverless /tmp it is
        ephemeral per instance and labelled as such in docs.
        """
        if _rate_limited(f"agent:{self.client_address[0]}", 60, 60):
            self._send_json(429, {"ok": False, "reason": "Rate limited."}); return
        supplied = self.headers.get("Authorization", "")
        tenant_id = self.headers.get("X-Tenant-Id", "")
        session_key = None
        actor = None
        store = _tenant_store()
        if store is not None and tenant_id:
            token = supplied.removeprefix("Bearer ").strip()
            try:
                principal = store.authorize(token, tenant_id, "viewer")
                actor = {
                    "tenant_id": tenant_id,
                    "user_id": principal.get("user_id", ""),
                    "email": principal.get("email", ""),
                    "role": principal.get("role", ""),
                }
                store.consume_quota(tenant_id, 1, session_token=token)
            except Exception:
                store.close()
                # Generic text: the exception class is internal detail and
                # must not reach the browser.
                self._send_json(403, {"ok": False, "reason": "Tenant agent denied."})
                return
            store.close()
            session_key = f"tenant-{tenant_id}"
        else:
            if not verify_agent_credential(supplied):
                self._send_json(401, {"ok": False, "reason": "Agent token required."})
                return
        length = min(int(self.headers.get("Content-Length") or 0), 65536)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            self._send_json(400, {"ok": False, "reason": "JSON body required."})
            return
        from cashflow import mcp_server
        model_meta = None
        if action == "forecast":
            result = mcp_server.run_forecast(str(payload.get("scenario", "late_30")))
        elif action == "actions":
            result = mcp_server.list_actions()
        elif action == "prepare":
            model_meta = None
            if session_key and tenant_id:
                brain = tenant_brain.summary(tenant_id)
                if brain is not None and brain.connected:
                    if not payload.get("action_id"):
                        from cashflow.qa_model import choose_action
                        key = tenant_brain.api_key_for_call(tenant_id) or ""
                        base = mcp_server.run_forecast("base")
                        late = mcp_server.run_forecast("late_30")
                        actions = mcp_server.list_actions()
                        model_meta = choose_action(
                            base, late, actions,
                            api_key=key or None,
                            base_url=brain.base_url,
                            model=brain.model,
                        )
                        model_meta["provider"] = brain.provider
                        payload["action_id"] = model_meta["action_id"]
                elif brain is not None:
                    # Saved but not validated: deterministic, no model call.
                    actions = mcp_server.list_actions()
                    ids = [str(a.get("action_id", "")) for a in actions.get("actions", [])]
                    wanted = "confirm_payment_date" if "confirm_payment_date" in ids else (ids[0] if ids else "")
                    model_meta = {
                        "connected": False, "mock": False, "model": brain.model,
                        "provider": brain.provider, "base_url": brain.base_url,
                        "lane": "deterministic harness, tenant brain not verified",
                        "action_id": wanted,
                        "reasoning": "", "draft": "",
                        "reason": "Tenant brain is saved but not verified; deterministic answer used.",
                    }
                    payload["action_id"] = wanted
                else:
                    # No brain at all: still deterministic, no model call.
                    if not payload.get("action_id"):
                        actions = mcp_server.list_actions()
                        ids = [str(a.get("action_id", "")) for a in actions.get("actions", [])]
                        wanted = ("confirm_payment_date"
                                  if "confirm_payment_date" in ids else (ids[0] if ids else ""))
                        payload["action_id"] = wanted
                    model_meta = {
                        "connected": False, "mock": False, "model": "",
                        "provider": "", "base_url": "",
                        "lane": "deterministic harness, no tenant brain",
                        "action_id": str(payload.get("action_id", "")),
                        "reasoning": "", "draft": "",
                        "reason": "No tenant model brain is connected; "
                                  "deterministic answer used.",
                    }
            result = mcp_server.prepare_pack(
                str(payload.get("action_id", "")), session_key=session_key,
                tenant_id=tenant_id or None, actor=actor)
            if result.get("ok"):
                try:
                    from cashflow.notify import notify_pack_ready
                    notify_pack_ready(pack_id=result["pack_id"], content_hash=result.get("content_hash", ""))
                except Exception:
                    pass
        elif action == "simulate":
            result = mcp_server._simulate_send(
                str(payload.get("pack_id", "")), session_key,
                actor_fields=actor or {}, tenant_id=tenant_id or None)
        else:
            self._send_json(404, {"ok": False, "reason": "Unknown agent action. No approval route exists for agents."})
            return
        try:
            mcp_server.record_agent_activity(action, result, session_key=session_key, run_id=self.headers.get("X-Qa-Run-Id", ""), model_meta=model_meta)
        except Exception:
            pass
        self._send_json(200 if result.get("ok") else 409, result)

    def _send_401(self, message: str, link: str = "/login",
                  link_label: str = "Sign in") -> None:
        """Send a 401 page with one shared shell.

        The live screens QA found the gate pages carried no viewport meta and
        no title, so a phone rendered them at 980 px and the tab title was
        meaningless. Every refusal now uses this shell: viewport, a real
        title, a plain sentence and a way back to sign in. Status stays 401.
        """
        self._send(
            401,
            render_template(
                "401.html",
                MESSAGE=message,
                LINK=link,
                LINK_LABEL=link_label,
            ),
        )

    # -- auth and CSRF gates ------------------------------------------------- #
    def _cookies(self) -> dict[str, str]:
        return parse_cookie_header(self.headers.get("Cookie", ""))

    def _cookie(self, name: str) -> str:
        """Read one cookie value by name."""
        return self._cookies().get(name, "")

    def _csrf_subject(self) -> str | None:
        """The session that owns this request, as a CSRF subject string.

        Precedence: a signed-in tenant (bound to their session token, which
        rotates on every login), then a signed-in director (bound to their
        session id), then the anonymous visitor cookie. The subject is what
        the token is HMAC'd with, so a token minted for one session never
        validates for another, and a page fetched by an anonymous visitor
        carries only that visitor's token.
        """
        cookies = self._cookies()
        tenant_token = self._cookie(TENANT_COOKIE)
        tenant_id = cookies.get(TENANT_ID_COOKIE, "")
        principal = self._tenant_principal
        if principal is not None and tenant_token:
            return "tenant:" + tenant_token
        if tenant_token and tenant_id:
            store = _tenant_store()
            if store is not None:
                try:
                    if store.authorize(tenant_token, tenant_id, "viewer") is not None:
                        return "tenant:" + tenant_token
                except Exception:
                    pass
                finally:
                    store.close()
        director = self._cookie(DIRECTOR_COOKIE)
        if director and director_session_valid(director):
            return "director:" + director
        visitor = self._cookie(VISITOR_COOKIE)
        if visitor:
            return "visit:" + visitor
        return None

    def _csrf(self) -> str:
        """The CSRF token for the session that owns this request, or ''."""
        subject = self._csrf_subject()
        return _csrf_token_for_subject(subject) if subject else ""

    def _director_authenticated(self, required_role: str = "director") -> bool:
        """True when the request carries a Director session cookie that matches
        the configured credential digest.  Sends 401 and returns False when not.
        """
        cookies = self._cookies()
        if cookies.get(TENANT_COOKIE) and cookies.get(TENANT_ID_COOKIE):
            store = _tenant_store()
            if store is not None:
                try:
                    principal = store.authorize(cookies[TENANT_COOKIE], cookies[TENANT_ID_COOKIE], required_role)
                    self._tenant_principal = principal
                    return True
                except Exception:
                    self._send_401("Tenant session invalid, expired, or role too low.")
                    return False
                finally:
                    store.close()
        expected_hash = director_credential_hash()
        supplied = cookies.get(DIRECTOR_COOKIE, "")
        if not expected_hash or not supplied:
            # Role-agnostic: the visitor may be a tenant or a director and
            # neither is told the other's credential is required.
            self._send_401("Sign in to continue.")
            return False
        if not director_session_valid(supplied):
            self._send_401("Sign in to continue.")
            return False
        return True

    # -- sandbox lifecycle (lane B) -----------------------------------------
    def _sandbox_manager(self):
        """The shared manager: one instance for the sweep and the director routes.

        A manager per request would keep its own record set and overwrite the
        state file; the sweep must see sandboxes a request created.
        """
        global _SHARED_SANDBOX_MANAGER
        if _SHARED_SANDBOX_MANAGER is None:
            _SHARED_SANDBOX_MANAGER = _build_sandbox_manager()
        if _SHARED_SANDBOX_MANAGER is None:
            raise RuntimeError("Northflank token is not set")
        return _SHARED_SANDBOX_MANAGER

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode() or "{}"
        return json.loads(raw)

    def handle_sandbox_status(self) -> None:
        if not self._director_authenticated():
            return
        try:
            from cashflow.web import sandbox

            manager = self._sandbox_manager()
            self._send_json(
                200,
                {
                    "project": manager.project,
                    "live": manager.live_count(),
                    "max_alive": manager.max_alive,
                    "judge_ready": manager.judge_ready,
                    "sandboxes": [sandbox.record_dict(r) for r in manager.list()],
                },
            )
        except Exception as exc:
            self._send_json(503, {"error": str(exc)})

    def handle_sandbox_create(self) -> None:
        if not self._director_authenticated():
            return
        try:
            from cashflow.web import sandbox

            body = self._read_json_body()
            manager = self._sandbox_manager()
            record = manager.create(
                customer_id=body["customer_id"],
                hire_id=body.get("hire_id"),
                demo=bool(body.get("demo")),
                plan=body.get("plan", sandbox.PLAN_1GB),
            )
            self._send_json(201, sandbox.record_dict(record))
        except KeyError as exc:
            self._send_json(400, {"error": f"missing field {exc}"})
        except sandbox.SandboxCapacityError as exc:
            self._send_json(409, {"error": str(exc)})
        except Exception as exc:
            self._send_json(502, {"error": str(exc)})

    def handle_sandbox_wipe(self) -> None:
        if not self._director_authenticated():
            return
        try:
            from cashflow.web import sandbox

            body = self._read_json_body()
            manager = self._sandbox_manager()
            hire_ends_at = body.get("hire_ends_at")
            if isinstance(hire_ends_at, str):
                hire_ends_at = sandbox._parse_iso(hire_ends_at)
            receipt = manager.wipe(
                body["tenant_id"],
                reason=body.get("reason", "hire_expired"),
                hire_ends_at=hire_ends_at,
                is_demo=bool(body.get("is_demo")),
                actor=body.get("actor", "director"),
                sandbox_id=body.get("sandbox_id"),
            )
            self._send_json(200, receipt)
        except KeyError as exc:
            self._send_json(400, {"error": f"missing field {exc}"})
        except sandbox.WipeRefused as exc:
            self._send_json(403, {"error": str(exc)})
        except Exception as exc:
            self._send_json(502, {"error": str(exc)})

    # -- /agent/status authorization ------------------------------------------ #
    def _agent_status_auth(self) -> tuple[str, dict | None, str | None] | None:
        """Who may read /agent/status, and which state file is theirs.

        A signed-in tenant reads only their own tenant state (cookie session,
        or tenant session token in the Authorization header; the token names
        its own tenant and a mismatched X-Tenant-Id is refused). A valid
        operator agent token reads the shared operator state. Everything
        else is refused before any run data is loaded.
        """
        cookies = self._cookies()
        tenant_cookie = cookies.get(TENANT_COOKIE, "")
        tenant_id_cookie = cookies.get(TENANT_ID_COOKIE, "")
        bearer = self.headers.get("Authorization", "")
        token = bearer[7:].strip() if bearer.startswith("Bearer ") else ""
        # The header is only a lookup key for a bearer token; the token must
        # itself belong to that tenant, so it cannot name someone else's.
        tenant_id_header = self.headers.get("X-Tenant-Id", "")

        store = _tenant_store()
        try:
            if tenant_cookie and tenant_id_cookie and store is not None:
                try:
                    principal = store.authorize(tenant_cookie, tenant_id_cookie, "viewer")
                except Exception:
                    principal = None
                if principal is not None:
                    self._tenant_principal = principal
                    return "tenant", principal, f"tenant-{principal['tenant_id']}"
            if token and store is not None:
                # A tenant session token presented as a bearer. The token
                # names its own tenant; a different X-Tenant-Id is refused,
                # never used to read someone else's state.
                token_tenant = store.tenant_id_for_session(token)
                if token_tenant is not None:
                    if tenant_id_header and tenant_id_header != token_tenant:
                        return None
                    try:
                        principal = store.authorize(token, token_tenant, "viewer")
                    except Exception:
                        principal = None
                    if principal is not None:
                        self._tenant_principal = principal
                        return "tenant", principal, f"tenant-{principal['tenant_id']}"
            if token and verify_agent_credential(bearer):
                return "operator", None, None
        finally:
            if store is not None:
                store.close()
        return None

    def _csrf_token(self, form: dict[str, str]) -> str:
        """The submitted token: the form field or the X-CSRF-Token header."""
        return form.get("csrf_token", "") or self.headers.get("X-CSRF-Token", "")

    def _csrf_matches(self, supplied: str) -> bool:
        expected = self._csrf()
        # The chat page carries the chat-scoped token (derived from the
        # tenant session token), which is just as session-bound as this one.
        # Accept either so a form posted from the chat page validates.
        chat_expected = qa_chat.csrf_for_session(
            self._cookies().get(TENANT_COOKIE, "")
        )
        if not supplied or not (expected or chat_expected):
            return False
        if expected and hmac.compare_digest(supplied, expected):
            return True
        return bool(chat_expected) and hmac.compare_digest(supplied, chat_expected)

    def _csrf_valid(self, form: dict[str, str]) -> bool:
        """True when the submitted token belongs to the session that owns this request.

        Sends 403 and returns False otherwise. The expected token is derived
        from the current session (tenant session token, director session id
        or visitor cookie), so a token read from another session's page --
        including the anonymous /login page -- never validates. Called only
        after the auth gate, so a cross-origin POST without the token never
        reaches a mutation.
        """
        if self._csrf_matches(self._csrf_token(form)):
            return True
        self._send(
            403,
            '<html><body><h1>403 forbidden</h1>'
            '<p>Missing or invalid CSRF token. Reload the page and try again.</p>'
            '</body></html>',
        )
        return False

    # -- approval GET ----------------------------------------------------- #
    def handle_approval_get(self, invoice_id: str) -> None:
        if not self._require_operator_only():
            return

        invoice = self.session.invoice
        if invoice.id != invoice_id:
            self._send(
                404,
                "<html><body><h1>404: unknown invoice {}</h1></body></html>".format(
                    html_escape(repr(invoice_id))
                ),
            )
            return

        # The session drives the lifecycle at startup; the screen only reads the
        # engine state (PENDING_APPROVAL by default), then the approve/reject
        # step moves it to APPROVED or REJECTED and persists the receipt.
        decision_record = self.session.store.get(invoice.id)
        saved = (
            decision_record
            if decision_record and decision_record.get("status") in (Status.APPROVED, Status.REJECTED)
            else None
        )

        ctx = {
            "APP_TITLE": "CashFlowEngine — Approval screen",
            "INVOICE_ID": invoice.id,
            "SUPPLIER": invoice.supplier,
            "CLIENT": invoice.client,
            "CURRENCY": invoice.currency,
            "AMOUNT": f'{invoice.base_amount:,.2f} {invoice.currency}',
            "DUE_DATE": invoice.due_date.isoformat(),
            "DAYS_OVERDUE": str(invoice.days_overdue),
            "DISCOUNT_RATE": f'{invoice.discount_rate:.1f}%',
            "DISCOUNT_AMOUNT": f'{invoice.discount_amount:,.2f} {invoice.currency}',
            "NET_AMOUNT": f'{invoice.net_amount:,.2f} {invoice.currency}',
            "DRAFT": draft_list_html(invoice.draft_text),
            "STATUS": invoice.status,
            "DECISION": saved["decision"].title() if saved else "Pending",
            "DECISION_BY": saved["approved_by"] if saved else "—",
            "DECISION_AT": saved["at"] if saved else "—",
            "DECISION_BODY": (
                DECISION_FORM_HTML.replace("@BY@", "manager-1")
                .replace("@CSRF_TOKEN@", self._csrf())
                if not saved
                else (
                    '<p class="saved-note">Decision saved: <span class="badge badge--{}">'
                    '{}</span> by <strong>{}</strong> at {}. The invoice now sits at {}.</p>'.format(
                        html_escape(invoice.status),
                        html_escape(invoice.status),
                        html_escape(saved["approved_by"]),
                        html_escape(saved["at"]),
                        html_escape(invoice.status),
                    )
                )
            ),
            "AUDIT": audit_list_html(saved["audit"] if saved else []),
            "SAVED": saved is not None,
        }
        body = render_template("approval.html", **ctx).encode("utf-8")
        self._send(200, body)

    # -- approval POST ---------------------------------------------------- #
    def handle_approval_post(self, invoice_id: str) -> None:
        # Gate order: authentication, then CSRF, then input validation, and only
        # then the double-submit lock.  Nothing is mutated before all three pass.
        # Operator-only: a tenant director is refused before the form is read.
        if not self._require_operator_only():
            return

        form = self._read_form()
        if not self._csrf_valid(form):
            return

        decision = form.get("decision", "").lower()
        by, by_user, by_email = self._approval_actor(form)
        if decision not in ALLOWED_DECISIONS:
            self._send(
                400,
                "<html><body><h1>400 bad decision: {}</h1>"
                "<p>Expected <code>approve</code> or <code>reject</code>.</p>"
                "</body></html>".format(html_escape(repr(decision))),
            )
            return

        with self.session._lock:
            if self.session._decided:
                self._send(
                    409,
                    '<html><body><h1>409 double submit</h1>'
                    '<p>A decision has already been saved for this invoice.</p>'
                    '</body></html>',
                )
                return
            self.session._decided = True

        try:
            self.session.decide(decision, by, actor_user_id=by_user, actor_email=by_email)
        except (PaymentGuardError, ValueError, InvariantError) as exc:
            # The decision did not land, so the invoice is still open for a
            # legitimate retry: release the lock before reporting the refusal.
            with self.session._lock:
                self.session._decided = False
            self._send(
                409,
                '<html><body><h1>409 guarded: {}</h1>'
                '</body></html>'.format(html_escape(str(exc))),
            )
            return

        # Re-render with the saved decision shown back to the manager.
        # Tenant decisions do not land here: the route is operator-only, and a
        # tenant's approval goes through /room/approve, which writes the tenant
        # database audit that /history reads. Keeping this tenant branch would
        # leave a second write path on a route that must be operator-only.
        self.handle_approval_get(invoice_id)

    # -- signed-in actor and decision history ------------------------------ #
    def _approval_actor(self, form: dict[str, str]) -> tuple[str, str, str]:
        """Return (approved_by, user_id, email) for the signed-in user.

        A tenant session is authoritative: the signed-in tenant's email is
        recorded and any client-supplied name in the form is ignored.  The
        shared director credential has no user record, so it falls back to the
        named director on the form -- the demo's one named director -- never
        to a tenant email.
        """
        principal = getattr(self, "_tenant_principal", None)
        if principal:
            email = str(principal.get("email") or "").strip()
            if email:
                return email, str(principal.get("user_id") or ""), email
        by = str(form.get("by") or "director (portal)").strip()
        return by, "", ""

    def handle_history_get(self) -> None:
        """GET /history: decisions from the append-only audit trail.

        Requires a signed-in director or tenant. The page is a read-only view
        over the same hash-chained log the engine and the portal write to, so
        what is listed is what would verify. A read failure is generic: the
        parser or IO error is never echoed to the browser.
        """
        if not (self._director_authenticated("viewer") or self._signed_in_tenant()):
            return
        principal = self._tenant_principal
        if principal is not None:
            # A tenant sees only their own audit rows from the tenant
            # database. The shared JSONL trail is not shown to a tenant.
            store = _tenant_store()
            if store is None:
                self._send(500, "<html><body><h1>500 history unavailable</h1>"
                               "<p>Tenant storage is not configured. Nothing was changed.</p>"
                               "</body></html>")
                return
            try:
                entries = store.list_audit(principal["tenant_id"])
            finally:
                store.close()
            rows = []
            for entry in entries:
                details = entry.get("details") or {}
                action = str(entry.get("action") or "")
                if action == "approval.recorded":
                    decision = ("Approved" if details.get("decision") == "approved"
                                else "Rejected")
                    subject = str(details.get("pack_id") or details.get("approval_id") or "")
                    actor = (str(details.get("actor_email") or "")
                             or str(entry.get("actor") or ""))
                    detail = f"Director decision on pack {subject}"
                elif action == "pack.sent":
                    decision = "Sent (simulated)"
                    subject = str(details.get("pack_id") or "")
                    actor = str(entry.get("actor") or "")
                    detail = "Simulated send recorded. Nothing was sent for real."
                elif action == "invoice.decision":
                    decision = ("Approved" if details.get("decision") == "approve"
                                else "Rejected")
                    subject = str(details.get("invoice_id") or action)
                    actor = str(details.get("actor_email") or entry.get("actor") or "")
                    detail = f"Director decision on invoice {subject}"
                else:
                    decision = "Recorded"
                    subject = str(details.get("pack_id") or details.get("invoice_id") or action)
                    actor = str(entry.get("actor") or "")
                    detail = action
                rows.append({
                    "at": str(entry.get("created_at") or ""),
                    "subject": subject,
                    "decision": decision,
                    "actor": actor,
                    "detail": detail,
                })
            rows.reverse()
            body = render_template(
                "history.html",
                HISTORY_ROWS=_history_rows_html(rows),
                HISTORY_COUNT=str(len(rows)),
            )
            self._send(200, body)
            return
        try:
            from cashflow.audit import AuditTrail, default_audit_path

            records = AuditTrail(default_audit_path()).read()
        except Exception:
            self._send(
                500,
                "<html><body><h1>500 history unavailable</h1>"
                "<p>The audit trail could not be read. Nothing was changed.</p>"
                "</body></html>",
            )
            return
        rows: list[dict[str, str]] = []
        for record in records:
            kind = record.get("kind")
            if kind == "transition" and record.get("to") in (Status.APPROVED, Status.REJECTED):
                rows.append({
                    "at": str(record.get("ts", "")),
                    "subject": str(record.get("invoice", "")),
                    "decision": ("Approved" if record.get("to") == Status.APPROVED
                                 else "Rejected"),
                    "actor": str(record.get("by", "")),
                    "detail": str(record.get("detail", "")),
                })
            elif (kind == "mcp_tool_call"
                  and record.get("tool") in ("portal_approve", "portal_reject")
                  and record.get("detail") == "ok"):
                rows.append({
                    "at": str(record.get("ts", "")),
                    "subject": str(record.get("pack_id", "")),
                    "decision": ("Approved" if record.get("tool") == "portal_approve"
                                 else "Rejected"),
                    "actor": str(record.get("actor_email") or record.get("actor") or ""),
                    "detail": f"pack {record.get('pack_id', '')}",
                })
        rows.reverse()  # newest first
        body = render_template(
            "history.html",
            HISTORY_ROWS=_history_rows_html(rows),
            HISTORY_COUNT=str(len(rows)),
        )
        self._send(200, body)

    # -- Director review GET --------------------------------------------- #
    def handle_review_get(self, path: str) -> None:
        """Render the expansion decision review screen (operator only)."""
        if not self._require_operator_only():
            return
        review = self.session.review
        scenario_id = path[len(REVIEW_PREFIX) + 1:] if path.startswith(REVIEW_PREFIX + "/") else ""
        if review is None or (scenario_id and scenario_id != review.scenario_id):
            self._send(
                404,
                "<html><body><h1>404: unknown review {}</h1></body></html>".format(
                    html_escape(repr(scenario_id))
                ),
            )
            return
        ctx = review_page_context(review, self._csrf())
        body = render_template("review.html", **ctx).encode("utf-8")
        self._send(200, body)

    # -- Director review POST -------------------------------------------- #
    def handle_review_post(self, path: str) -> None:
        """Record the operator's decision on the expansion recommendation."""
        if not self._require_operator_only():
            return

        form = self._read_form()
        if not self._csrf_valid(form):
            return

        review = self.session.review
        scenario_id = path[len(REVIEW_PREFIX) + 1:] if path.startswith(REVIEW_PREFIX + "/") else ""
        if review is None or (scenario_id and scenario_id != review.scenario_id):
            self._send(404, "<html><body><h1>404: unknown review</h1></body></html>")
            return

        decision = form.get("decision", "").lower()
        if decision not in ALLOWED_DECISIONS:
            self._send(
                400,
                "<html><body><h1>400 bad decision: {}</h1>"
                "<p>Expected <code>approve</code> or <code>reject</code>.</p>"
                "</body></html>".format(html_escape(repr(decision))),
            )
            return

        try:
            review.decide(decision, DIRECTOR_NAME)
        except (ReviewError, ValueError) as exc:
            self._send(
                409,
                '<html><body><h1>409 guarded: {}</h1></body></html>'.format(html_escape(str(exc))),
            )
            return

        self.handle_review_get(f"{REVIEW_PREFIX}/{review.scenario_id}")

    def _room_session_key(self) -> str | None:
        """Tenant-scoped state key; legacy judge key only without tenant."""
        if self._tenant_principal:
            return f"tenant-{self._tenant_principal['tenant_id']}"
        tid = self._cookies().get(TENANT_ID_COOKIE)
        if tid and self._cookies().get(TENANT_COOKIE):
            return f"tenant-{tid}"
        from cashflow.mcp_server import env_session_key
        return env_session_key()

    # -- Qa chat ---------------------------------------------------------- #
    def _signed_in_tenant(self) -> dict | None:
        """The signed-in tenant from the tenant cookies, or None.

        The tenant id always comes from the session, never from the request
        body, so a tenant cannot name another tenant in a payload.
        """
        cookies = self._cookies()
        store = _tenant_store()
        if store is None:
            return None
        try:
            if not (cookies.get(TENANT_COOKIE) and cookies.get(TENANT_ID_COOKIE)):
                return None
            principal = store.authorize(
                cookies[TENANT_COOKIE], cookies[TENANT_ID_COOKIE], "viewer"
            )
        except Exception:
            return None
        finally:
            store.close()
        self._tenant_principal = principal
        return principal

    def _tenant_memory(self, record: dict | None) -> dict | None:
        """The tenant's company memory, read with the tenant, not the thread.

        A thread's old memory is migrated into the tenant row once, so an
        existing account keeps what it had and a new session starts from it.
        """
        principal = self._tenant_principal or self._signed_in_tenant()
        if principal is None:
            return None
        store = _tenant_store()
        if store is None:
            return None
        try:
            memory = store.memory_get(principal["tenant_id"])
            if memory is None:
                legacy = record.get("memory") if record else None
                if (isinstance(legacy, dict)
                        and (legacy.get("facts") or legacy.get("notes"))):
                    memory = store.memory_save(principal["tenant_id"], legacy)
            return memory
        finally:
            store.close()

    def _chat_page(self, record: dict | None, status: int = 200,
                   brain=None, report: dict | None = None,
                   kept_previous: bool = False,
                   csrf_token: str | None = None,
                   files: list | None = None,
                   file_report: dict | None = None,
                   file_basis: dict | None = None,
                   memory: dict | None = None,
                   notice: str | None = None) -> None:
        csrf = (csrf_token
                or qa_chat.csrf_for_session(self._cookies().get(TENANT_COOKIE, ""))
                or (record["csrf"] if record else qa_chat.new_csrf()))
        messages = record["messages"] if record else []
        principal = self._tenant_principal
        if principal is None:
            principal = self._signed_in_tenant()
        if brain is None:
            brain = (tenant_brain.summary(principal["tenant_id"])
                     if principal else None)
        if files is None:
            files = files_basis.files_of(record)
        preflight_basis = record.get("basis") if record else None
        if isinstance(preflight_basis, dict) and preflight_basis.get("kind") == "file":
            file_basis = preflight_basis
            preflight_basis = None
        if file_basis is None and preflight_basis is None:
            preflight_basis = record.get("last_check") if record else None
        basis = preflight_basis
        if memory is None:
            memory = self._tenant_memory(record)
        body = chat_ui.chat_page(
            messages,
            csrf,
            brain_status=self._brain_status_dict(brain),
            basis=basis,
            report=report,
            kept_previous=kept_previous,
            files=files,
            file_report=file_report,
            file_basis=file_basis,
            memory=memory,
            notice=notice,
        )
        self._send(status, render_template("chat.html", CHAT_BODY=body))

    def _quota_status(self, tenant_id: str) -> dict:
        """Today's quota for a tenant. Read-only; never spends credit."""
        store = _tenant_store()
        try:
            return store.quota_status(tenant_id)
        finally:
            store.close()

    def handle_chat_get(self) -> None:
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_401("Sign in to continue.")
            return
        session_key=f"tenant-{principal['tenant_id']}"
        # A page view never creates or writes a chat record. The CSRF token is
        # derived from the tenant session, so the thread can be read without
        # a write and the 149 empty shells cannot be regenerated by a GET.
        record = qa_chat.load_conversation(session_key)
        session_token = self._cookies().get(TENANT_COOKIE, "")
        self._chat_page(record, csrf_token=qa_chat.csrf_for_session(
            self._cookies().get(TENANT_COOKIE, "")
        ), memory=self._tenant_memory(record))

    def handle_chat_post(self) -> None:
        # Same size cap and rate limit style as the other agent routes.
        if _rate_limited(f"chat:{self.client_address[0]}", 20, 60):
            self._send(429, "<html><body><h1>429 rate limited</h1></body></html>")
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_401("Sign in to continue.")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > 65536:
            self._send(413, "<html><body><h1>413 payload too large</h1></body></html>")
            return
        is_json = "application/json" in (self.headers.get("Content-Type") or "")
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if (length and is_json) else ""
        if is_json:
            try:
                payload = json.loads(raw or "{}")
            except json.JSONDecodeError:
                self._send(400, "<html><body><h1>400 json body required</h1></body></html>")
                return
            if not isinstance(payload, dict):
                self._send(400, "<html><body><h1>400 json body must be an object</h1></body></html>")
                return
            message = payload.get("message", "")
            csrf = str(payload.get("csrf_token", ""))
        else:
            form = self._read_form()
            message = form.get("message", "")
            csrf = form.get("csrf_token", "")
        if not isinstance(message, str):
            self._send(400, "<html><body><h1>400 message must be text</h1></body></html>")
            return
        text = " ".join(message.split())
        if not text:
            self._send(400, "<html><body><h1>400 a question is required</h1></body></html>")
            return
        if len(text) > qa_chat.MAX_MESSAGE_CHARS:
            self._send(413, "<html><body><h1>413 question too long</h1></body></html>")
            return

        session_key=f"tenant-{principal['tenant_id']}"
        try:
            record = qa_chat.load_conversation(session_key)
            expected = qa_chat.csrf_for_session(
                self._cookies().get(TENANT_COOKIE, "")
            )
            if not expected or not hmac.compare_digest(csrf, expected):
                self._send(403, "<html><body><h1>403 forbidden</h1>"
                               "<p>Missing or invalid CSRF token. Reload the chat page.</p>"
                               "</body></html>")
                return
            brain = tenant_brain.summary(principal["tenant_id"])
            basis = record.get("basis") if record else None
            file_basis = (basis if isinstance(basis, dict)
                          and basis.get("kind") == "file" else None)
            thread_files = files_basis.files_of(record) if record else []
            if (not file_basis and thread_files
                    and not (isinstance(basis, dict) and basis.get("ok"))):
                # Files are in the thread but nothing is confirmed and no
                # ledger basis is ready: a question cannot use an unconfirmed
                # file, so it is refused and nothing is charged.
                pending = (next((item for item in thread_files
                                if item.status != "confirmed"), None)
                           or thread_files[-1])
                reply = qa_chat.ChatReply(
                    text=(f"{pending.name} is not confirmed yet, so it is not used. "
                          "Confirm it, or correct it, before you ask."),
                    refused=True, mode="deterministic",
                )
                self._reply_unconfirmed(session_key, text, reply, brain,
                                        expected, is_json)
                return
            if file_basis:
                # A confirmed file answers in code from its own numbers. An
                # unconfirmed file is not used, so the question is refused
                # and nothing is charged.
                entry = next((item for item in files_basis.files_of(record)
                              if item.file_id == str(file_basis.get("file_id"))),
                             None)
                if entry is None or entry.status != "confirmed":
                    reply = qa_chat.ChatReply(
                        text=("That file is not confirmed yet, so it is not used. "
                              "Confirm it, or correct it, before you ask."),
                        refused=True, mode="deterministic",
                    )
                    record = qa_chat.append_messages(session_key, text, reply)
                    if is_json:
                        self._send_json(200, {
                            "ok": False,
                            "reply": reply.text,
                            "mode": "deterministic",
                            "tools": [],
                            "refused": True,
                            "figures": {},
                            "missing": ["confirmation of the file"],
                            "quota_used": 0,
                            "quota": None,
                        })
                    else:
                        self._chat_page(record, brain=brain, csrf_token=expected)
                    return
                document = files_basis.document_from_dict(
                    entry.document, entry.name, entry.kind, entry.size_bytes)
                reply_text, figures, refused, missing = files_basis.answer_question(
                    document, text)
                reply = qa_chat.ChatReply(
                    text=reply_text,
                    figures=figures,
                    tools=[],
                    refused=refused,
                    basis={"kind": "file", "file_id": entry.file_id,
                           "name": entry.name, "sha256": entry.sha256},
                    mode="deterministic",
                )
                record = qa_chat.append_messages(session_key, text, reply)
                if is_json:
                    self._send_json(200, {
                        "ok": not refused,
                        "reply": reply.text,
                        "mode": "deterministic",
                        "tools": [],
                        "refused": refused,
                        "figures": figures,
                        "missing": missing,
                        "quota_used": 0,
                        "quota": None,
                        "messages": len(record["messages"]),
                    })
                else:
                    self._chat_page(record, brain=brain, csrf_token=expected)
                return
            basis_obj = preflight.PreflightBasis.from_dict(basis) if basis else None
            last = record.get("last_check") if record else None
            check_obj = (preflight.PreflightBasis.from_dict(last)
                         if last else basis_obj)
            if basis_obj is None or not basis_obj.ready:
                # A question before the minimum set is a refusal, not an
                # answer: it names what is missing and consumes nothing.
                missing = (list(check_obj.missing) if check_obj
                           else list(preflight.REQUIRED_METRICS))
                sentence = preflight.lock_sentence(check_obj)
                reply = qa_chat.ChatReply(
                    text=(f"{REFUSAL_PREFIX} {sentence} No credit was used."),
                    refused=True, mode="deterministic",
                    missing=list(missing),
                )
                record = qa_chat.append_messages(session_key, text, reply)
                if is_json:
                    self._send_json(200, {
                        "ok": False,
                        "reply": reply.text,
                        "mode": reply.mode,
                        "tools": [],
                        "refused": True,
                        "figures": {},
                        "missing": missing,
                        "quota_used": 0,
                        "quota": None,
                    })
                else:
                    self._chat_page(record, csrf_token=expected)
                return
            reply = qa_chat.answer(
                text,
                session_key=session_key,
                brain=brain,
                tenant_id=principal["tenant_id"],
                memory=self._tenant_memory(record),
            )
            # The answer names the file and figures it used, so the owner can
            # see the basis and the numbers are never invented from chat text.
            reply.basis = basis_obj.to_dict()
            record = qa_chat.append_messages(session_key, text, reply)
            store = _tenant_store()
            memory_saved = True
            try:
                if reply.refused:
                    # A refusal is an answer, not a billable run.
                    quota = None
                else:
                    quota = store.consume_quota(principal["tenant_id"], 1)
                    # The memory belongs to the tenant, so it is stored with
                    # the tenant, not with this thread. A charged answer folds
                    # the customer's words in; a rolled-back answer stores
                    # nothing.
                    try:
                        store.memory_remember(principal["tenant_id"], text)
                    except Exception:
                        memory_saved = False
                        import traceback
                        traceback.print_exc()
            except QuotaExceeded:
                # Roll back the answer so a refusal is never charged.
                fresh = qa_chat.load_conversation(session_key)
                if fresh is not None:
                    fresh["messages"] = fresh["messages"][:-2]
                    qa_chat.save_conversation(session_key, fresh)
                status = store.quota_status(principal["tenant_id"])
                self._send_json(200, {
                    "ok": False,
                    "reply": ("Daily Qa quota is exhausted for today. "
                              "No answer was delivered and no extra credit was used."),
                    "mode": "deterministic",
                    "tools": [],
                    "refused": True,
                    "figures": {},
                    "missing": [],
                    "quota_used": 0,
                    "quota": status,
                })
                return
            finally:
                store.close()
        except qa_chat.ChatStateError:
            self._send(500, "<html><body><h1>500 conversation unavailable</h1>"
                           "<p>The thread could not be saved. Nothing was changed.</p>"
                           "</body></html>")
            return
        except Exception:
            # A chat bug must not drop the connection. Nothing is approved,
            # rejected or sent by this route, and the traceback is in the log.
            import traceback
            traceback.print_exc()
            self._send(500, "<html><body><h1>500 chat failed</h1>"
                           "<p>Qa could not produce a reply. Nothing was approved, "
                           "rejected or sent. Reload the page and try again.</p>"
                           "</body></html>")
            return

        if is_json:
            payload = {
                "ok": True,
                "reply": reply.text,
                "mode": reply.mode,
                "tools": reply.tools,
                "refused": reply.refused,
                "figures": reply.figures,
                "checks": reply.checks.to_dict() if reply.checks else None,
                "pack_id": reply.pack_id,
                "content_hash": reply.content_hash,
                "action_id": reply.action_id,
                "draft": reply.draft,
                "basis": reply.basis,
                "missing": list(reply.missing),
                "quota_used": 0 if reply.refused else 1,
                "quota": quota,
                "memory_saved": memory_saved,
                "messages": len(record["messages"]),
            }
            if reply.mode == "brain":
                payload["brain_provider"] = reply.brain_provider
                payload["brain_model"] = reply.brain_model
            self._send_json(200, payload)
            return
        self._chat_page(record, brain=brain, csrf_token=expected,
                        notice=None if memory_saved else
                        "Your answer is ready, but the memory could not be "
                        "saved. Tell me again or contact support.")

    def handle_chat_new_session(self) -> None:
        """Start a new thread for the signed-in tenant, keeping its memory.

        The thread is the worker session the customer sees. The tenant memory
        row is untouched, so the Lead still knows the company when the new
        thread asks. Only the transcript is cleared, and only for the signed-in
        tenant.
        """
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_401("Sign in to continue.")
            return
        expected = qa_chat.csrf_for_session(self._cookies().get(TENANT_COOKIE, ""))
        if not expected:
            self._send(403, "<html><body><h1>403 forbidden</h1>"
                           "<p>Reload the chat page.</p></body></html>")
            return
        form = self._read_form()
        if not hmac.compare_digest(form.get("csrf_token", ""), expected):
            self._send(403, "<html><body><h1>403 forbidden</h1>"
                           "<p>Missing or invalid CSRF token. Reload the page.</p>"
                           "</body></html>")
            return
        session_key = f"tenant-{principal['tenant_id']}"
        try:
            record = qa_chat.load_conversation(session_key)
        except qa_chat.ChatStateError:
            self._send(500, "<html><body><h1>500 conversation unavailable</h1>"
                           "<p>The thread could not be saved. Nothing was changed.</p>"
                           "</body></html>")
            return
        if record is None:
            record = {"messages": [], "basis": None}
        record["messages"] = []
        qa_chat.save_conversation(session_key, record)
        self._chat_page(record, csrf_token=expected,
                        notice="New session. The thread is empty. What I "
                               "remember about your company is kept.")

    def handle_voice_answer(self) -> None:
        """POST /voice/answer with one recorded WAV.

        The chain is STT, then the team, then TTS, in that order, all server
        side. The answer the speech model reads is the team's answer string and
        nothing else. The audio stays in memory for this response and is never
        written to disk, logged or stored. A client that hangs up mid-flight
        still gets a clean result: the work is not resumed and nothing is kept.
        """
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_json(401, {"ok": False, "reason": "no_session",
                                  "reply": "Sign in first, then press Call."})
            return
        tenant_id = principal["tenant_id"]
        # A coarse per-IP backstop behind the per-tenant quota. The quota
        # itself is per tenant, so a shared proxy does not lock tenants out
        # of each other.
        if _rate_limited(f"voice:ip:{self.client_address[0]}", 60, 60):
            self._send_json(429, {"ok": False, "reason": "rate_limited",
                                 "reply": "Too many voice calls in a row. Wait a moment and press Call again."})
            return
        token = self._cookies().get(TENANT_COOKIE, "")
        expected = qa_chat.csrf_for_session(token)
        supplied = self.headers.get("X-CSRF-Token", "")
        if not expected or not hmac.compare_digest(supplied, expected):
            self._send_json(403, {"ok": False, "reason": "csrf",
                                  "reply": "The page session expired. Reload the page and press Call again."})
            return
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type not in ("audio/wav", "application/octet-stream", "audio/x-wav"):
            self._send_json(415, {"ok": False, "reason": "not_audio",
                                 "reply": "The recording was not sent as a WAV file."})
            return
        wav = self._read_limited_body(voice_ui.MAX_WAV_BYTES)
        if wav is None:
            self._send_json(413, {"ok": False, "reason": "too_long",
                                  "reply": "The recording was too long. Try a shorter question."})
            return
        if not wav:
            self._send_json(400, {"ok": False, "reason": "no_audio",
                                  "reply": "I did not receive a recording. Press Call and try again."})
            return
        session_key = f"tenant-{principal['tenant_id']}"
        try:
            record = qa_chat.load_conversation(session_key)
        except qa_chat.ChatStateError:
            self._send_json(500, {"ok": False, "reason": "no_thread",
                                  "reply": "The thread could not be read. Reload the page and try again."})
            return
        basis_obj = None
        if record and record.get("basis"):
            basis_obj = preflight.PreflightBasis.from_dict(record["basis"])
        if basis_obj is None or not basis_obj.ready:
            # Same gate as the text box: a voice call before a file is checked
            # is a refusal, not an answer, and it spends no credit.
            missing = (list(basis_obj.missing) if basis_obj else list(preflight.REQUIRED_METRICS))
            self._send_json(200, {
                "ok": False,
                "reason": "no_basis",
                "reply": ("Bring and check your file first, then press Call. "
                          f"Still missing: {', '.join(preflight.missing_labels(missing))}. "
                          "No credit was used."),
                "missing": missing,
                "audio_kept": False,
            })
            return
        # Per-tenant voice guard, before any upstream call. The 13th call in a
        # minute and the daily spend cap both refuse here with a quota reason
        # and no credit used.
        decision = voice_usage.pre_call(tenant_id, wav)
        if not decision["allowed"]:
            voice_usage.record_refusal(
                tenant_id,
                stt_model=voice_ui.DEFAULT_STT_MODEL,
                tts_model=voice_ui.DEFAULT_TTS_MODEL,
                decision=decision,
            )
            self._send_json(429, {"ok": False, "reason": "quota",
                                  "limit": decision["limit"],
                                  "reply": decision["reply"]})
            return
        try:
            brain = tenant_brain.summary(tenant_id)
        except Exception:
            brain = None
        try:
            memory = self._tenant_memory(record)
        except Exception:
            memory = None
        backend = manager_voice.backend()
        if backend is None:
            self._send_json(200, {
                "ok": False,
                "reason": "not_configured",
                "reply": ("Voice is not set up on this instance yet. "
                          "The Manager is not answering. No credit was used."),
                "audio_kept": False,
            })
            return
        try:
            result = voice_ui.answer_voice(
                wav,
                session_key=session_key,
                brain=brain,
                tenant_id=tenant_id,
                backend=backend,
                memory=memory,
            )
        except Exception:
            # A voice bug must not drop the connection, and it must not keep
            # audio: nothing was written and the upstream call is abandoned.
            voice_usage.record(
                tenant_id,
                stt_model=voice_ui.DEFAULT_STT_MODEL,
                tts_model=voice_ui.DEFAULT_TTS_MODEL,
                input_chars=0,
                output_bytes=0,
                estimated_cost_usd=0.0,
                ok=False,
                reason="server",
            )
            logger.exception("voice answer failed")
            self._send_json(500, {"ok": False, "reason": "server",
                                  "reply": "Voice hit a problem on our side. "
                                           "The question was not changed and nothing was sent."})
            return
        if result.reason in ("ok", "tts_unavailable") and result.reply.strip():
            # The thread records the same two messages the text box leaves:
            # the customer's words and the answer, with its figures. A refusal
            # is recorded but not charged, and a quota refusal rolls the
            # answer back so a refusal is never charged.
            reply = qa_chat.ChatReply(
                text=result.reply,
                figures=dict(result.figures),
                tools=list(result.tools),
                refused=result.refused,
                mode=result.mode,
            )
            qa_chat.append_messages(session_key, result.transcript, reply)
            store = _tenant_store()
            try:
                if result.refused:
                    # A refusal is an answer, not a billable run.
                    quota = None
                else:
                    quota = store.consume_quota(tenant_id, 1)
                    try:
                        store.memory_remember(tenant_id, result.transcript)
                    except Exception:
                        logger.warning("voice memory remember failed for %s", tenant_id)
            except QuotaExceeded:
                fresh = qa_chat.load_conversation(session_key)
                if fresh is not None:
                    fresh["messages"] = fresh["messages"][:-2]
                    qa_chat.save_conversation(session_key, fresh)
                voice_usage.record(
                    tenant_id,
                    stt_model=voice_ui.DEFAULT_STT_MODEL,
                    tts_model=voice_ui.DEFAULT_TTS_MODEL,
                    input_chars=len(result.transcript),
                    output_bytes=len(result.audio or b""),
                    estimated_cost_usd=voice_usage.estimate_cost_usd(
                        voice_usage.wav_duration(wav),
                        len(result.transcript),
                        len(result.reply),
                    ),
                    ok=False,
                    reason="quota",
                )
                self._send_json(200, {
                    "ok": False,
                    "reason": "quota",
                    "reply": ("Daily Qa quota is exhausted for today. "
                              "No answer was delivered and no extra credit was used."),
                    "audio_kept": False,
                })
                return
            finally:
                # Close the per-request connection so a read transaction
                # cannot linger and block the next writer on the file.
                store.close()
        voice_usage.record(
            tenant_id,
            stt_model=voice_ui.DEFAULT_STT_MODEL,
            tts_model=voice_ui.DEFAULT_TTS_MODEL,
            input_chars=len(result.transcript),
            output_bytes=len(result.audio or b""),
            estimated_cost_usd=voice_usage.estimate_cost_usd(
                voice_usage.wav_duration(wav),
                len(result.transcript),
                len(result.reply),
            ),
            ok=result.ok,
            reason=result.reason,
        )
        payload: dict[str, object] = {
            "ok": result.ok,
            "reason": result.reason,
            "transcript": result.transcript,
            "reply": result.reply,
            "figures": result.figures,
            "mode": result.mode,
            "tts_input_sha256": result.tts_input_sha256,
            "tts_input_chars": result.tts_input_chars,
            "audio_kept": False,
        }
        if result.ok and result.audio:
            payload["audio_base64"] = base64.b64encode(result.audio).decode("ascii")
            payload["audio_bytes"] = len(result.audio)
        try:
            self._send_json(200, payload)
        except (BrokenPipeError, ConnectionResetError):
            # The client hung up or closed the tab. The work is finished, the
            # audio was never kept and nothing is logged with it.
            logger.info("voice answer: the client closed before the response")
            return

    # -- tenant pre-flight upload -------------------------------------------------- #
    def handle_preflight_upload(self) -> None:
        """Check an owner's CSV without spending credit.

        The check parses the file and saves it as the thread basis only when
        the minimum set is complete and nothing is wrong. A refused file
        changes nothing. This route never calls Qa and never consumes quota.
        """
        if _rate_limited(f"preflight:{self.client_address[0]}", 20, 60):
            self._send(429, "<html><body><h1>429 rate limited</h1></body></html>")
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_401("Sign in to continue.")
            return
        raw = self._read_limited_body(self.IMPORT_MAX_BYTES)
        if raw is None:
            self._send(413, "<html><body><h1>413 file too large</h1></body></html>")
            return
        content_type = self.headers.get("Content-Type") or ""
        fields = self._parse_multipart(raw, content_type)
        if fields is None:
            self._send(400, "<html><body><h1>400 multipart form required</h1>"
                           "<p>Use the upload form on the chat page.</p>"
                           "</body></html>")
            return
        session_key=f"tenant-{principal['tenant_id']}"
        try:
            record = qa_chat.load_conversation(session_key)
        except qa_chat.ChatStateError:
            self._send(500, "<html><body><h1>500 conversation unavailable</h1>"
                           "<p>The thread could not be read. Nothing was changed.</p>"
                           "</body></html>")
            return
        if record is None:
            # This is a POST (an upload), so creating the thread here is
            # allowed. The page itself never creates one.
            record = {
                "session_key": session_key,
                "csrf": qa_chat.new_csrf(),
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "messages": [],
            }
        expected = qa_chat.csrf_for_session(
            self._cookies().get(TENANT_COOKIE, "")
        )
        supplied = str(fields.get("csrf_token", ""))
        if not expected or not hmac.compare_digest(supplied, expected):
            self._send(403, "<html><body><h1>403 forbidden</h1>"
                           "<p>Missing or invalid CSRF token. Reload the chat page.</p>"
                           "</body></html>")
            return
        file_text = fields.get("file")
        if file_text is None:
            self._send(400, "<html><body><h1>400 a CSV file is required</h1>"
                           "<p>Choose a .csv file and check it.</p>"
                           "</body></html>")
            return
        filename = str(fields.get("filename") or "upload.csv")
        basis = preflight.parse_preflight_csv(file_text, filename=filename)
        kept_previous = False
        if basis.ready:
            record["basis"] = basis.to_dict()
        else:
            kept_previous = bool(record.get("basis"))
        # The last check is kept even when it is refused, so a later question
        # can name exactly what that file was missing. It never replaces a
        # good basis.
        record["last_check"] = basis.to_dict()
        try:
            qa_chat.save_conversation(session_key, record)
        except qa_chat.ChatStateError:
            self._send(500, "<html><body><h1>500 conversation unavailable</h1>"
                           "<p>The thread could not be saved. Nothing was changed.</p>"
                           "</body></html>")
            return
        report = preflight.report(basis, kept_previous=kept_previous)
        self._chat_page(record, report=report, kept_previous=kept_previous)

    # -- lane D: any file up to 20 MB, read and confirmed before use --------- #
    FILE_LIMIT = 20 * 1024 * 1024

    def _tenant_conversation(self, principal: dict, csrf: str) -> dict:
        session_key="tenant-" + str(principal["tenant_id"])
        record = qa_chat.load_conversation(session_key)
        if record is None:
            record = {
                "session_key": session_key,
                "tenant_id": principal["tenant_id"],
                "csrf": csrf,
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "messages": [],
            }
        record.setdefault("files", [])
        record["csrf"] = csrf
        return record

    def _append_record_message(self, record: dict, role: str, text: str) -> None:
        messages = record.setdefault("messages", [])
        messages.append({
            "role": role,
            "text": text,
            "tenant_id": record.get("tenant_id", ""),
        })
        if len(messages) > qa_chat.MAX_MESSAGES:
            del messages[: len(messages) - qa_chat.MAX_MESSAGES]

    def _render_files(self, record: dict, principal: dict, csrf: str,
                      refusal: dict | None = None) -> None:
        brain = tenant_brain.summary(principal["tenant_id"]) if principal else None
        self._chat_page(
            record,
            brain=brain,
            csrf_token=csrf,
            files=files_basis.files_of(record),
            file_report=refusal,
        )

    def _reply_unconfirmed(self, session_key: str, text: str, reply,
                           brain, expected: str, is_json: bool) -> None:
        record = qa_chat.append_messages(session_key, text, reply)
        if is_json:
            self._send_json(200, {
                "ok": False,
                "reply": reply.text,
                "mode": reply.mode,
                "tools": [],
                "refused": True,
                "figures": {},
                "missing": ["confirmation of the file"],
                "quota_used": 0,
                "quota": None,
            })
        else:
            self._chat_page(record, brain=brain, csrf_token=expected)

    def _ingest_file(self, principal: dict, csrf: str, filename: str,
                     data: bytes):
        """Read one upload into the thread. Returns (record, entry, refusal)."""
        document = read_bytes(data, filename)
        if not document.ok:
            record = self._tenant_conversation(principal, csrf)
            return record, None, {"refusal": files_basis.refusal_for(document)}
        entry = files_basis.entry_from_document(document, data, filename)
        if entry is None:
            record = self._tenant_conversation(principal, csrf)
            return record, None, {"refusal": files_basis.refusal_for(document)}
        record = self._tenant_conversation(principal, csrf)
        files = files_basis.files_of(record)
        if len(files) >= files_basis.MAX_FILES_PER_THREAD:
            return record, None, {
                "refusal": (f"This thread already holds "
                            f"{files_basis.MAX_FILES_PER_THREAD} files. "
                            "Remove one before adding another.")
            }
        files.append(entry)
        record["files"] = [item.to_dict() for item in files]
        self._append_record_message(
            record,
            "lead",
            f"This is what I understood from {entry.name}: {entry.summary}",
        )
        qa_chat.save_conversation(f"tenant-{principal['tenant_id']}", record)
        return record, entry, None

    def handle_files_upload(self) -> None:
        """Upload any supported file up to 20 MB, read it, show the table.

        Nothing is stored on this server's disk. The file stays in memory for
        the request, the parsed table goes into this tenant's thread, and the
        thread is deleted when the hire ends. The file is not used until the
        owner confirms it.
        """
        if _rate_limited(f"files:{self.client_address[0]}", 20, 60):
            self._send(429, "<html><body><h1>429 rate limited</h1></body></html>")
            return
        length = self.headers.get("Content-Length") or ""
        if length.isdigit() and int(length) > self.FILE_LIMIT + 65536:
            # Refuse before reading the body: a 20 MB cap is a cap, not a
            # first download. Drain it anyway so the client can finish and
            # read the answer; the bytes are discarded, never parsed.
            self._drain_body(min(int(length), 256 * 1024 * 1024))
            self._send(413, "<html><body><h1>413 file too large</h1>"
                           "<p>The largest file Qa reads is 20 MB. "
                           "Choose a smaller file.</p></body></html>")
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_401("Sign in to continue.")
            return
        raw = self._read_limited_body(self.FILE_LIMIT + 65536)
        if raw is None:
            self._send(413, "<html><body><h1>413 file too large</h1></body>"
                           "<p>The largest file Qa reads is 20 MB. "
                           "Choose a smaller file.</p></body></html>")
            return
        parsed = self._parse_multipart_files(
            raw, self.headers.get("Content-Type") or ""
        )
        if parsed is None:
            self._send(400, "<html><body><h1>400 multipart form required</h1>"
                           "<p>Use the file field on the chat page.</p></body></html>")
            return
        fields, filename, data = parsed
        expected = qa_chat.csrf_for_session(
            self._cookies().get(TENANT_COOKIE, "")
        )
        supplied = str(fields.get("csrf_token", ""))
        if not expected or not hmac.compare_digest(supplied, expected):
            self._send(403, "<html><body><h1>403 forbidden</h1>"
                           "<p>Missing or invalid CSRF token. Reload the chat page.</p>"
                           "</body></html>")
            return
        if not filename:
            self._send(400, "<html><body><h1>400 no file part</h1>"
                           "<p>Use the file field on the chat page.</p></body></html>")
            return
        if not data:
            record = self._tenant_conversation(principal, expected)
            self._render_files(
                record, principal, expected,
                {"refusal": "This file is empty."},
            )
            return
        record, entry, refusal = self._ingest_file(principal, expected, filename, data)
        self._render_files(record, principal, expected, refusal)

    def handle_files_confirm(self) -> None:
        """The owner confirmed a file. Only now is it the basis for the thread."""
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_401("Sign in to continue.")
            return
        form = self._read_form()
        if not self._require_csrf(form):
            return
        expected = qa_chat.csrf_for_session(
            self._cookies().get(TENANT_COOKIE, "")
        )
        record = self._tenant_conversation(principal, expected)
        file_id = str(form.get("file_id") or "")
        entry = next((item for item in files_basis.files_of(record)
                      if item.file_id == file_id), None)
        if entry is None:
            self._render_files(record, principal, expected,
                               {"refusal": "That file is not in this thread."})
            return
        if entry.status == "confirmed":
            self._render_files(record, principal, expected,
                               {"refusal": "That file is already confirmed and in use."})
            return
        files = files_basis.files_of(record)
        # The object in the list is a fresh parse; mutate that one so the
        # rebuild below writes the new status and summary.
        target = next((item for item in files if item.file_id == entry.file_id), entry)
        files_basis.confirm(target)
        record["files"] = [item.to_dict() for item in files]
        files_basis.set_basis(record, target)
        self._append_record_message(
            record, "lead",
            f"Confirmed. {entry.name} is the basis for this thread.",
        )
        qa_chat.save_conversation(f"tenant-{principal['tenant_id']}", record)
        self._render_files(record, principal, expected)

    def handle_files_correct(self) -> None:
        """The owner corrected the Lead's understanding. Still not in use."""
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_401("Sign in to continue.")
            return
        form = self._read_form()
        if not self._require_csrf(form):
            return
        expected = qa_chat.csrf_for_session(
            self._cookies().get(TENANT_COOKIE, "")
        )
        record = self._tenant_conversation(principal, expected)
        file_id = str(form.get("file_id") or "")
        entry = next((item for item in files_basis.files_of(record)
                      if item.file_id == file_id), None)
        if entry is None:
            self._render_files(record, principal, expected,
                               {"refusal": "That file is not in this thread."})
            return
        correction = str(form.get("correction") or "")
        if not correction.strip():
            self._render_files(record, principal, expected,
                               {"refusal": ("A correction is text. Tell me what the "
                                            "Lead should understand differently, "
                                            "then send it again.")})
            return
        files = files_basis.files_of(record)
        target = next((item for item in files if item.file_id == entry.file_id), entry)
        files_basis.correct(target, correction)
        record["files"] = [item.to_dict() for item in files]
        self._append_record_message(
            record, "lead",
            f"You corrected it. This is what I understand now: {entry.summary}",
        )
        qa_chat.save_conversation(f"tenant-{principal['tenant_id']}", record)
        self._render_files(record, principal, expected)

    def handle_files_sample(self) -> None:
        """Offer and read the sample file for a tenant who brings none."""
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_401("Sign in to continue.")
            return
        form = self._read_form()
        if not self._require_csrf(form):
            return
        expected = qa_chat.csrf_for_session(self._cookies().get(TENANT_COOKIE, ""))
        sample = sample_offer()
        record, entry, refusal = self._ingest_file(
            principal, expected, sample["filename"], sample["bytes"]
        )
        self._render_files(record, principal, expected, refusal)

    # -- per-day hire ------------------------------------------------------- #
    # -- sign up, test checkout, hiring page and the birth demo -------------

    def handle_signup_get(self) -> None:
        """GET /signup: sign up without an invite."""
        self._send(200, render_template(
            "signup.html", SIGNUP_BODY=onboarding_ui.signup_page()))

    def handle_signup_post(self) -> None:
        """POST /signup: create the tenant, the owner and the hire, then sign in."""
        if _rate_limited(f"signup:{self.client_address[0]}", 10, 60):
            self._send(429, "<html><body><h1>429 rate limited</h1></body></html>")
            return
        form = self._read_form()
        name = form.get("company", "").strip()
        email = form.get("email", "").strip().lower()
        password = form.get("password", "")
        try:
            days = int(form.get("days", ""))
        except ValueError:
            days = 0
        store = _tenant_store()
        if store is None:
            self._send(503, "<html><body><h1>503 sign-in not configured</h1></body></html>")
            return
        try:
            result = store.signup_tenant(name, email, password, days)
        except ValueError as exc:
            self._send(400, render_template(
                "signup.html",
                SIGNUP_BODY=onboarding_ui.signup_page(str(exc), email)))
            return
        except Exception as exc:  # noqa: BLE001 - never leak a traceback
            self._send(500, render_template(
                "signup.html",
                SIGNUP_BODY=onboarding_ui.signup_page("Sign up did not go through.", email)))
            return
        finally:
            store.close()
        self._send_tenant_session(result, "/hire")

    def handle_checkout_get(self) -> None:
        """GET /checkout: the test checkout, clearly labelled test mode."""
        query = parse_qs(urlparse(self.path).query)
        try:
            days = int(query.get("days", ["7"])[0])
        except ValueError:
            days = 7
        self._send(200, render_template(
            "checkout.html",
            CHECKOUT_BODY=onboarding_ui.checkout_page(days)))

    def handle_hiring_get(self) -> None:
        """GET /hiring: one short page on hiring and the income arithmetic."""
        self._send(200, render_template(
            "hiring.html", HIRING_BODY=onboarding_ui.hiring_page()))

    def _demo_tenant_id(self) -> str | None:
        """The demo tenant this browser is looking at, or None."""
        tenant_id = self._cookies().get("qd_demo")
        if not tenant_id:
            return None
        store = _tenant_store()
        if store is None:
            return None
        try:
            tenant = store.get_tenant(tenant_id)
            if not tenant["demo"]:
                return None
            return tenant_id
        except Exception:
            return None
        finally:
            store.close()

    def _demo_action_tenant_id(self) -> str | None:
        """The demo tenant this request may act on, or None.

        A signed-in browser acts on the tenant in its session: if that tenant
        is not a demo tenant the request is refused, whatever the form body
        says. An anonymous browser uses its demo cookie. The form's hidden
        tenant field is never read for authorization.
        """
        principal = self._signed_in_tenant()
        if principal is not None:
            tenant_id = principal["tenant_id"]
            store = _tenant_store()
            if store is None:
                return None
            try:
                tenant = store.get_tenant(tenant_id)
                if tenant is not None and tenant["demo"]:
                    return tenant_id
            except Exception:  # noqa: BLE001 - fail closed
                return None
            finally:
                store.close()
            return None
        return self._demo_tenant_id()

    def _ensure_demo_tenant(self) -> str | None:
        """Create a demo tenant on first view and return its id."""
        existing = self._demo_tenant_id()
        if existing:
            # Keep the cookie header current so a reload can render the page.
            self._demo_cookie = self._demo_cookie_header(existing)
            return existing
        store = _tenant_store()
        if store is None:
            return None
        try:
            tenant = store.create_tenant("Qafloor demo", daily_qa_quota=20,
                                        demo=True,
                                        expires_at=time.time() + 7 * 86400)
            store.hire_tenant(tenant["id"], 7)
            birth_ui.begin_birth(store, tenant["id"], 7)
        except Exception:  # noqa: BLE001 - a broken demo shows no tenant
            return None
        finally:
            store.close()
        self._demo_cookie = self._demo_cookie_header(tenant["id"])
        return tenant["id"]

    def _demo_cookie_header(self, tenant_id: str) -> list[str]:
        secure = "; Secure" if _cookie_secure() else ""
        return [f"qd_demo={tenant_id}; HttpOnly; SameSite=Strict; "
                f"Path=/; Max-Age=2592000{secure}"]

    def _render_birth(self, tenant_id: str, *,
                     error: str = "", cookies: list[str] | None = None) -> None:
        store = _tenant_store()
        if store is None:
            self._send(503, "<html><body><h1>503 hire storage not configured</h1></body></html>")
            return
        try:
            store.expire_due_tenants()
            steps = birth_ui.birth_steps(store, tenant_id)
            hire = store.hire_status(tenant_id)
            notice = store.hire_notice(tenant_id)
            receipt = store.deletion_receipt(tenant_id)
        finally:
            store.close()
        # The banner is a fact about the hire, not about the request: it shows
        # only when the hire is at its last day, so a moved parameter can
        # neither invent it nor hide it.
        moved = (hire.get("status") == "active"
                 and int(hire.get("days_remaining") or 0) <= 1)
        body = birth_ui.birth_page(steps, hire, notice, tenant_id=tenant_id,
                                  moved=moved, receipt=receipt, error=error)
        self._send(200, render_template("birth.html", BIRTH_BODY=body),
                   cookies=cookies)

    def handle_demo_birth_get(self) -> None:
        """GET /demo/birth: a real hire, born, with the five agents one by one."""
        tenant_id = self._ensure_demo_tenant()
        if tenant_id is None:
            self._send(503, "<html><body><h1>503 demo is not configured</h1></body></html>")
            return
        self._render_birth(tenant_id, cookies=self._demo_cookie)

    def handle_demo_clock_post(self) -> None:
        """POST /demo/clock: the simulated clock, demo tenant only."""
        tenant_id = self._demo_tenant_id()
        if tenant_id is None:
            # No demo cookie: make a fresh demo tenant. A real tenant id in
            # the form can never be accepted here, so a real hire is never
            # moved by this route.
            tenant_id = self._ensure_demo_tenant()
            if tenant_id is None:
                self._send(503, "<html><body><h1>503 demo is not configured</h1></body></html>")
                return
        store = _tenant_store()
        if store is None:
            self._send(503, "<html><body><h1>503 hire storage not configured</h1></body></html>")
            return
        try:
            store.simulate_clock(tenant_id, days_left=1)
        except ValueError as exc:
            self._render_birth(tenant_id, error=str(exc))
            return
        finally:
            store.close()
        # The request already carries the demo cookie, so nothing is set again.
        self._render_birth(tenant_id)

    def handle_demo_action_post(self) -> None:
        """POST /demo/action: continue the hire, or stop it and take the deletion."""
        tenant_id = self._demo_action_tenant_id()
        if tenant_id is None:
            self._send(403, "<html><body><h1>403 forbidden</h1></body></html>")
            return
        form = self._read_form()
        action = form.get("action", "")
        store = _tenant_store()
        if store is None:
            self._send(503, "<html><body><h1>503 hire storage not configured</h1></body></html>")
            return
        try:
            if action == "renew":
                store.renew_tenant(tenant_id, int(form.get("days", "7")))
            elif action == "end":
                # The demo clock stops one day short of the end, so a stop here
                # is an operator force, never a customer's early delete. The
                # receipt records why.
                store.expire_tenant(tenant_id, reason="operator_force",
                                    actor="demo", force=True)
            else:
                self._send(400, "<html><body><h1>400 unknown action</h1></body></html>")
                return
        except Exception as exc:  # noqa: BLE001 - show a plain reason
            self._render_birth(tenant_id, error=str(exc))
            return
        finally:
            store.close()
        # The request already carries the demo cookie, so nothing is set again.
        self._render_birth(tenant_id)

    def handle_hire_get(self) -> None:
        # Lazy sweep: a tenant who returns after expiry gets the deletion and
        # receipt written on the visit, without waiting for a scheduler.
        store = _tenant_store()
        if store is None:
            self._send(503, "<html><body><h1>503 hire storage not configured</h1></body></html>")
            return
        try:
            store.expire_due_tenants()
            principal = self._signed_in_tenant()
            if principal is None:
                self._send_401("Sign in to continue.")
                return
            state = store.hire_status(principal["tenant_id"])
            notice = store.hire_notice(principal["tenant_id"])
            receipt = store.deletion_receipt(principal["tenant_id"])
            is_demo = bool(store.get_tenant(principal["tenant_id"])["demo"])
        finally:
            store.close()
        body = hire_ui.hire_page(state, notice, receipt, demo=is_demo,
                                  csrf=self._csrf())
        self._send(200, render_template("hire.html", HIRE_BODY=body))

    def handle_hire_post(self) -> None:
        if _rate_limited(f"hire:{self.client_address[0]}", 10, 60):
            self._send(429, "<html><body><h1>429 rate limited</h1></body></html>")
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_401("Sign in to continue.")
            return
        if principal["role"] not in ("owner", "director"):
            self._send(403, "<html><body><h1>403 forbidden</h1>"
                           "<p>Only the tenant owner or director can start a hire.</p>"
                           "</body></html>")
            return
        form = self._read_form()
        action = form.get("action", "start")
        try:
            days = int(form.get("days", ""))
        except ValueError:
            days = 0
        if action not in ("start", "renew", "end"):
            self._send(400, "<html><body><h1>400 unknown action</h1></body></html>")
            return
        if action == "end" and not self._csrf_valid(form):
            # The only destructive action on this page. It needs the session
            # token, so a cross-site form cannot stop someone's hire.
            self._send(403, "<html><body><h1>403 forbidden</h1>"
                           "<p>Your session expired. Reload the hire page and "
                           "try again.</p></body></html>")
            return
        if not 1 <= days <= 365:
            if action == "end":
                # Ending needs no duration. A form that omits days still ends
                # the hire instead of being refused as a bad number.
                days = 7
            else:
                self._send(400, "<html><body><h1>400 days must be between 1 and 365</h1></body></html>")
                return
        store = _tenant_store()
        if store is None:
            self._send(503, "<html><body><h1>503 hire storage not configured</h1></body></html>")
            return
        try:
            is_demo = bool(store.get_tenant(principal["tenant_id"])["demo"])
            if action == "renew":
                store.renew_tenant(principal["tenant_id"], days,
                                   actor=principal["user_id"])
            elif action == "end":
                if store.hire_status(principal["tenant_id"])["status"] == "active":
                    # The owner is ending their own hire before its end date.
                    # That is a customer cancel, and it wipes the sandbox and
                    # stamps the receipt. An operator force does not.
                    receipt = store.cancel_tenant(
                        principal["tenant_id"],
                        actor=principal["user_id"],
                    )
                else:
                    receipt = store.expire_tenant(
                        principal["tenant_id"], reason="hire_expired",
                    )
            else:
                store.hire_tenant(principal["tenant_id"], days,
                                  actor=principal["user_id"])
        except ValueError as exc:
            # The receipt is operator-only. This POST may have swept the old
            # hire and invalidated the session, so the stale principal must
            # not be rendered the receipt; the page copy says the operator
            # holds it.
            message = str(exc)
            if "previous hire has ended" in message:
                message += (" Your operator keeps the deletion receipt for the "
                            "ended sandbox.")
            body = hire_ui.hire_page(
                store.hire_status(principal["tenant_id"]),
                store.hire_notice(principal["tenant_id"]),
                None,
                error=message, demo=is_demo)
            self._send(409, render_template("hire.html", HIRE_BODY=body))
            return
        finally:
            store.close()
        if action == "end":
            # The team is gone and the session is gone with it. The receipt is
            # the record, shown once here and kept by the operator.
            self._send(200, render_template(
                "hire.html",
                HIRE_BODY=hire_ui.receipt_page(receipt),
            ))
            return
        self._redirect("/hire")

    # -- tenant data export ------------------------------------------------- #

    def handle_export_get(self) -> None:
        """Download this tenant's own sandbox as one JSON file.

        Signed-in owner or director only. The tenant comes from the session
        cookie, never from the URL, so a tenant cannot ask for another
        tenant's data. Rate limited per tenant from the session, and one
        tenant.exported audit entry with no payload. HEAD is refused because
        a download writes that audit entry and a probe must not.
        """
        if self.command == "HEAD":
            self._send(405, "<html><body><h1>405 method not allowed</h1>"
                           "<p>Use GET /export to download your data.</p>"
                           "</body></html>")
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_401("Sign in to continue.")
            return
        if principal["role"] not in ("owner", "director"):
            self._send(403, "<html><body><h1>403 forbidden</h1>"
                           "<p>Only the tenant owner or director can download the data.</p>"
                           "</body></html>")
            return
        tenant_id = principal["tenant_id"]
        # The limit belongs to the tenant, not to the IP: tenants behind one
        # proxy or one CGNAT address must not block each other. The old
        # shared per-IP ceiling is gone; the per-tenant ceiling stands.
        if _rate_limited(f"export:tenant:{tenant_id}", 10, 60):
            self._send(429, "<html><body><h1>429 rate limited</h1>"
                           "<p>Too many downloads. Try again shortly.</p>"
                           "</body></html>")
            return
        try:
            record = qa_chat.load_conversation(f"tenant-{tenant_id}")
        except qa_chat.ChatStateError:
            self._send(500, "<html><body><h1>500 export unavailable</h1>"
                           "<p>Your chat history could not be read, so nothing was "
                           "downloaded. Contact your operator.</p>"
                           "</body></html>")
            return
        messages = record["messages"] if record else []
        store = _tenant_store()
        if store is None:
            self._send(503, "<html><body><h1>503 hire storage not configured</h1></body></html>")
            return
        try:
            payload = store.export_tenant(tenant_id,
                                         actor=principal["user_id"],
                                         chat_history=messages)
        except NotFound:
            self._send(404, "<html><body><h1>404 not found</h1>"
                           "<p>This tenant no longer exists.</p></body></html>")
            return
        except (Expired, TenantInactive):
            self._send_401("This tenant is expired or disabled.")
            return
        finally:
            store.close()
        # Brain metadata is supplemental: a brain store problem must not keep
        # the tenant from downloading their own data. It never carries a key.
        try:
            payload["model_brain"] = self._brain_status_dict(
                tenant_brain.summary(tenant_id))
        except Exception:
            payload["model_brain"] = None
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":")).encode("utf-8")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        filename = f"qafloor-export-{tenant_id}-{stamp}.json"
        self._send(200, body, "application/json; charset=utf-8",
                   headers={"Content-Disposition":
                            f'attachment; filename="{filename}"'})

    # -- tenant model brain settings ------------------------------------------- #
    def _brain_status_dict(self, brain) -> dict | None:
        """The small status the chat page may show. Never the key."""
        if brain is None:
            return None
        return {
            "connected": bool(brain.connected),
            "state": brain.state,
            "provider_name": brain.provider_name,
            "model": brain.model,
            "masked_key": brain.masked_key,
            "last_checked_at": brain.last_checked_at,
            "reason": brain.reason or brain.last_error,
        }

    def _settings_page(self, principal: dict, brain, notice: str = "",
                      error: str = "", status: int = 200) -> None:
        body = settings_ui.settings_page(
            brain,
            tenant_brain.csrf(principal["tenant_id"]),
            notice=notice,
            error=error,
            voice_masked=tenant_brain.voice_key_masked(principal["tenant_id"]),
        )
        self._send(status, render_template("settings.html", SETTINGS_BODY=body))

    def _settings_principal(self):
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_401("Sign in to continue.")
        return principal

    def _settings_notice(self, key: str) -> str:
        from urllib.parse import parse_qs, urlparse
        values = parse_qs(urlparse(self.path).query).get(key, [""])
        return values[0][:300]

    def handle_settings_get(self) -> None:
        principal = self._settings_principal()
        if principal is None:
            return
        brain = tenant_brain.summary(principal["tenant_id"])
        self._settings_page(principal, brain, notice=self._settings_notice("notice"))

    def handle_settings_post(self) -> None:
        if _rate_limited(f"settings:{self.client_address[0]}", 20, 60):
            self._send(429, "<html><body><h1>429 rate limited</h1></body></html>")
            return
        principal = self._settings_principal()
        if principal is None:
            return
        form = self._read_form()
        tenant_id = principal["tenant_id"]
        expected = tenant_brain.csrf(tenant_id)
        supplied = form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(supplied, expected):
            self._send(403, "<html><body><h1>403 forbidden</h1>"
                           "<p>Missing or invalid CSRF token. Reload the settings page.</p>"
                           "</body></html>")
            return
        mode = form.get("mode", "")
        if mode in ("voice_key", "voice_key_clear"):
            # The voice key lives at the Manager. The site keeps none, so an
            # old save or remove is refused rather than stored or cleared.
            self._redirect("/settings?notice=" + quote(
                "Voice keys are no longer used. Voice runs on the key held by the Manager."
            ), status=303)
            return
        try:
            if mode == "nous":
                provider = tenant_brain.PROVIDER_NOUS
            elif mode == "custom":
                provider = tenant_brain.PROVIDER_CUSTOM
            else:
                raise tenant_brain.BrainConfigError(
                    "Choose Nous Portal or your own API key. Local models are not supported."
                )
            api_key = form.get("api_key", "")
            existing = tenant_brain.summary(tenant_id)
            if not api_key:
                if existing is None:
                    raise tenant_brain.BrainConfigError("A key is required.")
                api_key = tenant_brain.api_key_for_call(tenant_id) or ""
            tenant_brain.connect(
                tenant_id,
                provider=provider,
                api_key=api_key,
                model=form.get("model") or None,
                base_url=form.get("base_url") or None,
                provider_name=form.get("provider_name") or None,
            )
            result = tenant_brain.check(tenant_id)
            if result.connected:
                self._redirect("/settings?notice=" + quote(
                    "Connection saved and checked. Qa is connected."), status=303)
            else:
                self._redirect("/settings?notice=" + quote(
                    "The key was saved, but the check failed: " + (result.last_error or "unknown reason") + "."
                ), status=303)
        except tenant_brain.BrainConfigError as exc:
            brain = tenant_brain.summary(tenant_id)
            self._settings_page(principal, brain, error=str(exc), status=400)
        except tenant_brain.BrainError as exc:
            brain = tenant_brain.summary(tenant_id)
            self._settings_page(principal, brain, error=f"The brain was not saved: {exc}", status=500)

    def handle_settings_test(self) -> None:
        principal = self._settings_principal()
        if principal is None:
            return
        tenant_id = principal["tenant_id"]
        if tenant_brain.summary(tenant_id) is None:
            self._redirect("/settings?notice=" + quote("No brain is stored. Connect one first."),
                           status=303)
            return
        form = self._read_form()
        tenant_id = principal["tenant_id"]
        expected = tenant_brain.csrf(tenant_id)
        supplied = form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(supplied, expected):
            self._send(403, "<html><body><h1>403 forbidden</h1>"
                           "<p>Missing or invalid CSRF token. Reload the settings page.</p>"
                           "</body></html>")
            return
        result = tenant_brain.check(tenant_id)
        if result.connected:
            self._redirect("/settings?notice=" + quote("Connection check passed."), status=303)
        self._redirect("/settings?notice=" + quote(
            "The connection check failed: " + (result.last_error or "unknown reason") + "."
        ), status=303)

    def handle_settings_remove(self) -> None:
        principal = self._settings_principal()
        if principal is None:
            return
        form = self._read_form()
        tenant_id = principal["tenant_id"]
        expected = tenant_brain.csrf(tenant_id)
        supplied = form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(supplied, expected):
            self._send(403, "<html><body><h1>403 forbidden</h1>"
                           "<p>Missing or invalid CSRF token. Reload the settings page.</p>"
                           "</body></html>")
            return
        tenant_brain.disconnect(tenant_id)
        self._redirect("/settings?notice=" + quote("Model brain disconnected. Qa is deterministic again."),
                       status=303)

    # -- tenant CSV import -------------------------------------------------- #
    IMPORT_MAX_BYTES = 262144  # 256 KiB, roughly a few thousand rows

    def _read_limited_body(self, limit: int) -> bytes | None:
        """Read a request body up to ``limit`` bytes; None when too large or short."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if length < 0 or length > limit:
            return None
        if not length:
            return b""
        raw = self.rfile.read(length)
        if len(raw) != length:
            # A short body means the client hung up or the connection broke.
            # Refuse it: never process a truncated recording, and never do
            # work or spend credit on bytes that are not the whole body.
            return None
        return raw


    def _drain_body(self, length: int) -> None:
        """Read and discard a body the server will not accept.

        The connection stays usable and the client can read the answer. The
        bytes are dropped, never parsed, so a large refusal costs nothing.
        """
        remaining = max(0, int(length))
        while remaining > 0:
            chunk = self.rfile.read(min(65536, remaining))
            if not chunk:
                break
            remaining -= len(chunk)

    def _parse_multipart_files(self, raw: bytes, content_type: str):
        """Multipart form carrying one file: (fields, filename, bytes) or None.

        The bytes stay in memory for the length of the request. Nothing is
        written to disk, so the file never lands on this server's disk.
        """
        parsed = _parse_multipart_body(raw, content_type)
        if parsed is None:
            return None
        fields, filename, payload, saw_file = parsed
        if not saw_file:
            return None
        fields["filename"] = filename
        return fields, filename, payload

    def _parse_multipart(self, raw: bytes, content_type: str) -> dict[str, str] | None:
        """Parse multipart/form-data into fields plus the text of ``file``.

        Only the CSV text is kept. The file name and part headers are dropped
        so a filename never reaches a log or a response. Returns None when the
        body is not multipart/form-data.
        """
        parsed = _parse_multipart_body(raw, content_type)
        if parsed is None:
            return None
        fields, filename, payload, saw_file = parsed
        if not saw_file:
            return fields
        fields["file"] = payload.decode("utf-8-sig", errors="replace")
        if filename:
            # The upload check reports the name the owner used. The import
            # route ignores this key and keeps using the text only.
            fields["filename"] = filename
        return fields

    def _import_json(self, preview) -> dict:
        """The preview as JSON: exact decimals as strings, never floats."""
        rows = [
            {
                "row_number": row.row_number,
                "date": row.date.isoformat(),
                "description": row.description,
                "amount": format(row.amount, "f"),
                "currency": row.currency,
                "type": row.type,
                "vat": format(row.vat, "f"),
            }
            for row in preview.rows[:200]
        ]
        currencies = sorted(set(preview.totals_in) | set(preview.totals_out))

        def money(values: dict[str, Decimal]) -> dict[str, str]:
            return {currency: format(values[currency], "f") for currency in sorted(values)}

        return {
            "ok": preview.ok,
            "data_label": preview.data_label,
            "row_count": len(preview.rows),
            "rows": rows,
            "rows_truncated": len(preview.rows) > 200,
            "errors": [
                {
                    "row_number": error.row_number,
                    "field": error.field,
                    "message": error.message,
                }
                for error in preview.errors
            ],
            "duplicate_rows": list(preview.duplicate_rows),
            "totals_in": money(preview.totals_in),
            "totals_out": money(preview.totals_out),
            "totals_vat_in": money(preview.totals_vat_in),
            "totals_vat_out": money(preview.totals_vat_out),
            "net": {currency: format(preview.net(currency), "f") for currency in currencies},
        }

    def _audit_import(
        self,
        principal: dict,
        data_label: str,
        csv_text: str,
        rows: int,
        errors: int,
        outcome: str,
    ) -> None:
        """Record an import attempt without writing its contents.

        A preview writes no ledger, but an attempt against real books is worth
        a durable line: who, which label, how many rows, and the outcome. Only
        a SHA-256 of the text is kept. An audit write that fails is printed to
        the server log and must not turn a read-only preview into a 500.
        """
        try:
            digest = hashlib.sha256(csv_text.encode("utf-8")).hexdigest() if csv_text else ""
            AuditTrail(default_audit_path()).append(
                kind="tenant_csv_import",
                by=str(principal.get("email") or ""),
                detail=outcome,
                tenant_id=str(principal.get("tenant_id") or ""),
                data_label=data_label,
                rows=rows,
                errors=errors,
                file_sha256=digest,
            )
        except Exception:
            import traceback
            traceback.print_exc()

    def handle_import_post(self) -> None:
        """Tenant CSV upload, handled by the existing importer.

        The route writes nothing: it returns a preview. It requires a signed-in
        tenant and that tenant's CSRF token. ``data_label`` is mandatory; a
        ``real`` import also needs an explicit confirmation and a director or
        owner role. A mixed-currency file comes back with ok=false and no
        totals; row errors leave ok=false with the rows that did parse, so
        the operator can see both. Nothing is imported in any case.
        """
        if _rate_limited(f"import:{self.client_address[0]}", 20, 60):
            self._send_json(429, {"ok": False, "reason": "Too many imports. Wait a minute and try again."})
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_json(401, {"ok": False, "reason": "Sign in to import a CSV."})
            return

        raw = self._read_limited_body(self.IMPORT_MAX_BYTES)
        if raw is None:
            self._send_json(413, {"ok": False, "reason": "The upload is too large. Maximum 256 KB."})
            return

        content_type = self.headers.get("Content-Type") or ""
        if "multipart/form-data" in content_type:
            fields = self._parse_multipart(raw, content_type)
            if fields is None:
                self._send_json(400, {"ok": False, "reason": "Expected multipart/form-data."})
                return
            csv_text = fields.get("file", "")
        else:
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(400, {"ok": False, "reason": "Expected JSON or multipart/form-data."})
                return
            if not isinstance(payload, dict):
                self._send_json(400, {"ok": False, "reason": "JSON body must be an object."})
                return
            fields = payload
            csv_text = str(payload.get("file") or payload.get("csv") or "")

        csrf = str(fields.get("csrf_token", ""))
        data_label = str(fields.get("data_label", ""))
        confirm = str(fields.get("real_confirm", "")).lower() in ("yes", "on", "true", "1")

        session_key=f"tenant-{principal['tenant_id']}"
        record = qa_chat.load_conversation(session_key)
        if record is None:
            # This is a POST (an import), so creating the thread here is
            # allowed. The page itself never creates one.
            record = {
                "session_key": session_key,
                "csrf": qa_chat.new_csrf(),
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "messages": [],
            }
        expected = qa_chat.csrf_for_session(
            self._cookies().get(TENANT_COOKIE, "")
        )
        if not expected or not hmac.compare_digest(csrf, expected):
            self._send_json(403, {"ok": False, "reason": "The import token is stale. Reload the page and try again."})
            return

        if data_label not in DATA_LABELS:
            self._audit_import(principal, data_label or "missing", csv_text, 0, 0, "missing label")
            self._send_json(
                400,
                {"ok": False, "reason": f"data_label is required and must be one of {DATA_LABELS}."},
            )
            return
        if data_label == "real":
            if str(principal.get("role") or "") not in ("director", "owner"):
                self._audit_import(principal, data_label, csv_text, 0, 0, "real without director role")
                self._send_json(403, {"ok": False, "reason": "Only a director or owner can import real data."})
                return
            if not confirm:
                self._audit_import(principal, data_label, csv_text, 0, 0, "real without confirmation")
                self._send_json(400, {"ok": False, "reason": "Real data needs an explicit confirmation tick."})
                return

        try:
            preview = preview_csv(csv_text, data_label=data_label)
        except Exception:
            self._audit_import(principal, data_label, csv_text, 0, 0, "parse error")
            # Generic text: a parser or IO message can carry content or paths.
            self._send_json(500, {"ok": False, "reason": "Import refused. Check the file and try again; nothing was imported."})
            return

        self._audit_import(
            principal,
            data_label,
            csv_text,
            len(preview.rows),
            len(preview.errors),
            "ok" if preview.ok else "refused",
        )
        self._send_json(200, self._import_json(preview))

    # -- portal approval room -------------------------------------------- #
    def handle_room_get(self, notice: str = "", status: int = 200) -> None:
        """GET /room: the signed-in tenant's Aurora dashboard.

        A tenant session always gets the dashboard; a director login (no
        tenant session) keeps the approval room. No session is refused 401.
        """
        tenant = self._signed_in_tenant()
        if tenant is not None:
            self._serve_tenant_dashboard(tenant)
            return
        self.handle_portal_room_get(notice, status)

    def handle_portal_room_get(self, notice: str = "", status: int = 200) -> None:
        """GET /portal: the approval room for tenants and the director."""
        if not self._director_authenticated("viewer"):
            return
        can_act = True
        if self._tenant_principal is not None:
            can_act = str(self._tenant_principal.get("role") or "") in ("director", "owner")
        tenant_pack = None
        tenant_approvals = None
        if self._tenant_principal is not None:
            store = _tenant_store()
            if store is not None:
                try:
                    tenant_pack = portal_room.tenant_pack(
                        store, self._tenant_principal["tenant_id"])
                    if tenant_pack is not None:
                        tenant_approvals = portal_room.tenant_approvals(
                            store, self._tenant_principal["tenant_id"],
                            tenant_pack["pack_id"])
                finally:
                    store.close()
        body = render_template(
            "room.html",
            ROOM_BODY=portal_room.room_body(
                self._csrf(), notice,
                session_key=self._room_session_key(),
                chat_link=self._tenant_principal is not None,
                can_act=can_act,
                tenant_pack=tenant_pack,
                tenant_approvals=tenant_approvals,
                tenant_session=self._tenant_principal is not None,
            ),
        )
        self._send(status, body)

    def _serve_aurora_demo(self, *, signed_in: bool = False, csrf: str = "") -> None:
        """Serve the read-only liquid-glass sample dashboard.

        The page is rendered from real demo data (cashflow.demo_case and the
        sample director pack) and at /demo and as the signed-in demo tenant's
        /room. A GET stays read-only: no auth for /demo, no chat record, no
        action controls.
        """
        try:
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            try:
                period = int(params.get("period", ["7"])[0])
            except ValueError:
                period = 7
            page = qf_demo.render_demo_page(
                signed_in=signed_in,
                csrf=csrf,
                view=params.get("view", ["overview"])[0],
                period=period,
                state=params.get("state", ["ready"])[0],
            )
        except Exception:
            # Generic text: the template or data error is logged, never shown.
            self._send(503, "<html><body><h1>503 sample dashboard unavailable</h1>"
                           "<p>The sample dashboard could not be rendered.</p>"
                           "</body></html>")
            return
        self._send(200, page, "text/html; charset=utf-8", csp=AURORA_DEMO_CSP)

    def handle_demo_get(self) -> None:
        """Public sample dashboard for reading. Read only by construction:
        no auth, no CSRF token, no forms, and no tenant session from cookies.
        """
        self._serve_aurora_demo()

    def handle_room_post(self, action: str) -> None:
        if not self._director_authenticated():
            return
        form = self._read_form()
        if not self._csrf_valid(form):
            return
        pack_id = form.get("pack_id", "")
        if action == "import":
            data_label = form.get("data_label", "")
            if data_label not in DATA_LABELS:
                self.handle_room_get("Import refused: choose sample or real. Nothing was imported.")
                return
            try:
                prev = preview_csv(form.get("csv", ""), data_label=data_label)
                notice = f"Import preview: {len(prev.rows)} rows, {len(prev.errors)} errors, totals in {prev.totals_in} out {prev.totals_out}"
            except Exception:
                # Generic text: a parser or IO message can carry file paths
                # or input fragments, so the operator gets a fixed line and
                # the detail stays in the server log.
                notice = "Import refused. Check the file and try again; nothing was imported."
            self.handle_room_get(notice)
            return
        if self._tenant_principal is not None:
            if action == "approve":
                ok, notice = self._tenant_room_action("approve", pack_id)
            elif action == "reject":
                ok, notice = self._tenant_room_action("reject", pack_id)
            elif action == "send":
                ok, notice = self._tenant_room_action("send", pack_id)
            elif action == "reset":
                ok, notice = False, "Tenant packs are not reset from the room."
            else:
                self._send(404, "<html><body><h1>404 not found</h1></body></html>")
                return
        else:
            if action == "approve":
                ok, notice = portal_room.approve_pack(
                    pack_id, session_key=self._room_session_key(),
                    actor=self._tenant_principal)
            elif action == "reject":
                ok, notice = portal_room.reject_pack(
                    pack_id, session_key=self._room_session_key(),
                    actor=self._tenant_principal)
            elif action == "send":
                ok, notice = portal_room.send_pack(
                    pack_id, session_key=self._room_session_key(),
                    actor=self._tenant_principal)
            elif action == "reset":
                portal_room.reset_sample(session_key=self._room_session_key())
                ok, notice = True, "Sample state reset."
            else:
                self._send(404, "<html><body><h1>404 not found</h1></body></html>")
                return
        self.handle_portal_room_get(notice, status=200 if ok else 409)

    def _tenant_room_action(self, action: str, pack_id: str) -> tuple[bool, str]:
        """Approve, reject or send a tenant pack through the tenant database.

        The tenant is the signed-in session, never the form. The role comes
        from the invite in the store. A viewer is refused before anything
        is written.
        """
        principal = self._tenant_principal
        if principal is None:
            return False, "Sign in as a tenant to act on a pack."
        store = _tenant_store()
        if store is None:
            return False, "Tenant storage is not configured. Nothing changed."
        token = self._cookies().get(TENANT_COOKIE, "")
        try:
            if action == "approve":
                return portal_room.tenant_decide(
                    store, principal["tenant_id"], pack_id, token, principal,
                    "approved")
            if action == "reject":
                return portal_room.tenant_decide(
                    store, principal["tenant_id"], pack_id, token, principal,
                    "rejected")
            if action == "send":
                return portal_room.tenant_send(
                    store, principal["tenant_id"], pack_id, token, principal)
            return False, "Unknown room action."
        finally:
            store.close()

    # -- tenant Aurora dashboard ------------------------------------------ #
    def _serve_tenant_dashboard(self, principal: dict) -> None:
        """Serve the tenant dashboard.

        A demo tenant sees the completed liquid-glass sample dashboard, the
        same build the public /demo serves; the page carries no tenant data.
        A real tenant sees a workspace page with only their own tenant
        record and counts; the sample forecast is never rendered for them.
        A GET never writes a chat record. The Qa token is derived from the
        tenant session, so the page works on a first visit with no record.
        """
        tenant_id = principal["tenant_id"]
        session_key = "tenant-" + tenant_id
        csrf = qa_chat.csrf_for_session(self._cookies().get(TENANT_COOKIE, ""))
        store = _tenant_store()
        if store is None:
            self._send(503, "<html><body><h1>503 tenant storage not configured</h1>"
                           "<p>The tenant database is not configured.</p>"
                           "</body></html>")
            return
        try:
            tenant = store.get_tenant(tenant_id)
            if bool(tenant.get("demo")):
                self._serve_aurora_demo(
                    signed_in=True, csrf=self._csrf()
                )
                return
            if not bool(tenant.get("demo")):
                packs = store.list_packs(tenant_id)
                approvals = store.list_approvals(tenant_id)
                record = qa_chat.load_conversation(session_key)
                messages = len(record.get("messages", [])) if record else 0
                quota = store.quota_status(tenant_id)
                tenant_name = str(tenant.get("name") or "Qafloor tenant")
                hire = store.hire_status(tenant_id)
                active = str(hire.get("status") or "") == "active"
                if hire.get("hire_days") is None:
                    hire_card = (
                        "<section class='card card--hire'>"
                        "<p class='eyebrow'>Your hire</p>"
                        "<h2>No hire yet</h2>"
                        "<p class='helper'>Start a hire from your hire page.</p>"
                        "<p><a class='btn' href='/hire'>Start a hire</a></p>"
                        "</section>"
                    )
                else:
                    hire_card = (
                        "<section class='card card--hire'>"
                        "<p class='eyebrow'>Your hire</p>"
                        f"<h2>{hire.get('hire_days')} day plan</h2>"
                        "<dl class='facts'>"
                        f"<div><dt>Days left</dt><dd>"
                        f"{hire.get('days_remaining', 0)}</dd></div>"
                        f"<div><dt>Ends</dt><dd>"
                        f"{html.escape(str(hire.get('expires_at') or ''), quote=True)}"
                        "</dd></div>"
                        f"<div><dt>Status</dt><dd>"
                        f"{html.escape(str(hire.get('status') or 'none'), quote=True)}"
                        "</dd></div>"
                        "</dl>"
                    )
                    if active:
                        hire_card += (
                            "<form method='post' action='/hire' class='inline-form'>"
                            "<input type='hidden' name='action' value='end'>"
                            f"<input type='hidden' name='csrf_token' value='"
                            f"{html.escape(self._csrf(), quote=True)}'>"
                            "<button class='btn btn--danger' type='submit'>"
                            "Stop the hire now</button></form>"
                            "<p class='helper'>Stopping deletes the team, the "
                            "files, the chat and the sandbox and gives a "
                            "deletion receipt. Only stop when you want the "
                            "team gone.</p>"
                        )
                    else:
                        hire_card += (
                            "<p class='helper'>This hire is over. The team "
                            "is deleted and the receipt is kept for your "
                            "operator.</p>"
                        )
                page = render_template(
                    "dashboard_hub.html",
                    TENANT_NAME=html.escape(tenant_name, quote=True),
                    TENANT_ID=html.escape(tenant_id, quote=True),
                    STATUS=html.escape(str(tenant.get("status") or "active"), quote=True),
                    QUOTA_USED=html.escape(str(quota.get("used", "")), quote=True),
                    QUOTA_LIMIT=html.escape(str(quota.get("daily_qa_quota", "")), quote=True),
                    PACK_COUNT=str(len(packs)),
                    APPROVAL_COUNT=str(len(approvals)),
                    MESSAGE_COUNT=str(messages),
                    CREATED_AT=html.escape(str(tenant.get("created_at") or ""), quote=True),
                    EXPIRES_AT=html.escape(str(tenant.get("expires_at") or ""), quote=True),
                    HIRE_CARD=hire_card,
                    LOGOUT_CSRF=self._csrf(),
                    CSRF=csrf,
                    REAL_DISABLED="" if str(principal.get("role") or "") in (
                        "director", "owner") else " disabled",
                    CONFIRM_ROW=(
                        '<div id="import-confirm-row"'
                        + ("" if str(principal.get("role") or "") in ("director", "owner")
                           else " hidden") + '><label>'
                        '<input type="checkbox" name="real_confirm" value="yes"> '
                        "I confirm this is real data</label></div>"
                    ),
                    GENERATED_AT=datetime.now(timezone.utc).strftime("%d %B %Y, %H:%M UTC"),
                    HOST=socket.gethostname(),
                    VOICE_WIDGET=voice_ui.widget_html(csrf, signed_in=True),
                )
                self._send(200, page)
                return
            tenant_name = str(tenant.get("name") or "Qafloor tenant")
        except Exception:
            # Generic text: the exception may carry paths or database detail.
            self._send(500, "<html><body><h1>500 dashboard unavailable</h1>"
                           "<p>The tenant record could not be read. Nothing was changed.</p>"
                           "</body></html>")
            return
        finally:
            store.close()
        initials = "".join(
            part[0].upper() for part in tenant_name.replace("@", " ").split()[:2]
        ) or "Q"
        can_act = str(principal.get("role") or "viewer") in ("director", "owner")
        review = getattr(self.session, "review", None)
        scenario_id = str(getattr(review, "scenario_id", "") or "")
        page = dashboard_ui.render_dashboard_page(
            tenant_name=tenant_name,
            avatar_initials=initials,
            can_chat=True,
            can_act=can_act,
            review_scenario_id=scenario_id,
            csrf=csrf,
            data_source="Demo case (invented sample ledger)",
        )
        self._send(200, page, csp=DASHBOARD_CSP)

    # -- tenant Agent page ------------------------------------------------- #
    def _tenant_demo(self, tenant_id: str) -> bool:
        """True for the seeded demo tenant, which is read only. The demo flag
        comes from the tenant store, never from a request body."""
        store = _tenant_store()
        if store is None:
            return False
        try:
            tenant = store.get_tenant(tenant_id)
        except Exception:
            return False
        finally:
            store.close()
        return bool(tenant and tenant.get("demo"))

    def handle_agent_get(self) -> None:
        """GET /room/agent: the signed-in tenant's Agent page.

        A tenant session is required; anonymous visitors get 401 and no page
        content. The page changes no tenant data: it writes no chat record, no
        brain row and no Telegram row, and it sends nothing. The brain and the
        Telegram store are read for the tenant's own row only.
        """
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_401("Sign in to continue.")
            return
        tenant_id = principal["tenant_id"]
        params = parse_qs(urlparse(self.path).query)
        notice = (params.get("notice") or [""])[0][:400]
        error = bool(params.get("error"))
        try:
            brain = tenant_brain.summary(tenant_id)
            brain_error = False
        except Exception:
            logger.exception("agent page: brain status read failed for tenant %s", tenant_id)
            brain, brain_error = None, True
        store = _tenant_store()
        try:
            memory = store.memory_get(tenant_id)
        finally:
            store.close()
        try:
            page = agent_ui.render_agent_page(
                brain=brain,
                brain_error=brain_error,
                # One session token for the page and its buttons, so a
                # GET writes nothing, not even a CSRF row.
                csrf=self._csrf(),
                logout_csrf=self._csrf(),
                notice=notice,
                error=error,
                tenant_id=tenant_id,
                demo=self._tenant_demo(tenant_id),
                memory=memory,
            )
        except Exception:
            logger.exception("agent page: render failed for tenant %s", tenant_id)
            self._send(503, "<html><body><h1>503 agent page unavailable</h1>"
                           "<p>The Agent page could not be rendered. Nothing was changed.</p>"
                           "</body></html>")
            return
        self._send(200, page, csp=AGENT_CSP)

    def _telegram_form_ok(self, form: dict[str, str]) -> bool:
        """The shared CSRF rule for the Telegram actions: form or header."""
        return self._csrf_matches(self._csrf_token(form))

    def _telegram_form(self) -> dict[str, str]:
        """Form fields for a Telegram action: a form post or a JSON body.

        The Agent page posts a form. A scripted caller sends JSON and the
        token in the X-CSRF-Token header, so the body is parsed the same way.
        """
        content_type = (self.headers.get("Content-Type") or "").lower()
        if "application/json" in content_type:
            body = self._read_json_body()
            return {
                str(key): str(value)
                for key, value in body.items()
                if isinstance(value, (str, int, float, bool))
            }
        return self._read_form()

    def _telegram_csrf_fail(self) -> None:
        self._send(403, "<html><body><h1>403 forbidden</h1>"
                       "<p>Missing or invalid CSRF token. Reload the Agent page.</p>"
                       "</body></html>")

    def handle_agent_telegram_save(self) -> None:
        """POST /agent/telegram/save: store this tenant's Telegram fields.

        Per-tenant storage, the token encrypted at rest, and a token the page
        never receives. An empty token keeps the stored token; a blank allowed
        ids or chat id field clears that field. Nothing is sent to Telegram
        here, and no test is run on save.
        """
        if _rate_limited(f"agent-telegram-save:{self.client_address[0]}", 20, 60):
            self._send_json(429, {"ok": False, "reason": "Rate limited."})
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_json(401, {"ok": False, "reason": "Sign in to set up Telegram."})
            return
        form = self._telegram_form()
        if not self._telegram_form_ok(form):
            self._telegram_csrf_fail()
            return
        tenant_id = principal["tenant_id"]
        try:
            result = telegram_mod.save_config(
                tenant_id,
                token=form.get("token") or None,
                allowed_users=form.get("allowed_users", None),
                chat_id=form.get("chat_id", None),
            )
        except Exception:
            logger.exception("agent telegram save failed for tenant %s", tenant_id)
            self._redirect("/room/agent?error=1&notice=" + quote(
                "The Telegram settings could not be saved. Nothing was changed."), status=303)
            return
        if not result["ok"]:
            self._redirect("/room/agent?error=1&notice=" + quote(
                "Telegram was not saved. " + result["reason"]), status=303)
            return
        self._redirect("/room/agent?notice=" + quote("Telegram saved for this tenant."), status=303)

    def handle_agent_telegram_test(self) -> None:
        """POST /agent/telegram/test: one getMe call for this tenant.

        getMe only, so nothing is sent to anyone. The result is written to the
        tenant's own row and the page is redirected back with a short notice.
        """
        if _rate_limited(f"agent-telegram-test:{self.client_address[0]}", 12, 60):
            self._send_json(429, {"ok": False, "reason": "Rate limited."})
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_json(401, {"ok": False, "reason": "Sign in to test your Telegram bot."})
            return
        form = self._telegram_form()
        if not self._telegram_form_ok(form):
            self._telegram_csrf_fail()
            return
        tenant_id = principal["tenant_id"]
        try:
            result = telegram_mod.test_connection(tenant_id)
        except Exception:
            logger.exception("agent telegram test failed for tenant %s", tenant_id)
            self._redirect("/room/agent?error=1&notice=" + quote(
                "The Telegram check could not run. Nothing was changed."), status=303)
            return
        if result["ok"]:
            username = result.get("bot_username") or "the bot"
            self._redirect("/room/agent?notice=" + quote(
                f"Connection check passed. Qa is connected as @{username}."), status=303)
            return
        self._redirect("/room/agent?error=1&notice=" + quote(
            "The connection check failed: " + result["reason"] + "."), status=303)

    def handle_agent_telegram_send(self) -> None:
        """POST /agent/telegram/send: one explicit test message.

        Only this button sends, only to the stored chat id, and never on the
        demo tenant, which is read only. A failed send changes no config.
        """
        if _rate_limited(f"agent-telegram-send:{self.client_address[0]}", 12, 60):
            self._send_json(429, {"ok": False, "reason": "Rate limited."})
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_json(401, {"ok": False, "reason": "Sign in to send a Telegram test message."})
            return
        form = self._telegram_form()
        if not self._telegram_form_ok(form):
            self._telegram_csrf_fail()
            return
        tenant_id = principal["tenant_id"]
        if self._tenant_demo(tenant_id):
            self._redirect("/room/agent?error=1&notice=" + quote(
                telegram_mod.disabled_for_demo()), status=303)
            return
        try:
            result = telegram_mod.send_message(tenant_id, "Qa is live on Telegram.")
        except Exception:
            logger.exception("agent telegram send failed for tenant %s", tenant_id)
            self._redirect("/room/agent?error=1&notice=" + quote(
                "The test message could not be sent. Nothing was changed."), status=303)
            return
        if result["ok"]:
            self._redirect("/room/agent?notice=" + quote(
                "Test message sent. If it does not appear, check the home chat id."), status=303)
            return
        self._redirect("/room/agent?error=1&notice=" + quote(
            "The test message was not sent: " + result["reason"] + "."), status=303)

    def handle_agent_telegram_create(self) -> None:
        """POST /agent/telegram/create: start this tenant's own bot creation.

        The Hermes Desktop pairing flow mints a QR and a link; the token stays
        with the portal and is stored only after the customer creates the bot.
        Nothing is sent to Telegram here, and no answer path runs.
        """
        if _rate_limited(f"agent-telegram-create:{self.client_address[0]}", 6, 60):
            self._send_json(429, {"ok": False, "reason": "Rate limited."})
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_json(401, {"ok": False, "reason": "Sign in to create your bot."})
            return
        form = self._telegram_form()
        if not self._telegram_form_ok(form):
            self._telegram_csrf_fail()
            return
        tenant_id = principal["tenant_id"]
        if self._tenant_demo(tenant_id):
            self._redirect("/room/agent?error=1&notice=" + quote(
                telegram_mod.disabled_for_demo()), status=303)
            return
        try:
            result = telegram_bot.start_bot_creation(tenant_id)
        except Exception:
            logger.exception("telegram create failed for tenant %s", tenant_id)
            self._redirect("/room/agent?error=1&notice=" + quote(
                "The bot creation could not start. Nothing was created."), status=303)
            return
        if result.get("ok"):
            self._redirect("/room/agent?notice=" + quote(
                "Bot creation started. Scan the QR on this page with your phone, "
                "then press Check when the bot is created."), status=303)
            return
        self._redirect("/room/agent?error=1&notice=" + quote(
            str(result.get("reason") or "The bot was not created.")), status=303)

    def handle_agent_telegram_create_poll(self) -> None:
        """POST /agent/telegram/create/poll: finish a waiting bot creation.

        One poll per press. When the bot exists its token is stored encrypted
        and the pairing is cleared. A still-pending pairing changes nothing.
        """
        if _rate_limited(f"agent-telegram-create-poll:{self.client_address[0]}", 12, 60):
            self._send_json(429, {"ok": False, "reason": "Rate limited."})
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_json(401, {"ok": False, "reason": "Sign in to check your bot."})
            return
        form = self._telegram_form()
        if not self._telegram_form_ok(form):
            self._telegram_csrf_fail()
            return
        tenant_id = principal["tenant_id"]
        if self._tenant_demo(tenant_id):
            self._redirect("/room/agent?error=1&notice=" + quote(
                telegram_mod.disabled_for_demo()), status=303)
            return
        try:
            result = telegram_bot.poll_bot_creation(tenant_id)
        except Exception:
            logger.exception("telegram create poll failed for tenant %s", tenant_id)
            self._redirect("/room/agent?error=1&notice=" + quote(
                "The bot creation check could not run. Nothing was stored."), status=303)
            return
        if result.get("ok"):
            self._redirect("/room/agent?notice=" + quote(
                f"Bot created and connected as @{result.get('bot_username')}. "
                "Only the user ids you added can use it."), status=303)
            return
        if str(result.get("reason")) == "still_waiting":
            self._redirect("/room/agent?notice=" + quote(
                "The bot is not created yet. Scan the QR, then press Check again."),
                status=303)
            return
        self._redirect("/room/agent?error=1&notice=" + quote(
            str(result.get("reason") or "The bot was not created. Nothing was stored.")),
            status=303)

    def handle_agent_telegram_check(self) -> None:
        """POST /agent/telegram/check: poll this tenant's bot once, now.

        The visible button for deployments where the background poller is off.
        The stored offset means a message already answered is not answered twice.
        """
        if _rate_limited(f"agent-telegram-check:{self.client_address[0]}", 8, 60):
            self._send_json(429, {"ok": False, "reason": "Rate limited."})
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_json(401, {"ok": False, "reason": "Sign in to check your bot."})
            return
        form = self._telegram_form()
        if not self._telegram_form_ok(form):
            self._telegram_csrf_fail()
            return
        tenant_id = principal["tenant_id"]
        if self._tenant_demo(tenant_id):
            self._redirect("/room/agent?error=1&notice=" + quote(
                telegram_mod.disabled_for_demo()), status=303)
            return
        try:
            result = telegram_bot.poll_once(
                tenant_id,
                answer=lambda text, tid: _answer_tenant_text(tid, text),
            )
        except Exception:
            logger.exception("telegram check failed for tenant %s", tenant_id)
            self._redirect("/room/agent?error=1&notice=" + quote(
                "The check could not run. Nothing was answered."), status=303)
            return
        if result.get("ok"):
            self._redirect("/room/agent?notice=" + quote(
                "Checked for new messages."), status=303)
            return
        self._redirect("/room/agent?error=1&notice=" + quote(
            f"The check did not run: {result.get('reason')}."), status=303)

    def handle_agent_test(self) -> None:
        """POST /agent/test: one validated model call for the tenant's brain.

        The Agent page button is the only caller. CSRF is checked with the
        session token the page and the sign-out form carry. The result
        redirects back to the Agent page with a short notice. The key is never
        read here.
        """
        if _rate_limited(f"agent-test:{self.client_address[0]}", 10, 60):
            self._send_json(429, {"ok": False, "reason": "Rate limited."})
            return
        principal = self._signed_in_tenant()
        if principal is None:
            self._send_json(401, {"ok": False, "reason": "Sign in to test your model brain."})
            return
        tenant_id = principal["tenant_id"]
        form = self._read_form()
        if not self._csrf_valid(form):
            return
        try:
            result = tenant_brain.check(tenant_id)
        except Exception:
            logger.exception("agent test: brain check failed for tenant %s", tenant_id)
            self._redirect("/room/agent?notice=" + quote(
                "The brain check could not run. Nothing was changed."), status=303)
            return
        if result.connected:
            self._redirect("/room/agent?notice=" + quote(
                "Connection check passed. Qa is connected."), status=303)
        detail = " ".join((result.last_error or "unknown reason").split()).rstrip(".")[:300]
        self._redirect("/room/agent?error=1&notice=" + quote(
            "The connection check failed: " + detail + "."), status=303)

    # -- judge front door (Vite build) ---------------------------------------- #
    def _serve_landing_index(self) -> None:
        """Serve the built Qafloor front door at /.

        The page is a static Vite build. If the build is missing this is a
        clear 503, never the old 401 session text and never a redirect into
        the authenticated room.
        """
        if not LANDING_INDEX.is_file():
            self._send(
                503,
                "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                "<title>Qafloor — front door build missing</title></head><body>"
                "<h1>Front door build missing</h1>"
                "<p>Run <code>npm run build</code> in frontend/ and restart the app.</p>"
                "</body></html>",
                "text/html; charset=utf-8",
            )
            return
        self._send(
            200,
            LANDING_INDEX.read_bytes(),
            "text/html; charset=utf-8",
            csp=LANDING_CSP,
        )

    def _serve_landing_root_file(self, name: str) -> None:
        """Serve one allowlisted root file from frontend/dist, path-safe.

        The hero media and the favicons live at the build root, outside
        /assets/, so they get their own narrow route: an allowlisted name
        resolved against LANDING_DIST and required to stay inside it. Same
        ETag and cache policy as a build asset, with a shorter max-age because
        these URLs are not content-hashed.
        """
        root = (LANDING_DIST / name).resolve()
        dist_root = LANDING_DIST.resolve()
        if not str(root).startswith(str(dist_root) + "/") or not root.is_file():
            self._send(404, "not found")
            return
        self._serve_build_file(root, LANDING_ROOT_FILES[name], False, LANDING_ROOT_CACHE)

    def _serve_landing_asset(self, asset_path: str) -> None:
        """Serve one built asset from frontend/dist/assets, path-safe."""
        root = (LANDING_ASSETS / asset_path).resolve()
        assets_root = LANDING_ASSETS.resolve()
        if not str(root).startswith(str(assets_root) + "/") or not root.is_file():
            self._send(404, "not found")
            return
        body = root.read_bytes()
        content_type = STATIC_CONTENT_TYPES.get(root.suffix, "application/octet-stream")
        etag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
        if_none_match = self.headers.get("If-None-Match", "")
        if etag in [part.strip() for part in if_none_match.split(",") if part.strip()]:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.send_header("Content-Length", "0")
            for name, value in SECURITY_HEADERS.items():
                if name == "Cache-Control":
                    continue
                self.send_header(name, value)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        for name, value in SECURITY_HEADERS.items():
            if name == "Cache-Control":
                continue
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    # -- static ------------------------------------------------------------ #
    def serve_static(self, filename: str) -> None:
        # The dashboard HTML is served per request with the current build
        # version injected into its asset URLs, so a deploy reaches every
        # client. It stays no-store: it carries the CSRF token and is rendered
        # per request.
        if filename == "qafloor-dashboard/index.html":
            body = asset_version.inject(
                (DASHBOARD_DIR / "index.html").read_text(encoding="utf-8")
            ).encode("utf-8")
            self._send(200, body, "text/html; charset=utf-8")
            return
        # Northflank deploys from a GitHub text snapshot, which cannot carry
        # the selected logo PNG binary. Its exact bytes ship as base64 text
        # beside it; decode and serve/write those bytes unchanged. This is
        # the selected logo 05 as-is, never a redraw or substitute.
        if filename == "qafloor-selected-logo-05.png":
            encoded = STATIC_DIR / "qafloor-selected-logo-05.png.b64"
            if encoded.is_file():
                logo = base64.b64decode(encoded.read_text(encoding="ascii"))
                target = STATIC_DIR / filename
                if not target.is_file():
                    try:
                        target.write_bytes(logo)
                    except OSError:
                        pass  # read-only runtime: serving bytes still works
                self._send(200, logo, "image/png")
                return
        version = asset_version.version_in_path("/static/" + filename)
        if version is not None:
            # /static/qafloor-dashboard/v<hash>/<asset> maps to the real build
            # file. The URL is immutable only while it names the current build.
            relative = "/".join(filename.split("/")[2:])
            path = (DASHBOARD_DIR / relative).resolve()
            dashboard_root = DASHBOARD_DIR.resolve()
            if not str(path).startswith(str(dashboard_root) + "/") or not path.is_file():
                self._send(404, "not found")
                return
            content_type = STATIC_CONTENT_TYPES.get(path.suffix, "application/octet-stream")
            self._serve_build_file(path, content_type, version == asset_version.build_id())
            return
        path = (STATIC_DIR / filename).resolve()
        # Tightened prefix check: must start with STATIC_DIR.resolve() + "/"
        # (trailing separator ensures we don't escape the static root).
        static_root = str(STATIC_DIR.resolve()) + "/"
        if not path.is_file() or not str(path).startswith(static_root):
            self._send(404, "not found")
            return
        content_type = STATIC_CONTENT_TYPES.get(path.suffix, "application/octet-stream")
        # /static/qafloor-dashboard ships fixed build assets (fonts, stylesheet,
        # script, background video). Only the versioned URL for the current
        # build is immutable for a year; the unversioned URL is no-store so a
        # deploy reaches returning clients. HTML stays no-store because the
        # dashboard page is rendered per request.
        dashboard_asset = (
            DASHBOARD_DIR.resolve() in path.parents
            and path.suffix.lower() not in (".html", ".htm")
        )
        if not dashboard_asset:
            # Everything outside the dashboard keeps the app-wide no-store
            # baseline through the normal _send path, so a file that forgets a
            # policy can never be cached by accident.
            self._send(200, path.read_bytes(), content_type)
            return
        self._serve_build_file(path, content_type, False)

    def _serve_build_file(self, path: Path, content_type: str, immutable: bool,
                      policy: str | None = None) -> None:
        """Send one build file with an ETag and the cache policy for its URL."""
        body = path.read_bytes()
        etag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
        policy = policy or (asset_version.IMMUTABLE if immutable else asset_version.NO_STORE)
        if_none_match = self.headers.get("If-None-Match", "")
        if etag in [part.strip() for part in if_none_match.split(",") if part.strip()]:
            # 304 repeats the validators, carries no body, and keeps every
            # security header so a cached copy cannot drop a policy.
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", policy)
            self.send_header("Content-Length", "0")
            for name, value in SECURITY_HEADERS.items():
                if name == "Cache-Control":
                    continue
                self.send_header(name, value)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", policy)
        for name, value in SECURITY_HEADERS.items():
            if name == "Cache-Control":
                continue
            self.send_header(name, value)
        self.end_headers()
        # HEAD mirrors GET headers (including Content-Length) with no body.
        if self.command != "HEAD":
            self.wfile.write(body)


    # -- login GET ----------------------------------------------------- #

    def _operator_director(self) -> bool:
        """True only for the operator director cookie, never a tenant session."""
        expected_hash = director_credential_hash()
        supplied = self._cookies().get(DIRECTOR_COOKIE, "")
        if not expected_hash or not supplied:
            return False
        return director_session_valid(supplied)

    def _require_operator_director(self) -> bool:
        if self._operator_director():
            return True
        self._send_401("Director sign-in required.", "/login", "Sign in as director")
        return False

    def _require_operator_only(self) -> bool:
        """Operator-only gate for shared review and approval data.

        True only for the operator director cookie. A signed-in tenant is
        refused 403: the request is authenticated, but it is not the operator,
        and the tenant's own decisions live on /room/<action> and
        /portal/<action>, which branch on the tenant principal. An anonymous
        visitor is refused 401. Without this gate a tenant director could read
        and decide the shared review session and the shared invoice, which is
        cross-tenant privilege escalation.
        """
        if self._operator_director():
            return True
        if self._signed_in_tenant() is not None:
            self._send(
                403,
                '<html><body><h1>403 forbidden</h1>'
                '<p>Operator sign-in required. Tenant decisions are made on the '
                'room pages.</p></body></html>',
            )
            return False
        self._send_401("Director sign-in required.", "/login", "Sign in as director")
        return False

    def _send_tenant_session(self, result: dict, location: str = "/room") -> None:
        """Set the tenant session cookie pair and redirect."""
        secure = "; Secure" if _cookie_secure() else ""
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header(
            "Set-Cookie",
            f"{TENANT_COOKIE}={result['session_token']}; HttpOnly; "
            f"SameSite=Strict; Path=/{secure}",
        )
        self.send_header(
            "Set-Cookie",
            f"{TENANT_ID_COOKIE}={result['tenant_id']}; HttpOnly; "
            f"SameSite=Strict; Path=/{secure}",
        )
        self.send_header("Content-Length", "0")
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()

    def _clear_session_cookies(self) -> None:
        """Expire the director and both tenant cookies on the same attributes
        they were set with, so the browser drops them immediately."""
        secure = "; Secure" if _cookie_secure() else ""
        for name in (DIRECTOR_COOKIE, TENANT_COOKIE, TENANT_ID_COOKIE, VISITOR_COOKIE):
            self.send_header(
                "Set-Cookie",
                f"{name}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0{secure}",
            )

    def _admin_page(self, *, selected_tenant_id: str | None = None,
                    new_link: str | None = None, new_email: str | None = None,
                    new_expires_at: str | None = None,
                    error: str | None = None) -> None:
        """Render the invite console for the chosen tenant (or the first)."""
        store = _tenant_store()
        if store is None:
            self._send(503, "<h1>503 invites not configured</h1>")
            return
        try:
            tenants = store.list_tenants()
            selected = None
            if tenants:
                if selected_tenant_id and any(
                        t["id"] == selected_tenant_id for t in tenants):
                    selected = next(
                        t for t in tenants if t["id"] == selected_tenant_id)
                else:
                    selected = tenants[0]
            invites = store.list_invites(selected["id"]) if selected else []
        finally:
            store.close()
        body = admin_invites.invites_page(
            tenants=tenants,
            selected=selected,
            invites=invites,
            csrf_token=self._csrf(),
            new_link=new_link,
            new_email=new_email,
            new_expires_at=new_expires_at,
            error=error,
        )
        self._send(200, body)

    def handle_admin_invites_get(self) -> None:
        if not self._require_operator_director():
            return
        selected = parse_qs(urlparse(self.path).query).get("tenant", [""])[0]
        self._admin_page(selected_tenant_id=selected or None)

    def handle_admin_invites_post(self) -> None:
        if not self._require_operator_director():
            return
        form = self._read_form()
        if not self._csrf_valid(form):
            return
        tenant_id = form.get("tenant_id", "")
        email = form.get("email", "").strip().lower()
        role = form.get("role", "viewer")
        try:
            ttl_hours = int(form.get("ttl_hours", "72"))
        except ValueError:
            self._admin_page(selected_tenant_id=tenant_id,
                             error="Link lifetime must be a whole number of hours.")
            return
        if not 1 <= ttl_hours <= 720:
            self._admin_page(
                selected_tenant_id=tenant_id,
                error="Link lifetime must be between 1 and 720 hours.",
            )
            return
        store = _tenant_store()
        if store is None:
            self._send(503, "<h1>503 invites not configured</h1>")
            return
        try:
            try:
                created = store.invite_user(tenant_id, email, role,
                                           ttl_hours=ttl_hours)
            except (ValueError, NotFound, TenancyError) as exc:
                self._admin_page(
                    selected_tenant_id=tenant_id,
                    error=f"Could not create the invite: {exc}",
                )
                return
            base = os.environ.get("QAFLOOR_PUBLIC_BASE_URL", "").rstrip("/")
            if not base:
                host = self.headers.get("Host", "127.0.0.1")
                scheme = "https" if _cookie_secure() else "http"
                base = f"{scheme}://{host}"
            link = (f"{base}/invite/accept?token={quote(created['token'])}"
                    f"&email={quote(created['email'])}")
            self._admin_page(
                selected_tenant_id=tenant_id,
                new_link=link,
                new_email=created["email"],
                new_expires_at=created["expires_at"],
            )
        finally:
            store.close()

    def handle_invite_accept_get(self) -> None:
        """GET /invite/accept: the sign-up page, prefilled from a shared link.

        Issues the pre-session cookie when the visitor has none and renders
        that visitor's CSRF token, so the POST is bound to the browser that
        opened the invite link. A token from another visitor's page does not
        validate here.
        """
        query = parse_qs(urlparse(self.path).query)
        email = query.get("email", [""])[0]
        token = query.get("token", [""])[0]
        visitor = self._cookie(VISITOR_COOKIE)
        set_cookie: list[str] = []
        if not visitor and not self._csrf_subject():
            visitor = secrets.token_urlsafe(32)
            set_cookie.append(_visitor_set_cookie(visitor))
        csrf = self._csrf() or _csrf_token_for_subject("visit:" + visitor)
        self._send(
            200,
            admin_invites.invite_accept_page(
                email=email, token=token, csrf_token=csrf,
            ),
            cookies=set_cookie or None,
        )

    def handle_invite_accept(self) -> None:
        """Invite onboarding: single-use token -> password -> session cookie."""
        # A single-use 256-bit token makes guessing infeasible, so this cap only
        # stops floods. It is generous because many users can share one office
        # NAT and the test umbrella reruns the whole suite in one process.
        if _rate_limited(f"invite:{self.client_address[0]}", 2000, 300):
            self._send(429, "<h1>429 rate limited</h1>"); return
        form = self._read_form()
        # CSRF first, before the invite is validated or consumed: a cross-site
        # POST must not reach the invite logic at all, and a token belonging to
        # another visitor's page must not be accepted here.
        if not self._csrf_valid(form):
            return
        token = form.get("token", "")
        email = form.get("email", "")
        password = form.get("password")
        confirm = form.get("confirm")
        if "password" not in form or not password or not confirm or password != confirm:
            # No passwordless accept: the invite token alone must never open a
            # session without a password. A missing field is a 400, not a skip.
            if not password or not confirm:
                error = "A password and its confirmation are required to accept this invite."
            else:
                error = "Passwords must be at least 8 characters and match."
            self._send(
                400,
                admin_invites.invite_accept_page(
                    email=email, token=token, csrf_token=self._csrf(),
                    error=error),
            )
            return
        store = _tenant_store()
        if store is None:
            self._send(503, "<h1>503 invite onboarding not configured</h1>"); return
        try:
            try:
                result = store.accept_invite(token, email=email, password=password)
            except ValueError as exc:
                self._send(
                    400,
                    admin_invites.invite_accept_page(
                        email=email, token=token, csrf_token=self._csrf(),
                        error=str(exc)),
                )
                return
            except PermissionDenied:
                self._send(
                    401,
                    admin_invites.invite_accept_page(
                        email=email, token=token, csrf_token=self._csrf(),
                        error="That invite was issued to a different email address."),
                )
                return
            except Expired:
                self._send(
                    401,
                    admin_invites.invite_accept_page(
                        email=email, token=token, csrf_token=self._csrf(),
                        error="This invite has expired."),
                )
                return
            except InvalidToken:
                self._send(
                    401,
                    admin_invites.invite_accept_page(
                        email=email, token=token, csrf_token=self._csrf(),
                        error="This invite is invalid, already used, or expired."),
                )
                return
            except TenancyError:
                self._send(
                    401,
                    admin_invites.invite_accept_page(
                        email=email, token=token, csrf_token=self._csrf(),
                        error="This invite cannot be used right now."),
                )
                return
        finally:
            store.close()
        self._send_tenant_session(result, "/room")

    def handle_legal_get(self, page: str) -> None:
        """GET /terms or /privacy: public legal pages, no auth, static wording."""
        sections = {"terms": _TERMS_SECTIONS, "privacy": _PRIVACY_SECTIONS}.get(page)
        if sections is None:
            self._send(404, "<html><body><h1>404 not found</h1></body></html>")
            return
        titles = {"terms": "Terms of use", "privacy": "Privacy"}
        body = render_template(
            "legal.html",
            LEGAL_TITLE=titles[page],
            LEGAL_BODY=_legal_sections(sections),
            DISCLAIMER_LINE=DISCLAIMER_LINE,
        )
        self._send(200, body)

    def handle_login_get(self, error: str = "", email: str = "") -> None:
        """GET /login: the aurora glass sign-in page.

        The page is read only here. The POST handles credential checks, the
        session cookie and the redirect to /room; a failed submit re-renders
        this page with a fixed sentence above the forms and keeps the address
        the visitor typed.

        The form carries a token bound to this visitor's pre-session cookie,
        which is issued on the first visit. A token from one visitor's /login
        is therefore useless with another visitor's cookies, and the login
        POST cannot be driven from another site.
        """
        visitor = self._cookie(VISITOR_COOKIE)
        set_cookie: list[str] = []
        if not visitor and not self._csrf_subject():
            visitor = secrets.token_urlsafe(32)
            set_cookie.append(_visitor_set_cookie(visitor))
        # The page carries whatever token its own POST would accept: the
        # visitor's for an anonymous visitor, the signed-in session's when a
        # session cookie is already present.
        csrf = self._csrf() or _csrf_token_for_subject("visit:" + visitor)
        self._send(
            200,
            login_ui.render_login_page(
                csrf=csrf,
                error=error,
                email=email,
            ),
            csp=AURORA_DEMO_CSP,
            cookies=set_cookie or None,
        )

    # -- login POST ----------------------------------------------------- #

    def _require_csrf(self, form: dict[str, str]) -> bool:
        """True when the form carries this request's session token; else 403.

        Used before authentication on /login, where the expected token is the
        one bound to the visitor's pre-session cookie.
        """
        return self._csrf_valid(form)

    def handle_login_post(self) -> None:
        # CSRF is checked before the credential is verified: a cross-site
        # POST cannot sign anyone in, and cannot probe the credential either.
        form = self._read_form()
        if not self._require_csrf(form):
            return
        email = form.get("email", "").strip()
        password = form.get("password", "")
        token = form.get("director_token", "")
        if not email and not password and not token:
            # An empty submit used to fall through to the director check and
            # come back as "Invalid director token". Say what is missing.
            self.handle_login_get("Enter your email and password.", email=email)
            return
        if bool(email) != bool(password) and not token:
            self.handle_login_get("Enter your email and password.", email=email)
            return
        if token and not email and not password:
            self.handle_director_login(form)
            return
        self.handle_tenant_login(form)

    def handle_director_login(self, form: dict[str, str]) -> None:
        token = form.get("director_token", "")
        key = _login_key_for(form)
        ip_key = _login_ip_key(self)
        if _login_blocked(key) or _login_ip_blocked(ip_key):
            self._send(429, '<html><body><h1>429 too many attempts</h1>'
                           '<p>Try again later.</p></body></html>')
            return
        # Verify the submitted token against the configured credential.
        if not verify_director_credential(token):
            _login_record_failure(key)
            _login_record_ip_failure(ip_key)
            # Re-render the sign-in page with the sentence above the cards.
            # The page is a GET-shaped render, so it answers 200: the submit
            # failed, but the form is still there and the visitor can try again.
            self.handle_login_get("Invalid director token.")
            return
        _login_clear(key)
        # Set the session cookie: HTTP-only, SameSite=Strict, with the same
        # absolute expiry the session record carries (Max-Age), and Secure by
        # default.  The value is the HMAC digest of the credential, never the
        # credential itself.
        self.session._director_identity = "director (portal)"
        ttl = _director_session_ttl()
        secure = "; Secure" if _cookie_secure() else ""
        self.send_response(302)
        self.send_header("Location", "/room")
        self.send_header(
            "Set-Cookie",
            "{}={}; HttpOnly; SameSite=Strict; Path=/; Max-Age={}{}".format(
                DIRECTOR_COOKIE, mint_director_session(), ttl, secure,
            ),
        )
        self.send_header("Content-Length", "0")
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()

    def handle_tenant_login(self, form: dict[str, str]) -> None:
        """Tenant email+password sign-in. Sets the session cookie pair."""
        email = form.get("email", "")
        password = form.get("password", "")
        key = _login_key_for(form)
        ip_key = _login_ip_key(self)
        if _login_blocked(key) or _login_ip_blocked(ip_key):
            self._send(429, '<html><body><h1>429 too many attempts</h1>'
                           '<p>Try again later.</p></body></html>')
            return
        store = _tenant_store()
        if store is None:
            self._send(503, "<h1>503 sign-in not configured</h1>")
            return
        try:
            result = store.login(email, password)
        finally:
            store.close()
        if result is None:
            _login_record_failure(key)
            _login_record_ip_failure(ip_key)
            # Re-render the sign-in page with the sentence above the cards and
            # the address kept, so a typo is fixed without retyping it.
            self.handle_login_get("Invalid email or password.", email=email)
            return
        _login_clear(key)
        self._send_tenant_session(result, "/room")
    def log_message(self, fmt: str, *args: object) -> None:  # quieter console
        print(f"[approval] {fmt % args}", flush=True)


# --------------------------------------------------------------------------- #
# server
# --------------------------------------------------------------------------- #
DISCLAIMER_LINE = ("Estimates from stated assumptions. Not financial advice. "
                  "No funds move. Sample data.")


def _legal_sections(sections) -> str:
    """Render static (heading, paragraphs, bullets) tuples as legal HTML."""
    parts = []
    for heading, paragraphs, bullets in sections:
        block = f"<h2>{html_escape(heading)}</h2>"
        for paragraph in paragraphs:
            block += f"<p>{html_escape(paragraph)}</p>"
        if bullets:
            block += "<ul>" + "".join(
                f"<li>{html_escape(item)}</li>" for item in bullets
            ) + "</ul>"
        parts.append(block)
    return "".join(parts)


_TERMS_SECTIONS = [
    ("What this is",
     ["Qafloor is a demo of cash-flow forecasting and a director approval step. "
      "It is not a bank, a payments provider or an accounting system. You can "
      "try the public sample room at /demo without an account."],
     []),
    ("Sample data",
     ["Unless you sign in and import your own numbers, every figure is invented "
      "sample data. Nothing here describes a real company, invoice, supplier or "
      "bank account. The sample ledger is labelled wherever it appears."],
     []),
    ("Estimates from stated assumptions",
     ["Every forecast is an estimate built from the assumptions shown with it, "
      "not a prediction or a promise. If an invoice pays late, cash can fall "
      "below zero. The dashboard shows that case next to the base case so the "
      "difference is visible."],
     []),
    ("Not financial advice",
     ["Qafloor and Qa do not give financial, legal, tax or accounting advice. "
      "Qa prepares drafts and packs: it recommends, it does not decide. "
      "Decisions about payments, discounts and cash are yours. Ask a qualified "
      "professional before you act."],
     []),
    ("No funds move",
     ["The demo never moves money. There is no bank, payment or card "
      "integration. Sending is simulated, and approving a pack in the demo "
      "transfers nothing. No money has moved in any sample run."],
     []),
    ("Qa cannot approve",
     ["Qa has no approve tool. Only a signed-in director or owner can approve "
      "or hold a pack, and a simulated send happens only after approval. The "
      "agent cannot bypass that step."],
     []),
    ("No warranty; no liability",
     ["The demo is provided as-is, without warranty of any kind. It is a "
      "sample, not a contract for services and not an offer of financial "
      "guidance. We are not liable for decisions made from it. Any real "
      "engagement needs its own written agreement."],
     []),
    ("Your use",
     ["Do not use the demo to process real personal or financial data unless "
      "you are entitled to do so and have your own agreement in place. Keep "
      "your director token private. Do not use another person's account."],
     []),
    ("Changes",
     ["We may change the demo and these notices. The page shows the current "
      "version; there is no separate version history."],
     []),
    ("Contact",
     ["Questions about the demo go to the operator of this Qafloor instance. "
      "There is no support desk or service level in the demo."],
     []),
]

_PRIVACY_SECTIONS = [
    ("Who is responsible",
     ["The operator of this Qafloor instance (Euphoria Experiences) is "
      "responsible for the demo data described here. This page covers the "
      "demo, not any separate product you may be offered later."],
     []),
    ("What we process",
     ["Your session cookie: an HttpOnly, SameSite=Strict cookie that keeps you "
      "signed in for this demo. It is not used for advertising.",
      "What you type in chat with Qa, and any data you import after signing "
      "in, stored in the instance's configured files.",
      "The public front door loads fonts and a 3D scene from third-party "
      "providers (Google Fonts and Spline). As with any web page, those "
      "providers may receive your request and IP address.",
      "When the Qa model lane is connected, the text you send Qa may be sent "
      "to the model provider (Nous Portal) to generate a draft. The figures "
      "come from Qafloor's own tools, not from the model."],
     []),
    ("Why we process it",
     ["To run the forecast, prepare a pack, answer your question, and keep "
      "the audit record of approvals and simulated sends. The audit record "
      "binds content, not a person's identity."],
     []),
    ("What we do not do",
     ["We do not sell data, run advertising or profiling, or share data for "
      "marketing. The demo does not move money and does not contact your bank "
      "or suppliers."],
     []),
    ("Cookies and local storage",
     ["Only strictly necessary session cookies are set, plus a local-storage "
      "value that remembers your theme choice. No non-essential cookies or "
      "consent banner are needed for them."],
     []),
    ("Retention and deletion",
     ["The demo has no automatic retention schedule. Chat transcripts and "
      "imported data stay in the instance's files until the operator deletes "
      "them. You can ask the operator to delete your data, and a signed-in "
      "owner or director can download their own record with /export. Tenant "
      "deletion does not by itself erase chat transcripts or the audit trail."],
     []),
    ("Security",
     ["Session cookies are HttpOnly and SameSite=Strict (Secure where the host "
      "requires it), state-changing forms carry CSRF tokens, and tenant data "
      "is scoped to the session. No system is risk-free; this is a demo, not "
      "a production service."],
     []),
    ("Your rights",
     ["If you have data-protection rights in your jurisdiction (such as under "
      "Saudi PDPL or GDPR), you can ask the operator for access, correction or "
      "deletion. This demo has no self-service access or deletion route; ask "
      "the operator and they will action it manually."],
     []),
    ("Changes",
     ["We may change this notice. The page shows the current version."],
     []),
    ("Contact",
     ["Questions or a deletion request go to the operator of this Qafloor "
      "instance."],
     []),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, runner: Handler, addr: str, port: int) -> None:
        super().__init__((addr, port), runner)
        Handler.session = runner.session


def _is_demo_tenant(tenant_id: str) -> bool:
    """True for the read-only demo tenant, which must never be polled or sent."""
    store = _tenant_store()
    if store is None:
        return False
    try:
        tenant = store.get_tenant(tenant_id)
        return bool(tenant and tenant.get("demo"))
    except Exception:
        return False
    finally:
        store.close()


def _deferred_phrase(count: int) -> str:
    """One clause for /health: what is waiting when the sweep cannot run."""
    if count < 0:
        return "expired hires not countable"
    if count == 0:
        return "no expired hires waiting"
    return f"{count} expired hire(s) not deleted"


def _count_expired_hires(db_path: str) -> int:
    """Count active expired hires for the degraded sweep notice.

    Read only and failure free: a database that cannot be read reports -1
    rather than blocking startup or failing /ready.
    """
    try:
        from cashflow.tenancy import TenantStore

        store = TenantStore(db_path)
        try:
            return store.count_expired_active()
        finally:
            store.close()
    except Exception:  # noqa: BLE001 - the count is a notice, not a gate
        return -1


def main() -> None:
    parser = argparse.ArgumentParser(description="CashFlowEngine approval screen (stdlib-only)")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"), help="bind address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", DEFAULT_PORT)), help=f"bind port (default {DEFAULT_PORT})")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logger = logging.getLogger("qafloor.web")

    # Startup gate: a missing or short CSRF secret warns once and the app
    # boots with a random per-process secret; a 32+ value keeps tokens stable.
    _check_csrf_secret_at_startup()

    # Origin/host check: refuse non-loopback without explicit opt-in.
    _check_origin_bind_address(args.host)

    session = AppraisalSession(REPO_ROOT / "data" / "approvals.json")
    # Attach the live session to the request handler class (shared across
    # request threads, one sample invoice per server instance).
    Handler.session = session
    server = Server(Handler, args.host, args.port)
    if os.environ.get("CASHFLOW_ALLOW_NON_LOCAL"):
        from cashflow.qa_worker import start_background
        start_background(args.port)
    # Automatic expiry: a tenant who never opens /hire still loses their
    # sandbox on the day their hire ends. The sweep runs in this process,
    # so it dies with the portal and restarts with it. Disable with
    # QAFLOOR_SWEEP=0 only for a deliberate single-run/manual setup; /health
    # then reports why the sweep is off, and /ready stays 200 because the
    # portal serves.
    db_path = str(tenant_db_path())
    storage_problems = prepare_storage()
    for problem in storage_problems:
        logger.error("qafloor storage problem at startup: %s", problem)
    sweep_store = None
    sweep_thread = None
    sweep_stop = None
    if _manager_configured():
        # The Manager owns the lifecycle: it pauses after 20 minutes idle and
        # wipes expiry. A second sweeper here would race it on the same services.
        from cashflow.expiry_sweep import mark_sweep_degraded

        mark_sweep_degraded(
            "delegated to the Manager; it pauses idle sandboxes and wipes expiry"
        )
        sweep_store = sweep_thread = sweep_stop = None
        logger.info("qafloor expiry sweep delegated to the Manager")
    elif os.environ.get("QAFLOOR_SWEEP", "1") != "0":
        from cashflow.expiry_sweep import (
            interval_from_env,
            mark_sweep_degraded,
            start_sweep_thread,
        )
        from cashflow.tenancy import TenantStore
        interval = interval_from_env()
        try:
            try:
                sandbox_manager = _build_sandbox_manager()
            except Exception as exc:  # noqa: BLE001 - a broken template must not
                logger.error("qafloor sandbox manager unavailable: %s: %s",  # start the
                             type(exc).__name__, exc)                  # portal
                sandbox_manager = None
            if sandbox_manager is None:
                # Fail closed for deletion, not for availability. Without
                # Northflank the sweep must not delete tenants and leave
                # their sandboxes running, so it stays off. But a missing
                # token is not an outage: /ready must stay 200 while the
                # portal serves, and /health names what is waiting. Failing
                # /ready here only restarts a platform that cannot fix it.
                deferred = _count_expired_hires(db_path)
                mark_sweep_degraded(
                    "Northflank sandbox manager unavailable; "
                    + _deferred_phrase(deferred),
                    deferred=deferred,
                )
                logger.warning(
                    "qafloor expiry sweep degraded: Northflank sandbox manager "
                    "unavailable; %s",
                    _deferred_phrase(deferred),
                )
                sweep_store = None
                sweep_thread = None
                sweep_stop = None
            else:
                _set_shared_sandbox_manager(sandbox_manager)
                sweep_store = TenantStore(db_path, notifier=HireNotifier(),
                                          sandbox_manager=sandbox_manager)
                sweep_thread, sweep_stop = start_sweep_thread(sweep_store,
                                                             interval=interval)
                logger.info("qafloor expiry sweep every %.0fs on %s", interval, db_path)
        except Exception as exc:  # noqa: BLE001
            logger.error("qafloor expiry sweep not started: %s: %s",
                         type(exc).__name__, exc)
            mark_sweep_degraded(f"sweep start failed: {type(exc).__name__}")
            sweep_store = None
            sweep_thread = None
            sweep_stop = None
    else:
        from cashflow.expiry_sweep import mark_sweep_degraded
        logger.info("qafloor expiry sweep disabled (QAFLOOR_SWEEP=0)")
        mark_sweep_degraded("disabled by QAFLOOR_SWEEP=0")
    # Telegram: each tenant's own bot is polled from this process, so a message
    # gets the same answer and the same memory as the portal chat. The poller
    # owns the per-bot offset, so a message is answered once. Disable with
    # QAFLOOR_TELEGRAM_POLL=0 for a manual /agent/telegram/check setup.
    tg_stop = None
    tg_thread = None
    if os.environ.get("QAFLOOR_TELEGRAM_POLL", "1") != "0":
        try:
            tg_stop = threading.Event()
            tg_thread = threading.Thread(
                target=telegram_bot.poll_loop,
                args=(tg_stop,),
                kwargs={
                    "answer": lambda text, tid: _answer_tenant_text(tid, text),
                    "is_demo": _is_demo_tenant,
                    "interval": float(
                        os.environ.get("QAFLOOR_TELEGRAM_POLL_INTERVAL", "3")),
                },
                name="qafloor-telegram-poller",
                daemon=True,
            )
            tg_thread.start()
            logger.info("qafloor telegram poller started")
        except Exception as exc:
            logger.error("qafloor telegram poller not started: %s", type(exc).__name__)
            tg_thread = None
            tg_stop = None
    else:
        logger.info("qafloor telegram poller disabled (QAFLOOR_TELEGRAM_POLL=0)")
    print(f"\nCashFlowEngine approval screen -> http://{args.host}:{args.port}/approval/{session.invoice.id}\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped", flush=True)
    finally:
        if sweep_stop is not None:
            sweep_stop.set()
        if sweep_thread is not None:
            sweep_thread.join(timeout=10)
        if sweep_store is not None:
            sweep_store.close()
        if tg_stop is not None:
            tg_stop.set()
        if tg_thread is not None:
            tg_thread.join(timeout=10)
        raise SystemExit(0)


# --------------------------------------------------------------------------- #
# origin/host check
# --------------------------------------------------------------------------- #


def _check_origin_bind_address(addr: str) -> None:
    """Refuse to bind a non-loopback address without an explicit opt-in flag.

    The only supported bind address for this prototype is 127.0.0.1 (loopback).
    Setting CASHFLOW_ALLOW_NON_LOCAL=1 in the environment is the explicit opt‑in
    that permits binding to other addresses.
    """
    if addr == "127.0.0.1":
        return
    allowed = os.environ.get("CASHFLOW_ALLOW_NON_LOCAL")
    if not allowed:
        msg = f"Refusing to bind non-loopback address {addr}; set CASHFLOW_ALLOW_NON_LOCAL=1 to opt-in."
        raise ValueError(msg)

if __name__ == "__main__":
    main()
