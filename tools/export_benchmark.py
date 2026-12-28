"""The benchmark of the model for the console, from the file that `benchmark_model.py` wrote."""

import argparse
import logging
import sys
from collections.abc import Iterable
from pathlib import Path
from statistics import median
from typing import Any

from pydantic import ValidationError

from benchmark_model import TARGET
from benchmark_report import SAVING, Report, Run, best_threads, onnx_goes_on, savings
from fraud_platform.registry.export import ExportRefusedError, write_history

KIND = "fraud-platform-model-benchmark"
SCHEMA_VERSION = 1
OUTPUT = Path(__file__).parents[1] / "frontend/src/evidence/history-benchmark.json"

logger = logging.getLogger(__name__)


def _spread(values: Iterable[float]) -> dict[str, float]:
    found = list(values)
    return {"median": median(found), "lowest": min(found), "highest": max(found)}


def _case(runs: list[Run]) -> dict[str, Any]:
    """One version under one load, over its rounds."""
    first = runs[0]
    return {
        "runtime": first.runtime,
        "threads": first.threads,
        "clients": first.clients,
        "cpu_ms": _spread(run.cpu_seconds_per_prediction * 1000 for run in runs),
        "p50_ms": _spread(run.p50_ms for run in runs),
        "p95_ms": _spread(run.p95_ms for run in runs),
        "p99_ms": _spread(run.p99_ms for run in runs),
        "per_second": _spread(run.per_second for run in runs),
        "peak_memory_mb": _spread(run.peak_memory_mb for run in runs),
    }


def build_benchmark(report: Report) -> dict[str, Any]:
    if not report.is_quiet:
        raise ExportRefusedError("The machine was busy during the benchmark")
    cases: dict[tuple[str, int | None, int], list[Run]] = {}
    for run in report.runs:
        cases.setdefault((run.runtime, run.threads, run.clients), []).append(run)
    if {runtime for runtime, _, _ in cases} != {"saved", "xgboost", "onnx"}:
        raise ExportRefusedError("The benchmark does not have the three versions")
    saved = savings(report)
    return {
        "kind": KIND,
        "schema_version": SCHEMA_VERSION,
        "commit": report.commit,
        "image": report.image,
        "model_digest": report.model_digest,
        "machine": report.machine.model_dump(include={"processor", "system", "docker"}),
        "limits": report.limits.model_dump(),
        "load": report.load.model_dump(include={"split", "rows", "seconds_per_run", "rounds"}),
        "parity": [found.model_dump() for found in report.parity],
        "chosen_threads": {
            runtime: best_threads(report.runs, runtime) for runtime in ("saved", "xgboost", "onnx")
        },
        "onnx_rule": {
            "required_saving": SAVING,
            "lowest_saving": min(saved),
            "highest_saving": max(saved),
            "passed": onnx_goes_on(report),
        },
        "cases": [_case(runs) for runs in cases.values()],
    }


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=TARGET)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    options = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        benchmark = build_benchmark(Report.model_validate_json(options.source.read_bytes()))
        write_history(benchmark, options.output)
    except (ExportRefusedError, OSError, ValidationError) as error:
        logger.error("%s", error)
        return 1
    logger.info("%d cases in %s", len(benchmark["cases"]), options.output)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
