"""`tools/release.py` in the cluster, with a small model in the place of the champion."""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import test_cluster
from test_cluster import (
    KEY,
    KEYS,
    NAMESPACE,
    NODE_PORT,
    PATH,
    REQUEST_SECONDS,
    SERVICE,
    SLOW,
    Traffic,
    new_card,
    objects,
    pods,
    pods_of,
    transaction,
)

import cluster
import release
import release_record
from fraud_platform.registry.answers import SUFFIX, read_expected
from fraud_platform.registry.package import DESCRIPTION, describe, read_package
from fraud_platform.registry.policy import DecisionPolicy

pytestmark = pytest.mark.cluster

# A bad version always takes all of it. A good one gets the time of the command.
BAD_SECONDS = 45
Command = Callable[..., int]
package = test_cluster.package
values = test_cluster.values
expected = test_cluster.expected


def image_from(digest: str, *lines: str) -> str:
    base = f"FROM {cluster.REGISTRY_ADDRESS}/{cluster.REPOSITORY}@{digest}"
    return cluster.push("-", text="\n".join([base, *lines]) + "\n")


def break_package(digest: str) -> str:
    # The build of the real image would refuse it.
    change = "RUN printf x >> /package/model/model.skops"
    return image_from(digest, "USER 0", change, "USER 65534:65534")


def change_thresholds(package: tuple[Path, str], tmp_path: Path) -> str:
    """The pods get ready with it, and only the answers are wrong."""
    folder, digest = package
    changed = shutil.copytree(folder, tmp_path / "changed")
    right = read_package(folder, digest)
    policy = DecisionPolicy(review=right.policy.review, decline=0.5)
    text = describe(right.origin, policy, right.reference_score)
    (changed / DESCRIPTION).write_text(text, encoding="utf-8", newline="\n")
    return cluster.push_package(changed, digest)


def names() -> set[str]:
    return {pod["metadata"]["name"] for pod in pods()}


def every_pod_is_ready_with(digest: str) -> bool:
    # With the ones that are stopping, which here have to be gone.
    found = objects("pods", "--selector", f"app={cluster.RELEASE}")
    good = [pod for pod in pods_of(digest) if cluster.is_ready(pod)]
    return len(good) >= 2 and len(good) == len(
        [pod for pod in found if "deletionTimestamp" not in pod["metadata"]]
    )


@pytest.fixture(autouse=True)
def records(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    folder = tmp_path / "records"
    monkeypatch.setattr(release_record, "FOLDER", folder)
    return folder


def last_record(folder: Path) -> dict[str, Any]:
    """The one of the last command, which never has the key."""
    path = max(folder.iterdir(), key=lambda one: one.stat().st_mtime_ns)
    text = path.read_text(encoding="utf-8")
    assert KEY not in text
    content: dict[str, Any] = json.loads(text)
    return content


def ready_before(pod: dict[str, Any], time: datetime) -> bool:
    return any(
        one["type"] == "Ready"
        and one["status"] == "True"
        and datetime.fromisoformat(one["lastTransitionTime"]) < time - timedelta(seconds=5)
        for one in pod["status"]["conditions"]
    )


def require_every_pod_says(record: dict[str, Any], image: str, decline: float) -> None:
    """Asks each pod for a prediction, which is another way than the one of the record."""
    assert record["served"]["image"] == image
    recorded = {pod["name"] for pod in record["pods"]}
    ended = datetime.fromisoformat(record["started"]) + timedelta(seconds=record["seconds"])
    found = pods()
    # The scaling can add a pod after the record was written.
    assert {pod["metadata"]["name"] for pod in found if ready_before(pod, ended)} <= recorded
    asked = [pod for pod in found if pod["metadata"]["name"] in recorded]
    assert asked
    for pod in asked:
        text = cluster.run(
            *("docker", "exec", "--interactive", cluster.NODE, "curl", "--silent"),
            *("--header", f"X-API-Key: {KEY}", "--header", "Content-Type: application/json"),
            *("--data", "@-", f"http://{pod['status']['podIP']}:8000{PATH}"),
            text=json.dumps(transaction(new_card())),
        )
        said = json.loads(text)
        assert said["thresholds"]["decline"] == record["served"]["decline_threshold"] == decline
        assert said["model"]["digest"] == record["served"]["model_digest"]
        assert said["model"]["version"] == record["served"]["model_version"]


@pytest.fixture
def command(monkeypatch: pytest.MonkeyPatch, values: Path, expected: Path) -> Command:
    """The whole command, apart from the branch, the registry of models and the namespace."""
    monkeypatch.setenv("FRAUD_API_KEYS", KEYS)
    monkeypatch.setattr(sys, "argv", ["release.py"])
    monkeypatch.setattr(release, "require_reviewed_code", lambda *_: None)
    replace = release.replace_version

    def run(image: str | None = None, *more: Path, seconds: int = release.SECONDS) -> int:
        there = partial(
            replace,
            namespace=NAMESPACE,
            node_port=NODE_PORT,
            values=[values, *more],
            seconds=seconds,
            request_seconds=REQUEST_SECONDS,
        )
        with monkeypatch.context() as patch:
            patch.setattr(release, "replace_version", there)
            if image is not None:
                version = release.Version(image, expected, 7)
                patch.setattr(release, "packed_champion", lambda _: nullcontext(version))
            return release.main()

    return run


@pytest.fixture(scope="module")
def built(package: tuple[Path, str]) -> str:
    digest = cluster.push_package(*package)
    image = f"{cluster.REGISTRY_ADDRESS}/{cluster.REPOSITORY}@{digest}"
    # The first download takes longer than the limit of the tests.
    cluster.run("docker", "exec", cluster.NODE, "crictl", "pull", image)
    return digest


@pytest.fixture(scope="module")
def namespace() -> Iterator[None]:
    cluster.write_kubeconfig()
    cluster.kubectl("delete", "namespace", NAMESPACE, "--ignore-not-found")
    yield
    cluster.kubectl("delete", "namespace", NAMESPACE, "--ignore-not-found")


@pytest.fixture
def running(namespace: None, built: str, command: Command) -> str:
    """The version that has to be there before each test, whatever the last one left."""
    assert command(built) == 0
    assert every_pod_is_ready_with(built)
    return built


def test_the_first_release_has_nothing_to_go_back_to(
    namespace: None,
    built: str,
    command: Command,
    records: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert command(break_package(built), seconds=BAD_SECONDS) == 1
    error = capsys.readouterr().err
    assert "This was the first release, so there is nothing to go back to" in error
    assert "do not match the digest" in error, error
    assert objects("deployments") == []
    assert release.history_of(NAMESPACE) == []
    record = last_record(records)
    assert (record["result"], record["served"], record["pods"]) == ("removed", None, [])


def test_the_same_commit_and_model_change_nothing(
    running: str,
    command: Command,
    package: tuple[Path, str],
    expected: Path,
    records: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    champion = SimpleNamespace(version=SimpleNamespace(number=7, digest=package[1]))
    monkeypatch.setattr(release, "current_champion", lambda: champion)

    def write_package(_: int, digest: str, target: Path) -> None:
        assert digest == package[1]
        shutil.copytree(package[0], target)
        shutil.copy(expected, target.with_name(target.name + SUFFIX))

    monkeypatch.setattr(release, "write_package", write_package)
    # Another commit in each run of the tests, because the image of an old one is used again.
    commit = uuid.uuid4().hex + "0" * 8
    of_champion = release.packed_champion
    monkeypatch.setattr(release, "packed_champion", lambda _: of_champion(commit))
    with Traffic() as traffic:
        assert command() == 0
        first, digest = names(), capsys.readouterr().out.strip().rpartition("@")[2]
        assert digest != running
        assert every_pod_is_ready_with(digest)
        record = last_record(records)
        assert (record["result"], record["tried"]["image"]) == ("released", digest)
        require_every_pod_says(record, digest, read_expected(expected).policy.decline)
        assert command() == 0
    assert capsys.readouterr().out.strip().rpartition("@")[2] == digest
    assert names() == first
    assert set(traffic.answers) == {200}


def test_a_broken_package_goes_back(
    running: str,
    command: Command,
    expected: Path,
    records: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before, broken = names(), break_package(running)
    with Traffic() as traffic:
        assert command(broken, seconds=BAD_SECONDS) == 1
    error = capsys.readouterr().err
    assert "do not match the digest" in error, error
    assert f"@{running}\nIt gives its expected answers" in error
    # The same pods, and not only the same version.
    assert names() == before
    assert every_pod_is_ready_with(running)
    assert traffic.answers
    assert set(traffic.answers) == {200}
    record = last_record(records)
    assert (record["result"], record["tried"]["image"]) == ("went_back", broken)
    assert record["tried"]["model_version"] == record["served"]["model_version"] == 7
    require_every_pod_says(record, running, read_expected(expected).policy.decline)


def test_a_wrong_setting_goes_back(
    running: str, command: Command, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = names()
    wrong = tmp_path / "wrong.yaml"
    wrong.write_text(json.dumps({"settings": {"BURST": "0"}}), encoding="utf-8")
    with Traffic() as traffic:
        assert command(running, wrong, seconds=BAD_SECONDS) == 1
    error = capsys.readouterr().err
    assert "FRAUD_API_BURST: Input should be greater than or equal to 1" in error
    assert f"Went back to {cluster.REGISTRY_ADDRESS}" in error
    assert names() == before
    assert every_pod_is_ready_with(running)
    assert traffic.answers
    assert set(traffic.answers) == {200}


def test_a_release_that_was_killed_can_run_again(
    running: str, command: Command, values: Path, expected: Path
) -> None:
    slow = image_from(running, f"CMD {json.dumps(['python', '-c', SLOW])}")
    script = f"""
from pathlib import Path
import cluster, release, release_record
with cluster.one_at_a_time():
    version = release.Version({slow!r}, Path({str(expected)!r}))
    record = release_record.Record(Path({str(release_record.FOLDER)!r}))
    values = [Path({str(values)!r})]
    release.replace_version(version, {KEYS!r}, record, {NAMESPACE!r}, {NODE_PORT}, values)
"""
    with Traffic() as traffic:
        killed = subprocess.Popen(
            [sys.executable, "-c", script],
            env={**os.environ, "PYTHONPATH": str(cluster.ROOT / "tools")},
            start_new_session=True,
        )
        try:
            limit = time.monotonic() + 60
            while not pods_of(slow):
                assert killed.poll() is None
                assert time.monotonic() < limit
                time.sleep(0.5)
        finally:
            kill_with_children(killed)
        assert release.history_of(NAMESPACE)[-1]["status"] == "pending-upgrade"
        assert command(slow) == 0
    assert every_pod_is_ready_with(slow)
    assert set(traffic.answers) == {200}


class Exposure:
    """Predictions one after the other, compared with the thresholds of the right version."""

    def __init__(self, decline: float) -> None:
        self.wrong: list[float] = []
        self.answers = 0
        self._decline = decline
        self._last_is_right = False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run)

    def _run(self) -> None:
        body = transaction(new_card())
        while not self._stop.wait(0.05):
            self._last_is_right = self._is_right(body)
            self.answers += 1
            if not self._last_is_right:
                self.wrong.append(time.monotonic())

    def _is_right(self, body: dict[str, Any]) -> bool:
        try:
            answer = httpx.post(
                SERVICE + PATH, json=body, headers={"X-API-Key": KEY}, timeout=30, trust_env=False
            )
        except httpx.TransportError:
            return False
        return bool(
            answer.status_code == 200 and answer.json()["thresholds"]["decline"] == self._decline
        )

    def __enter__(self) -> "Exposure":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        # Until the version that is back had the chance to answer.
        time.sleep(3)
        self._stop.set()
        self._thread.join()

    def require_ended(self, capsys: pytest.CaptureFixture[str], case: str) -> None:
        assert self.wrong, "The wrong version never had traffic, so nothing was measured"
        assert self._last_is_right
        seconds = self.wrong[-1] - self.wrong[0]
        with capsys.disabled():
            sys.stdout.write(
                f"\n{case}: {len(self.wrong)} of {self.answers} answers wrong, in {seconds:.1f} s\n"
            )


def test_a_wrong_store_address_goes_back(
    running: str,
    command: Command,
    expected: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    wrong = tmp_path / "wrong.yaml"
    wrong.write_text(json.dumps({"settings": {"STORE": "http://feast:1"}}), encoding="utf-8")
    with Exposure(read_expected(expected).policy.decline) as exposure:
        assert command(running, wrong) == 1
    error = capsys.readouterr().err
    assert "store_unavailable" in error
    assert f"@{running}\nIt gives its expected answers" in error
    assert every_pod_is_ready_with(running)
    exposure.require_ended(capsys, "Wrong store address")


def test_wrong_thresholds_go_back(
    running: str,
    command: Command,
    package: tuple[Path, str],
    expected: Path,
    records: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    other = change_thresholds(package, tmp_path)
    with Exposure(read_expected(expected).policy.decline) as exposure:
        assert command(other) == 1
    error = capsys.readouterr().err
    assert "the thresholds are not the expected ones" in error
    assert f"@{running}\nIt gives its expected answers" in error
    assert every_pod_is_ready_with(running)
    exposure.require_ended(capsys, "Wrong thresholds")
    record = last_record(records)
    assert (record["result"], record["tried"]["image"]) == ("went_back", other)
    assert [check["verdict"] for check in record["checks"]] == ["bad", "good"]
    require_every_pod_says(record, running, read_expected(expected).policy.decline)


def test_a_version_that_was_never_checked_is_not_one_to_go_back_to(
    running: str, command: Command, values: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # What a release leaves when it is killed after Helm and before the check.
    unchecked = image_from(running, "LABEL unchecked=yes")
    cluster.release(unchecked, KEYS, NAMESPACE, NODE_PORT, [values])
    assert command(break_package(running), seconds=BAD_SECONDS) == 1
    assert f"@{running}\nIt gives its expected answers" in capsys.readouterr().err
    assert every_pod_is_ready_with(running)


def kill_with_children(process: "subprocess.Popen[bytes]") -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)], check=False, capture_output=True
        )
    else:
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()
