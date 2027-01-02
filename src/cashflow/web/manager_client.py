"""Client for the Qafloor Manager service.

The Manager is one small service that holds the Northflank token and the model
key. The portal never holds either. This module is the only place the portal
talks to it, and it is the only place the portal's signing key is used.

Trust, per the goal: one Ed25519 key pair. The private key goes to the Manager
and to ~/.config/qafloor/ (mode 600). The public key goes in the repo. A
request is signed over method, path, body, a timestamp and a one-time nonce, and
the Manager refuses a stale timestamp, a repeated nonce or a bad signature.
A replay of a signed body is therefore refused by the Manager, and this client
never retries a non-idempotent POST: a retry after an ambiguous response would
be a second create.
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

#: The public key shipped in the repo. The private key is never in the repo.
REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PUBLIC_KEY = REPO_ROOT / "keys" / "manager-public-key.pem"
DEFAULT_PRIVATE_KEY = Path.home() / ".config" / "qafloor" / "manager-private-key.pem"

TIMESTAMP_TOLERANCE_SECONDS = 60
TIMEOUT_SECONDS = float(os.environ.get("QF_MANAGER_TIMEOUT", "90"))


class ManagerError(Exception):
    """The Manager answered, but not with what the caller needed."""


class ManagerUnavailable(ManagerError):
    """No Manager, or the Manager did not answer. Fail closed, never fake."""


class ManagerFull(ManagerError):
    """The project is at its cap. The body carries the true place in line."""

    def __init__(self, message: str, queue_position: int | None = None) -> None:
        super().__init__(message)
        self.queue_position = queue_position


class ManagerUnsupported(ManagerError):
    """The Manager is running but has not implemented this operation yet."""


def _b64_payload(raw: str) -> bytes:
    """The DER inside a PEM block, or the raw base64 when the file is base64."""
    text = raw.strip()
    if text.startswith("-----"):
        lines = [line for line in text.splitlines() if not line.startswith("-----")]
        return base64.b64decode("".join(lines))
    try:
        return base64.b64decode(text, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise ManagerError("the key file is neither PEM nor base64") from exc


def _load_private_key(path: Path) -> Ed25519PrivateKey:
    der = _b64_payload(path.read_text(encoding="utf-8"))
    if len(der) == 32:  # raw seed
        return Ed25519PrivateKey.from_private_bytes(der)
    if len(der) == 48:  # PKCS8 DER: 16-byte header then the 32-byte seed
        return Ed25519PrivateKey.from_private_bytes(der[16:])
    raise ManagerError(f"manager private key at {path} is not a 32-byte seed or PKCS8")


def private_key_path() -> Path:
    return Path(os.environ.get("QAFLOOR_MANAGER_PRIVATE_KEY", str(DEFAULT_PRIVATE_KEY)))


def public_key_path() -> Path:
    return Path(os.environ.get("QAFLOOR_MANAGER_PUBLIC_KEY", str(DEFAULT_PUBLIC_KEY)))


def load_private_key() -> Ed25519PrivateKey:
    path = private_key_path()
    if not path.exists():
        raise ManagerUnavailable(
            f"the Manager private key is not at {path}; the portal cannot sign "
            "a Manager request, so nothing is created"
        )
    return _load_private_key(path)


def load_public_key() -> Ed25519PublicKey:
    path = public_key_path()
    if not path.exists():
        raise ManagerError(f"the Manager public key is not in the repo at {path}")
    raw = path.read_text(encoding="utf-8").strip()
    if raw.startswith("-----"):
        lines = [line for line in raw.splitlines() if not line.startswith("-----")]
        der = base64.b64decode("".join(lines))
        # SPKI DER starts with the 12-byte prefix, then the 32-byte key.
        return Ed25519PublicKey.from_public_bytes(der[12:])
    return Ed25519PublicKey.from_public_bytes(base64.b64decode(raw, validate=True))


def _signed(private_key: Ed25519PrivateKey, method: str, path: str, body: bytes) -> dict[str, str]:
    timestamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    signed = "\n".join([method, path, timestamp, nonce, body.decode("utf-8", "replace")]).encode()
    return {
        "X-QF-Method": method,
        "X-QF-Path": path,
        "X-QF-Timestamp": timestamp,
        "X-QF-Nonce": nonce,
        "X-QF-Signature": base64.b64encode(private_key.sign(signed)).decode(),
        "Content-Type": "application/json",
    }


class ManagerClient:
    """One Manager endpoint, one key pair, no retries on a create."""

    def __init__(self, base_url: str | None = None, *, timeout: float | None = None) -> None:
        self.base_url = (base_url or os.environ.get("QAFLOOR_MANAGER_URL") or "").rstrip("/")
        if not self.base_url:
            raise ManagerUnavailable(
                "QAFLOOR_MANAGER_URL is not set: the portal has no Manager to "
                "create a team in, so it refuses to sign up"
            )
        self.timeout = timeout if timeout is not None else TIMEOUT_SECONDS
        self._private_key: Ed25519PrivateKey | None = None

    @property
    def private_key(self) -> Ed25519PrivateKey:
        if self._private_key is None:
            self._private_key = load_private_key()
        return self._private_key

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        body = b"" if payload is None else json.dumps(payload, separators=(",", ":")).encode()
        headers = _signed(self.private_key, method, path, body)
        # http.client, not urllib: urllib re-cases the QF headers, and the
        # Manager looks them up in the exact case it signed.
        parts = urllib.parse.urlsplit(self.base_url)
        connection = http.client.HTTPConnection(
            parts.hostname, parts.port or (443 if parts.scheme == "https" else 80),
            timeout=self.timeout,
        )
        try:
            connection.request(method, path, body=body or None, headers=headers)
            response = connection.getresponse()
            raw = response.read()
            status = response.status
        except OSError as exc:
            raise ManagerUnavailable(f"the Manager is not reachable: {exc}") from exc
        finally:
            connection.close()
        if status >= 400:
            try:
                data = json.loads(raw or b"{}")
            except ValueError:
                data = {"error": raw.decode("utf-8", "replace")[:400]}
            if status == 409:
                raise ManagerFull(
                    str(data.get("error") or "the project is full"),
                    queue_position=data.get("queue_position"),
                )
            if status == 404:
                raise ManagerUnsupported(
                    f"the Manager has no {method} {path}: {data.get('error', 'not found')}"
                )
            if status == 401:
                raise ManagerError(f"the Manager refused the signed request: {data.get('error')}")
            raise ManagerError(f"the Manager answered {status}: {data.get('error', '')}")
        try:
            return json.loads(raw or b"{}")
        except ValueError as exc:
            raise ManagerError("the Manager answered with something that is not JSON") from exc

    def raw(self, method: str, path: str, body: bytes,
            content_type: str = "application/json") -> bytes:
        """One signed request that returns the raw body (for audio).

        A non-2xx raises ManagerError carrying the Manager's message. One
        attempt, no retry: the caller decides whether to ask again.
        """
        headers = _signed(self.private_key, method, path, body)
        headers["Content-Type"] = content_type
        # http.client, not urllib: urllib re-cases the QF headers, and the
        # Manager looks them up in the exact case it signed.
        parts = urllib.parse.urlsplit(self.base_url)
        connection = http.client.HTTPConnection(
            parts.hostname, parts.port or (443 if parts.scheme == "https" else 80),
            timeout=self.timeout,
        )
        try:
            connection.request(method, path, body=body or None, headers=headers)
            response = connection.getresponse()
            raw = response.read()
            status = response.status
        except OSError as exc:
            raise ManagerUnavailable(f"the Manager is not reachable: {exc}") from exc
        finally:
            connection.close()
        if status >= 400:
            try:
                data = json.loads(raw or b"{}")
            except ValueError:
                data = {"error": raw.decode("utf-8", "replace")[:400]}
            if status == 404:
                raise ManagerUnsupported(
                    f"the Manager has no {method} {path}: {data.get('error', 'not found')}"
                )
            if status == 401:
                raise ManagerError(f"the Manager refused the signed request: {data.get('error')}")
            raise ManagerError(f"the Manager answered {status}: {data.get('error', '')}")
        return raw

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    def public_key(self) -> dict[str, str]:
        return self._request("GET", "/v1/public-key")

    def sandboxes(self) -> list[dict[str, Any]]:
        return self._request("GET", "/v1/sandboxes").get("sandboxes", [])

    def create(self, *, customer_id: str, hire_id: str | None = None,
              demo: bool = False, plan: str = "nf-compute-50",
              env: dict[str, str] | None = None) -> dict[str, Any]:
        """Create the customer's sandbox. A non-idempotent POST: no retry."""
        payload: dict[str, Any] = {
            "customer_id": customer_id,
            "hire_id": hire_id,
            "demo": demo,
            "plan": plan,
            "env": {str(k): str(v) for k, v in (env or {}).items()},
        }
        return self._request("POST", "/v1/sandboxes", payload)

    def wipe(self, service_id: str) -> dict[str, Any]:
        return self._request("POST", f"/v1/sandboxes/{urllib.parse.quote(service_id, safe='')}/wipe")