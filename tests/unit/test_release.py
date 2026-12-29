"""What `tools/release.py` decides without a cluster. The rest is in `tests/cluster`."""

import json
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import check_job
import cluster
import release
from fraud_platform.training.tracking import OfficialRunError

pytestmark = pytest.mark.slow

KEY, OLD_KEY = "k" * 32, "o" * 32
KEYS, OLD_KEYS = json.dumps({"test": KEY}), json.dumps({"test": OLD_KEY})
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
    ("statuses", "checked", "revision", "asked"),
    [
        ([], [], None, None),
        (["superseded", "deployed"], [2], 2, None),
        # Released before there was a check, or by `cluster-deploy`.
        (["deployed"], [], 1, None),
        (["superseded", "deployed"], [], 2, None),
        (["deployed", "failed"], [], 1, None),
        (["superseded", "failed", "deployed"], [], 3, None),
        (["deployed", "pending-upgrade"], [], 1, ("rollback", "1")),
        (["deployed", "failed", "pending-rollback"], [], 1, ("rollback", "1")),
        (["superseded", "pending-upgrade"], [], 1, ("rollback", "1")),
        (["superseded", "failed", "deployed"], [1, 3], 3, None),
        # Going back makes a new revision, with the objects of the one that was checked.
        (["deployed", "pending-upgrade"], [1], 3, ("rollback", "1")),
        (["deployed", "failed", "pending-rollback"], [1], 4, ("rollback", "1")),
        # Killed between the two last writes of Helm. The service is up, so nothing is deleted.
        (["superseded", "pending-upgrade"], [1], 3, ("rollback", "1")),
        # Killed before the check, so nobody knows if the last one answers right.
        (["superseded", "deployed"], [1], 3, ("rollback", "1")),
        (["pending-install"], [], None, ("uninstall",)),
        (["failed"], [], None, ("uninstall",)),
        (["uninstalling"], [], None, ("uninstall",)),
    ],
)
def test_what_a_killed_release_left_is_ended(
    monkeypatch: pytest.MonkeyPatch,
    statuses: list[str],
    checked: list[int],
    revision: int | None,
    asked: tuple[str, ...] | None,
) -> None:
    calls: list[tuple[str, ...]] = []
    marked: list[str] = []
    now = list(statuses)

    def helm(*arguments: str) -> str:
        if arguments[0] == "history":
            if not now:
                raise cluster.ClusterError("helm failed: Error: release: not found")
            return json.dumps([{"revision": at, "status": one} for at, one in enumerate(now, 1)])
        if arguments[0] == "rollback":
            now.append("deployed")
            calls.append((arguments[0], arguments[2]))
        else:
            calls.append((arguments[0],))
        return ""

    def kubectl(*arguments: str) -> str:
        if "label" in arguments:
            marked.append(arguments[-2])
            return ""
        # Helm copies the label of a revision to the next ones.
        last = max(checked, default="")
        return "\n".join(
            f"{at} {at if at in checked else last}" for at in range(1, len(statuses) + 1)
        )

    monkeypatch.setattr(cluster, "helm", helm)
    monkeypatch.setattr(cluster, "kubectl", kubectl)
    assert release.recover("fraud", 5) == revision
    assert calls == ([asked] if asked else [])
    assert marked == ([f"checked={revision}"] if checked and asked else [])


def test_a_cluster_that_does_not_answer_is_not_an_empty_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def helm(*_: str) -> str:
        raise cluster.ClusterError("helm failed: Error: Kubernetes cluster unreachable")

    monkeypatch.setattr(cluster, "helm", helm)
    with pytest.raises(cluster.ClusterError, match="unreachable"):
        release.recover("fraud", 5)


class Cluster:
    """What a release sees of the cluster. Each report is the one of a check, in order."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *reports: tuple[str, str]) -> None:
        self.status, self.after, self.expected = "deployed", OLD, "the answers"
        self.not_ready: str | None = None
        self.old: int | None = 1
        self.undone: list[int | None] = []
        self.checks: list[tuple[str, str]] = []
        self.marked = 0
        self._reports = iter(reports)
        monkeypatch.setattr(check_job, "push_check", lambda: "sha256:check")
        monkeypatch.setattr(check_job, "addresses_of", lambda *_: (["new"], []))
        monkeypatch.setattr(check_job, "run_check", self._check)
        monkeypatch.setattr(release, "recover", lambda *_: self.old)
        monkeypatch.setattr(release, "manifest_of", lambda *given: OLD if given[1:] else self.after)
        monkeypatch.setattr(
            release, "history_of", lambda _: [{"revision": 3, "status": self.status}]
        )
        monkeypatch.setattr(release, "upgrade", lambda *_: self.not_ready)
        monkeypatch.setattr(release, "undo", lambda old, *_: self.undone.append(old))
        monkeypatch.setattr(release, "mark_checked", self._mark)
        monkeypatch.setattr(release, "expected_in", lambda _: self.expected)
        monkeypatch.setattr(release, "keys_in", lambda _: OLD_KEYS)
        monkeypatch.setattr(cluster, "save_keys", lambda *_: "1")
        monkeypatch.setattr(cluster, "wait_for_scaling", lambda *_: None)
        monkeypatch.setattr(cluster, "kubectl", lambda *_: "")

    def _mark(self, _: str) -> int:
        self.marked += 1
        return 3

    def _check(
        self, image: str, expected: Path, key: str, *_: object, **__: object
    ) -> dict[str, Any]:
        self.checks.append((expected.name, key))
        verdict, reason = next(self._reports)
        return {"verdict": verdict, "reason": reason}

    def release(self) -> None:
        release.replace_version(release.Version(NEW, Path("new.json")), KEYS)

    def error(self) -> str:
        with pytest.raises(cluster.ClusterError) as caught:
            self.release()
        return str(caught.value)


GOOD, BAD = ("good", "right"), ("bad", "the thresholds are not the expected ones")
STORE_DOWN = ("unknown", "status 503, store_unavailable")
WENT_BACK = f"Went back to localhost:5001/fraud-api@sha256:{'a' * 64}"


def test_a_version_that_answers_right_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    one = Cluster(monkeypatch, GOOD)
    one.release()
    assert (one.undone, one.marked) == ([], 1)
    assert one.checks == [("new.json", KEY)]


@pytest.mark.parametrize("report", [BAD, STORE_DOWN])
def test_a_version_that_answers_wrong_goes_back(
    monkeypatch: pytest.MonkeyPatch, report: tuple[str, str]
) -> None:
    one = Cluster(monkeypatch, report, GOOD)
    error = one.error()
    assert report[1] in error
    assert "It could get requests for at most" in error
    assert error.endswith(f"{WENT_BACK}\nIt gives its expected answers")
    assert (one.undone, one.marked) == ([1], 1)
    # The pods of the old version are new, so they have the new keys.
    assert one.checks == [("new.json", KEY), ("expected.json", KEY)]


def test_a_failed_release_says_which_version_is_back(monkeypatch: pytest.MonkeyPatch) -> None:
    one = Cluster(monkeypatch, GOOD)
    one.not_ready = "helm failed: timed out"
    assert one.error() == f"helm failed: timed out\n{WENT_BACK}\nIt gives its expected answers"


def test_a_version_that_is_never_ready_is_not_undone_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one = Cluster(monkeypatch, GOOD)
    one.not_ready = "helm failed: timed out"
    error = one.error()
    assert error.startswith("helm failed: timed out")
    assert WENT_BACK in error
    assert one.undone == []
    # The old pods never stopped, so they still have the old keys.
    assert one.checks == [("expected.json", OLD_KEY)]


def test_a_store_that_is_down_for_both_does_not_blame_the_new_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one = Cluster(monkeypatch, STORE_DOWN, STORE_DOWN)
    assert "It cannot answer either, so the new version may be good" in one.error()
    assert one.marked == 0


def test_an_old_version_without_expected_answers_is_not_called_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one = Cluster(monkeypatch, BAD)
    one.expected = ""
    assert one.error().endswith("so they were not checked")
    assert one.marked == 0


def test_a_first_release_that_answers_wrong_is_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    one = Cluster(monkeypatch, BAD)
    one.old = None
    assert "there is nothing to go back to" in one.error()
    assert one.undone == [None]


@pytest.mark.parametrize("not_ready", [None, "helm failed: timed out"])
@pytest.mark.parametrize(
    ("status", "after", "second"),
    [("failed", OLD, GOOD), ("deployed", f"{OLD}\nother: 1", GOOD), ("deployed", OLD, BAD)],
)
def test_a_rollback_that_failed_is_never_called_one(
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    after: str,
    second: tuple[str, str],
    not_ready: str | None,
) -> None:
    # The new version is not asked when it is never ready.
    one = Cluster(monkeypatch, *([second] if not_ready else [BAD, second]))
    one.status, one.after, one.not_ready = status, after, not_ready
    error = one.error()
    assert (not_ready or BAD[1]) in error
    assert "The way back failed too" in error
    assert "Went back" not in error
    assert one.marked == 0


def test_a_check_that_cannot_run_goes_back(monkeypatch: pytest.MonkeyPatch) -> None:
    one = Cluster(monkeypatch, GOOD)

    def fail(*_: object) -> None:
        raise cluster.ClusterError("Only 1 of 2 pods are ready")

    monkeypatch.setattr(cluster, "wait_for_scaling", fail)
    assert one.error().startswith("Only 1 of 2 pods are ready")
    assert one.undone == [1]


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
    monkeypatch.setattr(release, "packed_champion", lambda _: pytest.fail("It was built"))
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


def image_of_champion(commit: str) -> str:
    with release.packed_champion(commit) as version:
        assert version.expected.name == "package.expected.json"
        return version.image


def test_an_image_is_built_once_for_each_commit_and_champion(
    monkeypatch: pytest.MonkeyPatch, tags: dict[str, str]
) -> None:
    choose_champion(monkeypatch, 1)
    assert [image_of_champion(COMMIT) for _ in range(2)] == ["sha256:0", "sha256:0"]
    assert image_of_champion("e" * 40) == "sha256:1"
    # The same model with another description, such as other thresholds.
    choose_champion(monkeypatch, 2)
    assert image_of_champion(COMMIT) == "sha256:2"
    assert all(len(tag) <= 128 for tag in tags)


def test_an_image_is_not_kept_if_the_code_changed_during_its_build(
    monkeypatch: pytest.MonkeyPatch, tags: dict[str, str]
) -> None:
    def refuse(*_: object) -> None:
        raise OfficialRunError("uncommitted changes")

    choose_champion(monkeypatch, 1)
    monkeypatch.setattr(release, "require_reviewed_code", refuse)
    with pytest.raises(OfficialRunError):
        image_of_champion(COMMIT)
    assert tags == {}


LOST = f"unable to retrieve container logs for containerd://{'0' * 59}19b40"


class BrokenPod:
    """A pod whose container ends and starts again. Each log is what kubectl gives, or its error."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.restarts = 1
        self.state = "running"
        self.previous: str | cluster.ClusterError = "do not match the digest"
        self.now: str | cluster.ClusterError = ""
        monkeypatch.setattr(cluster, "kubectl", self._kubectl)
        monkeypatch.setattr("time.sleep", lambda _: None)

    def _kubectl(self, *arguments: str) -> str:
        if "logs" in arguments:
            log = self.previous if "--previous" in arguments else self.now
            if isinstance(log, cluster.ClusterError):
                raise log
            return log
        container = {"restartCount": self.restarts, "state": {self.state: {}}}
        metadata = {"name": "one", "namespace": "fraud"}
        return json.dumps(
            {"items": [{"metadata": metadata, "status": {"containerStatuses": [container]}}]}
        )

    def problems(self, known: dict[str, cluster.Problem]) -> str:
        cluster.add_problems(known, "fraud")
        return known["one"].text


@pytest.mark.parametrize("lost", [LOST, "", cluster.ClusterError(f"docker failed: {LOST}")])
def test_the_reason_of_a_broken_pod_is_not_lost_when_it_starts_again(
    monkeypatch: pytest.MonkeyPatch, lost: str | cluster.ClusterError
) -> None:
    pod, known = BrokenPod(monkeypatch), dict[str, cluster.Problem]()
    assert pod.problems(known) == "do not match the digest"
    # Kubernetes deletes the container that ended, and the new one did not say anything yet.
    pod.previous = lost
    for pod.now in ("", "Starting", LOST, cluster.ClusterError("is waiting to start")):
        assert pod.problems(known) == "do not match the digest"
    pod.previous = "another reason"
    assert pod.problems(known) == "another reason"


def test_a_pod_that_never_ended_says_what_it_can(monkeypatch: pytest.MonkeyPatch) -> None:
    pod, known = BrokenPod(monkeypatch), dict[str, cluster.Problem]()
    pod.restarts, pod.now = 0, cluster.ClusterError("trying and failing to pull image")
    assert pod.problems(known) == "trying and failing to pull image"
    pod.now = "Starting"
    assert pod.problems(known) == "Starting"
    # It ended, and Kubernetes did not start it again yet.
    pod.state, pod.now = "terminated", "do not match the digest"
    assert pod.problems(known) == "do not match the digest"
    pod.state, pod.now = "running", "Starting"
    assert pod.problems(known) == "do not match the digest"


def test_a_log_that_is_lost_for_a_moment_is_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    pod = BrokenPod(monkeypatch)
    pod.previous = LOST

    def come_back(_: float) -> None:
        pod.previous = "do not match the digest"

    monkeypatch.setattr("time.sleep", come_back)
    assert cluster.problems_of("fraud") == "one:\ndo not match the digest"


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
    assert cluster.last_log(pod).text == log
