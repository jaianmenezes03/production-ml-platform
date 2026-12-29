"""Level 3 of the benchmarks of ADR-014, a load test of the service in the cluster.

k6 calls the pods from the network of the cluster, and pods are replaced, removed and killed during
the load. It needs the cluster of `tools/cluster.py`, uses a namespace and a store of its own, and
deletes both at the end. Leave the machine free while it runs.
"""

import argparse
import json
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

import cluster
from benchmark_cluster_report import (
    FORMAT,
    Case,
    ClusterReport,
    LoadSettings,
    cpus_of,
    read_settings,
    verdicts,
)
from benchmark_model import (
    CPUS,
    MEMORY_MB,
    ROOT,
    SAMPLE_SECONDS,
    RunRound,
    machine,
    output_of,
    quiet_rounds,
)
from benchmark_report import Limits
from benchmark_service import AROUND, Asked, asked_rows, load, private_stack
from fraud_platform.ingestion.splits import TRAIN, VALIDATION, manifest_checksums, read_split
from fraud_platform.registry.package import read_package

TARGET = ROOT / "benchmarks" / "cluster.json"
SETTINGS = ROOT / "configs" / "serving.yaml"
SCRIPT = ROOT / "tests" / "load"
NAMESPACE = "fraud-load"
# Only the network of the cluster reaches it, so it is not one of deploy/kind.yaml.
NODE_PORT = 30082
PATH = "/v1/predictions"
CHART = yaml.safe_load((cluster.DEPLOY / "fraud-api/values.yaml").read_text(encoding="utf-8"))
SCALING = CHART["autoscaling"]
# Between two counts of the pods.
COUNT_SECONDS = 5.0
READY_SECONDS = 180.0
# To start and to end, besides the time of a case.
EXTRA_SECONDS = 60.0


class Stopped(Exception):  # noqa: N818
    """The load of the machine got too high."""


def kubectl(*arguments: str) -> str:
    return cluster.kubectl("--namespace", NAMESPACE, *arguments)


def pods() -> list[dict[str, Any]]:
    """Without the ones that are stopping."""
    text = kubectl("get", "pods", "--selector", f"app={cluster.RELEASE}", "--output", "json")
    return [pod for pod in json.loads(text)["items"] if "deletionTimestamp" not in pod["metadata"]]


def ready_pods() -> list[dict[str, Any]]:
    return [pod for pod in pods() if cluster.is_ready(pod)]


def restarts() -> int:
    statuses = [pod["status"].get("containerStatuses", []) for pod in pods()]
    return sum(one["restartCount"] for some in statuses for one in some)


def wait_until(condition: Callable[[], bool], problem: str) -> None:
    limit = time.monotonic() + READY_SECONDS
    while not condition():
        if time.monotonic() > limit:
            raise cluster.ClusterError(f"{problem}\n{cluster.problems_of(NAMESPACE)}")
        time.sleep(0.5)


def update() -> None:
    """New pods with the same image, one at a time, as a release does."""
    kubectl("rollout", "restart", f"deployment/{cluster.RELEASE}")
    seconds = f"--timeout={READY_SECONDS:g}s"
    kubectl("rollout", "status", f"deployment/{cluster.RELEASE}", seconds)


def remove() -> None:
    """As Kubernetes does when it empties a node."""
    found = ready_pods()
    name = found[0]["metadata"]["name"]
    kubectl("delete", "pod", name)
    wait_until(lambda: len(ready_pods()) >= len(found), "No pod took the place of the removed one")


def kill() -> None:
    """The process ends without a signal that it can handle, as when it has no memory left."""
    found = ready_pods()
    before = restarts()
    container = found[0]["status"]["containerStatuses"][0]["containerID"].rpartition("/")[2]
    inspect = ("crictl", "inspect", "--output", "go-template", "--template", "{{.info.pid}}")
    pid = cluster.run("docker", "exec", cluster.NODE, *inspect, container)
    cluster.run("docker", "exec", cluster.NODE, "kill", "-KILL", pid)
    # Until Kubernetes notices, the pod still looks ready.
    wait_until(lambda: restarts() > before, "The pod was not killed")
    wait_until(lambda: len(ready_pods()) >= len(found), "The killed pod did not come back")


EVENTS: dict[str, Callable[[], None]] = {"update": update, "removal": remove, "kill": kill}


@dataclass
class Use:
    cpu_seconds: float
    peak_memory_mb: float


READ_USE = ("cat", "/sys/fs/cgroup/cpu.stat", "/sys/fs/cgroup/memory.peak")


def use_of(name: str) -> Use:
    return use_in(kubectl("exec", name, "--", *READ_USE))


def use_of_container(name: str) -> Use:
    return use_in(cluster.run("docker", "exec", name, *READ_USE))


def use_in(text: str) -> Use:
    lines = text.splitlines()
    [used] = [line.split()[1] for line in lines if line.startswith("usage_usec ")]
    return Use(int(used) / 1e6, int(lines[-1]) / 2**20)


def reserved_by_a_pod(chart: Mapping[str, Any]) -> Limits:
    """In the two units that the chart uses. Another one is an error."""
    asked = chart["resources"]["requests"]
    cpu, memory = str(asked["cpu"]), str(asked["memory"])
    if not cpu.endswith("m") or not memory.endswith("Mi"):
        raise ValueError("The chart must reserve CPU in m and memory in Mi")
    return Limits(cpus=int(cpu[:-1]) / 1000, memory_mb=int(memory[:-2]))


def answered_by(name: str, since: str) -> int:
    log = kubectl("logs", name, f"--since-time={since}")
    lines = [json.loads(line) for line in log.splitlines()]
    return sum(line.get("route") == PATH and line.get("status") == 200 for line in lines)


class Judged:
    """Works beside the callers, from the moment that they say that the judged time began."""

    def __init__(self, event: str | None, store: Mapping[str, str]) -> None:
        self._event = event
        # The container of each service.
        self._store = store
        self._store_before: dict[str, Use] = {}
        self._is_over = threading.Event()
        self._before: dict[str, Use] = {}
        self._since = ""
        self._thread = threading.Thread(target=self._run)
        self._problem: Exception | None = None
        self.event_seconds: float | None = None
        self.services: dict[str, dict[str, float]] = {}
        self.pod_counts: list[int] = []

    def begin(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """Also after a problem, or the thread would count the pods forever."""
        self._is_over.set()

    def _run(self) -> None:
        try:
            self._since = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            if self._event is None:
                names = [pod["metadata"]["name"] for pod in ready_pods()]
                self._before, self._store_before = self._uses(names)
                self.pod_counts.append(len(pods()))
                while not self._is_over.wait(COUNT_SECONDS):
                    self.pod_counts.append(len(pods()))
            else:
                start = time.monotonic()
                EVENTS[self._event]()
                self.event_seconds = time.monotonic() - start
        except Exception as error:
            self._problem = error

    def _uses(self, names: Sequence[str]) -> tuple[dict[str, Use], dict[str, Use]]:
        """Of the pods and of the store, all at once, because each reading takes a while."""
        with ThreadPoolExecutor() as pool:
            of_pods = pool.map(use_of, names)
            of_store = pool.map(use_of_container, self._store.values())
            return (
                dict(zip(names, of_pods, strict=True)),
                dict(zip(self._store, of_store, strict=True)),
            )

    def end(self) -> list[dict[str, Any]]:
        """The use of each pod, or nothing after an event."""
        if self._thread.ident is None:
            raise cluster.ClusterError("The judged time never began")
        self.stop()
        self._thread.join()
        if self._problem is not None:
            raise self._problem
        if self._event is not None:
            return []
        # A pod that is too busy to be ready also worked.
        names = [
            pod["metadata"]["name"]
            for pod in pods()
            if pod["metadata"]["name"] in self._before or cluster.is_ready(pod)
        ]
        if not self._before.keys() <= set(names):
            raise cluster.ClusterError("A pod left without an event, and its use is lost")
        of_pods, of_store = self._uses(names)
        for name, use in of_store.items():
            spent = use.cpu_seconds - self._store_before[name].cpu_seconds
            self.services[name] = asdict(Use(spent, use.peak_memory_mb))
        found = []
        for name, use in of_pods.items():
            before = self._before.get(name, Use(0.0, 0.0))
            found.append(
                {
                    "answered": answered_by(name, self._since),
                    "cpu_seconds": use.cpu_seconds - before.cpu_seconds,
                    "peak_memory_mb": use.peak_memory_mb,
                }
            )
        return found


@dataclass
class Seen:
    """What k6 writes while it runs, one line for each failure of the judged time."""

    failures: Counter[str] = field(default_factory=Counter)
    # For the error when k6 itself fails.
    others: list[str] = field(default_factory=list)

    def add(self, line: str) -> bool:
        """True when the judged time begins."""
        try:
            content = json.loads(line)
        except ValueError:
            content = None
        if not isinstance(content, dict):
            self.others.append(line)
            return False
        if content.get("phase") == "judged":
            self.failures[content["failure"]] += 1
        return "judged" in content


def attack(
    image: str,
    network: str,
    address: str,
    requests: Path,
    key: str,
    case: Case,
    is_over: Callable[[], bool],
    store: Mapping[str, str],
) -> dict[str, Any]:
    """One case, from k6 in a container of its own. `store` has the container of each service."""
    name = f"fraud-load-{secrets.token_hex(6)}"
    cpus, memory = AROUND["client"]
    settings = {"ADDRESS": address, "KEY": key, "RATE": case.rate, "SETTLE": case.settle}
    command = [
        *("docker", "run", "--rm", "--name", name, "--network", network),
        *("--read-only", "--cap-drop", "ALL", "--cpus", str(cpus), "--memory", f"{memory}m"),
        *("--volume", f"{requests.parent}:/requests:ro", "--volume", f"{SCRIPT}:/load:ro"),
        *(f"--env={one}={value}" for one, value in settings.items()),
        *(f"--env=SECONDS={case.seconds}", image, "run", "--quiet", "--no-usage-report"),
        *("--log-format", "raw", "/load/predictions.js"),
    ]
    judged, seen = Judged(case.event, store), Seen()
    limit = time.monotonic() + case.settle + case.seconds + EXTRA_SECONDS
    try:
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8"
        ) as process:
            if process.stdout is None or process.stderr is None:
                raise RuntimeError("k6 has no output")
            lines = process.stderr

            def read() -> None:
                for line in lines:
                    if seen.add(line.strip()):
                        judged.begin()

            reader = threading.Thread(target=read)
            reader.start()
            problem: Exception | None = None
            while process.poll() is None:
                if is_over():
                    problem = Stopped()
                elif time.monotonic() > limit:
                    problem = cluster.ClusterError("k6 did not end in time")
                if problem is not None:
                    # Only the command would stop here, and not the container.
                    output_of("docker", "kill", name)
                    break
                time.sleep(0.5)
            summary = process.stdout.read()
            reader.join()
    finally:
        judged.stop()
    if problem is not None:
        raise problem
    if process.returncode:
        raise cluster.ClusterError("\n".join(["k6 failed", *seen.others[-20:]]))
    return {
        "case": case.name,
        **result_of(json.loads(summary), seen.failures),
        "pods": judged.end(),
        "services": judged.services,
        "pod_counts": judged.pod_counts,
        "ready_pods": len(ready_pods()),
        "event_seconds": judged.event_seconds,
    }


def result_of(summary: dict[str, Any], failures: Counter[str]) -> dict[str, Any]:
    """Every request has to be an answer or a failure, or the counts say nothing."""
    times = summary["answered"]
    answered = int(times.get("count", 0))
    if answered + failures.total() != summary["started"]:
        raise cluster.ClusterError(
            f"k6 started {summary['started']} requests, but {answered} were answered and "
            f"{failures.total()} failed"
        )
    dropped = Counter({"dropped": int(summary["dropped"])} if summary["dropped"] else {})
    return {
        "predictions": answered,
        "failures": dict(failures + dropped),
        **{
            name: float(times[key]) if answered else None
            for name, key in (
                ("p50_ms", "med"),
                ("p95_ms", "p(95)"),
                ("p99_ms", "p(99)"),
                ("longest_ms", "max"),
            )
        },
    }


@dataclass(frozen=True)
class Service:
    """The release in its namespace. `values` has the address of the store."""

    image: str
    keys: str
    values: Path

    def scale(self, pods: int | None) -> None:
        """Automatic scaling always begins from its fewest pods."""
        self._release(SCALING["min"] if pods is None else pods, is_automatic=False)
        if pods is None:
            self._release(SCALING["min"], is_automatic=True)

    def _release(self, count: int, is_automatic: bool) -> None:
        content = json.loads(self.values.read_text(encoding="utf-8"))
        content |= {"replicas": count, "autoscaling": {"enabled": is_automatic}}
        self.values.write_text(json.dumps(content), encoding="utf-8")
        with cluster.one_at_a_time():
            cluster.release(self.image, self.keys, NAMESPACE, NODE_PORT, [self.values])
        wait_until(lambda: len(ready_pods()) == len(pods()) == count, f"There are no {count} pods")


@contextmanager
def deployed(image: str, store: str, folder: Path, key: str) -> Iterator[Service]:
    values = folder / "values.yaml"
    settings = {
        "STORE": store,
        # All the requests come from one caller, and its limit is not what is measured.
        "REQUESTS_PER_SECOND": "100000",
        "BURST": "100000",
    }
    values.write_text(json.dumps({"settings": settings}), encoding="utf-8")
    try:
        yield Service(image, json.dumps({"load": key}), values)
    finally:
        cluster.kubectl("delete", "namespace", NAMESPACE, "--ignore-not-found")


@contextmanager
def store_of(folder: Path, asked: Asked) -> Iterator[tuple[str, dict[str, str]]]:
    """A private copy of the stack that the pods reach. Gives its address and its containers."""
    with private_stack(folder) as (network, address):
        load(address, asked.histories)
        project = network.removesuffix("_default")
        cluster.connect(cluster.NODE, network)
        try:
            # The name of the container, because `feast` is also in the network of the stack.
            names = {name: f"{project}-{name}-1" for name in ("feast", "redis")}
            yield f"http://{names['feast']}:6566", names
        finally:
            cluster.run("docker", "network", "disconnect", network, cluster.NODE)


def run_cases(
    service: Service,
    settings: LoadSettings,
    cases: Sequence[Case],
    requests: Path,
    key: str,
    is_over: Callable[[], bool],
    store: Mapping[str, str],
) -> list[dict[str, Any]]:
    found = []
    address = f"http://{cluster.NODE}:{NODE_PORT}{PATH}"
    for case in cases:
        service.scale(case.pods)
        try:
            found.append(
                attack(settings.image, "kind", address, requests, key, case, is_over, store)
            )
        except Stopped:
            return []
        sys.stderr.write(f"{case.name}\n")
    return found


def write_requests(asked: Asked, folder: Path) -> Path:
    path = folder / "requests" / "requests.json"
    path.parent.mkdir()
    # The containers have another user, and on Linux only the owner could open it.
    path.parent.chmod(0o755)
    text = json.dumps({"rows": asked.rows, "timed": asked.timed})
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(0o644)
    return path


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="the folder written by registry.pack")
    parser.add_argument("digest")
    parser.add_argument("--splits", type=Path, default=ROOT / "data/processed/sparkov")
    parser.add_argument("--draft", action="store_true", help="print the result and write nothing")
    options = parser.parse_args(arguments)
    changed = output_of("git", "status", "--porcelain", "--", ".", ":!benchmarks/cluster.json")
    if changed and not options.draft:
        raise SystemExit("Commit the changes first, because the result names the commit")
    cluster.require_tools()
    settings = read_settings(SETTINGS)
    checksums = manifest_checksums(options.splits, (TRAIN, VALIDATION))
    train, validation = (
        read_split(options.splits, name, checksums[name]) for name in (TRAIN, VALIDATION)
    )
    asked = asked_rows(read_package(options.package, options.digest), train, validation)
    image = cluster.push_package(options.package, options.digest)
    key = secrets.token_hex(32)
    pod = Limits(cpus=CPUS, memory_mb=MEMORY_MB)
    around = {name: Limits(cpus=cpus, memory_mb=memory) for name, (cpus, memory) in AROUND.items()}
    cpus = cpus_of(pod, SCALING["max"], around)
    with tempfile.TemporaryDirectory() as text:
        folder = Path(text)
        requests = write_requests(asked, folder)
        with (
            store_of(folder, asked) as (store, names),
            deployed(image, store, folder, key) as service,
        ):
            own = [cluster.NODE, cluster.REGISTRY, *names.values()]

            @contextmanager
            def ready() -> Iterator[RunRound]:
                service.scale(SCALING["min"])
                yield lambda ordered, is_over: run_cases(
                    service,
                    settings,
                    [Case.model_validate(case) for case in ordered],
                    requests,
                    key,
                    is_over,
                    names,
                )

            cases = [case.model_dump() for case in settings.cases]
            found = quiet_rounds(ready, cases, settings.rounds, cpus, options.draft, own)
    report = ClusterReport.model_validate(
        {
            "format": FORMAT,
            "level": "cluster",
            "commit": output_of("git", "rev-parse", "HEAD"),
            "image": image,
            "model_digest": options.digest,
            "machine": machine(),
            "limits": pod,
            "requests": reserved_by_a_pod(CHART),
            "max_pods": SCALING["max"],
            "around": around,
            "own_containers": own,
            "settings": settings,
            "sample_seconds": SAMPLE_SECONDS,
            "rounds": found.rounds,
            "discarded": found.discarded,
            "runs": found.runs,
        }
    )
    result = report.model_dump_json(indent=2) + "\n"
    if options.draft:
        sys.stdout.write(result)
    else:
        TARGET.write_text(result, encoding="utf-8", newline="\n")
    lines = [f"{name}: {passed}" for name, passed in verdicts(report).items()]
    sys.stderr.write("\n".join(["Within the limits, in each round", *lines]) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
