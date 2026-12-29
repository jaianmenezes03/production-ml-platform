import json
import sys

import pytest

import measure_memory
from measure_memory import Peak


def stats(name: str, usage: str) -> str:
    return json.dumps({"Name": name, "MemUsage": usage})


@pytest.mark.parametrize(
    ("size", "expected"), [("512B", 512 / 2**20), ("512KiB", 0.5), ("1.5MiB", 1.5), ("4GiB", 4096)]
)
def test_the_sizes_of_docker_are_read(size: str, expected: float) -> None:
    assert measure_memory.mebibytes(size) == expected


@pytest.mark.parametrize("size", ["--", "", "12", "1.5MB", "1.5TiB"])
def test_a_size_that_is_not_known_is_refused(size: str) -> None:
    with pytest.raises(ValueError, match="Not a size"):
        measure_memory.mebibytes(size)


def test_the_highest_use_of_each_container_is_kept() -> None:
    peaks: dict[str, Peak] = {}
    for used in ("10MiB", "30MiB", "20MiB"):
        output = "\n".join([stats("a", f"{used} / 1GiB"), stats("b", "1MiB / 512MiB")])
        peaks = measure_memory.highest(peaks, output)
    assert peaks == {"a": Peak(30, 1024), "b": Peak(1, 512)}


def test_a_container_that_stopped_is_not_a_measure() -> None:
    assert measure_memory.highest({}, stats("a", "0B / 0B")) == {}


def test_the_table_says_what_was_not_measured() -> None:
    lines = measure_memory.table({"a": Peak(1, 100)}, {"a": Peak(9, 100), "b": Peak(5, 50)})
    assert [line.split() for line in lines.splitlines()] == [
        ["MiB", "idle", "load", "limit"],
        ["a", "1", "9", "100"],
        ["b", "-", "5", "50"],
    ]


def run_with(monkeypatch: pytest.MonkeyPatch, code: int) -> int:
    command = [sys.executable, "-c", f"raise SystemExit({code})"]
    monkeypatch.setattr(sys, "argv", ["measure_memory.py", "--idle", "0", *command])
    return measure_memory.main()


def test_the_command_decides_the_result(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(measure_memory, "sample", lambda peaks, project: {"a": Peak(1, 2)})
    assert [run_with(monkeypatch, code) for code in (0, 3)] == [0, 3]


def test_a_measure_that_stops_in_the_middle_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def once(peaks: dict[str, Peak], project: str) -> dict[str, Peak]:
        nonlocal calls
        calls += 1
        if calls > 1:
            raise RuntimeError("docker stats failed")
        return {"a": Peak(1, 2)}

    monkeypatch.setattr(measure_memory, "sample", once)
    assert run_with(monkeypatch, 0) == 1
