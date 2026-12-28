import json
from pathlib import Path

import pytest

from fraud_platform.serving.settings import SettingsError, read_settings

KEYS = {"console": "a" * 32, "load-test": "b" * 256}
GOOD = {
    "FRAUD_API_PACKAGE": "some/folder",
    "FRAUD_API_DIGEST": "d" * 64,
    "FRAUD_API_KEYS": json.dumps(KEYS),
}


def test_only_the_package_and_the_keys_are_required() -> None:
    settings = read_settings({**GOOD, "PATH": "ignored", "OTHER_PORT": "ignored"})
    assert settings.package == Path("some/folder")
    assert settings.digest == "d" * 64
    assert {name: key.get_secret_value() for name, key in settings.keys.items()} == KEYS
    # Open only to this machine, unless someone asks for more.
    assert settings.host == "127.0.0.1"
    assert settings.deadline_seconds == 0.5
    assert settings.store_seconds < settings.deadline_seconds


def test_values_come_from_the_environment() -> None:
    settings = read_settings(
        {**GOOD, "FRAUD_API_PORT": "9000", "FRAUD_API_STORE_SECONDS": "0.1", "FRAUD_API_BURST": "3"}
    )
    assert (settings.port, settings.store_seconds, settings.burst) == (9000, 0.1, 3)


@pytest.mark.parametrize("name", GOOD)
def test_missing_setting_is_named(name: str) -> None:
    with pytest.raises(SettingsError, match=f"^{name}: "):
        read_settings({key: value for key, value in GOOD.items() if key != name})


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DIGEST", "SECRET"),
        ("DIGEST", "D" * 64),
        ("KEYS", "SECRET"),
        ("KEYS", "{}"),
        ("KEYS", '["SECRET"]'),
        ("KEYS", json.dumps({"console": "SECRET" + "x" * 25})),
        ("KEYS", json.dumps({"console": "SECRET" + "x" * 251})),
        ("KEYS", json.dumps({"console": "SECRET" + "é" * 40})),
        ("KEYS", json.dumps({"console": "SECRET " + "x" * 40})),
        ("KEYS", json.dumps({"Bad Name": "SECRET" + "x" * 40})),
        ("STORE", "SECRET"),
        ("STORE", "ftp://SECRET"),
        ("STORE", "http://SECRET/path"),
        ("HOST", ""),
        ("PORT", "65536"),
        ("PORT", "-1"),
        ("PORT", "SECRET"),
        ("CONNECTIONS", "0"),
        ("CONNECTIONS", "65"),
        ("WAITING", "-1"),
        ("WAITING", "1025"),
        ("DEADLINE_SECONDS", "0"),
        ("DEADLINE_SECONDS", "nan"),
        ("DEADLINE_SECONDS", "61"),
        ("STORE_SECONDS", "0"),
        ("REQUESTS_PER_SECOND", "0"),
        ("REQUESTS_PER_SECOND", "1e-309"),
        ("REQUESTS_PER_SECOND", "inf"),
        ("BURST", "0"),
        ("MAX_BODY_BYTES", "0"),
        ("DRAIN_SECONDS", "-1"),
        ("DRAIN_SECONDS", "301"),
        # A name that does not exist can be a typo of a limit.
        ("WAITNG", "SECRET"),
    ],
)
def test_bad_setting_is_named_without_its_value(name: str, value: str) -> None:
    with pytest.raises(SettingsError, match=f"^FRAUD_API_{name}: ") as error:
        read_settings({**GOOD, f"FRAUD_API_{name}": value})
    assert "SECRET" not in str(error.value)
    assert error.value.__cause__ is None


@pytest.mark.parametrize("seconds", ["0.5", "0.6"])
def test_store_must_answer_before_the_deadline(seconds: str) -> None:
    with pytest.raises(SettingsError, match="must be below deadline_seconds"):
        read_settings({**GOOD, "FRAUD_API_STORE_SECONDS": seconds})


def test_two_callers_never_share_a_key() -> None:
    keys = json.dumps({"one": "k" * 32, "two": "k" * 32})
    with pytest.raises(SettingsError, match="Two callers have the same key") as error:
        read_settings({**GOOD, "FRAUD_API_KEYS": keys})
    assert "kkk" not in str(error.value)
