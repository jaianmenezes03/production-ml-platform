"""What `tools/exercise_service.py` decides. The real incidents are in `tests/cluster`."""

import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import check_job
import cluster
import exercise
import exercise_service
from exercise import Command, ExerciseError, Moment, Record, Runbook, Stack
from exercise_service import EXERCISES, Package, Service, ServiceExercise
from fraud_platform.registry.policy import DecisionPolicy

OWN = f"fraud-exercise-{'a' * 32}"
NODE = "fraud-platform-control-plane"
PODS = ("docker", "exec", NODE, "kubectl", "--namespace", "fraud", "get", "pods")
HISTORY = (
    *("helm", "--kubeconfig", "artifacts/cluster/kubeconfig"),
    *("--namespace", "fraud", "history", "fraud-api"),
)
PACKAGE = Package(Path("small"), "d" * 64, Path("small.expected.json"))
RUNBOOK = Runbook((("confirm",),), (("steps",),), (("ended",),))


def runbook_with(folder: Path, command: str) -> Runbook:
    path = folder / "one.md"
    sections = [f"## {title}\n\n- `{command}` shows it\n" for title in exercise.SECTIONS]
    path.write_text("\n".join(sections), encoding="utf-8")
    return exercise.read_runbook(path)


@pytest.mark.parametrize("command", [PODS, HISTORY])
def test_a_command_of_the_cluster_only_changes_its_namespace(
    tmp_path: Path, command: Command
) -> None:
    assert runbook_with(tmp_path, " ".join(command)).steps == (command,)
    moved = exercise.in_namespace(command, OWN)
    assert "fraud" not in moved
    assert [OWN if part == "fraud" else part for part in command] == list(moved)
    with pytest.raises(ExerciseError, match="was not made by an exercise"):
        exercise.in_namespace(command, "fraud")


@pytest.mark.parametrize(
    "command",
    [
        "kubectl get pods",
        " ".join(PODS[:6]),
        " ".join(PODS).replace("--namespace fraud ", ""),
        " ".join(PODS).replace("fraud get", "fraud-load get"),
        " ".join(PODS).replace(NODE, "another-node"),
        " ".join(PODS).replace("get pods", "delete namespace fraud"),
        " ".join(PODS).replace("get pods", "--context other get pods"),
        " ".join(HISTORY).replace("history", "uninstall"),
        " ".join(HISTORY).replace("--kubeconfig artifacts/cluster/kubeconfig ", ""),
        *(
            f"{' '.join(PODS)} {option}"
            for option in ("-n fraud", "-wn fraud", "-A", "--namespace=fraud", "--all-namespaces")
        ),
        *(f"{' '.join(PODS)} {option}" for option in ("--server=x", "--context x", "--cluster x")),
        *(f"{' '.join(HISTORY)} {option}" for option in ("--kube-context x", "--kubeconfig x")),
    ],
)
def test_a_command_that_could_reach_another_place_is_refused(tmp_path: Path, command: str) -> None:
    with pytest.raises(ExerciseError, match="is not 'docker compose"):
        runbook_with(tmp_path, command)
    with pytest.raises(ExerciseError, match="is not a command of the cluster"):
        exercise.in_namespace(tuple(command.split()), OWN)


class Commands:
    """Keeps what would run, and answers what the test chose."""

    def __init__(self, answers: Callable[[Command], str] = lambda _: "") -> None:
        self.calls: list[Command] = []
        self.answers = answers

    def __call__(self, *command: str, **_: object) -> str:
        self.calls.append(command)
        return self.answers(command)


def test_the_stack_alone_does_not_follow_a_command_of_the_cluster(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cluster, "run", commands := Commands())
    with pytest.raises(ExerciseError, match="needs the cluster"):
        Stack(OWN).follow((("docker", "compose", "ps"), PODS))
    assert commands.calls == []


@pytest.mark.parametrize("is_there", [True, False])
def test_the_node_leaves_the_network_before_it_is_deleted(
    monkeypatch: pytest.MonkeyPatch, is_there: bool
) -> None:
    commands = Commands(lambda command: "0123" if command[1] == "ps" and is_there else "")
    monkeypatch.setattr(cluster, "run", commands)
    Stack(OWN).remove()
    leave = ("docker", "network", "disconnect", "--force", f"{OWN}_default", NODE)
    assert [call for call in commands.calls if call[1] == "network"] == [leave] * is_there
    assert "down" in commands.calls[-1]


def service(*values: Path) -> Service:
    return Service(Stack(OWN), OWN, PACKAGE, "k" * 32, values)


def test_a_runbook_with_both_kinds_runs_in_the_place_of_the_exercise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cluster, "run", commands := Commands(lambda command: command[-1]))
    assert service().follow((("docker", "compose", "ps"), PODS)) == "ps\npods"
    compose, kubectl = commands.calls
    assert compose[:4] == ("docker", "compose", "--project-name", OWN)
    assert kubectl == exercise.in_namespace(PODS, OWN)


def test_the_pods_read_from_the_private_store(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    @contextmanager
    def place(value: object) -> Iterator[object]:
        yield value

    seen: list[dict[str, Any]] = []

    def release(
        image: str, keys: str, namespace: str, port: int, values: Sequence[Path], *_: object
    ) -> None:
        assert (image, namespace, port) == ("sha256:good", OWN, 30081)
        assert len(json.loads(keys)["exercise"]) == 64
        seen.extend(json.loads(path.read_text(encoding="utf-8")) for path in values)

    connected: list[tuple[str, str]] = []
    monkeypatch.setattr(exercise, "private_stack", lambda: place(Stack(OWN)))
    monkeypatch.setattr(exercise, "own_namespace", lambda: place(OWN))
    monkeypatch.setattr(cluster, "one_at_a_time", lambda: place(None))
    monkeypatch.setattr(cluster, "connect", lambda *pair: connected.append(pair))
    monkeypatch.setattr(cluster, "release", release)
    mine = tmp_path / "mine.yaml"
    mine.write_text(json.dumps({"settings": {"STORE": "http://feast:6566"}}), encoding="utf-8")
    with exercise_service.private_service(PACKAGE, "sha256:good", [mine]):
        pass
    assert connected == [(NODE, f"{OWN}_default")]
    # Helm uses the last one.
    assert seen[-1]["settings"] == {
        "STORE": f"http://{OWN}-feast-1:6566",
        # The default limit of a caller would refuse part of the load.
        "REQUESTS_PER_SECOND": "100000",
        "BURST": "100000",
    }
    assert seen[0]["settings"]["STORE"] == "http://feast:6566"


class Node:
    """A pod whose container starts again some reads after it was killed, or never."""

    def __init__(self, reads: int | None) -> None:
        self.reads = reads
        self.killed: list[str] = []

    def run(self, *command: str, **_: object) -> str:
        if "crictl" in command:
            assert command[-1] == "abc"
            return "4321"
        assert command[-3:-1] == ("kill", "-KILL")
        self.killed.append(command[-1])
        return ""

    def kubectl(self, *command: str) -> str:
        assert command[:2] == ("--namespace", OWN)
        if self.killed and self.reads:
            self.reads -= 1
        status = {
            "conditions": [{"type": "Ready", "status": "True"}],
            "containerStatuses": [
                {
                    "containerID": "containerd://abc",
                    # It had already started again once, for another reason.
                    "restartCount": 2 if self.killed and self.reads == 0 else 1,
                }
            ],
        }
        pod = {"metadata": {"name": "one"}, "status": status}
        return json.dumps({"items": [pod]} if "pods" in command else pod)


def killing(monkeypatch: pytest.MonkeyPatch, node: Node) -> Callable[[], str]:
    monkeypatch.setattr(cluster, "run", node.run)
    monkeypatch.setattr(cluster, "kubectl", node.kubectl)
    fail = exercise_service.kill_a_pod(service())
    assert node.killed == []
    return fail


def test_the_kill_ends_when_kubernetes_starts_the_pod_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    node = Node(reads=2)
    assert killing(monkeypatch, node)() == "Exit Code: 137"
    assert (node.killed, node.reads) == (["4321"], 0)


def test_a_pod_that_never_starts_again_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(exercise_service, "RESTART_SECONDS", 0.1)
    with pytest.raises(ExerciseError, match="did not start the killed pod again"):
        killing(monkeypatch, Node(reads=None))()


class FakeLoad:
    def __init__(self, steps: list[str], wrong: dict[str, int]) -> None:
        self.steps = steps
        self.wrong = wrong

    def wait_for_right_answers(self, _: float) -> Moment | None:
        self.steps.append("right")
        return Moment.now()

    def begin_count(self) -> None:
        self.steps.append("count")

    def wait_for_failure(self, symptom: str, _: float) -> Moment:
        self.steps.append(symptom)
        return Moment.now()

    def counts(self) -> dict[str, Any]:
        return {"right": 1, "wrong": self.wrong, "errors": {}}


class FakeService:
    def __init__(self, steps: list[str], shown: str) -> None:
        self.steps = steps
        self.shown = shown

    def follow(self, commands: Sequence[Command]) -> str:
        self.steps.extend(command[0] for command in commands)
        return self.shown


def carry_out(
    folder: Path, *, wrong: dict[str, int], allowed: bool = False, shown: str = "Exit  Code:   137"
) -> tuple[list[str], dict[str, Any]]:
    steps: list[str] = []

    def prepare(_: Service) -> Callable[[], str]:
        def fail() -> str:
            steps.append("fail")
            return "Exit Code: 137"

        steps.append("prepare")
        return fail

    one = ServiceExercise("pod-killed", prepare, "connection", allowed)
    record = Record(folder, "pod-killed")
    fakes: tuple[Any, Any] = FakeService(steps, shown), FakeLoad(steps, wrong)
    try:
        exercise_service.carry_out(one, RUNBOOK, record, *fakes)
    finally:
        content: dict[str, Any] = json.loads(record.path.read_text(encoding="utf-8"))
        assert content["load"]["wrong"] == wrong
    return steps, content


@pytest.fixture(autouse=True)
def _no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cluster, "run", Commands())


def test_the_symptom_is_seen_before_the_runbook_is_followed(tmp_path: Path) -> None:
    steps, content = carry_out(tmp_path, wrong={})
    before = ["right", "prepare", "right", "count", "fail"]
    assert steps == [*before, "connection", "confirm", "steps", "right", "ended"]
    assert list(content["times"]) == ["failure", "detection", "recovery"]


def test_wrong_answers_are_an_error_unless_they_are_the_incident(tmp_path: Path) -> None:
    carry_out(tmp_path / "allowed", wrong={"score": 3}, allowed=True)
    with pytest.raises(ExerciseError, match=r"wrong answers, which are not part of it.*score"):
        carry_out(tmp_path / "refused", wrong={"score": 3})


def test_a_runbook_that_does_not_show_the_cause_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ExerciseError, match="did not show 'Exit Code: 137'"):
        carry_out(tmp_path, wrong={}, shown="Running")


@pytest.mark.parametrize(
    ("verdict", "others", "problem"),
    [
        ("good", [], None),
        ("bad", [], "The release check says bad. A reason"),
        ("unknown", [], "The release check says unknown"),
        ("good", ["10.0.0.9:8000"], "pods of another version"),
    ],
)
def test_the_release_check_has_the_last_word(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    verdict: str,
    others: list[str],
    problem: str | None,
) -> None:
    def run_check(*arguments: object, namespace: str) -> dict[str, Any]:
        assert arguments == ("check", PACKAGE.expected, "k" * 32, ["10.0.0.1:8000"])
        assert namespace == OWN
        return {"verdict": verdict, "reason": "A reason"}

    monkeypatch.setattr(check_job, "addresses_of", lambda *_: (["10.0.0.1:8000"], others))
    monkeypatch.setattr(check_job, "run_check", run_check)
    record = Record(tmp_path, "one")
    if problem is None:
        exercise_service.require_good(service(), "sha256:good", "check", record)
        assert json.loads(record.path.read_text(encoding="utf-8"))["release_check"] == "good"
        return
    with pytest.raises(ExerciseError, match=problem):
        exercise_service.require_good(service(), "sha256:good", "check", record)


@pytest.mark.parametrize("decline", [0.3, 1.0, float("inf")])
def test_the_wrong_version_has_other_thresholds(decline: float) -> None:
    policy = DecisionPolicy(review=0.05, decline=decline)
    other = exercise_service.other_policy(policy)
    assert other.review == policy.review
    # Never is already the most that a version can approve, so it cannot be made worse this way.
    assert (other != policy) == (decline != float("inf"))


def test_the_symptoms_are_the_ones_of_the_runbooks() -> None:
    assert {name: (one.runbook, one.symptom) for name, one in EXERCISES.items()} == {
        "service-store-down": ("store-down", "store_unavailable"),
        "pod-killed": ("pod-killed", "connection"),
        "wrong-version": ("wrong-version", "the thresholds are not the expected ones"),
    }
    assert [name for name, one in EXERCISES.items() if one.has_wrong_answers] == ["wrong-version"]
