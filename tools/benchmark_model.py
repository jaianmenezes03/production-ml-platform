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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from benchmark_report import (
    FORMAT,
    Background,
    Parity,
    Report,
    best_threads,
    onnx_goes_on,
    savings,
)
from benchmark_worker import save_rows
from fraud_platform.features.schema import CARD_ID, TRANSACTION_ID
from fraud_platform.ingestion.splits import TRAIN, VALIDATION, manifest_checksums, read_split
from fraud_platform.streaming.parity import batch_features
from machine_load import background_load

ROOT = Path(__file__).parents[1]
TARGET = ROOT / "benchmarks" / "model.json"
SERVING = "fraud-platform/serving:benchmark"
IMAGE = "fraud-platform/serving-onnx:benchmark"
# The limits of a pod in deploy/fraud-api, because every level of the benchmarks uses the same.
CPUS, MEMORY_MB = 1.0, 512
# The parity is not timed, and keeps many more rows in memory.
PARITY_LIMITS = (2.0, 1024)
ROWS = 1000
# Containers for each version in the parity.
PARTS = 2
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


def work(
    image: str, rows: Path, *arguments: str, limits: tuple[float, int] = (CPUS, MEMORY_MB)
) -> dict[str, Any]:
    cpus, memory = limits
    text = output_of(
        *("docker", "run", "--rm", "--read-only", "--cap-drop", "ALL", "--network", "none"),
        *("--cpus", str(cpus), "--memory", f"{memory}m"),
        *("--volume", f"{ROOT / 'tools'}:/tools:ro", "--volume", f"{rows.parent}:/rows:ro"),
        *("--env", "PYTHONDONTWRITEBYTECODE=1", image),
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


def require_quiet(found: Background) -> None:
    if not found.is_quiet:
        raise SystemExit(
            "The machine is busy, so nothing is kept. Use --draft or wait\n"
            + found.model_dump_json()
        )


def write_rows(splits: Path, folder: Path) -> tuple[Path, Path]:
    """All the validation rows for the parity, and some over the whole period for the times."""
    checksums = manifest_checksums(splits, (TRAIN, VALIDATION))
    train, validation = (read_split(splits, name, checksums[name]) for name in (TRAIN, VALIDATION))
    features = batch_features(train, validation).drop(columns=[TRANSACTION_ID, CARD_ID])
    every, some = folder / "every.npz", folder / "some.npz"
    save_rows(every, features)
    save_rows(some, features.iloc[np.linspace(0, len(features) - 1, ROWS).astype(int)])
    return every, some


def timed(
    image: str, rows: Path, versions: list[tuple[str, int | None]], seconds: float, rounds: int
) -> tuple[list[Any], list[Any]]:
    """The runs, and what else the machine was doing before each round and after the last."""
    cases = [(*version, clients) for version in versions for clients in CLIENTS]
    runs, background = [], []
    for number in range(1, rounds + 1):
        background.append(background_load())
        # The other way round each time, so that a machine that gets slower is not one version.
        for runtime, threads, clients in cases if number % 2 else cases[::-1]:
            options = ["--clients", str(clients), "--seconds", str(seconds)]
            if threads:
                options += ["--threads", str(threads)]
            found = work(image, rows, "measure", runtime, *options)
            case = {"runtime": runtime, "threads": threads, "clients": clients, "round": number}
            runs.append(case | found)
        sys.stderr.write(f"round {number} of {rounds}\n")
    background.append(background_load())
    return runs, background


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="the folder written by registry.pack")
    parser.add_argument("digest")
    parser.add_argument("--splits", type=Path, default=ROOT / "data/processed/sparkov")
    parser.add_argument("--seconds", type=float, default=3.0)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--draft", action="store_true", help="print the result and write nothing")
    options = parser.parse_args(arguments)
    changed = output_of("git", "status", "--porcelain", "--", ".", ":!benchmarks/model.json")
    if changed and not options.draft:
        raise SystemExit("Commit the changes first, because the result names the commit")

    if not options.draft:
        require_quiet(Background.model_validate(background_load()))
    image = build(options.package.resolve(), options.digest)
    with tempfile.TemporaryDirectory() as folder:
        # The container has another user, and on Linux only the owner could open it.
        Path(folder).chmod(0o755)
        every, some = write_rows(options.splits, Path(folder))
        parity = compared(image, every)
        passed = {
            (found["runtime"], found["threads"])
            for found in parity
            if Parity.model_validate(found).passes
        }
        versions = [version for version in VERSIONS if version[0] == "saved" or version in passed]
        runs, background = timed(image, some, versions, options.seconds, options.rounds)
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
            },
            "background": background,
            "parity": parity,
            "runs": runs,
        }
    )
    text = report.model_dump_json(indent=2) + "\n"
    if not options.draft:
        for found in report.background:
            require_quiet(found)
    if options.draft:
        sys.stdout.write(text)
    else:
        TARGET.write_text(text, encoding="utf-8", newline="\n")
    summary = [f"parity {found.runtime} {found.threads}: {found.passes}" for found in report.parity]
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
