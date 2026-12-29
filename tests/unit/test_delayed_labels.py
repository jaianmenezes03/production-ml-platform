"""The labels that the seed gives to each fraud."""

from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import yaml

from fraud_platform.monitoring.labels import KnownLabels, labels_known, load_policy
from fraud_platform.streaming import labels as module
from fraud_platform.streaming.labels import (
    Arrival,
    LabelSimulation,
    label_arrivals,
    load_simulation,
)

OFFICIAL = Path(__file__).parents[2] / "configs/labels.yaml"
POLICY = load_policy(OFFICIAL)
SIMULATION = load_simulation(OFFICIAL)
CLEAN = LabelSimulation(
    seed=7, repeated_share=0.0, late_share=0.0, late_days=10, corrected_share=0.0
)
SENT = datetime(2026, 1, 1, tzinfo=UTC)
START = pd.Timestamp("2021-01-01")
# One in five is a fraud, so 10,000 of them, close to what the new period should have.
ROWS = 50_000


def transactions(rows: int = ROWS) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "trans_num": [f"{number:032x}" for number in range(rows)],
            "trans_date_trans_time": pd.Series(
                START + pd.to_timedelta(np.arange(rows) * 7, unit="s")
            ).astype("datetime64[us]"),
            "is_fraud": (np.arange(rows) % 5 == 0).astype("int64"),
        }
    )


FRAME = transactions()
TIMES: dict[str, datetime] = dict(
    zip(FRAME["trans_num"], FRAME["trans_date_trans_time"].dt.to_pydatetime(), strict=True)
)
FRAUDS = set(FRAME.loc[FRAME["is_fraud"] == 1, "trans_num"])


@pytest.fixture(scope="module")
def official() -> list[Arrival]:
    return label_arrivals(FRAME, POLICY, SIMULATION)


def test_each_version_of_the_policy_has_its_own_settings() -> None:
    """A result has only the version. To change a setting, add a version and keep the others."""
    shares = {"repeated_share": 0.05, "late_share": 0.05, "corrected_share": 0.01}
    versions = {
        1: (
            {7: 0.5, 30: 0.95, 60: 1.0},
            LabelSimulation(seed=20261229, late_days=10, **shares),
        )
    }
    assert versions[POLICY.version] == (POLICY.confirmed, SIMULATION)


def test_the_delays_follow_the_policy(official: list[Arrival]) -> None:
    delays = [
        one.occurred_at - TIMES[one.transaction_id]
        for one in {one.transaction_id: one for one in official if one.revision == 1}.values()
    ]
    assert len(delays) == len(FRAUDS)
    share = {day: np.mean([delay <= timedelta(days=day) for delay in delays]) for day in (7, 30)}
    assert share[7] == pytest.approx(0.50, abs=0.01)
    assert share[30] == pytest.approx(0.95, abs=0.01)
    assert min(delays) > timedelta(0)
    assert max(delays) <= timedelta(days=60)
    # Uniform inside each part, so half of the way has half of its share.
    for day, expected in ((3.5, 0.25), (18.5, 0.725), (45, 0.975)):
        found = np.mean([delay <= timedelta(days=day) for delay in delays])
        assert found == pytest.approx(expected, abs=0.015)


def test_every_fraud_has_a_label_and_nothing_else_does(official: list[Arrival]) -> None:
    assert {one.transaction_id for one in official} == FRAUDS


def test_the_same_seed_gives_the_same_labels(official: list[Arrival]) -> None:
    shuffled = FRAME.sample(frac=1, random_state=1)
    assert label_arrivals(shuffled, POLICY, SIMULATION) == official
    other = label_arrivals(FRAME, POLICY, replace(SIMULATION, seed=1))
    assert {one.known_at for one in other}.isdisjoint({one.known_at for one in official})


def test_fewer_transactions_get_the_same_labels(official: list[Arrival]) -> None:
    some = FRAME.iloc[::7]
    kept = set(some["trans_num"])
    assert label_arrivals(some, POLICY, SIMULATION) == [
        one for one in official if one.transaction_id in kept
    ]


def test_the_labels_come_in_order_of_arrival(official: list[Arrival]) -> None:
    moments = [one.at for one in official]
    assert moments == sorted(moments)


def test_some_labels_arrive_twice_with_the_same_content(official: list[Arrival]) -> None:
    found: dict[tuple[str, int], list[Arrival]] = {}
    for one in official:
        found.setdefault((one.transaction_id, one.revision), []).append(one)
    assert Counter(map(len, found.values())).keys() == {1, 2}
    twice = [pair for pair in found.values() if len(pair) == 2]
    assert len(twice) / len(found) == pytest.approx(0.05, abs=0.01)
    for first, second in twice:
        assert first.at == first.known_at < second.at <= first.at + timedelta(days=10)
        assert replace(second, at=first.at) == first


def test_some_labels_arrive_after_their_confirmation(official: list[Arrival]) -> None:
    unique = {(one.transaction_id, one.revision): one for one in official}.values()
    late = [one.known_at - one.occurred_at for one in unique if one.known_at != one.occurred_at]
    assert len(late) / len(unique) == pytest.approx(0.05, abs=0.01)
    assert min(late) > timedelta(0)
    assert timedelta(days=9) < max(late) <= timedelta(days=10)


def test_some_confirmations_are_taken_back_and_given_again(official: list[Arrival]) -> None:
    unique = {(one.transaction_id, one.revision): one for one in official}
    corrected = {name for name, revision in unique if revision > 1}
    assert len(corrected) / len(FRAUDS) == pytest.approx(0.01, abs=0.005)
    for name in corrected:
        three = [unique[name, revision] for revision in (1, 2, 3)]
        assert [one.status for one in three] == ["confirmed_fraud", "withdrawn", "confirmed_fraud"]
        moments = [one.occurred_at for one in three]
        assert moments == sorted(moments)
        assert moments[2] <= TIMES[name] + timedelta(days=60)
    assert not any(revision > 3 for _, revision in unique)


def test_each_problem_can_be_turned_off_and_on() -> None:
    some = FRAME.iloc[:500]
    clean = label_arrivals(some, POLICY, CLEAN)
    assert len(clean) == 100
    assert all(one.at == one.known_at == one.occurred_at for one in clean)
    everything = replace(CLEAN, repeated_share=1.0, late_share=1.0, corrected_share=1.0)
    broken = label_arrivals(some, POLICY, everything)
    assert len(broken) == 100 * 3 * 2
    assert all(one.known_at > one.occurred_at for one in broken)


def test_the_policy_reads_the_labels_and_ends_with_the_truth(official: list[Arrival]) -> None:
    ids = FRAME["trans_num"].to_numpy(dtype=str)
    times = FRAME["trans_date_trans_time"].to_numpy()
    events = [one.event(SENT) for one in official]
    truth = FRAME["is_fraud"].to_numpy() == 1

    def at(moment: datetime) -> KnownLabels:
        return labels_known(
            ids,
            times,
            events,
            policy=POLICY,
            as_of=moment,
            read_until=moment,
            quarantined_days=(),
        )

    # Every label arrived. The last ones can take 60 days and 10 more.
    end = max(TIMES.values()) + timedelta(days=70)
    assert at(end).official(np.ones(ROWS, dtype=bool)).tolist() == truth.tolist()
    for days in (10, 40, 63):
        now = at(START.to_pydatetime() + timedelta(days=days))
        arrived = {one.transaction_id for one in official if one.known_at <= now.as_of}
        # Nothing is known before some label of the same transaction has arrived.
        assert set(ids[now.confirmed]) <= arrived
        assert not (now.confirmed & ~truth).any()
        good = now.states == "matured_legitimate"
        old = times <= np.datetime64(now.as_of - timedelta(days=60))
        assert not (good & ~old).any()
        assert good.any() == (days == 63)


def test_an_arrival_becomes_an_event() -> None:
    arrival = label_arrivals(FRAME.iloc[:1], POLICY, CLEAN)[0]
    event = arrival.event(SENT)
    assert (event.transaction_id, event.revision, event.status) == ("0" * 32, 1, "confirmed_fraud")
    assert (event.occurred_at, event.known_at) == (arrival.occurred_at, arrival.known_at)
    assert (event.sent_at, event.producer, event.version) == (SENT, "label-replay", 1)


@pytest.mark.parametrize(
    ("column", "values", "message"),
    [
        ("trans_num", ["a", "a"], "id of its own"),
        ("trans_num", ["a", None], "id of its own"),
        ("is_fraud", [0.0, float("nan")], "fraud or not"),
        ("is_fraud", [0, 2], "fraud or not"),
        ("trans_date_trans_time", [START, pd.NaT], "time in microseconds"),
        ("trans_date_trans_time", ["2021-01-01", "2021-01-02"], "time in microseconds"),
    ],
)
def test_wrong_transactions_are_refused(column: str, values: list[Any], message: str) -> None:
    frame = FRAME.iloc[:2].reset_index(drop=True)
    series = pd.Series(values)
    frame[column] = series.astype("datetime64[us]") if pd.NaT in values else series
    with pytest.raises(ValueError, match=message):
        label_arrivals(frame, POLICY, SIMULATION)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("seed", -1),
        ("seed", 1.0),
        ("late_days", 0),
        ("late_days", True),
        ("repeated_share", 1.1),
        ("late_share", float("nan")),
        ("corrected_share", -0.1),
        ("corrected_share", "0.1"),
    ],
)
def test_a_wrong_setting_is_refused(tmp_path: Path, name: str, value: object) -> None:
    content = yaml.safe_load(OFFICIAL.read_text(encoding="utf-8"))
    path = tmp_path / "labels.yaml"
    content["simulation"][name] = value
    path.write_text(yaml.safe_dump(content), encoding="utf-8")
    with pytest.raises(ValueError, match=name):
        load_simulation(path)
    del content["simulation"][name]
    path.write_text(yaml.safe_dump(content), encoding="utf-8")
    with pytest.raises(ValueError, match="exactly these settings"):
        load_simulation(path)


def test_the_largest_draw_is_the_last_moment_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "_draw", lambda *_: 1.0)
    everything = replace(CLEAN, repeated_share=1.0, late_share=1.0, corrected_share=1.0)
    arrivals = label_arrivals(FRAME.iloc[:1], POLICY, everything)
    last = START.to_pydatetime() + timedelta(days=60)
    assert [one.revision for one in arrivals] == [1, 2, 3, 1, 2, 3]
    assert {one.occurred_at for one in arrivals} == {last}
    assert {one.known_at for one in arrivals} == {last + timedelta(days=10)}
    assert {one.at for one in arrivals} == {last + timedelta(days=days) for days in (10, 20)}


def test_the_smallest_settings_are_accepted() -> None:
    smallest = replace(CLEAN, seed=0, late_days=1)
    assert (smallest.seed, smallest.late_days) == (0, 1)
