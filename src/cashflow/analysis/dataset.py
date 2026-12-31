"""Loader and sample-label guard for the L13 labelled financial dataset.

The dataset is invented sample data (``sample: true`` plus a ``label`` that
starts with ``SAMPLE`` on every record). Nothing here calls a model, the
network or the clock: the reference date comes from ``as_of`` in the file or
from the caller, so every figure is reproducible.
"""

from __future__ import annotations

import json
from pathlib import Path
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

SAMPLE_FINANCIALS_PATH = Path(__file__).resolve().parents[2] / 'demo' / 'samples' / 'financials' / 'sample_company.json'

RECORD_COLLECTIONS = ('cash_accounts', 'receivables', 'payables')


def money(value) -> Decimal:
    return Decimal(str(value))


#: Currencies whose minor unit is three decimal places (kilowithin, baht and
#: Omani rial). Everything else uses two. Quantizing to a hard-coded 0.01
#: would silently drop a third decimal in these currencies.
CURRENCY_EXPONENTS: dict[str, int] = {
    "KWD": 3,
    "BHD": 3,
    "OMR": 3,
}
DEFAULT_CURRENCY_EXPONENT = 2


def currency_exponent(currency: str) -> int:
    """Number of decimal places stored for ``currency``."""
    return CURRENCY_EXPONENTS.get(str(currency or "").upper(), DEFAULT_CURRENCY_EXPONENT)


def quantize_money(value, currency: str) -> Decimal:
    """Quantize a money amount to the minor unit of ``currency``."""
    quantum = Decimal(1).scaleb(-currency_exponent(currency))
    return Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP)


def record_currency(record: dict, default: str) -> str:
    """The currency of one record, or the dataset default when it has none.

    A record may carry its own ``currency`` so a dataset can be checked for
    mixed currencies. The top-level currency is the fallback.
    """
    return str(record.get("currency") or default or "").upper()


def dataset_currencies(dataset: dict) -> set[str]:
    """Every currency in a dataset, including one stated per record.

    The top-level currency is always included when present. A dataset that
    mixes currencies returns more than one entry; callers must refuse to total
    it rather than add unlike amounts.
    """
    default = str(dataset.get("currency") or "").upper()
    currencies = {default} if default else set()
    for collection in ("cash_accounts", "receivables", "payables"):
        for record in dataset.get(collection) or []:
            currency = record_currency(record, default)
            if currency:
                currencies.add(currency)
    return currencies


def require_single_currency(dataset: dict) -> str:
    """Return the dataset's one currency, or raise on a mixed-currency set.

    Never sums across currencies. If more than one is present the caller gets
    the list and must convert outside with a stated, shown rate.
    """
    currencies = sorted(dataset_currencies(dataset))
    if len(currencies) > 1:
        raise ValueError(
            "mixed currencies refused: "
            + ", ".join(currencies)
            + ". Total them per currency, or convert with a stated rate and a "
            "shown rate source; this module does not invent one."
        )
    return currencies[0] if currencies else str(dataset.get("currency") or "")


def load_dataset_file(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding='utf-8'))


def load_sample_dataset(path: Path | None = None) -> dict:
    if path is None:
        path = SAMPLE_FINANCIALS_PATH
    return load_dataset_file(path)


def as_of_date(dataset: dict, as_of: date | None = None) -> date:
    if as_of is not None:
        return as_of
    return date.fromisoformat(dataset['as_of'])


def validate_sample_labels(dataset: dict) -> list[str]:
    labelled_ids: list[str] = []

    # Check top-level dataset
    if not (dataset.get('sample') is True and str(dataset.get('label', '')).startswith('SAMPLE')):
        labelled_ids.append('dataset')

    # Check each record in each collection
    for collection in RECORD_COLLECTIONS:
        records = dataset.get(collection, [])
        if not isinstance(records, list):
            continue
        for idx, record in enumerate(records):
            if not (record.get('sample') is True and str(record.get('label', '')).startswith('SAMPLE')):
                labelled_ids.append(f'{collection}[{idx}]')

    # Check the 'costs' dict
    costs = dataset.get('costs')
    if costs is not None and not (costs.get('sample') is True and str(costs.get('label', '')).startswith('SAMPLE')):
        labelled_ids.append('costs')

    # Check each scenario in forecast_assumptions.scenarios
    scenarios = dataset.get('forecast_assumptions', {}).get('scenarios', {})
    for scenario_name, scenario in scenarios.items():
        if not (scenario.get('sample') is True and str(scenario.get('label', '')).startswith('SAMPLE')):
            labelled_ids.append(f'scenarios.{scenario_name}')

    return labelled_ids


__all__ = [
    'SAMPLE_FINANCIALS_PATH',
    'RECORD_COLLECTIONS',
    'CURRENCY_EXPONENTS',
    'DEFAULT_CURRENCY_EXPONENT',
    'money',
    'quantize_money',
    'currency_exponent',
    'record_currency',
    'dataset_currencies',
    'require_single_currency',
    'load_dataset_file',
    'load_sample_dataset',
    'as_of_date',
    'validate_sample_labels',
]