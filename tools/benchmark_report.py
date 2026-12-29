"""The format of the benchmark of the model, and the rule of ADR-014 for ONNX Runtime."""

from collections.abc import Iterable
from statistics import median
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

# The first one had the load only between the rounds. It is kept for model-2-cpus.json.
FORMAT = 2
# From ADR-014. The score, and the CPU that ONNX Runtime has to save in every run.
SCORE_TOLERANCE = 1e-6
SAVING = 0.2
MIN_ROUNDS = 3
# The most that everything else can use for a result that is kept. The CPUs of all the other
# containers, and the share of the whole machine.
MAX_CONTAINERS, MAX_SHARE = 0.5, 0.25
# The CPU that more threads have to save to be worth it.
THREAD_SAVING = 0.05
# How many times a round can be thrown away because of the load, and all the rounds together.
MAX_DISCARDS, MAX_ALL_DISCARDS = 3, 6
Reason = Literal["during", "after"]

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
    sample_seconds: Positive | None = None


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


class RoundLoad(Part):
    """The load around one try of a round. It has no times of the model on purpose.

    So what is thrown away can only be chosen by the load, and never by the result.
    """

    round: Count
    # For the machine to get quiet. Nothing was timed in it.
    waited_seconds: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    before: Background
    # The whole machine, also with the benchmark, every `sample_seconds`.
    during_machine_cpus: Annotated[
        list[Annotated[float, Field(ge=0, allow_inf_nan=False)]], Field(min_length=1)
    ]
    after: Background

    def problem(self, benchmark_cpus: float) -> Reason | None:
        """The benchmark counts as the most that its container can use."""
        if is_peak(self.during_machine_cpus, benchmark_cpus, self.before.of_cpus):
            return "during"
        return None if self.after.is_quiet else "after"


class Discarded(RoundLoad):
    reason: Reason


def is_peak(samples: Iterable[float], benchmark_cpus: float, of_cpus: int) -> bool:
    return any(sample - benchmark_cpus > MAX_SHARE * of_cpus for sample in samples)


def too_many(discarded: Iterable[RoundLoad]) -> bool:
    numbers = [load.round for load in discarded]
    most = max((numbers.count(number) for number in numbers), default=0)
    return most > MAX_DISCARDS or len(numbers) > MAX_ALL_DISCARDS


INCOMPLETE = "The load of the machine is needed for every round"


def require_loads(
    kept: list[RoundLoad], discarded: list[Discarded], rounds: int, benchmark_cpus: float
) -> None:
    if [load.round for load in kept] != list(range(1, rounds + 1)):
        raise ValueError(INCOMPLETE)
    for load in discarded:
        if load.round > rounds or load.reason != load.problem(benchmark_cpus):
            raise ValueError("A round was thrown away without a reason in its load")
    if too_many(discarded):
        raise ValueError("Too many rounds were thrown away")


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
    format: Literal[1, 2]
    level: Literal["model"]
    commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    image: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    model_digest: Sha256
    machine: Machine
    limits: Limits
    load: Load
    # Only in the first format. Before each round, and after the last one.
    background: list[Background] | None = None
    # The tries that were kept, and the ones that were not.
    rounds: list[RoundLoad] | None = None
    discarded: list[Discarded] | None = None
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
        self._require_loads()
        cases = [(run.runtime, run.threads, run.clients, run.round) for run in self.runs]
        rounds = range(1, self.load.rounds + 1)
        wanted = {(*case[:3], number) for case in cases for number in rounds}
        if len(cases) != len(set(cases)) or set(cases) != wanted:
            raise ValueError("Each case needs one run in every round")
        return self

    def _require_loads(self) -> None:
        if self.format == 1:
            is_complete = (
                self.background is not None
                and len(self.background) == self.load.rounds + 1
                and self.rounds is None
                and self.discarded is None
            )
        else:
            is_complete = (
                self.background is None
                and self.load.sample_seconds is not None
                and self.rounds is not None
                and self.discarded is not None
            )
        if not is_complete:
            raise ValueError(INCOMPLETE)
        if self.rounds is not None:
            require_loads(self.rounds, self.discarded or [], self.load.rounds, self.limits.cpus)

    @property
    def is_quiet(self) -> bool:
        """If nothing else used too much of the machine in what was kept."""
        if self.background is not None:
            return all(load.is_quiet for load in self.background)
        return all(
            load.before.is_quiet and load.problem(self.limits.cpus) is None
            for load in self.rounds or []
        )


def best_threads(runs: Iterable[Run], runtime: str) -> int | None:
    """The fewest threads that use almost the least CPU for each prediction, over every load.

    XGBoost never starts more threads than the CPUs of its container. With one CPU, one and two
    threads are the same work, and only noise would choose between them.
    """
    costs: dict[int | None, list[float]] = {}
    for run in runs:
        if run.runtime == runtime:
            costs.setdefault(run.threads, []).append(run.cpu_seconds_per_prediction)
    if not costs:
        raise ValueError(f"There are no runs of {runtime}")
    medians = {threads: median(found) for threads, found in costs.items()}
    enough = min(medians.values()) / (1 - THREAD_SAVING)
    return min(
        (threads for threads, cost in medians.items() if cost <= enough),
        key=lambda threads: threads or 0,
    )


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
