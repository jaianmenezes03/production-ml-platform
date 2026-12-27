"""Synthetic splits, small enough to train on in a test."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from fraud_platform.features.schema import CATEGORIES
from fraud_platform.ingestion.download import file_sha256

ROWS = {"train": 1200, "validation": 400, "test": 400}


def synthetic_transactions() -> pd.DataFrame:
    """Fraud is more common at large amounts, so a model has something to learn."""
    random = np.random.default_rng(5)
    rows = sum(ROWS.values())
    amounts = random.lognormal(3, 1, rows).round(2)
    fraud = random.random(rows) < np.where(amounts > 60, 0.5, 0.02)
    return pd.DataFrame(
        {
            "trans_num": [f"{number:032x}" for number in range(rows)],
            "trans_date_trans_time": pd.Series(
                pd.Timestamp("2019-01-01") + pd.to_timedelta(np.arange(rows) * 30, unit="min")
            ).astype("datetime64[us]"),
            "card_id": random.integers(0, 12, rows),
            "merchant": "fraud_Example Shop",
            "category": random.choice(CATEGORIES, rows),
            "amt": amounts,
            "lat": 40.0,
            "long": -75.0,
            "merch_lat": 40 + random.random(rows).round(4),
            "merch_long": -75.0,
            "is_fraud": fraud.astype("int64"),
        }
    )


def write_synthetic_splits(folder: Path) -> Path:
    folder.mkdir()
    transactions = synthetic_transactions()
    manifest = {}
    start = 0
    for name, rows in ROWS.items():
        path = folder / f"{name}.parquet"
        transactions.iloc[start : start + rows].reset_index(drop=True).to_parquet(path)
        manifest[name] = {"sha256": file_sha256(path)}
        start += rows
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return folder
