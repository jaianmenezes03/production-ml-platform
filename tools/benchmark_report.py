"""The format of the benchmark of the model, and the rule of ADR-014 for ONNX Runtime."""

from collections.abc import Iterable
from statistics import median
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

FORMAT = 1
# From ADR-014. The score, and the CPU that ONNX Runtime has to save in every run.
SCORE_TOLERANCE = 1e-6
SAVING = 0.2
MIN_ROUNDS = 3
# The most that everything else can use for a result that is kept. The CPUs of all the other
# containers, and the share of the whole machine.
MAX_CONTAINERS, MAX_SHARE = 0.5, 0.25

Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=1)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Machine(Part):
    processor: str
    system: str
    docker: str
    docker_cpus: Count
    docker_memory_mb: Positive


class Limits(Part):
    """Of each container that is timed."""

    cpus: Positive
    memory_mb: Count


class Load(Part):
    split: Literal["validation"]
    rows: Count
    seconds_per_run: Positive
    rounds: Annotated[int, Field(ge=MIN_ROUNDS)]


class Background(Part):
    """What the rest of the machine used, in CPUs, while nothing was timed.

    `machine_cpus` has every program, also the containers.
    """

    container_cpus: dict[str, Annotated[float, Field(ge=0, allow_inf_nan=False)]]
    machine_cpus: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    of_cpus: Count

    @property
    def is_quiet(self) -> bool:
        containers = sum(self.container_cpus.values())
        return containers <= MAX_CONTAINERS and self.machine_cpus <= MAX_SHARE * self.of_cpus


class Parity(Part):
    runtime: Literal["xgboost", "onnx"]
    threads: Count
    rows: Count
    different_decisions: Annotated[int, Field(ge=0)]
    exact_rows: Annotated[int, Field(ge=0)]
    largest_difference: Annotated[float, Field(ge=0, allow_inf_nan=False)]

    @property
    def passes(self) -> bool:
        return self.different_decisions == 0 and self.largest_difference <= SCORE_TOLERANCE


class Run(Part):
    """One container. A failed prediction stops the benchmark, so there are no errors to count.

    Timeouts and rejections do not exist without the service, and come in level 2.
    """

    runtime: Literal["saved", "xgboost", "onnx"]
    # None is what the training left in the model.
    threads: Count | None
    clients: Count
    round: Count
    predictions: Count
    seconds: Positive
    per_second: Positive
    p50_ms: Positive
    p95_ms: Positive
    p99_ms: Positive
    cpu_seconds_per_prediction: Positive
    cpus_used: Positive
    peak_memory_mb: Positive


class Report(Part):
    format: Literal[1]
    level: Literal["model"]
    commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    image: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    model_digest: Sha256
    machine: Machine
    limits: Limits
    load: Load
    # Before each round, and after the last one.
    background: list[Background]
    parity: list[Parity]
    runs: list[Run]

    @model_validator(mode="after")
    def _complete(self) -> Self:
        compared = [(found.runtime, found.threads) for found in self.parity]
        if len(compared) != len(set(compared)):
            raise ValueError("A version has its parity more than once")
        passed = {(found.runtime, found.threads) for found in self.parity if found.passes}
        timed = {(run.runtime, run.threads) for run in self.runs if run.runtime != "saved"}
        if not timed <= passed:
            raise ValueError("A version that did not pass the parity is not timed")
        if len(self.background) != self.load.rounds + 1:
            raise ValueError("The load of the machine is needed around every round")
        cases = [(run.runtime, run.threads, run.clients, run.round) for run in self.runs]
        rounds = range(1, self.load.rounds + 1)
        wanted = {(*case[:3], number) for case in cases for number in rounds}
        if len(cases) != len(set(cases)) or set(cases) != wanted:
            raise ValueError("Each case needs one run in every round")
        return self


def best_threads(runs: Iterable[Run], runtime: str) -> int | None:
    """The number of threads with the least CPU for each prediction, over every load."""
    costs: dict[int | None, list[float]] = {}
    for run in runs:
        if run.runtime == runtime:
            costs.setdefault(run.threads, []).append(run.cpu_seconds_per_prediction)
    if not costs:
        raise ValueError(f"There are no runs of {runtime}")
    return min(costs, key=lambda threads: median(costs[threads]))


def savings(report: Report) -> list[float]:
    """The share of CPU that ONNX Runtime saves in each round and load, each at its best."""
    costs = {
        (run.runtime, run.clients, run.round): run.cpu_seconds_per_prediction
        for runtime in ("xgboost", "onnx")
        for run in report.runs
        if run.runtime == runtime and run.threads == best_threads(report.runs, runtime)
    }
    return [
        1 - costs["onnx", clients, number] / cost
        for (runtime, clients, number), cost in costs.items()
        if runtime == "xgboost"
    ]


def onnx_goes_on(report: Report) -> bool:
    """To the benchmark of the API, which has the second half of the rule."""
    return "onnx" in {run.runtime for run in report.runs} and min(savings(report)) >= SAVING
