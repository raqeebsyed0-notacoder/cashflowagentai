"""Config paths: review decisions and the outbox default under the data root.

The live host mounts the state volume at /data. The repository's data/
directory is the fallback for local runs and the compose image. These tests
pin the defaults and every override so a deploy cannot silently write into a
read-only source tree, and so /data is the default where it is writable.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from cashflow import paths


@pytest.fixture(autouse=True)
def _reset_data_root(monkeypatch):
    """Drop the per-process data-root cache so each test sees its own env."""
    monkeypatch.setattr(paths, "_DATA_ROOT", None)
    yield


def test_defaults_are_under_the_data_root(monkeypatch, tmp_path):
    monkeypatch.setenv("QAFLOOR_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("CASHFLOW_AUDIT_FILE", raising=False)
    monkeypatch.delenv("QAFLOOR_TENANT_DB", raising=False)
    monkeypatch.delenv("CASHFLOW_REVIEW_STORE", raising=False)
    monkeypatch.delenv("CASHFLOW_REVIEW_OUTBOX", raising=False)
    monkeypatch.delenv("QAFLOOR_OUTBOX_FILE", raising=False)
    assert paths.data_root() == tmp_path
    assert paths.review_store_file() == tmp_path / "review-decisions.json"
    assert paths.review_outbox_directory() == tmp_path / "outbox"
    assert paths.notify_outbox_path() == tmp_path / "notify-outbox.jsonl"
    assert paths.audit_path() == tmp_path / "audit.jsonl"
    assert paths.tenant_db_path() == tmp_path / "tenants.db"


def test_review_and_outbox_overrides(monkeypatch, tmp_path):
    monkeypatch.setenv("QAFLOOR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CASHFLOW_REVIEW_STORE", str(tmp_path / "custom-decisions.json"))
    monkeypatch.setenv("CASHFLOW_REVIEW_OUTBOX", str(tmp_path / "custom-outbox"))
    monkeypatch.setenv("QAFLOOR_OUTBOX_FILE", str(tmp_path / "custom-mail.jsonl"))
    assert paths.review_store_file() == tmp_path / "custom-decisions.json"
    assert paths.review_outbox_directory() == tmp_path / "custom-outbox"
    assert paths.notify_outbox_path() == tmp_path / "custom-mail.jsonl"


def test_data_root_falls_back_to_the_repository_data_dir(monkeypatch):
    monkeypatch.delenv("QAFLOOR_DATA_DIR", raising=False)
    if os.path.isdir("/data") and os.access("/data", os.W_OK):
        assert paths.data_root() == Path("/data")
    else:
        assert paths.data_root() == paths.REPO_ROOT / "data"


def test_review_paths_are_absolute(monkeypatch, tmp_path):
    monkeypatch.setenv("QAFLOOR_DATA_DIR", str(tmp_path))
    assert paths.review_store_file().is_absolute()
    assert paths.review_outbox_directory().is_absolute()