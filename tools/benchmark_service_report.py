"""The format of the benchmark of the API, and the second half of the rule of ADR-014."""

from collections.abc import Callable
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from benchmark_report import (
    MIN_ROUNDS,
    SAVING,
    SCORE_TOLERANCE,
    Count,
    Discarded,
    Limits,
    Machine,
    Part,
    Positive,
    RoundLoad,
    Sha256,
    require_loads,
)

FORMAT = 1
# From ADR-014, in every run.
FASTER = 0.1
# How far the sum of the parts can be from the total, from the plan of Phase 4.
PARTS_TOLERANCE = 0.05
BASE = "xgboost"
Version = Literal["xgboost", "onnx", "batch", "batch-2ms"]
Name = Literal[
    "access",
    "body",
    "validation",
    "waiting",
    "store",
    "features",
    "score",
    "decision",
    "return",
    "answer",
    "log",
]
Zero = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Whole = Annotated[int, Field(ge=0)]


class ServiceLoad(Part):
    split: Literal["validation"]
    # The same rows as level 1.
    rows: Count
    seconds_per_run: Positive
    rounds: Annotated[int, Field(ge=MIN_ROUNDS)]
    sample_seconds: Positive


class ServiceParity(Part):
    """Through the API, with several callers. The timed rows and the closest to each threshold."""

    version: Version
    rows: Count
    different_decisions: Whole
    largest_difference: Zero
    rows_per_batch: Positive | None

    @property
    def passes(self) -> bool:
        return self.different_decisions == 0 and self.largest_difference <= SCORE_TOLERANCE


class ServiceRun(Part):
    """One process of the service. The times are of the predictions that were answered."""

    version: Version
    # One of them. Clients that ask again at once, or requests per second that never wait.
    clients: Count | None
    rate: Positive | None
    round: Count
    predictions: Count
    # By the code of the service, or "timeout" and "connection".
    failures: dict[str, Count]
    # Of the first 200 requests to a new process, which are not timed.
    warm_up_failures: dict[str, Count]
    seconds: Positive
    per_second: Positive
    # Seen by the caller.
    p50_ms: Positive
    p95_ms: Positive
    p99_ms: Positive
    longest_ms: Positive
    mean_ms: Positive
    # Seen by the service, from the end of the headers to the line of the log.
    service_mean_ms: Positive
    parts_ms: dict[Name, Zero]
    # Of the store, over 50 ms.
    slow_reads: Whole
    cpu_seconds_per_prediction: Positive
    cpus_used: Positive
    peak_memory_mb: Positive
    rows_per_batch: Positive | None

    @property
    def load(self) -> tuple[int | None, float | None]:
        return self.clients, self.rate

    @model_validator(mode="after")
    def _adds_up(self) -> Self:
        if (self.clients is None) == (self.rate is None):
            raise ValueError("A run has clients or a rate")
        apart = abs(sum(self.parts_ms.values()) - self.service_mean_ms)
        if apart > PARTS_TOLERANCE * self.service_mean_ms:
            raise ValueError("The parts do not add up to the total")
        return self


class ServiceReport(Part):
    format: Literal[1]
    level: Literal["service"]
    commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    image: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    model_digest: Sha256
    machine: Machine
    limits: Limits
    # The other containers of the benchmark.
    around: dict[str, Limits]
    load: ServiceLoad
    rounds: list[RoundLoad]
    discarded: list[Discarded]
    parity: list[ServiceParity]
    runs: list[ServiceRun]

    @property
    def cpus(self) -> float:
        """The most that the whole benchmark can use."""
        return self.limits.cpus + sum(limits.cpus for limits in self.around.values())

    @model_validator(mode="after")
    def _complete(self) -> Self:
        compared = [found.version for found in self.parity]
        if len(compared) != len(set(compared)):
            raise ValueError("A version has its parity more than once")
        if not {run.version for run in self.runs} <= {
            found.version for found in self.parity if found.passes
        }:
            raise ValueError("A version that did not pass the parity is not timed")
        require_loads(self.rounds, self.discarded, self.load.rounds, self.cpus)
        cases = [(run.version, run.load, run.round) for run in self.runs]
        wanted = {
            (version, load, number)
            for version in {run.version for run in self.runs} | {BASE}
            for load in {run.load for run in self.runs}
            for number in range(1, self.load.rounds + 1)
        }
        if len(cases) != len(set(cases)) or set(cases) != wanted:
            raise ValueError("Each version needs every load in every round")
        return self

    @property
    def is_quiet(self) -> bool:
        return all(load.before.is_quiet and load.problem(self.cpus) is None for load in self.rounds)


def savings(
    report: ServiceReport, version: str, cost: Callable[[ServiceRun], float]
) -> list[float]:
    """The share that a version saves in each load and round, against XGBoost in the same one."""
    base = {(run.load, run.round): cost(run) for run in report.runs if run.version == BASE}
    return [
        1 - cost(run) / base[run.load, run.round] for run in report.runs if run.version == version
    ]


def cpu_savings(report: ServiceReport, version: str) -> list[float]:
    return savings(report, version, lambda run: run.cpu_seconds_per_prediction)


def p95_savings(report: ServiceReport, version: str) -> list[float]:
    return savings(report, version, lambda run: run.p95_ms)


def enters(report: ServiceReport, version: str) -> bool:
    """ONNX Runtime had the half of the CPU in level 1. For micro-batching this is the first one."""
    runs = [run for run in report.runs if run.version == version]
    if not runs or any(run.failures for run in runs):
        return False
    is_cheaper = version == "onnx" or min(cpu_savings(report, version)) >= SAVING
    return is_cheaper and min(p95_savings(report, version)) >= FASTER
