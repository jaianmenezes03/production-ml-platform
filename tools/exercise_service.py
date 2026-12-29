"""Causes an incident of the service under the normal load, and follows its runbook as written.

It needs the cluster of `tools/cluster.py`. The pods are in a namespace of their own and read from a
private copy of the store. Both are deleted at the end. See docs/runbooks/README.md.
"""

import argparse
import json
import secrets
import shutil
import signal
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

import check_job
import cluster
import exercise
from exercise import Command, ExerciseError, Moment, Record, Runbook, Stack
from exercise_load import Load
from fraud_platform.registry.answers import SUFFIX, ExpectedAnswers, read_expected
from fraud_platform.registry.package import DESCRIPTION, PackageError, describe, read_package
from fraud_platform.registry.policy import DecisionPolicy

# The one of deploy/kind.yaml for the tests, so the real service goes on beside the exercise.
NODE_PORT = 30081
ADDRESS = "http://127.0.0.1:8081"
START_SECONDS = 180
NOTICE_SECONDS = 60
RECOVERY_SECONDS = 180
RESTART_SECONDS = 60
# All the requests come from one caller, and its limit is not part of any incident here.
SETTINGS = {"REQUESTS_PER_SECOND": "100000", "BURST": "100000"}


@dataclass(frozen=True)
class Package:
    """What `registry.pack` writes. The answers are outside the folder."""

    folder: Path
    digest: str
    expected: Path

    def read_answers(self) -> ExpectedAnswers:
        answers = read_expected(self.expected)
        answers.require_same(read_package(self.folder, self.digest))
        return answers


@dataclass(frozen=True)
class Service:
    """The release of an exercise, with its own store."""

    stack: Stack
    namespace: str
    package: Package
    key: str
    values: tuple[Path, ...]

    def release(self, image: str) -> None:
        """As `cluster-deploy` does, which never asks for the expected answers."""
        keys = json.dumps({"exercise": self.key})
        with cluster.one_at_a_time():
            cluster.release(image, keys, self.namespace, NODE_PORT, self.values)

    def follow(self, commands: Sequence[Command]) -> str:
        return "\n".join(self._run(command) for command in commands)

    def _run(self, command: Command) -> str:
        if command[:2] == exercise.COMPOSE:
            return self.stack.follow((command,))
        # A Helm that outlives a killed exercise keeps the next one waiting.
        return cluster.run(*exercise.in_namespace(command, self.namespace), keeps_lock=True)

    def ready_pods(self) -> list[dict[str, Any]]:
        selector = ("--selector", f"app={cluster.RELEASE}", "--output", "json")
        text = cluster.kubectl("--namespace", self.namespace, "get", "pods", *selector)
        return [pod for pod in json.loads(text)["items"] if cluster.is_ready(pod)]


# Causes the failure, and gives back what the commands of "How to confirm" have to show.
Failure = Callable[[], str]


@dataclass(frozen=True)
class ServiceExercise:
    """`symptom` is what a caller gets. Wrong answers are an error if they are not part of it."""

    runbook: str
    prepare: Callable[[Service], Failure]
    symptom: str
    has_wrong_answers: bool = False


def stop_the_store(service: Service) -> Failure:
    def fail() -> str:
        service.stack.compose("kill", "redis")
        return "Exited"

    return fail


def kill_a_pod(service: Service) -> Failure:
    """The process ends without a signal that it can handle, as when it has no memory left."""
    pod = service.ready_pods()[0]["metadata"]["name"]

    def container() -> dict[str, Any]:
        text = cluster.kubectl(
            "--namespace", service.namespace, "get", "pod", pod, "--output", "json"
        )
        found: dict[str, Any] = json.loads(text)["status"]["containerStatuses"][0]
        return found

    before = container()
    inspect = ("crictl", "inspect", "--output", "go-template", "--template", "{{.info.pid}}")
    number = before["containerID"].rpartition("/")[2]
    process = cluster.run("docker", "exec", cluster.NODE, *inspect, number)

    def fail() -> str:
        cluster.run("docker", "exec", cluster.NODE, "kill", "-KILL", process)
        limit = time.monotonic() + RESTART_SECONDS
        while container()["restartCount"] == before["restartCount"]:
            if time.monotonic() > limit:
                raise ExerciseError("Kubernetes did not start the killed pod again")
            time.sleep(0.5)
        return "Exit Code: 137"

    return fail


def release_other_thresholds(service: Service) -> Failure:
    """The same model, so `/readyz` and the digest say that all is well."""
    package = service.package
    with tempfile.TemporaryDirectory() as folder:
        changed = shutil.copytree(package.folder, Path(folder) / "changed")
        right = read_package(package.folder, package.digest)
        text = describe(right.origin, other_policy(right.policy), right.reference_score)
        (changed / DESCRIPTION).write_text(text, encoding="utf-8", newline="\n")
        image = cluster.push_package(changed, package.digest)

    def fail() -> str:
        service.release(image)
        return image

    return fail


def other_policy(policy: DecisionPolicy) -> DecisionPolicy:
    """Almost nothing is declined, or never if that was already so."""
    return DecisionPolicy(review=policy.review, decline=1.0 if policy.decline < 1 else float("inf"))


EXERCISES = {
    "service-store-down": ServiceExercise("store-down", stop_the_store, "store_unavailable"),
    "pod-killed": ServiceExercise("pod-killed", kill_a_pod, "connection"),
    "wrong-version": ServiceExercise(
        "wrong-version",
        release_other_thresholds,
        "the thresholds are not the expected ones",
        has_wrong_answers=True,
    ),
}


@contextmanager
def private_service(package: Package, image: str, values: Sequence[Path]) -> Iterator[Service]:
    with (
        tempfile.TemporaryDirectory() as folder,
        exercise.private_stack() as stack,
        exercise.own_namespace() as namespace,
    ):
        cluster.connect(cluster.NODE, stack.network)
        own = Path(folder) / "values.yaml"
        # The name of the container, because `feast` is also in the network of the shared stack.
        settings = {**SETTINGS, "STORE": f"http://{stack.name}-feast-1:6566"}
        own.write_text(json.dumps({"settings": settings}), encoding="utf-8")
        # The last file wins, so no other one can point to the shared store.
        service = Service(stack, namespace, package, secrets.token_hex(32), (*values, own))
        service.release(image)
        yield service


def carry_out(
    one: ServiceExercise, runbook: Runbook, record: Record, service: Service, load: Load
) -> None:
    load.wait_for_right_answers(START_SECONDS)
    fail = one.prepare(service)
    # Preparing takes a while, and the incident has to start from a good service.
    load.wait_for_right_answers(START_SECONDS)
    load.begin_count()
    # From before the command, so that no time looks shorter than it was.
    start = Moment.now()
    try:
        cause = fail()
        record.mark("failure", start)
        record.mark("detection", load.wait_for_failure(one.symptom, NOTICE_SECONDS))
        # The columns of kubectl have any number of spaces.
        if cause not in " ".join(service.follow(runbook.confirm).split()):
            raise ExerciseError(f"'{exercise.CONFIRM}' did not show '{cause}'")
        service.follow(runbook.steps)
        recovery = load.wait_for_right_answers(RECOVERY_SECONDS)
        record.mark("recovery", recovery)
        service.follow(runbook.ended)
    finally:
        record.add("load", load.counts())
    wrong = load.counts()["wrong"]
    if wrong and not one.has_wrong_answers:
        raise ExerciseError(f"Callers got wrong answers, which are not part of it: {wrong}")


def require_good(service: Service, image: str, check: str, record: Record) -> None:
    """The release check of ADR-015, from inside the cluster."""
    pods, others = check_job.addresses_of(service.namespace, image)
    if others:
        raise ExerciseError("There are pods of another version after the steps")
    report = check_job.run_check(
        check, service.package.expected, service.key, pods, namespace=service.namespace
    )
    record.add("release_check", report["verdict"])
    if report["verdict"] != "good":
        raise ExerciseError(f"The release check says {report['verdict']}. {report['reason']}")


def run_exercise(name: str, package: Package, values: Sequence[Path], folder: Path) -> Path:
    """Gives back the record. It says that the exercise finished only after its place is gone."""
    one = EXERCISES[name]
    runbook = exercise.read_runbook(exercise.RUNBOOKS / f"{one.runbook}.md")
    answers = package.read_answers()
    cluster.require_tools()
    with exercise.recorded(name, folder) as record:
        image = cluster.push_package(package.folder, package.digest)
        check = check_job.push_check()
        with private_service(package, image, values) as service:
            with Load(ADDRESS, service.key, answers) as load:
                carry_out(one, runbook, record, service, load)
            require_good(service, image, check, record)
    return record.path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=sorted(EXERCISES))
    parser.add_argument("package", type=Path, help="The folder written by registry.pack")
    parser.add_argument("digest", help="The digest of its model")
    parser.add_argument("--values", type=Path, action="append", default=[], help="More Helm values")
    parser.add_argument(
        "--records", type=Path, default=exercise.RECORDS, help="The folder of the record"
    )
    arguments = parser.parse_args()
    folder: Path = arguments.package.resolve()
    package = Package(folder, arguments.digest, folder.with_name(folder.name + SUFFIX))
    # Without this the process would end at once and leave everything running.
    signal.signal(signal.SIGTERM, exercise.stop)
    try:
        path = run_exercise(arguments.name, package, arguments.values, arguments.records)
    except (ExerciseError, cluster.ClusterError, PackageError, httpx.HTTPError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(f"{path.read_text(encoding='utf-8')}{path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
