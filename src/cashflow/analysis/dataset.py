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
from decimal import Decimal

SAMPLE_FINANCIALS_PATH = Path(__file__).resolve().parents[2] / 'demo' / 'samples' / 'financials' / 'sample_company.json'

RECORD_COLLECTIONS = ('cash_accounts', 'receivables', 'payables')


def money(value) -> Decimal:
    return Decimal(str(value))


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
    'money',
    'load_dataset_file',
    'load_sample_dataset',
    'as_of_date',
    'validate_sample_labels',
]