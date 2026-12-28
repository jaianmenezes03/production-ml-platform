"""The comparison between the features of the stream and of the batch, without any service."""

import logging
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from fraud_platform.streaming import parity as module
from fraud_platform.streaming.parity import (
    ParityError,
    compare,
    load_settings,
    summarise,
)

CONFIG = Path(__file__).parents[2] / "configs" / "streaming.yaml"
TOLERANCE = 1e-9
Row = dict[str, Any]


def batch() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "trans_num": ["a", "b", "c"],
            # Ids that a float cannot tell apart.
            "card_id": [2**60, 2**60 + 1, 7],
            "category": ["home", "travel", "home"],
            "card_count_1h": [0, 2, 1],
            "card_amount_sum_1h": [0.0, 300.0, 5.5],
            "card_seconds_since_last": [np.nan, 60.0, 3.0],
            "hour_of_day": np.array([0, 23, 5], dtype="int32"),
        }
    )


def online() -> list[Row]:
    """Written by hand, in another order, as the topic gives it."""
    return [
        {
            "trans_num": "c",
            "card_id": 7,
            "category": "home",
            "card_count_1h": 1,
            "card_amount_sum_1h": 5.5,
            "card_seconds_since_last": 3.0,
            "hour_of_day": 5,
        },
        {
            "trans_num": "a",
            "card_id": 2**60,
            "category": "home",
            "card_count_1h": 0,
            "card_amount_sum_1h": 0.0,
            "card_seconds_since_last": None,
            "hour_of_day": 0,
        },
        {
            "trans_num": "b",
            "card_id": 2**60 + 1,
            "category": "travel",
            "card_count_1h": 2,
            "card_amount_sum_1h": 300.0,
            "card_seconds_since_last": 60.0,
            "hour_of_day": 23,
        },
    ]


def test_equal_rows_in_any_order_are_equal() -> None:
    found = compare(batch(), online(), TOLERANCE)
    assert found.is_equal
    assert (found.rows, found.exact_rows, found.largest_difference) == (3, 3, 0.0)


@pytest.mark.parametrize(
    ("change", "field"),
    [
        (lambda rows: rows[:-1], "missing"),
        (lambda rows: [*rows, rows[0]], "repeated"),
        (lambda rows: [*rows, rows[0] | {"trans_num": "d"}], "unknown"),
        (lambda _: [], "missing"),
    ],
)
def test_every_row_has_to_be_there_once(
    change: Callable[[list[Row]], list[Row]], field: str
) -> None:
    found = compare(batch(), change(online()), TOLERANCE)
    assert not found.is_equal
    counts = {name: getattr(found, name) for name in ("missing", "repeated", "unknown")}
    assert counts == dict.fromkeys(counts, 0) | {field: 3 if not change(online()) else 1}


# The row `b`, last in the topic, with one other value.
@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("card_id", 2**60),
        ("category", "home"),
        ("card_count_1h", 3),
        ("card_count_1h", 2.0000000001),
        ("card_count_1h", None),
        # Equal to the batch for Python, but not what a model should get.
        ("card_count_1h", 2.0),
        ("hour_of_day", 22),
        ("card_amount_sum_1h", 300.0 * (1 + 2e-9)),
        ("card_amount_sum_1h", 300.0 * (1 - 2e-9)),
        ("card_amount_sum_1h", float("inf")),
        ("card_seconds_since_last", None),
    ],
)
def test_one_wrong_value_is_found_in_its_column(column: str, value: object) -> None:
    rows = online()
    rows[2][column] = value
    found = compare(batch(), rows, TOLERANCE)
    assert not found.is_equal
    assert found.different == {column: 1}
    assert found.exact_rows == 2


def test_a_boolean_is_not_a_count() -> None:
    rows = online()
    rows[0]["card_count_1h"] = True
    assert compare(batch(), rows, TOLERANCE).different == {"card_count_1h": 1}


@pytest.mark.parametrize("column", ["card_amount_sum_1h", "card_seconds_since_last"])
def test_zero_and_missing_accept_nothing_else(column: str) -> None:
    rows = online()
    # The batch has zero in one and a missing value in the other.
    rows[1][column] = 1e-300
    assert compare(batch(), rows, TOLERANCE).different == {column: 1}


def test_a_rounding_difference_is_accepted_and_reported() -> None:
    rows = online()
    rows[2]["card_amount_sum_1h"] = 300.0 * (1 + 5e-10)
    found = compare(batch(), rows, TOLERANCE)
    assert found.is_equal
    assert found.exact_rows == 2
    assert found.largest_difference == pytest.approx(5e-10, rel=1e-3)


@pytest.mark.parametrize(
    "change",
    [
        lambda row: {name: value for name, value in row.items() if name != "hour_of_day"},
        lambda row: row | {"is_fraud": 0},
        lambda row: row | {"card_amount_sum_1h": "300.0"},
        lambda row: row | {"card_seconds_since_last": True},
    ],
)
def test_rows_that_are_not_features_are_refused(change: Callable[[Row], Row]) -> None:
    rows = online()
    rows[2] = change(rows[2])
    with pytest.raises(ParityError):
        compare(batch(), rows, TOLERANCE)


def test_the_batch_cannot_be_empty_or_repeated() -> None:
    # Nothing would be compared, and it would look equal.
    with pytest.raises(ValueError, match="once"):
        compare(batch().head(0), [], TOLERANCE)
    with pytest.raises(ValueError, match="once"):
        compare(pd.concat([batch(), batch()]), online(), TOLERANCE)


def test_the_summary_counts_the_reads_over_the_limit() -> None:
    # 1 to 100 milliseconds, given in seconds.
    found = summarise([number / 1000 for number in range(100, 0, -1)], limit_ms=98.0)
    assert found.reads == 100
    assert (found.median_ms, found.p95_ms, found.p99_ms, found.largest_ms) == pytest.approx(
        (50.5, 95.05, 99.01, 100)
    )
    assert found.share_over_limit == pytest.approx(0.02)


def test_the_settings_of_the_repository_are_valid() -> None:
    settings = load_settings(CONFIG)
    # The limits that the plan of Phase 3 agreed on.
    assert (settings.tolerance, settings.latency.limit_ms) == (1e-9, 50.0)
    assert settings.updaters == 4


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("updaters: 4", "updater: 4"),
        ("updaters: 4", "updaters: 0"),
        ("updaters: 4", "updaters: 5"),
        ("updaters: 4", "updaters: 2.5"),
        ("tolerance: 1.0e-9", "tolerance: .nan"),
        ("tolerance: 1.0e-9", "tolerance: -1.0"),
        ("tolerance: 1.0e-9", "tolerance: 1.0"),
        # YAML reads this one as text.
        ("tolerance: 1.0e-9", "tolerance: 1e-9"),
        ("reads: 10000", "reads: 0"),
        ("reads: 10000", "reads: 3"),
        ("reads: 10000", "reads: 10000.0"),
        ("clients: [1, 4]", "clients: []"),
        ("clients: [1, 4]", "clients: [0]"),
        ("limit_ms: 50.0", "limit_ms: .inf"),
        ("limit_ms: 50.0", "limit_ms: 0.0"),
        ("limit_ms: 50.0", "limit: 50.0"),
    ],
)
def test_wrong_settings_are_refused(tmp_path: Path, before: str, after: str) -> None:
    text = CONFIG.read_text(encoding="utf-8")
    assert before in text
    path = tmp_path / "streaming.yaml"
    path.write_text(text.replace(before, after), encoding="utf-8")
    with pytest.raises(ValueError, match="must"):
        load_settings(path)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("updaters: 4", "updaters: 1"),
        ("tolerance: 1.0e-9", "tolerance: 0.0"),
        ("reads: 10000", "reads: 4"),
    ],
)
def test_the_limits_of_the_settings_are_accepted(tmp_path: Path, before: str, after: str) -> None:
    path = tmp_path / "streaming.yaml"
    path.write_text(CONFIG.read_text(encoding="utf-8").replace(before, after), encoding="utf-8")
    assert load_settings(path) != load_settings(CONFIG)


def test_a_difference_equal_to_the_tolerance_is_accepted() -> None:
    rows = online()
    rows[2]["card_amount_sum_1h"] = 450.0
    assert compare(batch(), rows, 0.5).is_equal
    assert not compare(batch(), rows, 0.49).is_equal


def test_the_command_fails_when_something_is_different(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    rows = online()
    rows[2]["card_count_1h"] = 9
    outcome = compare(batch(), rows, TOLERANCE)
    monkeypatch.setattr(module, "run", lambda *_: outcome)
    monkeypatch.setattr(sys, "argv", ["parity", "--settings", str(CONFIG)])
    caplog.set_level(logging.INFO)
    with pytest.raises(SystemExit) as stopped:
        module.main()
    assert stopped.value.code == 1
    assert "card_count_1h" in caplog.text


def test_a_service_that_is_down_ends_in_a_short_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(*_: object) -> None:
        raise ParityError("no broker")

    monkeypatch.setattr(module, "run", fail)
    monkeypatch.setattr(sys, "argv", ["parity", "--settings", str(CONFIG)])
    with pytest.raises(SystemExit) as stopped:
        module.main()
    assert stopped.value.code == 1
    assert "no broker" in caplog.text
