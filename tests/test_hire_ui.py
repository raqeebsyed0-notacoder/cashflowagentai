"""Qafloor P8: the hire page badge and the receipt's audience.

The badge must not claim a deletion that has not happened yet, and the
receipt copy must say who holds it: the tenant is signed out when it is
written, so it is not shown to them.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cashflow.web import hire as hire_ui  # noqa: E402


def _state(status: str, deleted_at: str | None = None) -> dict:
    return {
        "tenant_id": "tenant-1",
        "hire_days": 3,
        "started_at": "2026-12-01T00:00:00+00:00",
        "expires_at": "2026-12-04T00:00:00+00:00",
        "expires_at_epoch": 0,
        "status": status,
        "seconds_remaining": 0,
        "days_remaining": 0,
        "billing": "test_sample",
        "payment": "none",
        "deleted_at": deleted_at,
    }


def _receipt() -> dict:
    return {
        "receipt_id": "rcpt_test",
        "tenant_id": "tenant-1",
        "hire_days": 3,
        "hired_at": "2026-12-01T00:00:00+00:00",
        "expires_at": "2026-12-04T00:00:00+00:00",
        "deleted_at": "2026-12-04T00:00:00+00:00",
        "billing": "test_sample",
        "payment": "none",
        "deleted_counts": {"packs": 1, "users": 1},
        "kept_counts": {"audit_log_entries": 4, "hire_record": 1,
                        "deletion_receipt": 1},
        "kept_for_audit": ["audit_log"],
    }


def test_expired_badge_says_deletion_pending_not_deleted():
    body = hire_ui.hire_page(_state("expired"), None, None)
    assert "Ended - deletion pending" in body
    assert "sandbox deleted" not in body


def test_deleted_badge_still_says_deleted():
    body = hire_ui.hire_page(_state("deleted", deleted_at="2026-12-04T00:00:00+00:00"),
                             None, None)
    assert ">Deleted<" in body
    assert "deletion pending" not in body


def test_receipt_copy_names_the_operator_as_the_holder():
    body = hire_ui.hire_page(_state("deleted", deleted_at="2026-12-04T00:00:00+00:00"),
                             None, _receipt())
    assert "belongs to your operator" in body
    assert "not shown to them" in body
    assert "This receipt contains no financial content" in body

def test_hire_page_offers_download_before_expiry():
    body = hire_ui.hire_page(_state("active"), None, None)
    assert "Download your data before expiry" in body
    assert "href='/export'" in body


def test_expired_hire_page_offers_download():
    body = hire_ui.hire_page(_state("expired"), None, None)
    assert "Download your data before expiry" in body


def test_deleted_hire_page_hides_download():
    body = hire_ui.hire_page(
        _state("deleted", deleted_at="2026-12-04T00:00:00+00:00"), None, None)
    assert "Download your data before expiry" not in body
