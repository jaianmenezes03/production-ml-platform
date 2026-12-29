"""The file of the console with the releases."""

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

import export_releases
from ci_releases import TESTS
from export_releases import OUTPUT, REGISTRY, build_releases, main, read_releases
from fraud_platform.registry.export import ExportRefusedError

OLD = {
    "image": f"sha256:{'a' * 64}",
    "model_version": 1,
    "model_digest": "d" * 64,
    "review_threshold": 0.2,
    "decline_threshold": None,
}
NEW = {**OLD, "image": f"sha256:{'b' * 64}", "model_version": 2, "decline_threshold": 0.9}


RUN = "https://github.com/jaianmenezes03/production-ml-platform/actions/runs/5"


@pytest.fixture(autouse=True)
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "registry.json"
    versions = [{"version": number, "digest": "d" * 64} for number in (1, 2)]
    path.write_text(json.dumps({"versions": versions}), encoding="utf-8")
    monkeypatch.setattr(export_releases, "REGISTRY", path)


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
        "schema_version": 2,
        "releases": [
            {
                "started_at": "2027-01-02T03:04:05Z",
                "origin": {"kind": "release"},
                **expected,
                "failure": {"cause": "unknown", "text": None},
            }
        ],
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


def test_the_committed_file_has_only_versions_of_the_registry() -> None:
    known = {
        (one["version"], one["digest"]) for one in json.loads(REGISTRY.read_bytes())["versions"]
    }
    for release in json.loads(OUTPUT.read_bytes())["releases"]:
        said = [release["tried"], release["served"]]
        for version in [*said, *(pod["version"] for pod in release["pods"] or [])]:
            if version is not None and version["model_version"] is not None:
                assert (version["model_version"], version["model_digest"]) in known


def test_a_release_of_a_version_that_the_registry_does_not_have_is_refused(tmp_path: Path) -> None:
    output = tmp_path / "releases.json"
    for number, version in enumerate(
        ({**NEW, "model_version": 3}, {**NEW, "model_digest": "e" * 64})
    ):
        source = folder_with(tmp_path / str(number), record(tried=version))
        assert main(["--source", str(source), "--output", str(output)]) == 1
        assert not output.exists()


def error_line(message: str) -> str:
    return json.dumps({"level": "ERROR", "logger": "__main__", "message": message})


ANSWERS_WRONG = [{"step": "answers_wrong", "seconds": 60}]
SETTING = "FRAUD_API_BURST: Input should be greater than or equal to 1"
NO_STORE = "answer 1 of 12: status 503, store_unavailable"
PACKAGE = "The model files do not match the digest of the package"


@pytest.mark.parametrize(
    ("changes", "failure"),
    [
        ({"reason": f"helm failed\npod:\n{error_line(SETTING)}\nWent back"}, ("setting", SETTING)),
        (
            {"reason": error_line(f"{SETTING}; FRAUD_API_PORT: Field required")},
            ("setting", f"{SETTING}; FRAUD_API_PORT: Field required"),
        ),
        (
            {"reason": error_line(f"The model cannot be used: {PACKAGE}")},
            ("package", PACKAGE),
        ),
        ({"events": ANSWERS_WRONG}, ("answers", "the thresholds are not the expected ones")),
        (
            {"events": ANSWERS_WRONG, "checks": [{**record()["checks"][0], "reason": NO_STORE}]},
            ("store", NO_STORE),
        ),
        # Any other text could have something that is not for this file.
        ({"reason": error_line("password=hunter2")}, ("unknown", None)),
        ({"reason": error_line(f"{SETTING}; password=hunter2")}, ("unknown", None)),
        ({"reason": SETTING.replace("BURST", "burst")}, ("unknown", None)),
        ({"reason": None, "events": ANSWERS_WRONG, "checks": []}, ("unknown", None)),
        ({"result": "released", "reason": None}, None),
        ({"result": "unfinished", "reason": None}, None),
    ],
)
def test_only_what_failed_leaves_the_reason(
    tmp_path: Path, changes: dict[str, Any], failure: tuple[str, str | None] | None
) -> None:
    source = folder_with(tmp_path / "records", record(**changes))
    (found,) = build_releases(read_releases(source))["releases"]
    assert found["failure"] == (failure and {"cause": failure[0], "text": failure[1]})
    assert "hunter2" not in json.dumps(found)


STORE, FIRST = "test_a_wrong_store_address_goe0", "test_the_first_release_has_not12"
SMALL = {**OLD, "model_version": 7, "model_digest": "e" * 64}


def ci_record(**changes: object) -> dict[str, Any]:
    pods = [{"name": "one", "version": SMALL}]
    return record(**{"tried": SMALL, "served": SMALL, "pods": pods, **changes})


def fake_github(
    monkeypatch: pytest.MonkeyPatch, records: dict[str, list[dict[str, Any]]], **changes: str
) -> None:
    run = {
        "event": "push",
        "headBranch": "main",
        "headSha": "c" * 40,
        "status": "completed",
        "conclusion": "failure",
        "url": RUN,
        "workflowName": "CI",
        **changes,
    }

    def answer(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if command[:3] == ["gh", "run", "download"]:
            folder = Path(command[command.index("--dir") + 1])
            for name, found in records.items():
                (folder / name).mkdir()
                folder_with(folder / name / "records", *found)
        return subprocess.CompletedProcess(command, 0, json.dumps(run), "")

    monkeypatch.setattr(subprocess, "run", answer)


def test_every_release_of_a_run_says_that_it_is_a_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = ci_record(id="2" * 32, result="released", reason=None)
    killed = ci_record(id="3" * 32, result="unfinished", commit=None, served=None, pods=None)
    fake_github(monkeypatch, {STORE: [ci_record(), good], FIRST: [killed]})
    output = tmp_path / "releases.json"
    assert main(["--ci-run", "5", "--output", str(output)]) == 0
    releases = {one["id"][0]: one for one in json.loads(output.read_bytes())["releases"]}
    assert {key: one["origin"]["test"] for key, one in releases.items()} == {
        "1": "test_a_wrong_store_address_goes_back",
        "2": "test_a_wrong_store_address_goes_back",
        "3": "test_the_first_release_has_nothing_to_go_back_to",
    }
    for one in releases.values():
        assert one["origin"]["kind"] == "ci_test"
        assert one["origin"]["run_url"] == RUN
        assert one["origin"]["model"] == "Small test model, trained on made-up rows"
    # The number was made up by the test. The digest is the one of the model that ran.
    unnumbered = {**SMALL, "model_version": None}
    assert releases["1"]["tried"] == releases["1"]["served"] == unnumbered
    assert releases["1"]["pods"] == [{"name": "one", "version": unnumbered}]
    assert releases["3"]["tried"] == unnumbered


@pytest.mark.parametrize(
    "changes",
    [
        {"event": "pull_request"},
        {"headBranch": "feat/other"},
        {"status": "in_progress"},
        {"workflowName": "Other"},
        {"headSha": "a" * 40},
    ],
)
def test_a_run_that_is_not_a_finished_one_of_main_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changes: dict[str, str]
) -> None:
    fake_github(monkeypatch, {STORE: [ci_record()]}, **changes)
    output = tmp_path / "releases.json"
    assert main(["--ci-run", "5", "--output", str(output)]) == 1
    assert not output.exists()


@pytest.mark.parametrize("records", [{}, {"test_of_another_file0": [ci_record()]}])
def test_a_run_without_known_records_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, records: dict[str, list[dict[str, Any]]]
) -> None:
    fake_github(monkeypatch, records)
    assert main(["--ci-run", "5", "--output", str(tmp_path / "releases.json")]) == 1


def test_a_failure_of_github_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(command: list[str], **_: object) -> None:
        raise subprocess.CalledProcessError(1, command, stderr="no artifact")

    monkeypatch.setattr(subprocess, "run", refuse)
    assert main(["--ci-run", "5", "--output", str(tmp_path / "releases.json")]) == 1


def test_a_release_and_the_ones_of_ci_stay_side_by_side(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "releases.json"
    fake_github(monkeypatch, {STORE: [ci_record()]})
    source = folder_with(tmp_path / "records", record(id="2" * 32))
    from_ci, from_here = ["--ci-run", "5"], ["--source", str(source)]
    for arguments in (from_ci, from_here, from_ci):
        assert main([*arguments, "--output", str(output)]) == 0
    releases = json.loads(output.read_bytes())["releases"]
    assert [one["origin"]["kind"] for one in releases] == ["release", "ci_test"]


def test_the_folder_of_each_test_has_one_name() -> None:
    names = re.findall(r"^def (test_\w+)\(", TESTS.read_text(encoding="utf-8"), re.MULTILINE)
    assert names
    assert len({name[:30] for name in names}) == len(names)
