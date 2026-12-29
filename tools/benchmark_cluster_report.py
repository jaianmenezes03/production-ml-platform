"""The settings and the format of the load test in the cluster, with the limits of ADR-014."""

from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import Field, model_validator

from benchmark_report import (
    MIN_ROUNDS,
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
# From ADR-014. The times are seen by the caller.
P95_MS, P99_MS = 50.0, 100.0
MAX_FAILED, MAX_FAILED_AFTER_KILL = 0.001, 0.01
# The one of `around` that asks. It is not part of the service.
CLIENT = "client"
Event = Literal["update", "removal", "kill"]
Whole = Annotated[int, Field(ge=0)]
Name = Annotated[str, Field(pattern=r"^[a-z][a-z-]*$")]


class Case(Part):
    name: Name
    # None is automatic scaling.
    pods: Count | None
    rate: Count
    # Seconds at the same rate that are not judged, and then the ones that are.
    settle: Count
    seconds: Count
    event: Event | None


class LoadSettings(Part):
    image: Annotated[str, Field(pattern=r"^\S+@sha256:[0-9a-f]{64}$")]
    rounds: Annotated[int, Field(ge=MIN_ROUNDS)]
    cases: Annotated[list[Case], Field(min_length=1)]

    @model_validator(mode="after")
    def _different_names(self) -> Self:
        names = [case.name for case in self.cases]
        if len(names) != len(set(names)):
            raise ValueError("Two cases have the same name")
        return self


def read_settings(path: Path) -> LoadSettings:
    return LoadSettings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


class Use(Part):
    """Of one container in the judged time. The peak of the memory is since it started."""

    cpu_seconds: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    peak_memory_mb: Positive


class PodUse(Use):
    """One that started inside the judged time counts from its start."""

    answered: Whole


class ClusterRun(Part):
    """What the callers saw in the judged time of one case."""

    case: Name
    round: Count
    # Answered in time, with the score and the decision of the batch.
    predictions: Whole
    # By the code of the service, or "timeout", "connection", "wrong_answer" and "dropped".
    failures: dict[str, Count]
    p50_ms: Positive | None
    p95_ms: Positive | None
    p99_ms: Positive | None
    longest_ms: Positive | None
    # At the end. Empty after an event, because the pods that left took their numbers with them.
    pods: list[PodUse]
    ready_pods: Count
    # Of the store, and how many pods there were every few seconds. Also empty after an event.
    services: dict[str, Use]
    pod_counts: list[Count]
    # From its start until every pod was ready again.
    event_seconds: Positive | None

    @property
    def failed(self) -> float:
        failures = sum(self.failures.values())
        return failures / (failures + self.predictions)

    @property
    def cpu_seconds_per_1000(self) -> float | None:
        if not self.pods or not self.predictions:
            return None
        return sum(pod.cpu_seconds for pod in self.pods) / self.predictions * 1000

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        times = (self.p50_ms, self.p95_ms, self.p99_ms, self.longest_ms)
        if any((time is None) != (self.predictions == 0) for time in times):
            raise ValueError("A run has times only when something was answered")
        if not self.predictions and not self.failures:
            raise ValueError("Nothing was asked")
        return self


class ClusterReport(Part):
    format: Literal[1]
    level: Literal["cluster"]
    commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    image: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    model_digest: Sha256
    machine: Machine
    # Of each pod, and of the containers around them.
    limits: Limits
    # What the chart reserves for each pod.
    requests: Limits
    max_pods: Count
    around: dict[str, Limits]
    # Never in the load of the others. Their use is in the one of the machine.
    own_containers: list[str]
    settings: LoadSettings
    sample_seconds: Positive
    rounds: list[RoundLoad]
    discarded: list[Discarded]
    runs: list[ClusterRun]

    @property
    def cpus(self) -> float:
        """The most that the whole benchmark can use."""
        return cpus_of(self.limits, self.max_pods, self.around)

    @model_validator(mode="after")
    def _complete(self) -> Self:
        require_loads(self.rounds, self.discarded, self.settings.rounds, self.cpus)
        wanted = {
            (case.name, number)
            for case in self.settings.cases
            for number in range(1, self.settings.rounds + 1)
        }
        found = [(run.case, run.round) for run in self.runs]
        if len(found) != len(set(found)) or set(found) != wanted:
            raise ValueError("Each case needs one run in every round")
        cases = {case.name: case for case in self.settings.cases}
        for run in self.runs:
            case = cases[run.case]
            if (case.event is None) != (run.event_seconds is None):
                raise ValueError("A run does not have the event of its case")
            measured = self.around.keys() - {CLIENT} if case.event is None else set()
            if run.services.keys() != measured or bool(run.pod_counts) != (case.event is None):
                raise ValueError("A run without an event needs the use of the store and its pods")
            if run.event_seconds is not None and run.event_seconds > case.seconds:
                raise ValueError("The event did not end inside the judged time")
            asked = run.predictions + sum(run.failures.values())
            # The last request can start just before or after the end.
            if abs(asked - case.rate * case.seconds) > max(2, 0.01 * case.rate * case.seconds):
                raise ValueError("The callers did not ask at the rate of the case")
        return self


def cpus_of(pod: Limits, pods: int, around: dict[str, Limits]) -> float:
    return pod.cpus * pods + sum(limits.cpus for limits in around.values())


def is_within_limits(case: Case, run: ClusterRun) -> bool:
    """The times are only for a normal load. During an event ADR-014 has a limit for failures."""
    if case.event is not None:
        limit = MAX_FAILED_AFTER_KILL if case.event == "kill" else MAX_FAILED
        return run.failed <= limit
    if run.p95_ms is None or run.p99_ms is None:
        return False
    return run.p95_ms <= P95_MS and run.p99_ms <= P99_MS and run.failed < MAX_FAILED


def verdicts(report: ClusterReport) -> dict[str, list[bool]]:
    """If each case was within the limits, in each round."""
    return {
        case.name: [is_within_limits(case, run) for run in report.runs if run.case == case.name]
        for case in report.settings.cases
    }
