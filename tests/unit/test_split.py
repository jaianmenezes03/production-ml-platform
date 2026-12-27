import dataclasses
import hashlib
import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pandera.pandas as pa
import pytest

from fraud_platform.features import schema
from fraud_platform.ingestion.split import (
    DatasetSplitError,
    split_transactions,
    write_splits,
)
from fraud_platform.ingestion.validation import DatasetValidationError

NAMES = ("train", "validation", "test")
FILES = ["manifest.json", *(f"{name}.parquet" for name in sorted(NAMES))]
COLUMNS = [
    "trans_num",
    "trans_date_trans_time",
    "card_id",
    "merchant",
    "category",
    "amt",
    "lat",
    "long",
    "merch_lat",
    "merch_long",
    "is_fraud",
]
CARDS = ("4000000000000000002", "60000000001", "4000000000000000001")


def raw(hours: Sequence[int], legitimate: Sequence[int] = ()) -> pd.DataFrame:
    """Invented transactions, one per hour given. All are frauds except the positions listed."""
    count = len(hours)
    offsets = pd.Series(pd.to_timedelta(list(hours), unit="h"))
    return pd.DataFrame(
        {
            "trans_date_trans_time": (pd.Timestamp("2019-01-01") + offsets).astype(
                "datetime64[us]"
            ),
            "cc_num": [CARDS[number % len(CARDS)] for number in range(count)],
            "merchant": "fraud_Example Shop",
            "category": "travel",
            "amt": [10.1 + number for number in range(count)],
            "first": "Firstname",
            "last": "Lastname",
            "gender": "F",
            "street": "1 Example Street",
            "city": "Exampleville",
            "state": "NY",
            "zip": "1234",
            "lat": 40.123456,
            "long": -75.5,
            "city_pop": pd.array([1000] * count, dtype="Int64"),
            "job": "Tester",
            "dob": pd.Series([pd.Timestamp("1980-05-17")] * count, dtype="datetime64[us]"),
            "trans_num": [f"{number:032x}" for number in range(count)],
            "unix_time": pd.array([1325376000 + 3600 * hour for hour in hours], dtype="Int64"),
            "merch_lat": 41.0,
            "merch_long": -75.0,
            "is_fraud": pd.array([int(n not in legitimate) for n in range(count)], dtype="Int64"),
        }
    )


def write_raw(source: Path, frame: pd.DataFrame) -> Path:
    source.mkdir()
    # Without this, a file where every time is midnight would be written with dates only.
    times = frame["trans_date_trans_time"].dt.strftime("%Y-%m-%d %H:%M:%S")
    frame = frame.assign(trans_date_trans_time=times)
    middle = len(frame) // 2
    frame.iloc[middle:].to_csv(source / "fraudTrain.csv")
    frame.iloc[:middle].to_csv(source / "fraudTest.csv")
    return source


def ids(frame: pd.DataFrame) -> list[int]:
    return [int(value, 16) for value in frame["trans_num"]]


def sizes(frame: pd.DataFrame) -> list[int]:
    return [len(split) for split in split_transactions(frame).values()]


def content(target: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in target.iterdir()}


def snapshot(target: Path) -> dict[str, bytes | None]:
    return {path.name: path.read_bytes() if path.is_file() else None for path in target.iterdir()}


def test_rows_are_cut_70_15_15_in_time_order() -> None:
    splits = split_transactions(raw(range(100)))
    assert tuple(splits) == NAMES
    assert [ids(split) for split in splits.values()] == [
        list(range(70)),
        list(range(70, 85)),
        list(range(85, 100)),
    ]


@pytest.mark.parametrize(
    ("tied", "expected"),
    [
        (range(65, 75), [65, 20, 15]),
        (range(69, 71), [69, 16, 15]),
        (range(60, 70), [70, 15, 15]),
        (range(70, 80), [70, 15, 15]),
        (range(80, 100), [70, 10, 20]),
    ],
)
def test_tied_transactions_go_together_to_the_later_split(tied: range, expected: list[int]) -> None:
    hours = [tied.start if hour in tied else hour for hour in range(100)]
    splits = split_transactions(raw(hours))
    assert [len(split) for split in splits.values()] == expected
    times = [set(split["trans_date_trans_time"]) for split in splits.values()]
    assert len(set.union(*times)) == sum(map(len, times))


def test_the_result_does_not_depend_on_the_input_order() -> None:
    frame = raw([hour // 3 for hour in range(100)])
    expected = split_transactions(frame)
    shuffled = split_transactions(frame.sample(frac=1, random_state=7))
    for name in NAMES:
        pd.testing.assert_frame_equal(shuffled[name], expected[name])


def test_only_the_allowed_columns_are_kept() -> None:
    for split in split_transactions(raw(range(100))).values():
        assert list(split.columns) == COLUMNS


def test_a_new_column_in_the_source_is_not_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    extended = schema.RAW_SCHEMA.add_columns({"phone": pa.Column("str")})
    monkeypatch.setattr(schema, "RAW_SCHEMA", extended)
    for split in split_transactions(raw(range(100)).assign(phone="555")).values():
        assert list(split.columns) == COLUMNS


def test_a_card_has_one_id_in_all_splits() -> None:
    frame = raw(range(100))
    splits = split_transactions(frame)
    pairs = {
        (number % len(CARDS), card_id)
        for split in splits.values()
        for number, card_id in zip(ids(split), split["card_id"], strict=True)
    }
    assert len(pairs) == len(CARDS)
    assert {card_id for _, card_id in pairs} == set(range(len(CARDS)))
    # Other card numbers in the same places give the same ids, so nothing of the number is left.
    renumbered = frame.assign(cc_num=frame["cc_num"].str[::-1].str.replace("0", "7"))
    pd.testing.assert_frame_equal(split_transactions(renumbered)["train"], splits["train"])


def test_card_ids_do_not_follow_time_or_card_number() -> None:
    frame = raw(range(1000)).assign(cc_num=[str(4 * 10**15 + number) for number in range(1000)])
    card_ids = pd.concat(split_transactions(frame).values(), ignore_index=True)["card_id"]
    assert sorted(card_ids) == list(range(1000))
    # Here position, time and card number grow together. Chance alone stays within about 0.1.
    assert abs(card_ids.corr(pd.Series(range(1000)))) < 0.1


def test_values_survive_the_round_trip(tmp_path: Path) -> None:
    frame = raw(range(100), legitimate=[3, 75])
    write_splits(write_raw(tmp_path / "raw", frame), tmp_path / "out")
    written = pd.concat(
        [pd.read_parquet(tmp_path / "out" / f"{name}.parquet") for name in NAMES],
        ignore_index=True,
    )
    kept = [name for name in COLUMNS if name != "card_id"]
    pd.testing.assert_frame_equal(written[kept], frame[kept].astype({"is_fraud": "int64"}))


def test_the_report_describes_the_written_files(tmp_path: Path) -> None:
    frame = raw(range(100), legitimate=[0, 1, 72])
    target = tmp_path / "processed" / "out"
    report = write_splits(write_raw(tmp_path / "raw", frame), target)
    assert [path.name for path in sorted(target.iterdir())] == FILES
    summaries = [report.train, report.validation, report.test]
    assert [summary.rows for summary in summaries] == [70, 15, 15]
    assert [summary.frauds for summary in summaries] == [68, 14, 15]
    assert report.train.first_timestamp == datetime(2019, 1, 1)
    assert report.train.last_timestamp == datetime(2019, 1, 3, 21)
    assert report.validation.first_timestamp == datetime(2019, 1, 3, 22)
    assert report.test.last_timestamp == datetime(2019, 1, 5, 3)
    for name, summary in zip(NAMES, summaries, strict=True):
        assert (
            summary.sha256 == hashlib.sha256((target / f"{name}.parquet").read_bytes()).hexdigest()
        )
    with pytest.raises(dataclasses.FrozenInstanceError):
        report.train.__setattr__("rows", 1)


def test_the_manifest_holds_the_report_and_nothing_else(tmp_path: Path) -> None:
    report = write_splits(write_raw(tmp_path / "raw", raw(range(100))), tmp_path / "out")
    manifest = json.loads((tmp_path / "out" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest == {
        name: {
            "rows": summary.rows,
            "frauds": summary.frauds,
            "first_timestamp": summary.first_timestamp.isoformat(),
            "last_timestamp": summary.last_timestamp.isoformat(),
            "sha256": summary.sha256,
        }
        for name, summary in zip(NAMES, (report.train, report.validation, report.test), strict=True)
    }


def test_two_runs_write_identical_files(tmp_path: Path) -> None:
    source = write_raw(tmp_path / "raw", raw(range(100)))
    first = write_splits(source, tmp_path / "first")
    assert write_splits(source, tmp_path / "second") == first
    assert write_splits(source, tmp_path / "first") == first
    assert content(tmp_path / "first") == content(tmp_path / "second")


def test_invalid_data_is_refused() -> None:
    frame = raw(range(100))
    with pytest.raises(DatasetValidationError, match="no transactions"):
        split_transactions(frame.head(0))
    with pytest.raises(DatasetValidationError, match="must be unique"):
        split_transactions(frame.assign(trans_num=f"{1:032x}"))
    with pytest.raises(DatasetValidationError, match="unexpected column"):
        split_transactions(frame.assign(extra=1))
    undated = frame.assign(
        trans_date_trans_time=frame["trans_date_trans_time"].where(frame.amt > 11)
    )
    with pytest.raises(DatasetValidationError, match="missing or unreadable"):
        split_transactions(undated)


@pytest.mark.parametrize("hours", [[0], [0, 1, 2], [5] * 100, [0] * 50 + [1] * 50])
def test_too_few_rows_or_distinct_times_are_refused(hours: list[int]) -> None:
    with pytest.raises(DatasetSplitError, match="Not enough transactions"):
        split_transactions(raw(hours))


def test_four_rows_are_the_minimum() -> None:
    assert sizes(raw(range(4))) == [2, 1, 1]


@pytest.mark.parametrize(
    ("name", "legitimate"),
    [("train", range(70)), ("validation", range(70, 85)), ("test", range(85, 100))],
)
def test_a_split_without_fraud_is_refused(name: str, legitimate: range) -> None:
    with pytest.raises(DatasetSplitError, match=f"The {name} split has no fraud"):
        split_transactions(raw(range(100), legitimate))


@pytest.fixture
def previous(tmp_path: Path) -> tuple[Path, Path, dict[str, bytes]]:
    """A new source, and a destination that already holds the splits of an older one."""
    target = tmp_path / "work" / "out"
    write_splits(write_raw(tmp_path / "old", raw(range(100))), target)
    return write_raw(tmp_path / "new", raw(range(200))), target, content(target)


Previous = tuple[Path, Path, dict[str, bytes]]


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
def test_a_failed_write_keeps_the_previous_files(
    previous: Previous, monkeypatch: pytest.MonkeyPatch, error: type[BaseException]
) -> None:
    source, target, before = previous
    to_parquet: Callable[..., object] = pd.DataFrame.to_parquet

    def fail_on_the_last(frame: pd.DataFrame, path: Path, **options: object) -> None:
        if path.name == "test.parquet":
            path.write_bytes(b"half")
            raise error
        to_parquet(frame, path, **options)

    monkeypatch.setattr(pd.DataFrame, "to_parquet", fail_on_the_last)
    with pytest.raises(error):
        write_splits(source, target)
    assert content(target) == before
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
@pytest.mark.parametrize("failing_call", [1, 2])
def test_a_failed_replacement_keeps_the_previous_files(
    previous: Previous,
    monkeypatch: pytest.MonkeyPatch,
    error: type[BaseException],
    failing_call: int,
) -> None:
    source, target, before = previous
    rename, calls = Path.rename, 0

    def fail_once(path: Path, destination: Path) -> Path:
        nonlocal calls
        calls += 1
        if calls == failing_call:
            raise error
        return rename(path, destination)

    monkeypatch.setattr(Path, "rename", fail_once)
    with pytest.raises(error):
        write_splits(source, target)
    assert content(target) == before
    assert list(target.parent.iterdir()) == [target]


def test_the_destination_never_holds_a_mix(
    previous: Previous, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, target, before = previous
    rename = Path.rename
    seen: list[dict[str, bytes] | None] = []

    def observe(path: Path, destination: Path) -> Path:
        moved = rename(path, destination)
        seen.append(content(target) if target.exists() else None)
        return moved

    monkeypatch.setattr(Path, "rename", observe)
    write_splits(source, target)
    # A process killed between the two moves leaves no destination, which cannot look valid.
    assert seen == [None, content(target)]
    assert content(target) != before
    assert list(target.parent.iterdir()) == [target]


def edit_manifest(target: Path, change: Callable[[dict[str, Any]], object]) -> None:
    path = target / "manifest.json"
    manifest = json.loads(path.read_bytes())
    change(manifest)
    path.write_text(json.dumps(manifest), encoding="utf-8")


def replace_by_folder(path: Path) -> None:
    path.unlink()
    path.mkdir()


@pytest.mark.parametrize(
    "tamper",
    [
        lambda target: (target / "notes.txt").write_text("mine"),
        lambda target: (target / "manifest.json").unlink(),
        lambda target: (target / "test.parquet").unlink(),
        lambda target: (target / "train.parquet").write_bytes(b"mine"),
        lambda target: replace_by_folder(target / "train.parquet"),
        lambda target: replace_by_folder(target / "manifest.json"),
        lambda target: (target / "manifest.json").write_bytes(b""),
        lambda target: (target / "manifest.json").write_bytes(b"\xff"),
        lambda target: (target / "manifest.json").write_text("[]"),
        lambda target: (target / "manifest.json").write_text('{"train": 1}'),
        lambda target: edit_manifest(target, lambda manifest: manifest.pop("test")),
        lambda target: edit_manifest(target, lambda manifest: manifest.update(more={})),
        lambda target: edit_manifest(target, lambda manifest: manifest["test"].pop("sha256")),
        lambda target: edit_manifest(target, lambda manifest: manifest.update(test=["sha256"])),
    ],
)
def test_a_folder_not_written_by_the_split_is_refused(
    previous: Previous, tamper: Callable[[Path], object]
) -> None:
    source, target, _ = previous
    tamper(target)
    before = snapshot(target)
    with pytest.raises(DatasetSplitError, match="did not write"):
        write_splits(source, target)
    assert snapshot(target) == before
    assert list(target.parent.iterdir()) == [target]


def test_a_linked_file_is_refused(
    previous: Previous, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, target, before = previous
    elsewhere = (target / "train.parquet").rename(tmp_path / "elsewhere.parquet")
    try:
        (target / "train.parquet").symlink_to(elsewhere)
    except OSError:
        # Windows accounts without the privilege cannot create links, so the answer is simulated.
        elsewhere.rename(target / "train.parquet")
        monkeypatch.setattr(Path, "is_symlink", lambda path: path.name == "train.parquet")
    with pytest.raises(DatasetSplitError, match="did not write"):
        write_splits(source, target)
    assert (target / "train.parquet").is_symlink()
    assert content(target) == before


def test_a_failure_on_a_new_destination_shows_its_own_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    moved = []

    def refuse(path: Path, target: Path) -> Path:
        moved.append(path.name)
        raise PermissionError("the disk refused")

    source = write_raw(tmp_path / "raw", raw(range(100)))
    monkeypatch.setattr(Path, "rename", refuse)
    with pytest.raises(PermissionError, match="the disk refused"):
        write_splits(source, tmp_path / "out")
    # There is nothing to restore, and trying would hide the first error.
    assert moved == ["new"]
    assert not (tmp_path / "out").exists()


def test_an_empty_destination_is_used(tmp_path: Path) -> None:
    (tmp_path / "out").mkdir()
    write_splits(write_raw(tmp_path / "raw", raw(range(100))), tmp_path / "out")
    assert sorted(content(tmp_path / "out")) == FILES


def test_a_file_that_arrives_during_the_run_is_not_deleted(
    previous: Previous, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, target, before = previous
    to_parquet: Callable[..., object] = pd.DataFrame.to_parquet

    def write_beside(frame: pd.DataFrame, path: Path, **options: object) -> None:
        (target / "notes.txt").write_bytes(b"mine")
        to_parquet(frame, path, **options)

    monkeypatch.setattr(pd.DataFrame, "to_parquet", write_beside)
    with pytest.raises(DatasetSplitError, match="did not write"):
        write_splits(source, target)
    assert content(target) == before | {"notes.txt": b"mine"}
    assert list(target.parent.iterdir()) == [target]


def test_the_source_and_plain_files_are_refused_as_destination(previous: Previous) -> None:
    source, _, _ = previous
    before = content(source)
    for target in (source, source / "fraudTest.csv"):
        with pytest.raises(DatasetSplitError, match="did not write"):
            write_splits(source, target)
    assert content(source) == before


def run(source: Path, target: Path) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "fraud_platform.ingestion.split"]
    arguments = ["--source", str(source), "--target", str(target)]
    return subprocess.run([*command, *arguments], capture_output=True, text=True, check=False)


def test_the_command_reports_totals_and_no_values(tmp_path: Path) -> None:
    source = write_raw(tmp_path / "raw", raw(range(100)))
    result = run(source, tmp_path / "out")
    assert result.returncode == 0, result.stderr
    assert "train: 70 rows, 70 frauds" in result.stderr
    output = result.stdout + result.stderr
    assert not any(value in output for value in (*CARDS, "Firstname", "Example", f"{1:032x}"))


def test_the_command_fails_without_a_traceback(tmp_path: Path) -> None:
    unusable = run(tmp_path, tmp_path / "out")
    short = run(write_raw(tmp_path / "raw", raw(range(3))), tmp_path / "out")
    assert [unusable.returncode, short.returncode] == [1, 1]
    assert "file not found" in unusable.stderr
    assert "Not enough transactions" in short.stderr
    assert "Traceback" not in unusable.stderr + short.stderr
    assert not (tmp_path / "out").exists()
