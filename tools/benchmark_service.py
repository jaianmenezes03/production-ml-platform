"""Level 2 of the benchmarks of ADR-014, the whole API in its image, in front of a real Feast.

Everything runs in a private copy of the stack, which is deleted at the end. Leave the machine free
while it runs.
"""

import argparse
import json
import secrets
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from benchmark_model import (
    CLIENTS,
    CPUS,
    MEMORY_MB,
    ROOT,
    ROWS,
    SAMPLE_SECONDS,
    RunRound,
    build,
    machine,
    output_of,
    quiet_rounds,
    run_inside,
)
from benchmark_service_report import (
    BASE,
    FORMAT,
    ServiceParity,
    ServiceReport,
    cpu_savings,
    enters,
    p95_savings,
)
from fraud_platform.features.history import LONGEST_WINDOW, CardHistory
from fraud_platform.features.online_store import OnlineStore, StoredHistory, final_histories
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
from fraud_platform.ingestion.splits import TRAIN, VALIDATION, manifest_checksums, read_split
from fraud_platform.registry.package import ModelPackage, read_package
from fraud_platform.streaming.parity import batch_features

TARGET = ROOT / "benchmarks" / "service.json"
VERSIONS = ("xgboost", "onnx", "batch", "batch-2ms")
# The normal load of ADR-014. The peak needs more than one pod, and belongs to level 3.
RATE = 50.0
LOADS: tuple[dict[str, Any], ...] = (
    *({"clients": clients, "rate": None} for clients in CLIENTS),
    {"clients": None, "rate": RATE},
)
# Validation rows on each side of a threshold and around it, only for the parity.
CLOSEST = 100
# Far above the cards of the dataset. Each row has a card of its own, with the history before it.
FIRST_CARD = 10**12
# CPUs and MB of the containers around the service. In the compose file they have no limit.
AROUND = {"client": (1.0, 256), "feast": (2.0, 1024), "redis": (0.5, 512)}
SERVICE, CLIENT = "service", "client"
STACK = """
services:
  redis:
    ports: !reset []
    cpus: {redis[0]}
    mem_limit: {redis[1]}m
  feast:
    ports: !override ["127.0.0.1::6566"]
    cpus: {feast[0]}
    mem_limit: {feast[1]}m
"""


@dataclass(frozen=True)
class Asked:
    """The requests with what the batch gives for each, and the histories that they need."""

    rows: list[dict[str, Any]]
    timed: int
    histories: list[CardHistory]


def chosen(scores: np.ndarray, thresholds: tuple[float, float]) -> np.ndarray:
    """The rows of level 1, and then the ones with the scores closest to each threshold."""
    spread = np.linspace(0, len(scores) - 1, ROWS).astype(int)
    close = [np.argsort(np.abs(scores - limit), kind="stable")[:CLOSEST] for limit in thresholds]
    return np.concatenate([spread, *close])


def recent(past: pd.DataFrame) -> pd.DataFrame:
    """Without most of what a history drops anyway, because building all of it takes a minute."""
    times = past[TRANSACTION_TIME]
    latest = times.iloc[-1]
    before = times[times < latest]
    first = latest if before.empty else min(before.iloc[-1], latest - LONGEST_WINDOW)
    kept: pd.DataFrame = past.loc[times >= first]
    return kept


def asked_rows(package: ModelPackage, train: pd.DataFrame, validation: pd.DataFrame) -> Asked:
    inputs = batch_features(train, validation).drop(columns=[TRANSACTION_ID, CARD_ID])
    scores = package.model.predict_proba(inputs)[:, 1]
    policy = package.policy
    places = chosen(scores, (policy.review, policy.decline))
    needed = [TRANSACTION_ID, CARD_ID, TRANSACTION_TIME, AMOUNT]
    joined = pd.concat([train[needed], validation[needed]], ignore_index=True)
    of_card = joined.groupby(CARD_ID).indices
    rows, histories = [], []
    for number, place in enumerate(places.tolist()):
        row, card = validation.iloc[place], FIRST_CARD + number
        before = of_card[row[CARD_ID]]
        past = joined.iloc[before[before < len(train) + place]]
        if not past.empty:
            histories += final_histories(recent(past).assign(**{CARD_ID: card}))
        rows.append(
            {
                "body": {
                    "transaction_id": row[TRANSACTION_ID],
                    "card_id": card,
                    "time": row[TRANSACTION_TIME].isoformat(),
                    "amount": float(row[AMOUNT]),
                    "category": row[CATEGORY],
                    "latitude": float(row[LATITUDE]),
                    "longitude": float(row[LONGITUDE]),
                    "merchant_latitude": float(row[MERCHANT_LATITUDE]),
                    "merchant_longitude": float(row[MERCHANT_LONGITUDE]),
                },
                "score": float(scores[place]),
                "decision": policy.decide(float(scores[place])).value,
            }
        )
    return Asked(rows, min(ROWS, len(rows)), histories)


@contextmanager
def private_stack(folder: Path) -> Iterator[tuple[str, str]]:
    """The network and the address of a copy of Redis and Feast, with volumes of its own."""
    changes = folder / "stack.yaml"
    changes.write_text(STACK.format(**AROUND), encoding="utf-8")
    project = f"fraud-benchmark-{uuid.uuid4().hex[:12]}"
    compose = (
        *("docker", "compose", "-p", project),
        *("-f", str(ROOT / "compose.yaml"), "-f", str(changes)),
    )
    try:
        output_of(*compose, "up", "--build", "--wait", "--wait-timeout", "120", "redis", "feast")
        yield f"{project}_default", f"http://{output_of(*compose, 'port', 'feast', '6566')}"
    finally:
        output_of(*compose, "down", "--volumes", "--timeout", "2")


def load(address: str, histories: list[CardHistory]) -> None:
    with OnlineStore(address, seconds=60) as store:
        for some in batched(histories, 50):
            store.write_many([StoredHistory(history, 1) for history in some])


def started(name: str, image: str, options: list[str], inside: list[str]) -> str:
    limits = (CPUS, MEMORY_MB) if name == SERVICE else AROUND[name]
    return output_of(
        *("docker", "run", "--detach", "--read-only", "--cap-drop", "ALL"),
        *("--cpus", str(limits[0]), "--memory", f"{limits[1]}m"),
        *("--volume", f"{ROOT / 'tools'}:/tools:ro", "--env", "PYTHONDONTWRITEBYTECODE=1"),
        *(*options, image, *inside),
    )


@contextmanager
def containers(
    image: str, network: str, requests: Path, key: str, is_patient: bool = False
) -> Iterator[Callable[..., Any]]:
    """The service and its callers, both idle. Gives a function that runs cases in them.

    A patient one is for the parity, where a late answer is not a wrong one and nothing is timed.
    """
    settings = {
        "STORE": "http://feast:6566",
        "KEYS": json.dumps({"benchmark": key}),
        # All the requests come from one caller, and its limit is not what is measured.
        "REQUESTS_PER_SECOND": "100000",
        "BURST": "100000",
        "DRAIN_SECONDS": "0",
        **({"STORE_SECONDS": "20", "DEADLINE_SECONDS": "40"} if is_patient else {}),
    }
    names = [f"--env=FRAUD_API_{name}={text}" for name, text in settings.items()]
    joined = ["--network", network]
    running: list[str] = []
    try:
        service = [*joined, "--network-alias", SERVICE, *names]
        running.append(started(SERVICE, image, service, ["python", "/tools/benchmark_control.py"]))
        client = [*joined, "--volume", f"{requests.parent}:/requests:ro"]
        running.append(started(CLIENT, image, client, ["sleep", "infinity"]))
        inside = ["python", "/tools/benchmark_client.py"]

        def run(
            work: str, cases: list[dict[str, Any]], seconds: float, is_over: Callable[[], bool]
        ) -> list[dict[str, Any]]:
            command = [
                *(*inside, work, f"/requests/{requests.name}", "--host", SERVICE, "--key", key),
                *("--cases", json.dumps(cases), "--seconds", str(seconds)),
                *(("--call-seconds", "50") if is_patient else ()),
            ]
            try:
                return run_inside(running[1], command, is_over)
            except SystemExit as error:
                logs = subprocess.run(
                    ["docker", "logs", "--tail", "20", running[0]],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=60,
                    check=False,
                )
                raise SystemExit(f"{error}\n{logs.stderr[-3000:]}") from None

        yield run
    finally:
        for container in running:
            output_of("docker", "rm", "--force", container)


def measured(
    image: str, asked: Asked, folder: Path, options: argparse.Namespace
) -> tuple[list[ServiceParity], Any]:
    requests = folder / "requests" / "requests.json"
    requests.parent.mkdir()
    # The containers have another user, and on Linux only the owner could open it.
    requests.parent.chmod(0o755)
    requests.write_text(
        json.dumps({"rows": asked.rows, "timed": asked.timed}), encoding="utf-8", newline="\n"
    )
    key = secrets.token_hex(32)
    with private_stack(folder) as (network, address):
        load(address, asked.histories)
        with containers(image, network, requests, key, is_patient=True) as run:
            cases = [{"version": version} for version in VERSIONS]
            found = run("parity", cases, options.seconds, lambda: False)
        parity = [ServiceParity.model_validate(one) for one in found]
        passed = [one.version for one in parity if one.passes]
        if BASE not in passed:
            raise SystemExit(f"The service does not give the scores of the batch\n{parity}")

        @contextmanager
        def ready() -> Iterator[RunRound]:
            with containers(image, network, requests, key) as run:
                yield lambda ordered, is_over: run("round", ordered, options.seconds, is_over)

        cases = [{"version": version, **some} for some in LOADS for version in passed]
        cpus = CPUS + sum(limits[0] for limits in AROUND.values())
        return parity, quiet_rounds(ready, cases, options.rounds, cpus, options.draft)


def summary_of(report: ServiceReport) -> list[str]:
    lines = [f"parity {one.version}: {one.passes}" for one in report.parity]
    for version in sorted({run.version for run in report.runs} - {BASE}):
        cpu, p95 = cpu_savings(report, version), p95_savings(report, version)
        lines.append(
            f"{version}: saves {min(cpu):.0%} to {max(cpu):.0%} of the CPU and "
            f"{min(p95):.0%} to {max(p95):.0%} of the P95. Enters: {enters(report, version)}"
        )
    return lines


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="the folder written by registry.pack")
    parser.add_argument("digest")
    parser.add_argument("--splits", type=Path, default=ROOT / "data/processed/sparkov")
    parser.add_argument("--seconds", type=float, default=10.0)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--draft", action="store_true", help="print the result and write nothing")
    options = parser.parse_args(arguments)
    changed = output_of("git", "status", "--porcelain", "--", ".", ":!benchmarks/service.json")
    if changed and not options.draft:
        raise SystemExit("Commit the changes first, because the result names the commit")

    image = build(options.package.resolve(), options.digest)
    checksums = manifest_checksums(options.splits, (TRAIN, VALIDATION))
    train, validation = (
        read_split(options.splits, name, checksums[name]) for name in (TRAIN, VALIDATION)
    )
    package = read_package(options.package, options.digest)
    asked = asked_rows(package, train, validation)
    with tempfile.TemporaryDirectory() as folder:
        parity, found = measured(image, asked, Path(folder), options)
    report = ServiceReport.model_validate(
        {
            "format": FORMAT,
            "level": "service",
            "commit": output_of("git", "rev-parse", "HEAD"),
            "image": image,
            "model_digest": options.digest,
            "machine": machine(),
            "limits": {"cpus": CPUS, "memory_mb": MEMORY_MB},
            "around": {
                name: {"cpus": cpus, "memory_mb": memory} for name, (cpus, memory) in AROUND.items()
            },
            "load": {
                "split": VALIDATION,
                "rows": asked.timed,
                "seconds_per_run": options.seconds,
                "rounds": options.rounds,
                "sample_seconds": SAMPLE_SECONDS,
            },
            "rounds": found.rounds,
            "discarded": found.discarded,
            "parity": parity,
            "runs": found.runs,
        }
    )
    text = report.model_dump_json(indent=2) + "\n"
    if options.draft:
        sys.stdout.write(text)
    else:
        TARGET.write_text(text, encoding="utf-8", newline="\n")
    sys.stderr.write("\n".join(summary_of(report)) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
