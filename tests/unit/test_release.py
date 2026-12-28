"""What `tools/release.py` decides without a cluster. The rest is in `tests/cluster`."""

import json
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import cluster
import release
from fraud_platform.training.tracking import OfficialRunError

pytestmark = pytest.mark.slow

KEYS = json.dumps({"test": "k" * 32})
COMMIT = "c" * 40
OLD = f"image: localhost:5001/fraud-api@sha256:{'a' * 64}"
NEW = f"sha256:{'b' * 64}"


@pytest.fixture
def port(monkeypatch: pytest.MonkeyPatch) -> int:
    """Not the real one, which a release of this machine could have."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        number: int = free.getsockname()[1]
    monkeypatch.setattr(cluster, "LOCK_PORT", number)
    return number


def require_busy() -> None:
    with (
        pytest.raises(cluster.ClusterError, match="Another release is running"),
        cluster.one_at_a_time(),
    ):
        pytest.fail("There were two at the same time")


def test_there_is_only_one_release_at_a_time(port: int) -> None:
    with cluster.one_at_a_time():
        require_busy()
    with cluster.one_at_a_time():
        pass


def test_the_helm_of_a_killed_release_still_holds_the_lock(port: int) -> None:
    waits = [sys.executable, "-c", "import sys; sys.stdin.read()"]
    with cluster.one_at_a_time():
        helm = subprocess.Popen(waits, stdin=subprocess.PIPE, close_fds=False)
    try:
        require_busy()
    finally:
        helm.communicate()
    with cluster.one_at_a_time():
        pass


@pytest.mark.parametrize(
    ("statuses", "revision", "asked"),
    [
        ([], None, None),
        (["deployed"], 1, None),
        (["superseded", "deployed"], 2, None),
        (["deployed", "failed"], 1, None),
        (["superseded", "failed", "deployed"], 3, None),
        (["deployed", "pending-upgrade"], 1, ("rollback", "1")),
        (["deployed", "failed", "pending-rollback"], 1, ("rollback", "1")),
        # Killed between the two last writes of Helm. The service is up, so nothing is deleted.
        (["superseded", "pending-upgrade"], 1, ("rollback", "1")),
        (["pending-install"], None, ("uninstall",)),
        (["failed"], None, ("uninstall",)),
        (["uninstalling"], None, ("uninstall",)),
    ],
)
def test_what_a_killed_release_left_is_ended(
    monkeypatch: pytest.MonkeyPatch,
    statuses: list[str],
    revision: int | None,
    asked: tuple[str, ...] | None,
) -> None:
    calls: list[tuple[str, ...]] = []

    def helm(*arguments: str) -> str:
        if arguments[0] != "history":
            calls.append(tuple(one for one in arguments[:3] if one[0] not in "-f"))
            return ""
        if not statuses:
            raise cluster.ClusterError("helm failed: Error: release: not found")
        return json.dumps([{"revision": at, "status": one} for at, one in enumerate(statuses, 1)])

    monkeypatch.setattr(cluster, "helm", helm)
    assert release.recover("fraud", 5) == revision
    assert calls == ([asked] if asked else [])


def test_a_cluster_that_does_not_answer_is_not_an_empty_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def helm(*_: str) -> str:
        raise cluster.ClusterError("helm failed: Error: Kubernetes cluster unreachable")

    monkeypatch.setattr(cluster, "helm", helm)
    with pytest.raises(cluster.ClusterError, match="unreachable"):
        release.recover("fraud", 5)


def fail_and_go_back(monkeypatch: pytest.MonkeyPatch, status: str, after: str) -> str:
    """The error of a release whose new pods never got ready."""
    manifests = iter([OLD, after])
    monkeypatch.setattr(release, "recover", lambda *_: 1)
    monkeypatch.setattr(release, "manifest_of", lambda _: next(manifests))
    monkeypatch.setattr(release, "history_of", lambda _: [{"revision": 3, "status": status}])
    monkeypatch.setattr(release, "upgrade", lambda *_: "helm failed: timed out")
    monkeypatch.setattr(cluster, "save_keys", lambda *_: "1")
    monkeypatch.setattr(cluster, "kubectl", lambda *_: "")
    with pytest.raises(cluster.ClusterError, match="helm failed: timed out") as caught:
        release.replace_version(NEW, KEYS)
    return str(caught.value)


def test_a_failed_release_says_which_version_is_back(monkeypatch: pytest.MonkeyPatch) -> None:
    error = fail_and_go_back(monkeypatch, "deployed", OLD)
    assert error.endswith(f"Went back to localhost:5001/fraud-api@sha256:{'a' * 64}")


@pytest.mark.parametrize(("status", "after"), [("failed", OLD), ("deployed", f"{OLD}\nother: 1")])
def test_a_rollback_that_failed_is_never_called_one(
    monkeypatch: pytest.MonkeyPatch, status: str, after: str
) -> None:
    error = fail_and_go_back(monkeypatch, status, after)
    assert "The way back failed too" in error
    assert "Went back" not in error


@pytest.mark.parametrize(
    ("keys", "problem"),
    [
        (None, "Set FRAUD_API_KEYS first"),
        ("not json", "FRAUD_API_KEYS: Invalid JSON"),
        (json.dumps({"test": "short"}), "at least 32"),
    ],
)
def test_bad_keys_stop_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    keys: str | None,
    problem: str,
) -> None:
    monkeypatch.setattr(sys, "argv", ["release.py"])
    monkeypatch.setattr(cluster, "require_tools", lambda: None)
    monkeypatch.setattr(release, "replace_version", lambda *_: pytest.fail("It was released"))
    monkeypatch.delenv("FRAUD_API_KEYS", raising=False)
    if keys is not None:
        monkeypatch.setenv("FRAUD_API_KEYS", keys)
    assert release.main() == 1
    error = capsys.readouterr().err
    assert problem in error
    assert "short" not in error.replace("too short", "")


def test_code_that_is_not_on_main_is_not_released(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], port: int
) -> None:
    def refuse(root: Path, commit: str) -> None:
        assert (root, commit) == (cluster.ROOT, COMMIT)
        raise OfficialRunError("HEAD is not on main")

    monkeypatch.setattr(sys, "argv", ["release.py"])
    monkeypatch.setenv("FRAUD_API_KEYS", KEYS)
    monkeypatch.setattr(cluster, "require_tools", lambda: None)
    monkeypatch.setattr(cluster, "run", lambda *_: COMMIT)
    monkeypatch.setattr(release, "require_reviewed_code", refuse)
    monkeypatch.setattr(release, "image_of_champion", lambda _: pytest.fail("It was built"))
    assert release.main() == 1
    assert "HEAD is not on main" in capsys.readouterr().err


@pytest.fixture
def tags(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """The registry. The description of the package comes from the number of the champion."""
    found: dict[str, str] = {}

    def write(number: int, digest: str, target: Path) -> None:
        target.mkdir()
        (target / "package.json").write_text(f"{number} {digest}", encoding="utf-8")

    def push(package: Path, digest: str) -> str:
        assert (package / "package.json").read_text(encoding="utf-8").endswith(digest)
        return f"sha256:{len(found)}"

    monkeypatch.setattr(release, "write_package", write)
    monkeypatch.setattr(release, "require_reviewed_code", lambda *_: None)
    monkeypatch.setattr(cluster, "digest_in_registry", found.get)
    monkeypatch.setattr(cluster, "push_package", push)
    monkeypatch.setattr(cluster, "add_tag", lambda digest, tag: found.update({tag: digest}))
    return found


def choose_champion(monkeypatch: pytest.MonkeyPatch, number: int) -> None:
    champion: Any = SimpleNamespace(version=SimpleNamespace(number=number, digest="d" * 64))
    monkeypatch.setattr(release, "current_champion", lambda: champion)


def test_an_image_is_built_once_for_each_commit_and_champion(
    monkeypatch: pytest.MonkeyPatch, tags: dict[str, str]
) -> None:
    choose_champion(monkeypatch, 1)
    assert [release.image_of_champion(COMMIT) for _ in range(2)] == ["sha256:0", "sha256:0"]
    assert release.image_of_champion("e" * 40) == "sha256:1"
    # The same model with another description, such as other thresholds.
    choose_champion(monkeypatch, 2)
    assert release.image_of_champion(COMMIT) == "sha256:2"
    assert all(len(tag) <= 128 for tag in tags)


def test_an_image_is_not_kept_if_the_code_changed_during_its_build(
    monkeypatch: pytest.MonkeyPatch, tags: dict[str, str]
) -> None:
    def refuse(*_: object) -> None:
        raise OfficialRunError("uncommitted changes")

    choose_champion(monkeypatch, 1)
    monkeypatch.setattr(release, "require_reviewed_code", refuse)
    with pytest.raises(OfficialRunError):
        release.image_of_champion(COMMIT)
    assert tags == {}


@pytest.mark.parametrize(("restarts", "log"), [(0, "now"), (2, "before")])
def test_the_log_is_the_one_of_the_container_that_failed(
    monkeypatch: pytest.MonkeyPatch, restarts: int, log: str
) -> None:
    pod = {
        "metadata": {"name": "one", "namespace": "fraud"},
        "status": {"containerStatuses": [{"restartCount": restarts}]},
    }
    monkeypatch.setattr(
        cluster, "kubectl", lambda *given: "before" if "--previous" in given else "now"
    )
    assert cluster.last_log(pod) == log
