"""CSV import preview for Qafloor cash movements.

Preview only: this module validates and totals rows, it never writes to a
ledger. Amounts are exact ``Decimal`` values end to end; floats are never
used. Every import must be labelled ``sample`` or ``real`` by the caller so
sample data can never be silently treated as a tenant's real books. The
label is enforced by the caller: a real import needs an explicit confirmation
outside this function. A file mixing currencies is refused as a whole, never
added together. An optional ``vat`` column is accepted and reported separately
from the cash amount; VAT does not change the movement total.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Iterable, TextIO

__all__ = [
    "TEMPLATE_COLUMNS",
    "OPTIONAL_COLUMNS",
    "ACCEPTED_COLUMNS",
    "TEMPLATE_CSV",
    "DATA_LABELS",
    "CsvRow",
    "RowError",
    "ImportPreview",
    "dedupe_hash",
    "preview_csv",
    "write_template",
]

TEMPLATE_COLUMNS = ("date", "description", "amount", "currency", "type")
# VAT is optional. It is reported per row and per currency; it is not added to
# the cash amount, because the amount is the movement and VAT is a description
# of tax on it. The preview shows both so nobody has to guess which one they
# are reading.
OPTIONAL_COLUMNS = ("vat",)
ACCEPTED_COLUMNS = TEMPLATE_COLUMNS + OPTIONAL_COLUMNS
TEMPLATE_CSV = (
    "date,description,amount,currency,type\n"
    "2026-01-05,Customer payment received,12500.00,AED,in\n"
    "2026-01-07,Office rent,4200.00,AED,out\n"
)
DATA_LABELS = ("sample", "real")

# Currencies accepted at import. GCC first (the launch market), then common
# trade currencies. Anything else is a per-row error, not a silent pass.
SUPPORTED_CURRENCIES = frozenset(
    {
        "AED", "SAR", "QAR", "KWD", "BHD", "OMR",
        "USD", "EUR", "GBP", "INR", "PKR", "PHP", "CNY", "JPY",
    }
)

_TYPE_ALIASES = {
    "in": "in",
    "income": "in",
    "receipt": "in",
    "out": "out",
    "expense": "out",
    "payment": "out",
}

# Positive decimal, up to 3 fractional digits (KWD/BHD/OMR use 3).
# Rejects signs, thousands separators, exponents, NaN and Infinity, all of
# which Decimal() would otherwise accept.
_AMOUNT_RE = re.compile(r"^\d+(\.\d{1,3})?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class CsvRow:
    row_number: int
    date: date
    description: str
    amount: Decimal
    currency: str
    type: str  # "in" or "out"
    dedupe_hash: str
    data_label: str  # "sample" or "real"
    vat: Decimal = Decimal("0")


@dataclass(frozen=True)
class RowError:
    row_number: int
    field: str
    message: str


@dataclass
class ImportPreview:
    data_label: str
    rows: list[CsvRow] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)
    # Row numbers dropped as duplicates (within the file or against
    # ``existing_hashes``). Duplicates are excluded from rows and totals.
    duplicate_rows: list[int] = field(default_factory=list)
    # Exact Decimal totals per currency; currencies are never mixed.
    totals_in: dict[str, Decimal] = field(default_factory=dict)
    totals_out: dict[str, Decimal] = field(default_factory=dict)
    # VAT per currency, reported separately from the cash totals above.
    totals_vat_in: dict[str, Decimal] = field(default_factory=dict)
    totals_vat_out: dict[str, Decimal] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors

    def net(self, currency: str) -> Decimal:
        return self.totals_in.get(currency, Decimal("0")) - self.totals_out.get(
            currency, Decimal("0")
        )


def dedupe_hash(
    row_date: date, description: str, amount: Decimal, currency: str, row_type: str
) -> str:
    """Stable hash of the normalised row, for duplicate detection."""
    normalised = "|".join(
        [
            row_date.isoformat(),
            " ".join(description.split()).casefold(),
            format(amount.normalize(), "f"),
            currency.upper(),
            row_type,
        ]
    )
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


def write_template(path: str | Path) -> Path:
    target = Path(path)
    target.write_text(TEMPLATE_CSV, encoding="utf-8", newline="")
    return target


def preview_csv(
    source: str | Path | TextIO,
    *,
    data_label: str,
    existing_hashes: Iterable[str] = (),
) -> ImportPreview:
    """Validate CSV text/a path/a stream and return a preview.

    ``data_label`` is required and must be ``"sample"`` or ``"real"``.
    Invalid rows produce per-row errors and are excluded; valid rows are
    returned with exact Decimal totals split in/out per currency.
    """
    if data_label not in DATA_LABELS:
        raise ValueError(
            f"data_label is required and must be one of {DATA_LABELS}, "
            f"got {data_label!r}"
        )

    if isinstance(source, (str, Path)) and "\n" not in str(source) and Path(source).exists():
        text = Path(source).read_text(encoding="utf-8-sig")
    elif isinstance(source, str):
        text = source
    elif isinstance(source, Path):
        text = source.read_text(encoding="utf-8-sig")
    else:
        text = source.read()

    preview = ImportPreview(data_label=data_label)
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))

    header = [name.strip() if name else "" for name in (reader.fieldnames or [])]
    if sorted(header) not in (sorted(TEMPLATE_COLUMNS), sorted(ACCEPTED_COLUMNS)):
        preview.errors.append(
            RowError(
                1,
                "header",
                "header must be exactly: "
                + ",".join(TEMPLATE_COLUMNS)
                + ", optionally with a vat column",
            )
        )
        return preview

    seen = set(existing_hashes)
    for raw in reader:
        row_number = reader.line_num
        values = {
            key.strip(): (value.strip() if isinstance(value, str) else "")
            for key, value in raw.items()
            if key is not None
        }
        if raw.get(None):
            preview.errors.append(
                RowError(row_number, "row", "row has more fields than the template")
            )
            continue
        if not any(values.values()):
            continue  # blank line

        row_errors: list[RowError] = []

        parsed_date: date | None = None
        if not _DATE_RE.match(values["date"]):
            row_errors.append(
                RowError(row_number, "date", "date must be YYYY-MM-DD")
            )
        else:
            try:
                parsed_date = date.fromisoformat(values["date"])
            except ValueError:
                row_errors.append(
                    RowError(row_number, "date", f"not a real date: {values['date']}")
                )

        description = values["description"]
        if not description:
            row_errors.append(RowError(row_number, "description", "description is required"))
        elif len(description) > 200:
            row_errors.append(
                RowError(row_number, "description", "description exceeds 200 characters")
            )

        amount: Decimal | None = None
        if not _AMOUNT_RE.match(values["amount"]):
            row_errors.append(
                RowError(
                    row_number,
                    "amount",
                    "amount must be a positive number with up to 3 decimal places, "
                    "no sign, separators or exponent; direction comes from type",
                )
            )
        else:
            amount = Decimal(values["amount"])
            if amount <= 0:
                row_errors.append(RowError(row_number, "amount", "amount must be above zero"))
                amount = None

        currency = values["currency"].upper()
        if currency not in SUPPORTED_CURRENCIES:
            row_errors.append(
                RowError(row_number, "currency", f"unsupported currency: {values['currency']!r}")
            )

        vat = Decimal("0")
        if "vat" in values:
            raw_vat = values["vat"]
            if raw_vat == "":
                # A blank VAT cell reads as zero VAT on that row. The column
                # is still required to be numeric when it carries a value.
                vat = Decimal("0")
            elif not _AMOUNT_RE.match(raw_vat):
                row_errors.append(
                    RowError(
                        row_number,
                        "vat",
                        "vat must be a non-negative number with up to 3 decimal "
                        "places, no sign or separators",
                    )
                )
            else:
                vat = Decimal(raw_vat)

        row_type = _TYPE_ALIASES.get(values["type"].casefold())
        if row_type is None:
            row_errors.append(
                RowError(row_number, "type", "type must be in or out")
            )

        if row_errors:
            preview.errors.extend(row_errors)
            continue

        assert parsed_date is not None and amount is not None and row_type is not None
        row_hash = dedupe_hash(parsed_date, description, amount, currency, row_type)
        if row_hash in seen:
            preview.duplicate_rows.append(row_number)
            continue
        seen.add(row_hash)

        preview.rows.append(
            CsvRow(
                row_number=row_number,
                date=parsed_date,
                description=description,
                amount=amount,
                currency=currency,
                type=row_type,
                dedupe_hash=row_hash,
                data_label=data_label,
                vat=vat,
            )
        )
        totals = preview.totals_in if row_type == "in" else preview.totals_out
        totals[currency] = totals.get(currency, Decimal("0")) + amount
        vat_totals = (
            preview.totals_vat_in if row_type == "in" else preview.totals_vat_out
        )
        vat_totals[currency] = vat_totals.get(currency, Decimal("0")) + vat

    currencies = sorted({row.currency for row in preview.rows})
    if len(currencies) > 1:
        # A mixed-currency file is refused as a whole. Adding AED to USD would
        # produce one number that means nothing, and inventing an exchange rate
        # would invent money. The caller decides: one currency per file, or a
        # conversion done outside this importer with a stated rate.
        preview.rows.clear()
        preview.totals_in.clear()
        preview.totals_out.clear()
        preview.totals_vat_in.clear()
        preview.totals_vat_out.clear()
        preview.duplicate_rows.clear()
        preview.errors.append(
            RowError(
                0,
                "currency",
                "mixed-currency file refused: "
                + ", ".join(currencies)
                + ". Import one currency per file. Converting between currencies "
                "needs a stated rate and a rate source; this importer does not "
                "invent one.",
            )
        )
    return preview
