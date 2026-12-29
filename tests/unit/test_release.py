"""What `tools/release.py` decides without a cluster. The rest is in `tests/cluster`."""

import json
import socket
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import check_job
import cluster
import release
import release_record
from fraud_platform.training.tracking import OfficialRunError
from release_record import Record, ServedVersion, ServingPod, Step

pytestmark = pytest.mark.slow

KEY, OLD_KEY = "k" * 32, "o" * 32
KEYS, OLD_KEYS = json.dumps({"test": KEY}), json.dumps({"test": OLD_KEY})
COMMIT = "c" * 40
OLD = f"image: localhost:5001/fraud-api@sha256:{'a' * 64}"
NEW = f"sha256:{'b' * 64}"


@pytest.fixture(autouse=True)
def records(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    folder = tmp_path / "records"
    monkeypatch.setattr(release_record, "FOLDER", folder)
    return folder


def read_record(folder: Path) -> dict[str, Any]:
    [path] = folder.iterdir()
    content: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return content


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
        self.old_keys, self.removed = OLD_KEYS, True
        self.record = Record(release_record.FOLDER)
        self.asked: list[str] = []
        self._reports = iter(reports)
        monkeypatch.setattr(
            release_record, "version_of", lambda image, _, number: ServedVersion(image, number)
        )
        monkeypatch.setattr(release_record, "serving_pods", self._pods)
        monkeypatch.setattr(check_job, "push_check", lambda: "sha256:check")
        monkeypatch.setattr(check_job, "addresses_of", lambda *_: (["new"], []))
        monkeypatch.setattr(check_job, "run_check", self._check)
        monkeypatch.setattr(release, "recover", lambda *_: self.old)
        monkeypatch.setattr(release, "manifest_of", lambda *given: OLD if given[1:] else self.after)
        monkeypatch.setattr(release, "history_of", self._history)
        monkeypatch.setattr(release, "upgrade", lambda *_: self.not_ready)
        monkeypatch.setattr(release, "undo", lambda old, *_: self.undone.append(old))
        monkeypatch.setattr(release, "mark_checked", self._mark)
        monkeypatch.setattr(release, "expected_in", lambda _: self.expected)
        monkeypatch.setattr(release, "keys_in", lambda _: self.old_keys)
        monkeypatch.setattr(cluster, "save_keys", lambda *_: "1")
        monkeypatch.setattr(cluster, "wait_for_scaling", lambda *_: None)
        monkeypatch.setattr(cluster, "kubectl", lambda *_: "")

    def _pods(self, _: str, keys: list[str]) -> list[ServingPod]:
        self.asked = list(keys)
        return [ServingPod("one", ServedVersion("what the pod says"))]

    def _history(self, _: str) -> list[dict[str, Any]]:
        if self.old is None and self.removed:
            return []
        return [{"revision": 3, "status": self.status}]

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
        release.replace_version(release.Version(NEW, Path("new.json"), 7), KEYS, self.record)

    def error(self) -> str:
        with pytest.raises(cluster.ClusterError) as caught:
            self.release()
        return str(caught.value)


def steps(record: Record) -> list[str]:
    return [event["step"] for event in record.events]


GOOD, BAD = ("good", "right"), ("bad", "the thresholds are not the expected ones")
STORE_DOWN = ("unknown", "status 503, store_unavailable")
WENT_BACK = f"Went back to localhost:5001/fraud-api@sha256:{'a' * 64}"


def test_a_version_that_answers_right_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    one = Cluster(monkeypatch, GOOD)
    one.release()
    assert (one.undone, one.marked) == ([], 1)
    assert one.checks == [("new.json", KEY)]
    record = one.record
    assert (record.result, record.tried) == ("released", ServedVersion(NEW, 7))
    assert steps(record) == [
        *("packed", "check_built", "recovering", "upgrading", "ready", "answers_right")
    ]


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
    assert one.record.result == "went_back"
    assert steps(one.record)[-4:] == ["ready", "answers_wrong", "going_back", "back"]
    assert [(check["image"], check["verdict"]) for check in one.record.checks] == [
        (NEW, report[0]),
        (f"sha256:{'a' * 64}", "good"),
    ]
    assert one.record.pods == [ServingPod("one", ServedVersion("what the pod says"))]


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
    assert one.record.result == "went_back"
    assert steps(one.record)[-3:] == ["upgrading", "not_ready", "back"]
    assert one.asked == [KEY, OLD_KEY]
    assert one.record.secrets == {OLD_KEY}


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
    assert one.record.result == "removed"


@pytest.mark.parametrize("not_ready", [None, "helm failed: timed out"])
def test_a_first_release_that_is_still_there_is_not_called_removed(
    monkeypatch: pytest.MonkeyPatch, not_ready: str | None
) -> None:
    one = Cluster(monkeypatch, BAD)
    one.old, one.removed, one.not_ready = None, False, not_ready
    error = one.error()
    assert "The way back failed too" in error
    assert "It was removed" not in error
    one.record.end(error)
    assert one.record.result == "failed"


@pytest.mark.parametrize("old_keys", ["not json", "{}", '["x"]', '{"test": 1}', '{"test": ""}'])
def test_broken_keys_of_the_old_version_do_not_stop_a_good_one(
    monkeypatch: pytest.MonkeyPatch, old_keys: str
) -> None:
    one = Cluster(monkeypatch, GOOD)
    one.old_keys = old_keys
    one.release()
    assert (one.record.result, one.record.secrets) == ("released", set())
    assert one.asked == [KEY]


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
    one.record.end(error)
    assert one.record.result == "failed"
    assert "back" not in steps(one.record)


@pytest.mark.parametrize(
    "problem", [cluster.ClusterError("docker failed"), OSError("no memory"), ValueError("no JSON")]
)
def test_pods_that_cannot_be_asked_do_not_change_how_it_ended(
    monkeypatch: pytest.MonkeyPatch, problem: Exception
) -> None:
    def fail(*_: object) -> None:
        raise problem

    good = Cluster(monkeypatch, GOOD)
    monkeypatch.setattr(release_record, "serving_pods", fail)
    good.release()
    assert (good.record.result, good.record.pods) == ("released", None)
    bad = Cluster(monkeypatch, BAD, GOOD)
    monkeypatch.setattr(release_record, "serving_pods", fail)
    assert WENT_BACK in bad.error()
    assert (bad.record.result, bad.record.pods) == ("went_back", None)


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
    records: Path,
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
    record = read_record(records)
    assert (record["result"], record["commit"]) == ("refused", None)
    assert problem in record["reason"]


@pytest.fixture
def ready_to_release(monkeypatch: pytest.MonkeyPatch, port: int) -> None:
    monkeypatch.setattr(sys, "argv", ["release.py"])
    monkeypatch.setenv("FRAUD_API_KEYS", KEYS)
    monkeypatch.setattr(cluster, "require_tools", lambda: None)
    monkeypatch.setattr(cluster, "run", lambda *_: COMMIT)
    monkeypatch.setattr(cluster, "write_kubeconfig", lambda: None)
    monkeypatch.setattr(release, "require_reviewed_code", lambda *_: None)
    version = release.Version(NEW, Path("new.json"))
    monkeypatch.setattr(release, "packed_champion", lambda _: nullcontext(version))


def test_the_record_says_how_the_command_ended(
    monkeypatch: pytest.MonkeyPatch, ready_to_release: None, records: Path
) -> None:
    def replace(_: object, keys: str, record: Record) -> None:
        assert (keys, record.secrets) == (KEYS, {KEY})
        # A release that is killed here leaves this.
        assert read_record(records)["result"] == "unfinished"
        record.add_event(Step.RECOVERING)
        raise cluster.ClusterError(f"a log with {KEY}")

    monkeypatch.setattr(release, "replace_version", replace)
    assert release.main() == 1
    record = read_record(records)
    assert (record["result"], record["commit"]) == ("failed", COMMIT)
    assert record["reason"] == "a log with [key]"


def test_a_mistake_of_the_code_is_in_the_record_without_its_text(
    monkeypatch: pytest.MonkeyPatch, ready_to_release: None, records: Path
) -> None:
    def replace(*_: object) -> None:
        raise ValueError("SECRET")

    monkeypatch.setattr(release, "replace_version", replace)
    with pytest.raises(ValueError, match="SECRET"):
        release.main()
    assert (read_record(records)["result"], read_record(records)["reason"]) == (
        "refused",
        "ValueError",
    )


def test_a_release_that_is_interrupted_says_so(
    monkeypatch: pytest.MonkeyPatch, ready_to_release: None, records: Path
) -> None:
    def replace(_: object, __: object, record: Record) -> None:
        record.add_event(Step.RECOVERING)
        raise KeyboardInterrupt

    monkeypatch.setattr(release, "replace_version", replace)
    with pytest.raises(KeyboardInterrupt):
        release.main()
    record = read_record(records)
    assert (record["result"], record["reason"]) == ("failed", "KeyboardInterrupt")


def test_nothing_is_released_without_a_place_for_the_record(
    monkeypatch: pytest.MonkeyPatch,
    ready_to_release: None,
    records: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    records.write_text("a file in the place of the folder", encoding="utf-8")
    monkeypatch.setattr(release, "replace_version", lambda *_: pytest.fail("It was released"))
    assert release.main() == 1
    assert "nothing was released" in capsys.readouterr().err


def test_a_record_that_is_lost_does_not_change_how_it_ended(
    monkeypatch: pytest.MonkeyPatch,
    ready_to_release: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def replace(_: object, __: object, record: Record) -> None:
        def full() -> None:
            raise OSError("No space left on device")

        monkeypatch.setattr(record, "save", full)
        record.add_event(Step.UPGRADING)

    monkeypatch.setattr(release, "replace_version", replace)
    assert release.main() == 0
    captured = capsys.readouterr()
    assert NEW in captured.out
    assert "The record could not be written: No space left on device" in captured.err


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
