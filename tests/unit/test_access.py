import pytest

from fraud_platform.serving.access import ApiKeys, CallerLimit

ONE, TWO = "a" * 32, "b" * 32


def test_each_key_is_of_its_caller() -> None:
    keys = ApiKeys({"one": ONE, "two": TWO})
    assert keys.caller_of(ONE) == "one"
    assert keys.caller_of(TWO) == "two"


@pytest.mark.parametrize("key", ["", "one", ONE[:-1], ONE + "a", ONE.upper(), "é" * 32])
def test_any_other_key_has_no_caller(key: str) -> None:
    assert ApiKeys({"one": ONE, "two": TWO}).caller_of(key) is None


def test_keys_are_not_kept() -> None:
    assert ONE not in repr(vars(ApiKeys({"one": ONE})))


def test_burst_is_refilled_at_the_rate() -> None:
    limit = CallerLimit(requests_per_second=2, burst=3)
    assert [limit.wait_of("one", 10.0) for _ in range(5)] == [0, 0, 0, 0.5, 0.5]
    # Half of a request came back, and a refused one costs nothing.
    assert limit.wait_of("one", 10.25) == 0.25
    assert limit.wait_of("one", 10.5) == 0
    assert limit.wait_of("one", 10.5) == 0.5


def test_a_long_pause_never_gives_more_than_the_burst() -> None:
    limit = CallerLimit(requests_per_second=2, burst=3)
    limit.wait_of("one", 0.0)
    assert [limit.wait_of("one", 1000.0) for _ in range(4)] == [0, 0, 0, 0.5]


def test_one_caller_does_not_use_the_limit_of_another() -> None:
    limit = CallerLimit(requests_per_second=1, burst=1)
    assert limit.wait_of("one", 0.0) == 0
    assert limit.wait_of("one", 0.0) == 1
    assert limit.wait_of("two", 0.0) == 0
