"""Runs inside the image for `benchmark_model`. Compares or times one way to run the model."""

import argparse
import gc
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from importlib import import_module
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from fraud_platform.features.schema import CATEGORIES, CATEGORY
from fraud_platform.registry.package import ModelPackage, read_package
from fraud_platform.serving.prediction import COLUMN_TYPES, NativeXGBoost, Predictor
from onnx_trees import OnnxTrees

# "saved" is the model exactly as scikit-learn runs it, with the threads of the training.
RUNTIMES = ("saved", "xgboost", "onnx")
WARM_UPS = 100
SECONDS = 60.0


class Candidate(Predictor):
    """The service with another way to run the trees, or with the saved model for None."""

    def __init__(self, package: ModelPackage, native: NativeXGBoost | None) -> None:
        super().__init__(package)
        self._native = native


def candidate(package: ModelPackage, runtime: str, threads: int) -> Candidate:
    builders: Mapping[str, Callable[[], NativeXGBoost | None]] = {
        "saved": lambda: None,
        "xgboost": lambda: NativeXGBoost(package, threads),
        "onnx": lambda: OnnxTrees(package, threads),
    }
    return Candidate(package, builders[runtime]())


def save_rows(path: Path, features: pd.DataFrame) -> None:
    """Without pickle or Parquet, which the image cannot read."""
    columns: dict[str, Any] = {
        str(name): features[name].to_numpy(dtype="U" if name == CATEGORY else None)
        for name in features
    }
    np.savez(path, **columns)


def load_rows(path: Path, columns: Mapping[str, str]) -> pd.DataFrame:
    with np.load(path, allow_pickle=False) as rows:
        return pd.DataFrame(
            {
                name: pd.Series(rows[name], dtype=COLUMN_TYPES[kind])
                for name, kind in columns.items()
            }
        )


def extremes(row: pd.DataFrame) -> pd.DataFrame:
    """One value of a real row changed at a time, to the limits and to missing."""
    # Pandas joins by the index, so another one would turn every new value into a missing one.
    row = row.reset_index(drop=True)
    changed = [row.assign(**{CATEGORY: pd.Series([name], dtype="str")}) for name in CATEGORIES]
    for name, kind in row.dtypes.items():
        limits: dict[str, list[float]] = {"f": [5e-324, 1e300, float("nan")], "i": [0, 2**31 - 1]}
        for value in limits.get(kind.kind, []):
            changed.append(row.assign(**{str(name): pd.Series([value], dtype=kind)}))
    return pd.concat(changed, ignore_index=True)


def parity(
    package: ModelPackage, runtime: str, rows: pd.DataFrame, threads: int = 1
) -> dict[str, Any]:
    """One row at a time against the saved model."""
    rows = pd.concat([rows, extremes(rows.head(1))], ignore_index=True)
    expected = package.model.predict_proba(rows)[:, 1]
    trees = {"xgboost": NativeXGBoost, "onnx": OnnxTrees}[runtime](package, threads)
    values = zip(*(rows[name].tolist() for name in rows), strict=True)
    found = np.array([trees.score(row) for row in values])
    decide = package.policy.decide
    return {
        "runtime": runtime,
        "threads": threads,
        "rows": len(rows),
        "different_decisions": sum(
            decide(a) != decide(b) for a, b in zip(found.tolist(), expected.tolist(), strict=True)
        ),
        # NaN is not equal to anything, so a missing score is never hidden.
        "exact_rows": int((found == expected).sum()),
        "largest_difference": float(np.abs(found - expected).max()),
    }


def measure(
    predictor: Predictor, rows: list[pd.DataFrame], clients: int, seconds: float
) -> dict[str, Any]:
    """Every client is a thread that asks again as soon as it has the answer."""
    if len(rows) < clients:
        raise ValueError("Each client needs a row of its own")
    began: list[float] = []

    def begin() -> None:
        began.extend([time.perf_counter(), time.process_time()])

    # The clock starts before the first client is let go, so no work is left out.
    together = threading.Barrier(clients + 1, action=begin)
    times: list[list[float]] = [[] for _ in range(clients)]
    failures: list[BaseException] = []

    def endless(client: int) -> Iterator[pd.DataFrame]:
        while True:
            yield from rows[client::clients]

    def ask(client: int) -> None:
        try:
            some = endless(client)
            for _ in range(WARM_UPS):
                predictor.score(next(some))
            together.wait(SECONDS)
            limit = time.perf_counter() + seconds
            before = time.perf_counter()
            while before < limit:
                predictor.score(next(some))
                now = time.perf_counter()
                times[client].append(now - before)
                before = now
        except BaseException as error:
            failures.append(error)
            together.abort()

    # As the service does before it is ready.
    gc.collect()
    gc.freeze()
    threads = [
        threading.Thread(target=ask, args=(client,), daemon=True) for client in range(clients)
    ]
    for thread in threads:
        thread.start()
    try:
        together.wait(SECONDS)
    except threading.BrokenBarrierError:
        raise RuntimeError("A client could not start") from next(iter(failures), None)
    for thread in threads:
        thread.join()
    passed, used = time.perf_counter() - began[0], time.process_time() - began[1]
    if failures:
        raise RuntimeError("A prediction failed, so the times mean nothing") from failures[0]
    every = np.concatenate([np.array(some) for some in times]) * 1000
    p50, p95, p99 = np.percentile(every, [50, 95, 99])
    return {
        "predictions": every.size,
        "seconds": passed,
        "per_second": every.size / passed,
        "p50_ms": float(p50),
        "p95_ms": float(p95),
        "p99_ms": float(p99),
        "cpu_seconds_per_prediction": used / every.size,
        "cpus_used": used / passed,
    }


def measure_round(rows: Path, cases: list[dict[str, Any]], seconds: float) -> list[Any]:
    """Each case in a process of its own, one after the other, and all in the same container.

    Starting a container uses several CPUs of the machine, so none starts during a round.
    """
    found = []
    for case in cases:
        options = ["--clients", str(case["clients"]), "--seconds", str(seconds)]
        if case["threads"]:
            options += ["--threads", str(case["threads"])]
        command = [sys.executable, __file__, "measure", case["runtime"], str(rows), *options]
        text = subprocess.run(command, stdout=subprocess.PIPE, text=True, check=True).stdout
        found.append({**case, **json.loads(text)})
    return found


def peak_memory_mb() -> float:
    """Only on Linux, where the image runs."""
    usage = import_module("resource")
    peak: int = usage.getrusage(usage.RUSAGE_SELF).ru_maxrss
    return peak / 1024


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", choices=["parity", "measure", "round"])
    parser.add_argument("runtime", choices=[*RUNTIMES, "all"])
    parser.add_argument("rows", type=Path)
    parser.add_argument("--part", type=int, default=0)
    parser.add_argument("--parts", type=int, default=1)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--clients", type=int, default=1)
    parser.add_argument("--seconds", type=float, default=3.0)
    parser.add_argument("--cases", type=json.loads, help="a JSON list, only for a round")
    options = parser.parse_args(arguments)
    if options.work == "round":
        runs = measure_round(options.rows, options.cases, options.seconds)
        sys.stdout.write(json.dumps(runs) + "\n")
        return 0
    package = read_package(Path(os.environ["FRAUD_API_PACKAGE"]), os.environ["FRAUD_API_DIGEST"])
    rows = load_rows(options.rows, package.columns)
    if options.work == "parity":
        some = rows.iloc[options.part :: options.parts]
        result = parity(package, options.runtime, some, options.threads)
    else:
        predictor = candidate(package, options.runtime, options.threads)
        singles = [rows.iloc[[number]].reset_index(drop=True) for number in range(len(rows))]
        result = measure(predictor, singles, options.clients, options.seconds)
        result["peak_memory_mb"] = peak_memory_mb()
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
