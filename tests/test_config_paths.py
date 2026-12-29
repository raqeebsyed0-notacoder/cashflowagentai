"""Config paths: review decisions and the outbox default under the data root.

The live host mounts the state volume at /data. The compose image mounts it
at /app/data. The repository's data/ directory is the fallback for local runs
and for an image with neither volume writable. These tests pin the defaults
and every override so a deploy cannot silently write into a read-only source
tree, and so the first writable volume wins.
"""

from __future__ import annotations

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


def test_data_root_falls_back_to_the_repository_data_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("QAFLOOR_DATA_DIR", raising=False)
    monkeypatch.setattr(paths, "_DATA_CANDIDATES", (str(tmp_path / "missing"),))
    assert paths.data_root() == paths.REPO_ROOT / "data"


def test_data_root_prefers_the_first_writable_volume(monkeypatch, tmp_path):
    monkeypatch.delenv("QAFLOOR_DATA_DIR", raising=False)
    live = tmp_path / "data"
    compose = tmp_path / "appdata"
    live.mkdir()
    compose.mkdir()
    monkeypatch.setattr(
        paths, "_DATA_CANDIDATES", (str(live), str(compose))
    )
    assert paths.data_root() == live


def test_data_root_uses_the_compose_volume_when_live_missing(monkeypatch, tmp_path):
    monkeypatch.delenv("QAFLOOR_DATA_DIR", raising=False)
    compose = tmp_path / "appdata"
    compose.mkdir()
    monkeypatch.setattr(
        paths, "_DATA_CANDIDATES", (str(tmp_path / "missing"), str(compose))
    )
    assert paths.data_root() == compose


def test_review_paths_are_absolute(monkeypatch, tmp_path):
    monkeypatch.setenv("QAFLOOR_DATA_DIR", str(tmp_path))
    assert paths.review_store_file().is_absolute()
    assert paths.review_outbox_directory().is_absolute()