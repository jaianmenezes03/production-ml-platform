"""The format of the record of a release, and how the pods are asked for their version."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import test_api
from small_package import POLICY
from test_api import environment, running
from test_online_store import FakeFeast

import check_job
import cluster
import release_record
from release_record import Record, Result, ServedVersion, ServingPod, Step

pytestmark = pytest.mark.slow

package = test_api.package
feast = test_api.feast
DIGEST, OTHER = f"sha256:{'a' * 64}", f"sha256:{'b' * 64}"
OLD = ServedVersion(DIGEST, 1, "d" * 64, 0.2, None)
NEW = ServedVersion(OTHER, 2, "e" * 64, 0.2, 0.9)


def written(record: Record) -> dict[str, Any]:
    [path] = record.folder.iterdir()
    assert path == record.path
    content: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return content


def test_the_format_is_the_documented_one(tmp_path: Path) -> None:
    record = Record(tmp_path, commit="c" * 40, tried=NEW)
    record.add_event(Step.RECOVERING)
    record.add_check(OTHER, {"verdict": "bad", "reason": "wrong", "seconds": 0.5, "pods": []})
    record.pods = [ServingPod("one", OLD), ServingPod("two", OLD)]
    record.result = Result.WENT_BACK
    record.end("wrong\nWent back")
    content = written(record)
    assert content.pop("seconds") >= content["events"][0].pop("seconds") >= 0
    assert content.pop("started").endswith("+00:00")
    old = {
        "image": DIGEST,
        "model_version": 1,
        "model_digest": "d" * 64,
        "review_threshold": 0.2,
        "decline_threshold": None,
    }
    new = {
        "image": OTHER,
        "model_version": 2,
        "model_digest": "e" * 64,
        "review_threshold": 0.2,
        "decline_threshold": 0.9,
    }
    check = {"image": OTHER, "verdict": "bad", "reason": "wrong", "seconds": 0.5, "pods": []}
    assert content == {
        "format": 1,
        "id": record.id,
        "commit": "c" * 40,
        "result": "went_back",
        "reason": "wrong\nWent back",
        "tried": new,
        "served": old,
        "pods": [{"name": "one", "version": old}, {"name": "two", "version": old}],
        "checks": [check],
        "events": [{"step": "recovering"}],
    }


@pytest.mark.parametrize(
    ("pods", "shown"),
    [
        (None, None),
        ([], []),
        ([ServingPod("one", OLD), ServingPod("two", NEW)], ["one", "two"]),
        # One that does not say its version could have any.
        ([ServingPod("one", OLD), ServingPod("two", ServedVersion(DIGEST))], ["one", "two"]),
    ],
)
def test_there_is_a_served_version_only_when_every_pod_says_the_same(
    tmp_path: Path, pods: list[ServingPod] | None, shown: list[str] | None
) -> None:
    record = Record(tmp_path, pods=pods)
    record.end()
    content = written(record)
    assert content["served"] is None
    found = content["pods"]
    assert (None if found is None else [pod["name"] for pod in found]) == shown


@pytest.mark.parametrize(
    ("steps", "result"),
    [
        ([], "refused"),
        ([Step.PACKED, Step.CHECK_BUILT], "refused"),
        ([Step.PACKED, Step.RECOVERING], "failed"),
    ],
)
def test_a_release_that_stopped_says_if_the_cluster_could_have_changed(
    tmp_path: Path, steps: list[Step], result: str
) -> None:
    record = Record(tmp_path)
    for step in steps:
        record.add_event(step)
        assert written(record)["result"] == "unfinished"
    record.end("it stopped")
    assert written(record)["result"] == result


def test_a_key_is_never_written(tmp_path: Path) -> None:
    # JSON writes the quote and the backslash of the second one in another way.
    keys = {"k" * 32, 'q"\\' * 11}
    record = Record(tmp_path, secrets=keys)
    record.add_check(DIGEST, {"reason": f"a check with {'k' * 32}"})
    record.end(" and ".join(["a log with", *sorted(keys)]))
    content = written(record)
    assert content["reason"] == "a log with and [key] and [key]"
    assert content["checks"][0]["reason"] == "a check with [key]"


def pod(name: str, address: str, ready: bool = True, **metadata: str) -> dict[str, Any]:
    conditions = [{"type": "Ready", "status": str(ready)}]
    return {
        "metadata": {"name": name, **metadata},
        "spec": {"containers": [{"image": f"localhost:5001/fraud-api@{DIGEST}"}]},
        "status": {"podIP": address, "conditions": conditions},
    }


def test_each_pod_says_what_it_serves(
    monkeypatch: pytest.MonkeyPatch, package: tuple[Path, str], feast: FakeFeast
) -> None:
    """With the real service and curl. Only the way into the node is missing."""
    key, wrong = 'q"\\' * 11, "w" * 32
    commands: list[tuple[str, ...]] = []

    def run(*command: str, text: str, seconds: float) -> str:
        commands.append(command)
        curl = command[command.index(cluster.NODE) + 1 :]
        result = subprocess.run(
            curl, input=text, capture_output=True, text=True, timeout=seconds, check=False
        )
        if result.returncode:
            raise cluster.ClusterError(result.stderr)
        return result.stdout

    found = [
        pod("one", "127.0.0.1"),
        pod("stopping", "127.0.0.1", deletionTimestamp="now"),
        pod("starting", "127.0.0.1", ready=False),
    ]
    monkeypatch.setattr(cluster, "kubectl", lambda *_: json.dumps({"items": found}))
    monkeypatch.setattr(cluster, "run", run)
    settings = environment(package, feast.address, keys=json.dumps({"console": key}))
    with running(settings) as client:
        monkeypatch.setattr(check_job, "PORT", client.base_url.port)
        served = release_record.serving_pods("fraud", [wrong, key])
    version = ServedVersion(DIGEST, 7, package[1], POLICY.review, POLICY.decline)
    assert served == [ServingPod("one", version)]
    assert len(commands) == 2
    assert not any(secret in part for part in sum(commands, ()) for secret in (key, wrong))


@pytest.mark.parametrize("answer", ["", "{}", '{"model": {"name": "x"}}', None])
def test_a_pod_that_does_not_say_its_version_is_asked_again(
    monkeypatch: pytest.MonkeyPatch, answer: str | None
) -> None:
    asked: list[str] = []

    def ask(address: str, key: str) -> str:
        asked.append(f"{address} {key}")
        if answer is None:
            raise cluster.ClusterError("docker failed: 404")
        return answer

    monkeypatch.setattr(release_record, "_ask", ask)
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr(
        cluster, "kubectl", lambda *_: json.dumps({"items": [pod("one", "10.0.0.1")]})
    )
    assert release_record.serving_pods("fraud", ["key", "key"]) == [
        ServingPod("one", ServedVersion(DIGEST))
    ]
    assert asked == ["10.0.0.1:8000 key"] * 3
