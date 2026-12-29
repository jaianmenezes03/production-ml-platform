"""Level 1 of the benchmarks of ADR-014, only the model, inside the image of the service.

Builds the image with a package, compares every validation row with the saved model, and then times
each version. Leave the machine free while it runs.
"""

import argparse
import json
import platform
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Collection, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from benchmark_report import (
    FORMAT,
    Background,
    Discarded,
    Parity,
    Report,
    RoundLoad,
    best_threads,
    is_peak,
    onnx_goes_on,
    savings,
    too_many,
)
from benchmark_worker import save_rows
from fraud_platform.features.schema import CARD_ID, TRANSACTION_ID
from fraud_platform.ingestion.splits import TRAIN, VALIDATION, manifest_checksums, read_split
from fraud_platform.streaming.parity import batch_features
from machine_load import LoadSampler, background_load

ROOT = Path(__file__).parents[1]
TARGET = ROOT / "benchmarks" / "model.json"
# Out of Git. compare_benchmark.py compares it with the committed one.
LOCAL = ROOT / "artifacts" / "benchmark-model.json"
SERVING = "fraud-platform/serving:benchmark"
IMAGE = "fraud-platform/serving-onnx:benchmark"
# The limits of a pod in deploy/fraud-api, because every level of the benchmarks uses the same.
CPUS, MEMORY_MB = 1.0, 512
# The parity is not timed, and keeps many more rows in memory.
PARITY_LIMITS = (2.0, 1024)
ROWS = 1000
# Containers for each version in the parity.
PARTS = 2
# The load is read this often during a round.
SAMPLE_SECONDS = 5.0
# The longest that a round can take.
ROUND_SECONDS = 600.0
# The longest wait for a quiet machine before a round, and between two readings of it.
QUIET_SECONDS, PAUSE_SECONDS = 600.0, 5.0
# How many of them run at once.
TOGETHER = 4
CLIENTS = (1, 2, 4)
# The saved model keeps the threads of the training.
FASTER = (("xgboost", 1), ("xgboost", 2), ("onnx", 1), ("onnx", 2))
VERSIONS: tuple[tuple[str, int | None], ...] = (
    ("saved", None),
    *FASTER,
)


def output_of(*command: str, seconds: float = 600) -> str:
    result = subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=seconds
    )
    if result.returncode:
        raise SystemExit(f"{command[0]} {command[1]} failed\n{result.stderr[-3000:]}")
    return result.stdout.strip()


def build(package: Path, digest: str) -> str:
    """The image by its own digest, so that every run uses the same one."""
    output_of(
        *("docker", "build", "--file", "src/fraud_platform/serving/Dockerfile"),
        *("--build-context", f"package={package}", "--build-arg", f"MODEL_DIGEST={digest}"),
        *("--tag", SERVING, "."),
    )
    output_of(
        *("docker", "build", "--build-arg", f"SERVING={SERVING}", "--tag", IMAGE, "benchmarks"),
    )
    return output_of("docker", "image", "inspect", "--format", "{{.Id}}", IMAGE)


def options_of(rows: Path, limits: tuple[float, int]) -> list[str]:
    cpus, memory = limits
    return [
        *("--read-only", "--cap-drop", "ALL", "--network", "none"),
        *("--cpus", str(cpus), "--memory", f"{memory}m"),
        *("--volume", f"{ROOT / 'tools'}:/tools:ro", "--volume", f"{rows.parent}:/rows:ro"),
        *("--env", "PYTHONDONTWRITEBYTECODE=1"),
    ]


@contextmanager
def idle_container(image: str, rows: Path) -> Iterator[str]:
    """Started before the load is read, because its start uses several CPUs of the machine."""
    limits = (CPUS, MEMORY_MB)
    options = options_of(rows, limits)
    container = output_of("docker", "run", "--detach", *options, image, "sleep", "infinity")
    try:
        yield container
    finally:
        output_of("docker", "rm", "--force", container)


def run_round(
    container: str,
    rows: Path,
    cases: list[dict[str, Any]],
    seconds: float,
    is_over: Callable[[], bool],
) -> list[dict[str, Any]]:
    """The cases one after the other. It gives nothing if `is_over` stops it before the end."""
    command = [
        *("python", "/tools/benchmark_worker.py", "round", "all", f"/rows/{rows.name}"),
        *("--seconds", str(seconds), "--cases", json.dumps(cases)),
    ]
    return run_inside(container, command, is_over)


def run_inside(
    container: str, inside: list[str], is_over: Callable[[], bool]
) -> list[dict[str, Any]]:
    """The JSON that a command writes in the container, or nothing if `is_over` stops it."""
    command = ["docker", "exec", container, *inside]
    limit = time.monotonic() + ROUND_SECONDS
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8"
    ) as process:
        while True:
            try:
                text, problem = process.communicate(timeout=1)
                break
            except subprocess.TimeoutExpired:
                if is_over():
                    # Stopping only the command here would leave the work going on in the container,
                    # and the load read after the round would include it.
                    output_of("docker", "kill", container)
                    process.kill()
                    return []
                if time.monotonic() > limit:
                    process.kill()
                    raise SystemExit("A round did not end in time") from None
    if process.returncode:
        raise SystemExit(f"A round failed\n{problem[-3000:]}")
    runs: list[dict[str, Any]] = json.loads(text)
    return runs


def work(
    image: str, rows: Path, *arguments: str, limits: tuple[float, int] = (CPUS, MEMORY_MB)
) -> dict[str, Any]:
    text = output_of(
        *("docker", "run", "--rm", *options_of(rows, limits), image),
        *("python", "/tools/benchmark_worker.py", *arguments[:2], f"/rows/{rows.name}"),
        *arguments[2:],
    )
    found: dict[str, Any] = json.loads(text)
    return found


def machine() -> dict[str, Any]:
    docker = json.loads(output_of("docker", "info", "--format", "{{json .}}"))
    return {
        "processor": platform.processor(),
        "system": f"{platform.system()} {platform.release()}",
        "docker": docker["ServerVersion"],
        "docker_cpus": docker["NCPU"],
        "docker_memory_mb": docker["MemTotal"] / 2**20,
    }


def compared(image: str, rows: Path) -> list[dict[str, Any]]:
    """Nothing is timed here, so the parts of the split can share the machine."""

    def compare(case: tuple[str, int, int]) -> dict[str, Any]:
        runtime, threads, part = case
        options = ["--threads", str(threads), "--part", str(part), "--parts", str(PARTS)]
        return work(image, rows, "parity", runtime, *options, limits=PARITY_LIMITS)

    cases = [(*version, part) for version in FASTER for part in range(PARTS)]
    with ThreadPoolExecutor(TOGETHER) as pool:
        found = list(pool.map(compare, cases))
    return [joined(found[start : start + PARTS]) for start in range(0, len(found), PARTS)]


def joined(parts: list[dict[str, Any]]) -> dict[str, Any]:
    counts = ("rows", "different_decisions", "exact_rows")
    return {
        "runtime": parts[0]["runtime"],
        "threads": parts[0]["threads"],
        **{name: sum(part[name] for part in parts) for name in counts},
        "largest_difference": max(part["largest_difference"] for part in parts),
    }


def write_rows(splits: Path, folder: Path) -> tuple[Path, Path]:
    """All the validation rows for the parity, and some over the whole period for the times."""
    checksums = manifest_checksums(splits, (TRAIN, VALIDATION))
    train, validation = (read_split(splits, name, checksums[name]) for name in (TRAIN, VALIDATION))
    features = batch_features(train, validation).drop(columns=[TRANSACTION_ID, CARD_ID])
    every, some = folder / "every.npz", folder / "some.npz"
    save_rows(every, features)
    save_rows(some, features.iloc[np.linspace(0, len(features) - 1, ROWS).astype(int)])
    return every, some


# Runs the cases, or gives nothing when the function that it receives finds too much load.
RunRound = Callable[[list[dict[str, Any]], Callable[[], bool]], list[dict[str, Any]]]


@dataclass
class Timed:
    runs: list[dict[str, Any]] = field(default_factory=list)
    rounds: list[RoundLoad] = field(default_factory=list)
    discarded: list[Discarded] = field(default_factory=list)


def read_load(own: Collection[str] = ()) -> Background:
    """`own` are the containers of the benchmark, which stay in the load of the machine."""
    found = Background.model_validate(background_load())
    others = {name: cpus for name, cpus in found.container_cpus.items() if name not in own}
    return found.model_copy(update={"container_cpus": others})


def wait_until_quiet(is_draft: bool, own: Collection[str] = ()) -> tuple[float, Background]:
    """How long it took, and the load at the end."""
    start = time.monotonic()
    while True:
        waited = time.monotonic() - start
        found = read_load(own)
        if found.is_quiet or is_draft:
            return waited, found
        if waited > QUIET_SECONDS:
            raise SystemExit(
                f"The machine was busy for {QUIET_SECONDS:g} seconds, so nothing is kept. "
                f"Wait, or use --draft\n{found.model_dump_json()}"
            )
        time.sleep(PAUSE_SECONDS)


def timed(
    image: str,
    rows: Path,
    versions: list[tuple[str, int | None]],
    seconds: float,
    rounds: int,
    is_draft: bool,
) -> Timed:
    cases = [
        {"runtime": runtime, "threads": threads, "clients": clients}
        for runtime, threads in versions
        for clients in CLIENTS
    ]

    @contextmanager
    def ready() -> Iterator[RunRound]:
        with idle_container(image, rows) as container:
            yield lambda ordered, is_over: run_round(container, rows, ordered, seconds, is_over)

    return quiet_rounds(ready, cases, rounds, CPUS, is_draft)


def quiet_rounds(
    ready: Callable[[], AbstractContextManager[RunRound]],
    cases: list[dict[str, Any]],
    rounds: int,
    cpus: float,
    is_draft: bool,
    own: Collection[str] = (),
) -> Timed:
    """A round with too much load around or during it is made again. A draft keeps every one.

    `ready` starts the containers before the load is read, and `cpus` is the most that they use.
    """
    result = Timed()
    for number in range(1, rounds + 1):
        # The other way round each time, so that a machine that gets slower is not one version.
        ordered = cases if number % 2 else cases[::-1]
        while True:
            with ready() as run:
                waited, before = wait_until_quiet(is_draft, own)
                with LoadSampler(SAMPLE_SECONDS) as sampler:

                    def is_over(
                        sampler: LoadSampler = sampler, before: Background = before
                    ) -> bool:
                        return not is_draft and is_peak(sampler.samples, cpus, before.of_cpus)

                    runs = run(ordered, is_over)
                after = read_load(own)
            load = RoundLoad(
                round=number,
                waited_seconds=waited,
                before=before,
                during_machine_cpus=sampler.samples,
                after=after,
            )
            # Only the load decides. Nobody looks at the runs here.
            reason = None if is_draft else load.problem(cpus)
            if reason is None:
                result.runs += [{**run, "round": number} for run in runs]
                result.rounds.append(load)
                sys.stderr.write(f"round {number} of {rounds}\n")
                break
            result.discarded.append(Discarded(**dict(load), reason=reason))
            sys.stderr.write(f"round {number} thrown away, load {reason} it\n")
            if too_many(result.discarded):
                loads = "\n".join(found.model_dump_json() for found in result.discarded)
                raise SystemExit(f"Too many rounds were thrown away, so nothing is kept\n{loads}")
    return result


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="the folder written by registry.pack")
    parser.add_argument("digest")
    parser.add_argument("--splits", type=Path, default=ROOT / "data/processed/sparkov")
    parser.add_argument("--seconds", type=float, default=3.0)
    parser.add_argument("--rounds", type=int, default=3)
    kept = parser.add_mutually_exclusive_group()
    kept.add_argument("--draft", action="store_true", help="print the result and write nothing")
    kept.add_argument("--official", action="store_true", help="replace the committed result")
    options = parser.parse_args(arguments)
    changed = output_of("git", "status", "--porcelain", "--", ".", ":!benchmarks/model.json")
    if changed and not options.draft:
        raise SystemExit("Commit the changes first, because the result names the commit")

    image = build(options.package.resolve(), options.digest)
    with tempfile.TemporaryDirectory() as folder:
        # The container has another user, and on Linux only the owner could open it.
        Path(folder).chmod(0o755)
        every, some = write_rows(options.splits, Path(folder))
        parity = compared(image, every)
        passed = {
            (one["runtime"], one["threads"]) for one in parity if Parity.model_validate(one).passes
        }
        versions = [version for version in VERSIONS if version[0] == "saved" or version in passed]
        found = timed(
            image, some, versions, options.seconds, options.rounds, is_draft=options.draft
        )
    report = Report.model_validate(
        {
            "format": FORMAT,
            "level": "model",
            "commit": output_of("git", "rev-parse", "HEAD"),
            "image": image,
            "model_digest": options.digest,
            "machine": machine(),
            "limits": {"cpus": CPUS, "memory_mb": MEMORY_MB},
            "load": {
                "split": VALIDATION,
                "rows": ROWS,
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
        target = TARGET if options.official else LOCAL
        target.parent.mkdir(exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        sys.stderr.write(f"written to {target}\n")
    summary = [f"parity {one.runtime} {one.threads}: {one.passes}" for one in report.parity]
    if {"xgboost", "onnx"} <= {run.runtime for run in report.runs}:
        summary += [
            f"best threads: xgboost {best_threads(report.runs, 'xgboost')}, "
            f"onnx {best_threads(report.runs, 'onnx')}",
            f"CPU saved by ONNX Runtime: {min(savings(report)):.0%} to {max(savings(report)):.0%}",
            f"ONNX Runtime goes on to level 2: {onnx_goes_on(report)}",
        ]
    sys.stderr.write("\n".join(summary) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
