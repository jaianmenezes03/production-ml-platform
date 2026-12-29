"""What is known about a transaction at each moment. The times are worked out by hand."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pytest
import yaml
from numpy.typing import NDArray

from fraud_platform.events.labels import LabelEvent
from fraud_platform.monitoring.labels import (
    KnownLabels,
    LabelError,
    LabelPolicy,
    labels_known,
    load_policy,
)

OFFICIAL = Path(__file__).parents[2] / "configs/labels.yaml"
POLICY = LabelPolicy(version=3, confirmed={7: 0.5, 30: 0.95, 60: 1.0})
MICROSECOND = timedelta(microseconds=1)
# Two transactions on 1 January and one on the next day.
IDS = np.array(["early", "last", "next"])
TIMES = np.array(
    ["2021-01-01T08:00", "2021-01-01T20:00", "2021-01-02T09:00"], dtype="datetime64[us]"
)
# 60 days after "last" and after "next".
FIRST_MATURE = datetime(2021, 3, 2, 20)
SECOND_MATURE = datetime(2021, 3, 3, 9)
PENDING, FRAUD, GOOD = "pending", "confirmed_fraud", "matured_legitimate"


def label(
    transaction_id: str = "early",
    known_at: datetime = datetime(2021, 1, 5),
    status: Literal["confirmed_fraud", "withdrawn"] = "confirmed_fraud",
    revision: int = 1,
    occurred_at: datetime | None = None,
    sent_at: datetime = datetime(2026, 1, 1, tzinfo=UTC),
) -> LabelEvent:
    return LabelEvent(
        version=1,
        transaction_id=transaction_id,
        revision=revision,
        known_at=known_at,
        occurred_at=occurred_at or known_at,
        sent_at=sent_at,
        producer="test",
        status=status,
    )


def known(
    *labels: LabelEvent,
    as_of: datetime,
    read_until: datetime | None = None,
    quarantined: tuple[date, ...] = (),
    ids: NDArray[Any] = IDS,
    times: NDArray[Any] = TIMES,
) -> KnownLabels:
    return labels_known(
        ids,
        times,
        labels,
        policy=POLICY,
        as_of=as_of,
        read_until=read_until or as_of,
        quarantined_days=quarantined,
    )


def test_a_label_is_invisible_before_it_arrives() -> None:
    arrives = datetime(2021, 1, 9)
    late = label(known_at=arrives, occurred_at=datetime(2021, 1, 5))
    before = known(late, as_of=arrives - MICROSECOND)
    assert before.states.tolist() == [PENDING] * 3
    assert np.isnat(before.fraud_known_at).all()
    after = known(late, as_of=arrives)
    assert after.states.tolist() == [FRAUD, PENDING, PENDING]
    assert after.fraud_known_at[0] == np.datetime64(arrives)


def test_a_day_matures_60_days_after_its_last_transaction() -> None:
    before = known(as_of=FIRST_MATURE - MICROSECOND)
    assert before.states.tolist() == [PENDING] * 3
    after = known(as_of=FIRST_MATURE)
    assert after.states.tolist() == [GOOD, GOOD, PENDING]
    assert after.matured_at[:2].tolist() == [FIRST_MATURE] * 2
    assert np.isnat(after.matured_at[2])
    assert known(as_of=SECOND_MATURE).states.tolist() == [GOOD] * 3


def test_a_cohort_waits_for_the_labels_to_be_read() -> None:
    later = datetime(2021, 6, 1)
    behind = known(as_of=later, read_until=FIRST_MATURE - MICROSECOND)
    assert behind.states.tolist() == [PENDING] * 3
    assert known(as_of=later, read_until=FIRST_MATURE).states.tolist() == [GOOD, GOOD, PENDING]


def test_reading_ahead_does_not_make_a_cohort_mature() -> None:
    ahead = known(as_of=FIRST_MATURE - MICROSECOND, read_until=datetime(2022, 1, 1))
    assert ahead.states.tolist() == [PENDING] * 3


def test_a_cohort_waits_for_its_quarantine_and_the_others_do_not() -> None:
    fraud = label("last")
    held = known(fraud, as_of=SECOND_MATURE, quarantined=(date(2021, 1, 1),))
    assert held.states.tolist() == [PENDING, FRAUD, GOOD]


def test_a_correction_keeps_what_was_known_before_it() -> None:
    history = (
        label(known_at=datetime(2021, 1, 5)),
        label(known_at=datetime(2021, 1, 20), status="withdrawn", revision=2),
        label(known_at=datetime(2021, 4, 1), revision=3),
    )
    states = {
        day: known(*history, as_of=day).states[0]
        for day in (datetime(2021, 1, 6), datetime(2021, 1, 21), SECOND_MATURE)
    }
    assert list(states.values()) == [FRAUD, PENDING, GOOD]
    # Found again after the maturity, so the official result gets another version.
    last = known(*history, as_of=datetime(2021, 4, 1))
    assert last.states[0] == FRAUD
    assert last.official(np.array([True, True, True])).tolist() == [True, False, False]


def test_an_older_revision_that_arrives_later_does_not_count() -> None:
    withdrawn = label(known_at=datetime(2021, 1, 8), status="withdrawn", revision=2)
    confirmed = label(known_at=datetime(2021, 1, 10), occurred_at=datetime(2021, 1, 5))
    for order in ((withdrawn, confirmed), (confirmed, withdrawn)):
        assert known(*order, as_of=datetime(2021, 1, 11)).states[0] == PENDING


def test_a_label_sent_twice_changes_nothing() -> None:
    again = label(sent_at=datetime(2026, 2, 2, tzinfo=UTC))
    once = known(label(), as_of=SECOND_MATURE)
    twice = known(label(), again, as_of=SECOND_MATURE)
    np.testing.assert_array_equal(once.fraud_known_at, twice.fraud_known_at)
    np.testing.assert_array_equal(once.states, twice.states)


@pytest.mark.parametrize(
    "other",
    [
        label(status="withdrawn"),
        label(known_at=datetime(2021, 1, 6), occurred_at=datetime(2021, 1, 5)),
        label(occurred_at=datetime(2021, 1, 4)),
    ],
)
def test_the_same_id_with_other_content_is_refused(other: LabelEvent) -> None:
    with pytest.raises(LabelError, match="same id and other content"):
        known(label(), other, as_of=SECOND_MATURE)
    # What has not arrived cannot even give an error.
    assert known(label(), other, as_of=datetime(2021, 1, 4)).states[0] == PENDING


def test_an_official_number_refuses_every_row_of_an_open_cohort() -> None:
    result = known(label("early"), label("next"), as_of=FIRST_MATURE)
    assert result.official(result.mature).tolist() == [True, False]
    # The third one is a confirmed fraud, and its day is still open.
    with pytest.raises(LabelError, match="1 of 3 transactions are in a cohort that is not mature"):
        result.official(np.array([True, True, True]))
    pending = known(as_of=FIRST_MATURE)
    with pytest.raises(LabelError, match="1 of 1 transactions"):
        pending.official(np.array([False, False, True]))


def test_an_official_number_needs_rows() -> None:
    result = known(as_of=FIRST_MATURE)
    with pytest.raises(LabelError, match="at least one"):
        result.official(np.zeros(3, dtype=bool))
    for rows in (np.ones(2, dtype=bool), np.array([0, 1, 2])):
        with pytest.raises(LabelError, match="one boolean per transaction"):
            result.official(rows)


def test_a_label_of_another_transaction_is_only_counted() -> None:
    result = known(label("unknown"), label("last"), as_of=datetime(2021, 1, 6))
    assert result.unmatched == 1
    assert result.states.tolist() == [PENDING, FRAUD, PENDING]


def test_the_result_says_its_moment_and_its_policy() -> None:
    result = known(as_of=FIRST_MATURE)
    assert (result.as_of, result.policy_version) == (FIRST_MATURE, 3)


@pytest.mark.parametrize(
    ("changed", "message"),
    [
        ({"ids": np.array(["a", "a", "b"])}, "must not repeat"),
        ({"ids": np.array([1, 2, 3])}, "must be texts"),
        ({"ids": np.array([], dtype=str), "times": TIMES[:0]}, "at least one"),
        ({"ids": IDS.reshape(3, 1)}, "must be texts"),
        ({"times": TIMES[:2]}, "one time in microseconds"),
        ({"times": TIMES.astype("datetime64[ns]")}, "one time in microseconds"),
        ({"times": np.array([*TIMES[:2], np.datetime64("NaT", "us")])}, "must have a time"),
        ({"as_of": datetime(2021, 1, 2, 8)}, "not after as_of"),
        ({"as_of": datetime(2021, 5, 1, tzinfo=UTC)}, "as_of must be a datetime"),
        ({"read_until": datetime(2021, 5, 1, tzinfo=UTC)}, "read_until must be a datetime"),
        ({"as_of": date(2021, 5, 1)}, "as_of must be a datetime"),
    ],
)
def test_wrong_input_is_refused(changed: dict[str, Any], message: str) -> None:
    arguments: dict[str, Any] = {"as_of": datetime(2021, 5, 1)} | changed
    with pytest.raises(LabelError, match=message):
        known(**arguments)


def test_a_label_older_than_its_transaction_is_refused() -> None:
    too_early = label(known_at=datetime(2021, 1, 1, 8) - MICROSECOND)
    with pytest.raises(LabelError, match="older than its transaction"):
        known(too_early, as_of=SECOND_MATURE)


def test_the_official_policy_is_the_approved_one() -> None:
    policy = load_policy(OFFICIAL)
    assert policy == LabelPolicy(version=1, confirmed={7: 0.5, 30: 0.95, 60: 1.0})
    assert policy.mature_days == 60


@pytest.mark.parametrize(
    ("changed", "message"),
    [
        ({"version": 0}, "version"),
        ({"version": True}, "version"),
        ({"confirmed": {}}, "a share for each day"),
        ({"confirmed": None}, "a share for each day"),
        ({"confirmed": {30: 0.5, 7: 1.0}}, "days of confirmed"),
        ({"confirmed": {0: 1.0}}, "days of confirmed"),
        ({"confirmed": {7.5: 1.0}}, "days of confirmed"),
        ({"confirmed": {7: 0.5, 30: 0.5, 60: 1.0}}, "shares of confirmed"),
        ({"confirmed": {7: 0.5, 60: 1.1}}, "shares of confirmed"),
        ({"confirmed": {7: float("nan"), 60: 1.0}}, "shares of confirmed"),
        ({"confirmed": {7: 0.5, 60: 0.99}}, "last share"),
    ],
)
def test_a_wrong_policy_is_refused(
    tmp_path: Path, changed: dict[str, object], message: str
) -> None:
    content = yaml.safe_load(OFFICIAL.read_text(encoding="utf-8"))
    path = tmp_path / "labels.yaml"
    policy = {"policy": content["policy"] | changed}
    # Sorted keys would put the days in order.
    path.write_text(yaml.safe_dump(policy, sort_keys=False), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_policy(path)


@pytest.mark.parametrize("content", [None, {}, {"policy": {"version": 1}}])
def test_a_policy_without_a_setting_is_refused(tmp_path: Path, content: object) -> None:
    path = tmp_path / "labels.yaml"
    path.write_text(yaml.safe_dump(content), encoding="utf-8")
    with pytest.raises(ValueError, match="exactly version and confirmed"):
        load_policy(path)


def test_the_exact_moment_of_a_transaction_is_accepted() -> None:
    moment = datetime(2021, 1, 2, 9)
    result = known(label("next", known_at=moment), as_of=moment)
    assert result.states.tolist() == [PENDING, PENDING, FRAUD]


def test_the_first_transaction_is_not_an_unknown_one() -> None:
    assert known(label("early"), as_of=SECOND_MATURE).unmatched == 0
