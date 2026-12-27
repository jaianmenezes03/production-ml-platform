import csv
import logging
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from fraud_platform.features.schema import RAW_SCHEMA
from fraud_platform.ingestion import validation
from fraud_platform.ingestion.validation import (
    DatasetValidationError,
    ValidationReport,
    load_transactions,
    validate,
)

Row = dict[str, str]
TRAIN, TEST = "fraudTrain.csv", "fraudTest.csv"


def transaction(number: int, **changes: str) -> Row:
    """An invented transaction, with the text that the raw files would have."""
    row = {
        "trans_date_trans_time": "2019-01-01 12:00:00",
        "cc_num": "4000000000000000001",
        "merchant": "fraud_Example Shop",
        "category": "travel",
        "amt": "10.50",
        "first": "Firstname",
        "last": "Lastname",
        "gender": "F",
        "street": "1 Example Street",
        "city": "Exampleville",
        "state": "NY",
        "zip": "1234",
        "lat": "40.5",
        "long": "-75.5",
        "city_pop": "1000",
        "job": "Tester",
        "dob": "1980-05-17",
        "trans_num": f"{number:032x}",
        "unix_time": "1325419200",
        "merch_lat": "41.0",
        "merch_long": "-75.0",
        "is_fraud": "0",
    }
    return row | changes


def clocks(unix_day: str, day: str) -> Row:
    seconds = int(datetime.fromisoformat(f"{unix_day}T12:00:00+00:00").timestamp())
    return {"trans_date_trans_time": f"{day} 12:00:00", "unix_time": str(seconds)}


def valid_files() -> dict[str, list[Row]]:
    after_leap_day = {"trans_date_trans_time": "2020-12-31 12:00:00", "unix_time": "1388491200"}
    return {
        TRAIN: [transaction(1), transaction(2, is_fraud="1", cc_num="60000000001")],
        TEST: [transaction(3, merchant="fraud_Other Shop", **after_leap_day), transaction(4)],
    }


def write(source: Path, files: dict[str, list[Row]]) -> Path:
    for name, rows in files.items():
        with (source / name).open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(["", *rows[0]])
            writer.writerows([index, *row.values()] for index, row in enumerate(rows))
    return source


def problems_of(source: Path) -> tuple[str, ...]:
    with pytest.raises(DatasetValidationError) as caught:
        validate(load_transactions(source))
    return caught.value.problems


def test_valid_files_are_summarised_together(tmp_path: Path) -> None:
    assert validate(load_transactions(write(tmp_path, valid_files()))) == ValidationReport(
        rows=4,
        frauds=1,
        first_timestamp=datetime(2019, 1, 1, 12),
        last_timestamp=datetime(2020, 12, 31, 12),
        cards=2,
        merchants=2,
    )


def test_identifiers_are_read_as_text(tmp_path: Path) -> None:
    frame = load_transactions(write(tmp_path, valid_files()))
    assert frame["cc_num"].iloc[0] == "4000000000000000001"
    assert frame["zip"].iloc[0] == "1234"


BLANK = "must not be blank"
CLOCK = "unix_time must be seven years behind the transaction time"
FAR = "merchant must be within one degree of the customer"


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"cc_num": "4.0e+18"}, "cc_num: must have 8 to 19 digits"),
        ({"cc_num": "4" * 20}, "cc_num: must have 8 to 19 digits"),
        ({"merchant": " "}, f"merchant: {BLANK}"),
        ({"category": "gambling"}, "category: must be a known category"),
        ({"amt": "0"}, "amt: must be positive and finite"),
        ({"amt": "-3"}, "amt: must be positive and finite"),
        ({"amt": "inf"}, "amt: must be positive and finite"),
        ({"first": " "}, f"first: {BLANK}"),
        ({"last": " "}, f"last: {BLANK}"),
        ({"gender": "X"}, "gender: must be F or M"),
        ({"street": " "}, f"street: {BLANK}"),
        ({"city": " "}, f"city: {BLANK}"),
        ({"state": "ZZ"}, "state: must be a US state"),
        ({"zip": "123"}, "zip: must have 4 or 5 digits"),
        ({"lat": "90.1", "merch_lat": "90"}, "lat: must be within 90 degrees"),
        ({"long": "-180.1", "merch_long": "-180"}, "long: must be within 180 degrees"),
        ({"merch_lat": "90.1", "lat": "90"}, "merch_lat: must be within 90 degrees"),
        ({"merch_long": "180.1", "long": "180"}, "merch_long: must be within 180 degrees"),
        ({"city_pop": "0"}, "city_pop: must be positive"),
        ({"job": " "}, f"job: {BLANK}"),
        ({"trans_num": "not-hexadecimal"}, "trans_num: must be 32 hexadecimal digits"),
        ({"is_fraud": "2"}, "is_fraud: must be 0 or 1"),
        ({"unix_time": "1325419201"}, CLOCK),
        ({"unix_time": "1546344000"}, CLOCK),
        ({"unix_time": "9000000000000000"}, CLOCK),
        ({"merch_lat": "41.6"}, FAR),
        ({"merch_lat": "41.500001"}, FAR),
        ({"merch_long": "-76.6"}, FAR),
        ({"dob": "2019-01-02"}, "birth date must be before the transaction"),
    ],
)
def test_one_broken_value_breaks_one_rule(
    tmp_path: Path, changes: dict[str, str], problem: str
) -> None:
    files = valid_files()
    files[TEST][1] |= changes
    assert problems_of(write(tmp_path, files)) == (f"{problem} (1 rows)",)


@pytest.mark.parametrize("column", list(RAW_SCHEMA.columns))
def test_missing_values_are_rejected(tmp_path: Path, column: str) -> None:
    files = valid_files()
    files[TRAIN][0][column] = files[TEST][0][column] = ""
    assert problems_of(write(tmp_path, files)) == (f"{column}: missing or unreadable (2 rows)",)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("amt", "ten"),
        ("city_pop", "10.5"),
        ("unix_time", "1e30"),
        ("is_fraud", "yes"),
        ("dob", "17/05/1980"),
        ("trans_date_trans_time", "2019-01-01"),
    ],
)
def test_values_of_the_wrong_type_are_rejected(tmp_path: Path, column: str, value: str) -> None:
    files = valid_files()
    files[TRAIN][1][column] = value
    assert problems_of(write(tmp_path, files)) == (f"{column}: missing or unreadable (1 rows)",)


def test_transaction_ids_are_unique_across_files(tmp_path: Path) -> None:
    files = valid_files()
    files[TEST][0]["trans_num"] = files[TRAIN][0]["trans_num"]
    assert problems_of(write(tmp_path, files)) == ("trans_num: must be unique (1 rows)",)


def test_every_broken_rule_is_listed_with_its_count(tmp_path: Path) -> None:
    files = valid_files()
    for row in files[TRAIN]:
        row["amt"] = "-1"
    files[TEST][0]["state"] = "ZZ"
    assert set(problems_of(write(tmp_path, files))) == {
        "amt: must be positive and finite (2 rows)",
        "state: must be a US state (1 rows)",
    }


def test_missing_and_unexpected_columns_are_rejected(tmp_path: Path) -> None:
    files = valid_files()
    files[TEST] = [
        {("private" if name == "amt" else name): value for name, value in row.items()}
        for row in files[TEST]
    ]
    source = write(tmp_path, files)
    assert problems_of(source) == (
        f"{TEST}: column amt is missing",
        f"{TEST}: unexpected columns (1)",
    )


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        (b"", "not a readable CSV file"),
        (b"\xff\xfe\x00", "not a readable CSV file"),
        (("," + ",".join(RAW_SCHEMA.columns) + "\n").encode(), "no transactions"),
    ],
)
def test_unusable_files_are_rejected(tmp_path: Path, content: bytes, problem: str) -> None:
    source = write(tmp_path, valid_files())
    (source / TEST).write_bytes(content)
    assert problems_of(source) == (f"{TEST}: {problem}",)


def test_rows_with_extra_fields_are_rejected(tmp_path: Path) -> None:
    source = write(tmp_path, valid_files())
    with (source / TEST).open("a", encoding="utf-8") as output:
        output.write(",".join(["9", *transaction(9).values(), "extra"]) + "\n")
    assert problems_of(source) == (f"{TEST}: not a readable CSV file",)


@pytest.mark.parametrize("chunk_rows", [1, 100])
@pytest.mark.parametrize(
    ("before", "after"), [("9,", ""), ("8,9,", ""), ("", ",extra"), ("", ","), ("", ",,")]
)
def test_files_with_more_fields_than_the_header_are_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: str, after: str, chunk_rows: int
) -> None:
    monkeypatch.setattr(validation, "CHUNK_ROWS", chunk_rows)
    source = write(tmp_path, valid_files())
    header, *rows = (source / TEST).read_text(encoding="utf-8").splitlines()
    lines = [header, *(f"{before}{row}{after}" for row in rows)]
    (source / TEST).write_text("\n".join(lines), encoding="utf-8")
    assert problems_of(source) == (f"{TEST}: not a readable CSV file",)


def test_rows_with_fewer_fields_than_the_header_are_rejected(tmp_path: Path) -> None:
    source = write(tmp_path, valid_files())
    lines = (source / TEST).read_text(encoding="utf-8").splitlines()
    lines[-1] = lines[-1].rpartition(",")[0]
    (source / TEST).write_text("\n".join(lines), encoding="utf-8")
    assert problems_of(source) == ("is_fraud: missing or unreadable (1 rows)",)


@pytest.mark.parametrize(
    ("unix_day", "day"),
    [
        ("2012-02-28", "2019-02-28"),
        ("2012-02-29", "2019-02-28"),
        ("2012-03-01", "2019-03-01"),
        ("2013-02-28", "2020-02-28"),
        ("2013-03-01", "2020-03-01"),
    ],
)
def test_clocks_agree_around_leap_days(tmp_path: Path, unix_day: str, day: str) -> None:
    files = valid_files()
    files[TEST][1] |= clocks(unix_day, day)
    assert validate(load_transactions(write(tmp_path, files))).rows == 4


@pytest.mark.parametrize(
    ("unix_day", "day"),
    [
        ("2012-01-02", "2019-01-01"),
        ("2012-03-01", "2019-02-28"),
        ("2013-02-28", "2020-02-29"),
        ("2013-03-01", "2020-02-29"),
        ("2013-06-01", "2020-05-31"),
    ],
)
def test_clocks_one_day_apart_are_rejected(tmp_path: Path, unix_day: str, day: str) -> None:
    files = valid_files()
    files[TEST][1] |= clocks(unix_day, day)
    assert problems_of(write(tmp_path, files)) == (f"{CLOCK} (1 rows)",)


@pytest.mark.parametrize(
    ("customer", "merchant"), [("31.2", "32.2"), ("32.2", "31.2"), ("40.1", "41.1")]
)
def test_a_merchant_exactly_one_degree_away_is_valid(
    tmp_path: Path, customer: str, merchant: str
) -> None:
    files = valid_files()
    files[TEST][1] |= {"lat": customer, "merch_lat": merchant}
    files[TEST][0] |= {"long": f"-{customer}", "merch_long": f"-{merchant}"}
    assert validate(load_transactions(write(tmp_path, files))).rows == 4


def test_absent_files_are_reported_together(tmp_path: Path) -> None:
    assert problems_of(tmp_path) == (f"{TRAIN}: file not found", f"{TEST}: file not found")


def test_a_frame_is_checked_without_the_files(tmp_path: Path) -> None:
    frame = load_transactions(write(tmp_path, valid_files()))
    changed = frame.drop(columns="city").assign(amt=frame["amt"].astype(str), private=1)
    with pytest.raises(DatasetValidationError) as caught:
        validate(changed)
    assert {"column city is missing", "unexpected column", "amt: wrong type"} <= set(
        caught.value.problems
    )
    with pytest.raises(DatasetValidationError, match="no transactions"):
        validate(frame.iloc[:0])


def test_errors_never_show_row_values(tmp_path: Path) -> None:
    secrets = {name: f"private-{name}" for name in RAW_SCHEMA.columns}
    files = valid_files()
    files[TRAIN][0] |= secrets
    files[TRAIN][1] |= {"cc_num": "4" * 20, "dob": "2019-06-01", "amt": "-98765.25"}
    with pytest.raises(DatasetValidationError) as caught:
        validate(load_transactions(write(tmp_path, files)))
    shown = "".join(traceback.format_exception(caught.value))
    for value in ("private-", "4" * 20, "2019-06-01", "98765", "Lastname"):
        assert value not in shown
    assert caught.value.__context__ is None


def test_a_file_without_header_does_not_show_its_first_row(tmp_path: Path) -> None:
    source = write(tmp_path, valid_files())
    lines = (source / TEST).read_text(encoding="utf-8").splitlines()
    (source / TEST).write_text("\n".join(lines[1:]), encoding="utf-8")
    problems = " ".join(problems_of(source))
    assert "column cc_num is missing" in problems
    assert not any(value in problems for value in transaction(3).values() if len(value) > 4)


def run_main(monkeypatch: pytest.MonkeyPatch, source: Path) -> None:
    monkeypatch.setattr(sys, "argv", ["validation", "--source", str(source)])
    validation.main()


def test_command_logs_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    run_main(monkeypatch, write(tmp_path, valid_files()))
    assert "rows=4, frauds=1" in caplog.text


def test_command_fails_on_invalid_data(tmp_path: Path) -> None:
    files = valid_files()
    files[TRAIN][0]["amt"] = "-1"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "fraud_platform.ingestion.validation",
            "--source",
            str(write(tmp_path, files)),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "amt: must be positive and finite (1 rows)" in result.stderr
    assert "Traceback" not in result.stderr


def test_large_files_are_read_in_chunks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(validation, "CHUNK_ROWS", 1)
    frame = load_transactions(write(tmp_path, valid_files()))
    assert list(frame.index) == [0, 1, 2, 3]
    pd.testing.assert_series_equal(frame["amt"], pd.Series([10.5] * 4, name="amt"))
