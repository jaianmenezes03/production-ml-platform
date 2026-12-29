"""The file of the console with the releases."""

import json
from pathlib import Path
from typing import Any

import pytest

from export_releases import OUTPUT, build_releases, main, read_releases
from fraud_platform.registry.export import ExportRefusedError

OLD = {
    "image": f"sha256:{'a' * 64}",
    "model_version": 1,
    "model_digest": "d" * 64,
    "review_threshold": 0.2,
    "decline_threshold": None,
}
NEW = {**OLD, "image": f"sha256:{'b' * 64}", "model_version": 2, "decline_threshold": 0.9}


def record(**changes: object) -> dict[str, Any]:
    """In the format of docs/prediction-api.md. Nothing was released."""
    return {
        "format": 1,
        "id": "1" * 32,
        "started": "2027-01-02T03:04:05+00:00",
        "seconds": 90,
        "commit": "c" * 40,
        "result": "went_back",
        "reason": "a log of a broken pod",
        "tried": NEW,
        "served": OLD,
        "pods": [{"name": "one", "version": OLD}, {"name": "two", "version": OLD}],
        "checks": [
            {
                "image": NEW["image"],
                "verdict": "bad",
                "reason": "the thresholds are not the expected ones",
                "seconds": 0.5,
                "digest": "d" * 64,
                "pods": [
                    {
                        "address": "10.244.0.9:8000",
                        "right": 0,
                        "tried_again": 0,
                        "slowest_milliseconds": 31.4,
                    }
                ],
            }
        ],
        "events": [{"step": "packed", "seconds": 20.5}],
        **changes,
    }


def folder_with(folder: Path, *records: dict[str, Any]) -> Path:
    folder.mkdir()
    for number, content in enumerate(records):
        (folder / f"{number}.json").write_text(json.dumps(content), encoding="utf-8")
    return folder


def test_a_release_keeps_what_was_tried_and_what_the_pods_said(tmp_path: Path) -> None:
    source, output = folder_with(tmp_path / "records", record()), tmp_path / "releases.json"
    assert main(["--source", str(source), "--output", str(output)]) == 0
    expected = record()
    for name in ("format", "started", "reason"):
        del expected[name]
    del expected["checks"][0]["digest"], expected["checks"][0]["pods"][0]["address"]
    text = output.read_text(encoding="utf-8")
    assert json.loads(text) == {
        "kind": "fraud-platform-releases",
        "schema_version": 1,
        "releases": [{"started_at": "2027-01-02T03:04:05Z", **expected}],
    }
    assert "a log of a broken pod" not in text


def test_the_newest_release_comes_first_in_utc(tmp_path: Path) -> None:
    # As text, the second one would look newer.
    newer = record(id="2" * 32, started="2027-01-02T03:04:05+00:00")
    older = record(id="3" * 32, started="2027-01-02T04:04:05+02:00")
    source = folder_with(tmp_path / "records", older, newer)
    found = build_releases(read_releases(source))["releases"]
    assert [one["id"] for one in found] == ["2" * 32, "3" * 32]
    assert found[1]["started_at"] == "2027-01-02T02:04:05Z"


@pytest.mark.parametrize(
    "changes",
    [
        {"served": NEW},
        {"served": None},
        {"pods": None},
        {"pods": []},
        {"pods": [{"name": "one", "version": OLD}, {"name": "two", "version": NEW}]},
    ],
)
def test_a_served_version_that_the_pods_do_not_say_is_refused(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    source = folder_with(tmp_path / "records", record(**changes))
    with pytest.raises(ExportRefusedError, match="not the one of its pods"):
        read_releases(source)


@pytest.mark.parametrize(
    "changes",
    [{"format": 2}, {"result": "good"}, {"seconds": -1}, {"commit": "main"}, {"key": "k" * 32}],
)
def test_another_format_is_refused_without_its_values(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    source = folder_with(tmp_path / "records", record(**changes))
    with pytest.raises(ExportRefusedError, match="is not a record") as refused:
        read_releases(source)
    assert "broken pod" not in str(refused.value)
    assert "k" * 32 not in str(refused.value)


def test_a_release_twice_is_refused(tmp_path: Path) -> None:
    source = folder_with(tmp_path / "records", record(), record())
    with pytest.raises(ExportRefusedError, match="repeated"):
        build_releases(read_releases(source))


def test_a_release_that_is_published_is_never_lost(tmp_path: Path) -> None:
    output = tmp_path / "releases.json"
    first = folder_with(tmp_path / "first", record())
    assert main(["--source", str(first), "--output", str(output)]) == 0
    before = output.read_bytes()
    other = folder_with(tmp_path / "other", record(id="2" * 32))
    empty = folder_with(tmp_path / "empty")
    for source in (other, empty, tmp_path / "missing"):
        assert main(["--source", str(source), "--output", str(output)]) == 1
        assert output.read_bytes() == before
    both = folder_with(tmp_path / "both", record(), record(id="2" * 32))
    assert main(["--source", str(both), "--output", str(output)]) == 0
    assert len(json.loads(output.read_bytes())["releases"]) == 2


@pytest.mark.parametrize("content", ["{}", '{"kind": "fraud-platform-history"}', "[]", "text"])
def test_the_file_of_another_command_stays_as_it_is(tmp_path: Path, content: str) -> None:
    source, output = folder_with(tmp_path / "records", record()), tmp_path / "other.json"
    output.write_text(content, encoding="utf-8")
    assert main(["--source", str(source), "--output", str(output)]) == 1
    assert output.read_text(encoding="utf-8") == content


def test_the_committed_file_is_an_export() -> None:
    committed = json.loads(OUTPUT.read_bytes())
    assert {**committed, "releases": []} == build_releases([])
