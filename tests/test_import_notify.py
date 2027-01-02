"""CSV import preview, pack-ready notify dry-run, Qa bridge no-approve."""

import importlib.util
import json
import os
import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from cashflow.import_csv import TEMPLATE_CSV, preview_csv
from cashflow.notify import NotifyError, notify_pack_ready

REPO = Path(__file__).resolve().parent.parent


def _load_bridge():
    spec = importlib.util.spec_from_file_location(
        "qafloor_bridge", REPO / "qa-template" / "qafloor_bridge.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- CSV import -----------------------------------------------------------

def test_template_preview_totals_exact_decimal():
    preview = preview_csv(TEMPLATE_CSV, data_label="sample")
    assert preview.ok
    assert preview.data_label == "sample"
    assert len(preview.rows) == 2
    assert preview.totals_in == {"AED": Decimal("12500.00")}
    assert preview.totals_out == {"AED": Decimal("4200.00")}
    assert preview.net("AED") == Decimal("8300.00")
    assert all(isinstance(row.amount, Decimal) for row in preview.rows)


def test_label_is_required_and_checked():
    with pytest.raises(ValueError):
        preview_csv(TEMPLATE_CSV, data_label="")
    with pytest.raises(ValueError):
        preview_csv(TEMPLATE_CSV, data_label="production")


def test_validation_errors_per_row():
    text = (
        "date,description,amount,currency,type\n"
        "2026-02-30,Bad date,10.00,AED,in\n"
        "2026-01-05,,10.00,AED,in\n"
        "2026-01-05,Negative,-5.00,AED,in\n"
        "2026-01-05,Separators,\"1,000.00\",AED,in\n"
        "2026-01-05,Bad currency,10.00,XXX,in\n"
        "2026-01-05,Bad type,10.00,AED,sideways\n"
        "2026-01-06,Good row,0.10,AED,in\n"
        "2026-01-07,Good row two,0.20,AED,in\n"
    )
    preview = preview_csv(text, data_label="real")
    assert not preview.ok
    by_row = {}
    for error in preview.errors:
        by_row.setdefault(error.row_number, []).append(error.field)
    assert by_row[2] == ["date"]
    assert by_row[3] == ["description"]
    assert by_row[4] == ["amount"]
    assert by_row[5] == ["amount"]
    assert by_row[6] == ["currency"]
    assert by_row[7] == ["type"]
    # Exact Decimal: 0.10 + 0.20 is 0.30, never a float artefact.
    assert preview.totals_in == {"AED": Decimal("0.30")}
    assert len(preview.rows) == 2


def test_bad_header_rejected():
    preview = preview_csv("date,amount\n2026-01-05,10.00\n", data_label="real")
    assert not preview.ok
    assert preview.errors[0].field == "header"
    assert preview.rows == []


def test_dedupe_within_file_and_against_existing():
    text = (
        "date,description,amount,currency,type\n"
        "2026-01-05,Customer payment,100.00,AED,in\n"
        "2026-01-05,  customer   PAYMENT ,100.0,AED,in\n"
        "2026-01-06,Rent,40.00,AED,out\n"
    )
    preview = preview_csv(text, data_label="real")
    assert preview.duplicate_rows == [3]
    assert len(preview.rows) == 2
    assert preview.totals_in == {"AED": Decimal("100.00")}

    again = preview_csv(
        text,
        data_label="real",
        existing_hashes=[row.dedupe_hash for row in preview.rows],
    )
    assert again.rows == []
    assert again.duplicate_rows == [2, 3, 4]
    assert again.totals_in == {} and again.totals_out == {}


def test_mixed_currency_file_is_refused_not_summed():
    text = (
        "date,description,amount,currency,type\n"
        "2026-01-05,A,10.000,KWD,in\n"
        "2026-01-05,B,10.00,AED,in\n"
    )
    preview = preview_csv(text, data_label="sample")
    assert not preview.ok
    assert preview.rows == []
    assert preview.totals_in == {} and preview.totals_out == {}
    assert len(preview.errors) == 1
    error = preview.errors[0]
    assert error.row_number == 0 and error.field == "currency"
    assert "KWD" in error.message and "AED" in error.message
    assert "stated rate" in error.message


def test_three_decimal_precision_is_preserved_in_totals():
    text = (
        "date,description,amount,currency,type\n"
        "2026-01-05,A,10.001,KWD,in\n"
        "2026-01-06,B,0.002,KWD,in\n"
        "2026-01-07,C,10.000,KWD,out\n"
    )
    preview = preview_csv(text, data_label="sample")
    assert preview.ok
    # 10.001 + 0.002 is 10.003, not a float artefact and not rounded to 2 dp.
    assert preview.totals_in == {"KWD": Decimal("10.003")}
    assert preview.totals_out == {"KWD": Decimal("10.000")}
    assert preview.net("KWD") == Decimal("0.003")
    assert format(preview.net("KWD"), "f") == "0.003"


def test_optional_vat_column_is_accepted_and_reported_separately():
    text = (
        "date,description,amount,currency,type,vat\n"
        "2026-01-05,Invoice,100.000,AED,in,15.000\n"
        "2026-01-06,Rent,50.00,AED,out,0.000\n"
        "2026-01-07,Blank vat,5.00,AED,in,\n"
    )
    preview = preview_csv(text, data_label="sample")
    assert preview.ok
    assert len(preview.rows) == 3
    assert preview.rows[0].vat == Decimal("15.000")
    assert preview.rows[1].vat == Decimal("0.000")
    assert preview.rows[2].vat == Decimal("0")
    # VAT is reported, not folded into the cash movement.
    assert preview.totals_in == {"AED": Decimal("105.000")}
    assert preview.totals_vat_in == {"AED": Decimal("15.000")}
    assert preview.totals_out == {"AED": Decimal("50.00")}
    assert preview.totals_vat_out == {"AED": Decimal("0.000")}


def test_vat_column_rejects_negative_or_junk():
    text = (
        "date,description,amount,currency,type,vat\n"
        "2026-01-05,Bad vat,10.00,AED,in,-1.00\n"
        "2026-01-06,Junk vat,10.00,AED,in,\"1,000.00\"\n"
    )
    preview = preview_csv(text, data_label="sample")
    assert not preview.ok
    by_row = {error.row_number: error.field for error in preview.errors}
    assert by_row[2] == "vat"
    assert by_row[3] == "vat"


# --- Notify ---------------------------------------------------------------

def test_notify_dry_run_writes_outbox_without_secrets_or_figures(tmp_path):
    outbox = tmp_path / "outbox.jsonl"
    env = {
        "QAFLOOR_OUTBOX_FILE": str(outbox),
        "QAFLOOR_SMTP_PASSWORD": "must-never-appear",
    }
    result = notify_pack_ready(
        pack_id="pack-123",
        content_hash="abc123hash",
        portal_url="https://portal.example.test/packs/pack-123",
        floor_label="below floor",
        recipient="director@example.test",
        environ=env,
    )
    assert result.status == "dry_run"
    record = json.loads(outbox.read_text(encoding="utf-8").strip())
    assert record["pack_id"] == "pack-123"
    body = record["body"]
    assert "pack-123" in body
    assert "abc123hash" in body
    assert "https://portal.example.test/packs/pack-123" in body
    assert "below floor" in body
    assert "must-never-appear" not in outbox.read_text(encoding="utf-8")


def test_notify_refuses_figures_in_floor_label(tmp_path):
    with pytest.raises(NotifyError):
        notify_pack_ready(
            pack_id="pack-123",
            content_hash="abc123hash",
            portal_url="https://portal.example.test/packs/pack-123",
            floor_label="below floor by 4200 AED",
            recipient="director@example.test",
            environ={"QAFLOOR_OUTBOX_FILE": str(tmp_path / "o.jsonl")},
        )


def test_notify_smtp_path_uses_env_and_hides_password_on_failure():
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            sent["host"], sent["port"] = host, port

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self):
            sent["tls"] = True

        def login(self, username, password):
            sent["username"] = username

        def send_message(self, message):
            sent["subject"] = message["Subject"]
            sent["body"] = message.get_content()

    env = {
        "QAFLOOR_SMTP_HOST": "smtp.example.test",
        "QAFLOOR_SMTP_PORT": "587",
        "QAFLOOR_SMTP_FROM": "qafloor@example.test",
        "QAFLOOR_SMTP_USERNAME": "mailer",
        "QAFLOOR_SMTP_PASSWORD": "must-never-appear",
        "QAFLOOR_NOTIFY_TO": "director@example.test",
        "QAFLOOR_PORTAL_URL": "https://portal.example.test",
    }
    result = notify_pack_ready(
        pack_id="pack-9",
        content_hash="hash9",
        floor_label="above floor",
        environ=env,
        smtp_factory=FakeSMTP,
    )
    assert result.status == "sent"
    assert sent["tls"] is True
    assert "pack-9" in sent["body"] and "hash9" in sent["body"]
    assert "must-never-appear" not in sent["body"]


# --- Qa bridge ------------------------------------------------------------

def test_bridge_has_no_approve_command():
    bridge = _load_bridge()
    assert set(bridge.COMMAND_TO_TOOL) == {
        "forecast", "actions", "prepare", "simulate", "read"
    }
    with pytest.raises(SystemExit) as excinfo:
        bridge.build_parser().parse_args(["approve", "--pack-id", "pack-1"])
    assert excinfo.value.code == 2
    with pytest.raises(ValueError):
        bridge.call_bridge("approve", {"pack_id": "pack-1"}, environ={})


def test_bridge_maps_commands_and_sends_tenant_token(capsys):
    bridge = _load_bridge()
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"ok": true}'

    def fake_opener(request, timeout=None):
        captured["url"] = request.full_url
        captured["auth"] = request.get_header("Authorization")
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse()

    env = {
        "QAFLOOR_BRIDGE_URL": "https://bridge.example.test",
        "QAFLOOR_TENANT_ID": "tenant-1",
        "QAFLOOR_TENANT_TOKEN": "tenant-secret",
    }
    code = bridge.main(
        ["prepare", "--action-id", "confirm_payment_date"],
        environ=env,
        opener=fake_opener,
    )
    assert code == 0
    assert captured["payload"] == {"action_id": "confirm_payment_date"}
    assert captured["url"].endswith("/agent/prepare")
    assert captured["auth"] == "Bearer tenant-secret"
    assert "tenant-secret" not in capsys.readouterr().out


def test_bridge_requires_token_env(capsys):
    bridge = _load_bridge()
    code = bridge.main(
        ["actions"], environ={"QAFLOOR_BRIDGE_URL": "https://bridge.example.test"}
    )
    assert code == 1
    assert "QAFLOOR_TENANT_TOKEN" in capsys.readouterr().err


def test_qa_rules_cover_the_contract():
    rules = (REPO / "qa-template" / "QA-RULES.md").read_text(encoding="utf-8")
    for phrase in (
        "free model lane",
        "own Nous",
        "never approves",
        "Five tools only",
        "Quota",
        "Stop conditions",
    ):
        assert phrase in rules
