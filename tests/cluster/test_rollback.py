"""`tools/release.py` in the cluster, with a small model in the place of the champion."""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_cluster
from test_cluster import KEYS, NAMESPACE, NODE_PORT, SLOW, Traffic, objects, pods, pods_of

import cluster
import release

pytestmark = pytest.mark.cluster

# A bad version always takes all of it. A good one gets the time of the command.
BAD_SECONDS = 45
Command = Callable[..., int]
package = test_cluster.package
values = test_cluster.values


def image_from(digest: str, *lines: str) -> str:
    base = f"FROM {cluster.REGISTRY_ADDRESS}/{cluster.REPOSITORY}@{digest}"
    return cluster.push("-", text="\n".join([base, *lines]) + "\n")


def break_package(digest: str) -> str:
    # The build of the real image would refuse it.
    change = "RUN printf x >> /package/model/model.skops"
    return image_from(digest, "USER 0", change, "USER 65534:65534")


def names() -> set[str]:
    return {pod["metadata"]["name"] for pod in pods()}


def every_pod_is_ready_with(digest: str) -> bool:
    # With the ones that are stopping, which here have to be gone.
    found = objects("pods", "--selector", f"app={cluster.RELEASE}")
    good = [pod for pod in pods_of(digest) if cluster.is_ready(pod)]
    return len(good) >= 2 and len(good) == len(
        [pod for pod in found if "deletionTimestamp" not in pod["metadata"]]
    )


@pytest.fixture
def command(monkeypatch: pytest.MonkeyPatch, values: Path) -> Command:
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
        )
        with monkeypatch.context() as patch:
            patch.setattr(release, "replace_version", there)
            if image is not None:
                patch.setattr(release, "image_of_champion", lambda _: image)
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
    namespace: None, built: str, command: Command, capsys: pytest.CaptureFixture[str]
) -> None:
    assert command(break_package(built), seconds=BAD_SECONDS) == 1
    error = capsys.readouterr().err
    assert "This was the first release, so there is nothing to go back to" in error
    assert "do not match the digest" in error
    assert objects("deployments") == []
    assert release.history_of(NAMESPACE) == []


def test_the_same_commit_and_model_change_nothing(
    running: str,
    command: Command,
    package: tuple[Path, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    champion = SimpleNamespace(version=SimpleNamespace(number=7, digest=package[1]))
    monkeypatch.setattr(release, "current_champion", lambda: champion)
    monkeypatch.setattr(
        release, "write_package", lambda *given: shutil.copytree(package[0], given[2])
    )
    # Another commit in each run of the tests, because the image of an old one is used again.
    commit = uuid.uuid4().hex + "0" * 8
    of_champion = release.image_of_champion
    monkeypatch.setattr(release, "image_of_champion", lambda _: of_champion(commit))
    with Traffic() as traffic:
        assert command() == 0
        first, digest = names(), capsys.readouterr().out.strip().rpartition("@")[2]
        assert digest != running
        assert every_pod_is_ready_with(digest)
        assert command() == 0
    assert capsys.readouterr().out.strip().rpartition("@")[2] == digest
    assert names() == first
    assert set(traffic.answers) == {200}


def test_a_broken_package_goes_back(
    running: str, command: Command, capsys: pytest.CaptureFixture[str]
) -> None:
    before, broken = names(), break_package(running)
    with Traffic() as traffic:
        assert command(broken, seconds=BAD_SECONDS) == 1
    error = capsys.readouterr().err
    assert "do not match the digest" in error
    assert error.strip().endswith(f"@{running}")
    # The same pods, and not only the same version.
    assert names() == before
    assert every_pod_is_ready_with(running)
    assert traffic.answers
    assert set(traffic.answers) == {200}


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
    running: str, command: Command, values: Path
) -> None:
    slow = image_from(running, f"CMD {json.dumps(['python', '-c', SLOW])}")
    script = f"""
from pathlib import Path
import cluster, release
with cluster.one_at_a_time():
    release.replace_version({slow!r}, {KEYS!r}, {NAMESPACE!r}, {NODE_PORT}, [Path({str(values)!r})])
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


def kill_with_children(process: "subprocess.Popen[bytes]") -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)], check=False, capture_output=True
        )
    else:
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()
