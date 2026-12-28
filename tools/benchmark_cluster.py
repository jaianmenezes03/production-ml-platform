"""Level 3 of the benchmarks of ADR-014, the service in the cluster of `tools/cluster.py`.

Sends validation transactions with k6 to one pod, to more pods and with automatic scaling, and then
replaces pods during the load. Leave the machine free while it runs. See docs/prediction-api.md.
"""

import argparse
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
import yaml

import cluster
from cluster_report import (
    EVENTS,
    FORMAT,
    PHASES,
    Answer,
    Event,
    Phase,
    Pod,
    Report,
    Settings,
    count,
    in_window,
    phase_of,
    problems,
    read_answers,
)
from fraud_platform.features.schema import (
    AMOUNT,
    CARD_ID,
    CATEGORY,
    LATITUDE,
    LONGITUDE,
    MERCHANT_LATITUDE,
    MERCHANT_LONGITUDE,
    TRANSACTION_ID,
    TRANSACTION_TIME,
)
from fraud_platform.ingestion.splits import VALIDATION, manifest_checksums, read_split

SETTINGS = cluster.ROOT / "configs" / "serving.yaml"
TARGET = cluster.ROOT / "benchmarks" / "cluster.json"
SCRIPT = cluster.ROOT / "tests" / "load" / "predictions.js"
# Beside the real service, on the port of the tests.
NAMESPACE, NODE_PORT = "fraud-load", 30081
SERVICE = "http://127.0.0.1:8081"
PATH = "/v1/predictions"
CALLER = "load"
# Time for the client to start and to end, besides its load.
CLIENT_MARGIN = 60


def read_settings(path: Path) -> Settings:
    return Settings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def requests_of(validation: pd.DataFrame) -> list[dict[str, Any]]:
    """The last transaction of each card. The store accepts it with the training histories and also
    after the whole replay, and an earlier one would be a conflict there."""
    last = validation.drop_duplicates(CARD_ID, keep="last")
    return [
        {
            "transaction_id": row[TRANSACTION_ID],
            "card_id": row[CARD_ID],
            "time": row[TRANSACTION_TIME].isoformat(),
            "amount": row[AMOUNT],
            "category": row[CATEGORY],
            "latitude": row[LATITUDE],
            "longitude": row[LONGITUDE],
            "merchant_latitude": row[MERCHANT_LATITUDE],
            "merchant_longitude": row[MERCHANT_LONGITUDE],
        }
        for row in last.to_dict("records")
    ]


def require_answers(bodies: Sequence[dict[str, Any]], key: str) -> None:
    """A card without its history is less work, so the times would look better than they are."""
    with httpx.Client(base_url=SERVICE, timeout=10, trust_env=False) as client:
        for body in bodies:
            response = client.post(PATH, json=body, headers={"X-API-Key": key})
            if response.status_code != httpx.codes.OK:
                code = response.json()["code"]
                raise cluster.ClusterError(f"A transaction of the load got the error {code}")
            if not response.json()["card_known"]:
                raise cluster.ClusterError("The store has no history of a card of the load")


def kubectl(*arguments: str) -> str:
    return cluster.kubectl("--namespace", NAMESPACE, *arguments)


def every_pod() -> list[dict[str, Any]]:
    """Also the ones that are stopping."""
    text = kubectl("get", "pods", "--selector", f"app={cluster.RELEASE}", "--output", "json")
    found: list[dict[str, Any]] = json.loads(text)["items"]
    return found


def running_pods() -> list[str]:
    """Also one that is too busy to say that it is ready."""
    return [
        name_of(pod)
        for pod in every_pod()
        if "running" in pod["status"].get("containerStatuses", [{"state": {}}])[0]["state"]
    ]


def name_of(pod: dict[str, Any]) -> str:
    name: str = pod["metadata"]["name"]
    return name


def wait_until(is_done: Callable[[], bool], what: str, seconds: float = 180) -> None:
    limit = time.monotonic() + seconds
    while not is_done():
        if time.monotonic() > limit:
            raise cluster.ClusterError(f"Waited {seconds} seconds until {what}")
        time.sleep(0.5)


def start_case(image: str, key: str, values: dict[str, Any]) -> None:
    """From nothing, because the pods that an earlier peak added stay for minutes."""
    cluster.helm(
        *("uninstall", cluster.RELEASE, "--namespace", NAMESPACE, "--ignore-not-found", "--wait")
    )
    wait_until(lambda: not every_pod(), "the pods of the last case ended")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "values.yaml"
        path.write_text(json.dumps(values), encoding="utf-8")
        cluster.release(image, json.dumps({CALLER: key}), NAMESPACE, NODE_PORT, [path])


def node_time() -> str:
    """The clock of the containers, which can be away from the one of Windows."""
    return cluster.run("docker", "exec", cluster.NODE, "date", "-u", "+%Y-%m-%dT%H:%M:%S.%3NZ")


def milliseconds_of(time_of_node: str) -> float:
    return pd.Timestamp(time_of_node).timestamp() * 1000


def parse_usage(text: str) -> tuple[float, float]:
    """CPU seconds and the peak of memory in MB, from the files of the control group."""
    lines = text.split()
    return int(lines[lines.index("usage_usec") + 1]) / 1e6, int(lines[-1]) / 2**20


def usage_of(pods: Sequence[str]) -> dict[str, tuple[float, float]]:
    files = ("/sys/fs/cgroup/cpu.stat", "/sys/fs/cgroup/memory.peak")
    with ThreadPoolExecutor(max(len(pods), 1)) as pool:
        texts = pool.map(lambda pod: kubectl("exec", pod, "--", "cat", *files), pods)
        return {pod: parse_usage(text) for pod, text in zip(pods, texts, strict=True)}


def predictions_in(log: str) -> int:
    lines = (json.loads(line) for line in log.splitlines())
    return sum(line.get("route") == PATH and line.get("status") == httpx.codes.OK for line in lines)


class Client:
    """k6 beside the node, in the same network, so nothing of Windows is between them."""

    def __init__(self, settings: Settings, folder: Path, key: str) -> None:
        self._settings = settings
        self._folder = folder
        self._key = key
        self._image: str = cluster.read_versions()["k6"]

    def send(self, per_second: int, seconds: int) -> tuple[list[Answer], int]:
        output = self._folder / "answers.csv"
        output.unlink(missing_ok=True)
        client = self._settings.client
        environment = {
            "LOAD_URL": f"http://{cluster.NODE}:{NODE_PORT}{PATH}",
            "LOAD_ROWS": "/load/rows.json",
            "LOAD_KEY": self._key,
            "LOAD_PER_SECOND": str(per_second),
            "LOAD_SECONDS": str(seconds),
            "LOAD_REQUESTS": str(client.requests),
            "LOAD_TIMEOUT_MS": str(self._settings.limits.timeout_ms),
            "K6_CSV_TIME_FORMAT": "unix_milli",
            "K6_NO_USAGE_REPORT": "true",
        }
        name = f"fraud-platform-load-{secrets.token_hex(4)}"
        # Only the names go in the command, because any program can read the ones that run.
        names = [argument for one in environment for argument in ("--env", one)]
        command = [
            *("docker", "run", "--rm", "--name", name, "--network", "kind", "--read-only"),
            *("--cap-drop", "ALL", "--security-opt", "no-new-privileges"),
            *("--cpus", str(client.cpus), *names),
            *("--volume", f"{SCRIPT.parent}:/scripts:ro", "--volume", f"{self._folder}:/load"),
            *(self._image, "run", "--quiet", "--summary-mode", "disabled"),
            *("--out", "csv=/load/answers.csv", f"/scripts/{SCRIPT.name}"),
        ]
        try:
            result = subprocess.run(
                command,
                env={**os.environ, **environment},
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=seconds + CLIENT_MARGIN,
                check=False,
            )
        except subprocess.TimeoutExpired:
            cluster.run("docker", "rm", "--force", name)
            raise cluster.ClusterError("k6 did not end in time") from None
        if result.returncode:
            raise cluster.ClusterError(f"k6 failed: {result.stderr.strip()[-2000:]}")
        with output.open(encoding="utf-8", newline="") as lines:
            return read_answers(lines)


def run_phases(client: Client, settings: Settings) -> list[Phase]:
    found = []
    for name in PHASES:
        per_second, seconds = settings.load.of(name)
        # The logs are cut at a whole second, which could still have the end of the last phase.
        time.sleep(1)
        started = node_time()
        before = usage_of(running_pods())
        answers, dropped = client.send(per_second, seconds)
        after = usage_of(running_pods())
        if not before.keys() <= after.keys():
            raise cluster.ClusterError("A pod was lost during the load")
        pods = []
        for pod, (cpu, memory) in after.items():
            predictions = predictions_in(kubectl("logs", pod, "--since-time", started))
            pods.append(
                Pod(
                    predictions=predictions,
                    per_second=predictions / seconds,
                    # A pod that started during the phase had to load the model too.
                    cpu_seconds=cpu - before.get(pod, (0.0, 0.0))[0],
                    peak_memory_mb=memory,
                )
            )
        found.append(phase_of(name, answers, dropped, pods, seconds, settings.limits))
    return found


def replace_pods(event: Event) -> None:
    """Returns when every pod is ready again and the replaced ones are gone."""
    if event == "update":
        old = {name_of(pod) for pod in every_pod()}
        kubectl("rollout", "restart", f"deployment/{cluster.RELEASE}")
        wait_until(lambda: is_settled(old), "the update ended")
        return
    victim = every_pod()[0]
    if event == "removal":
        kubectl("delete", "pod", name_of(victim))
        wait_until(lambda: is_settled({name_of(victim)}), "another pod took the place")
        return
    status = victim["status"]["containerStatuses"][0]
    container = status["containerID"].rpartition("/")[2]
    # The process gets no signal that it can answer. Kubernetes only sees that it is gone.
    cluster.run("docker", "exec", cluster.NODE, "crictl", "stop", "--timeout", "0", container)

    def is_back() -> bool:
        found = next(pod for pod in every_pod() if name_of(pod) == name_of(victim))
        restarts = found["status"]["containerStatuses"][0]["restartCount"]
        return bool(restarts > status["restartCount"] and cluster.is_ready(found))

    wait_until(is_back, "the container started again")


def is_settled(old: set[str]) -> bool:
    found = every_pod()
    deployment = json.loads(kubectl("get", "deployment", cluster.RELEASE, "--output", "json"))
    wanted = deployment["spec"]["replicas"]
    return (
        old.isdisjoint(name_of(pod) for pod in found)
        and len(found) >= wanted
        and all(cluster.is_ready(pod) for pod in found)
    )


def run_replacement(client: Client, settings: Settings, event: Event) -> dict[str, Any]:
    """The pods are replaced while the client sends the normal load."""
    replacement = settings.replacement
    seconds = replacement.before_seconds + replacement.window_seconds + 5
    with ThreadPoolExecutor(1) as pool:
        load = pool.submit(client.send, settings.load.normal_per_second, seconds)
        # The container of the client also takes a moment to start.
        time.sleep(replacement.before_seconds)
        start, clock = node_time(), time.monotonic()
        replace_pods(event)
        taken = time.monotonic() - clock
        answers, dropped = load.result()
    window = in_window(answers, milliseconds_of(start), replacement.window_seconds)
    return {"event": event, "seconds": taken, "counts": count(window, dropped).model_dump()}


def measure(
    client: Client, settings: Settings, image: str, key: str
) -> dict[str, list[dict[str, Any]]]:
    runs, replacements = [], []
    for number in range(1, settings.load.rounds + 1):
        # The other way round each time, so that a machine that gets slower is not one case.
        step = 1 if number % 2 else -1
        for case in list(settings.cases)[::step]:
            start_case(image, key, settings.cases[case])
            phases = [phase.model_dump() for phase in run_phases(client, settings)]
            runs.append({"case": case, "round": number, "phases": phases})
        for event in EVENTS[::step]:
            start_case(image, key, settings.cases[settings.replacement.case])
            replacements.append({"round": number, **run_replacement(client, settings, event)})
        sys.stderr.write(f"round {number} of {settings.load.rounds}\n")
    return {"runs": runs, "replacements": replacements}


def resources_of_a_pod() -> dict[str, Any]:
    resources: dict[str, Any] = every_pod()[0]["spec"]["containers"][0]["resources"]
    return resources


def benchmark(options: argparse.Namespace) -> Report:
    settings = read_settings(options.settings)
    cluster.require_tools()
    if cluster.CLUSTER not in cluster.run("kind", "get", "clusters").splitlines():
        raise cluster.ClusterError("The cluster is not running. Run 'uv run poe cluster' first")
    commit = cluster.run("git", "rev-parse", "HEAD")
    checksums = manifest_checksums(options.splits, (VALIDATION,))
    bodies = requests_of(read_split(options.splits, VALIDATION, checksums[VALIDATION]))
    key = secrets.token_hex(32)
    image = cluster.push_package(options.package, options.digest)
    cluster.write_kubeconfig()
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        (folder / "rows.json").write_text(json.dumps(bodies), encoding="utf-8")
        # The client has another user, and on Linux only the owner could write here.
        folder.chmod(0o777)
        try:
            client = Client(settings, folder, key)
            start_case(image, key, settings.cases[settings.replacement.case])
            require_answers(bodies, key)
            measured = measure(client, settings, image, key)
            resources = resources_of_a_pod()
        finally:
            cluster.kubectl("delete", "namespace", NAMESPACE, "--ignore-not-found")
    return Report.model_validate(
        {
            "format": FORMAT,
            "level": "cluster",
            "commit": commit,
            "image": image,
            "model_digest": options.digest,
            "client": cluster.read_versions()["k6"],
            "split": VALIDATION,
            "rows": len(bodies),
            "resources": resources,
            "settings": settings.model_dump(),
            **measured,
        }
    )


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="the folder written by registry.pack")
    parser.add_argument("digest", help="the digest of its model")
    parser.add_argument("--splits", type=Path, default=cluster.ROOT / "data/processed/sparkov")
    parser.add_argument("--settings", type=Path, default=SETTINGS)
    parser.add_argument("--draft", action="store_true", help="print the result and write nothing")
    options = parser.parse_args(arguments)
    try:
        result = f":!{TARGET.relative_to(cluster.ROOT).as_posix()}"
        if not options.draft and cluster.run("git", "status", "--porcelain", "--", ".", result):
            raise cluster.ClusterError("Commit first, because the result names the commit")
        report = benchmark(options)
    except (cluster.ClusterError, httpx.HTTPError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    text = report.model_dump_json(indent=2) + "\n"
    if options.draft:
        sys.stdout.write(text)
    else:
        TARGET.parent.mkdir(exist_ok=True)
        TARGET.write_text(text, encoding="utf-8", newline="\n")
    found = problems(report)
    sys.stderr.write("\n".join(found or ["Every limit is as the plan expects"]) + "\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
