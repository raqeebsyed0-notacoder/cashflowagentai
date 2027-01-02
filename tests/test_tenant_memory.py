"""The tenant's company memory: one row per tenant, facts with their dates.

The memory is what the Lead keeps across sessions. It is keyed by the tenant,
not by a thread, so a new session starts from it and another tenant cannot
read it. These tests pin the shape, the extractor, the first-seen rule and
the honest empty state.
"""

from __future__ import annotations

import json

import pytest

from cashflow import tenant_memory
from cashflow.tenancy import TenantStore


def test_memory_starts_empty_and_is_honest():
    memory = tenant_memory.empty()
    assert tenant_memory.fact_rows(memory) == []
    assert tenant_memory.note_rows(memory) == []


def test_remember_extracts_a_fact_and_keeps_its_first_sighting():
    memory = tenant_memory.remember(tenant_memory.empty(), "Our payroll day is the 25th.")
    assert memory["facts"]["payroll_day"] == "the 25th"
    assert memory["fact_meta"]["payroll_day"]["first_seen"] == memory["fact_meta"]["payroll_day"]["last_seen"]
    first = memory["fact_meta"]["payroll_day"]["first_seen"]

    # Restating the same fact later must not erase when the Lead first knew it.
    again = tenant_memory.remember(memory, "Payroll is on the 25th.")
    assert again["facts"]["payroll_day"] == "the 25th"
    assert again["fact_meta"]["payroll_day"]["first_seen"] == first
    assert again["fact_meta"]["payroll_day"]["last_seen"] >= first


def test_remember_extracts_the_plan_length():
    memory = tenant_memory.remember(tenant_memory.empty(), "We run a 30 day plan.")
    assert memory["facts"]["plan_days"] == "30 days"


def test_every_message_is_a_note_with_its_time():
    memory = tenant_memory.remember(tenant_memory.empty(), "Who owns the payables file?")
    assert len(memory["notes"]) == 1
    assert memory["notes"][0]["text"] == "Who owns the payables file?"
    assert memory["notes"][0]["at"]


def test_notes_are_capped_and_duplicates_collapse():
    memory = tenant_memory.empty()
    for index in range(300):
        memory = tenant_memory.remember(memory, f"Message number {index}")
    assert len(memory["notes"]) == tenant_memory.MAX_NOTES
    memory = tenant_memory.remember(memory, "Message number 0")
    assert sum(1 for note in memory["notes"] if note["text"] == "Message number 0") == 1


def test_normalize_repairs_bad_data_without_inventing_facts():
    memory = tenant_memory.normalize({"facts": "not a dict", "notes": [1, None, {"text": "ok"}]})
    assert memory["facts"] == {}
    assert [note["text"] for note in memory["notes"]] == ["ok"]
    assert memory["updated_at"]


def test_memory_is_keyed_by_tenant_and_never_shared():
    """The store is the boundary: tenant A's memory cannot be read from B."""
    store = TenantStore(":memory:")
    try:
        alpha = store.create_tenant("Alpha", ttl_days=30)
        beta = store.create_tenant("Beta", ttl_days=30)
        store.memory_remember(alpha["id"], "Alpha payroll is the 25th.")
        alpha_memory = store.memory_get(alpha["id"])
        beta_memory = store.memory_get(beta["id"])
        assert alpha_memory is not None
        assert alpha_memory["facts"]["payroll_day"] == "the 25th"
        assert beta_memory is None or beta_memory["facts"] == {}
        assert "Alpha payroll" not in json.dumps(beta_memory or {})
    finally:
        store.close()


def test_memory_survives_a_store_reopen(tmp_path):
    path = tmp_path / "tenants.db"
    store = TenantStore(path)
    tenant = store.create_tenant("Persist", ttl_days=30)
    store.memory_remember(tenant["id"], "We run a 30 day plan.")
    store.close()

    reopened = TenantStore(path)
    try:
        block = reopened.memory_get(tenant["id"])
        assert block is not None
        assert block["facts"]["plan_days"] == "30 days"
        assert len(block["notes"]) == 1
    finally:
        reopened.close()