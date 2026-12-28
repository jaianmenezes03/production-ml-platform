"""The settings and the format of the load test of the cluster, and the limits of ADR-014."""

import csv
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self
from urllib.parse import parse_qs

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

FORMAT = 1
MIN_ROUNDS = 3
# The client can start one request more or less at the ends. A bigger gap is another load.
MIN_SENT = 0.99

ANSWER, DROPPED = "answer_ms", "dropped_iterations"
OK = "ok"
# The time limit of the client, in the codes of k6, and the ones of the service.
TIMEOUTS = {"network_1050", "prediction_late"}
REJECTIONS = {"caller_limit", "service_full", "connections_busy"}

Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
NotNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Share = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=1)]
CountOrZero = Annotated[int, Field(ge=0)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
PhaseName = Literal["normal", "rise", "peak"]
Event = Literal["update", "removal", "kill"]

PHASES: tuple[PhaseName, ...] = ("normal", "rise", "peak")
EVENTS: tuple[Event, ...] = ("update", "removal", "kill")


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Limits(Part):
    p95_ms: Positive
    p99_ms: Positive
    timeout_ms: Count
    failed: Share
    failed_after_kill: Share


class Load(Part):
    normal_per_second: Count
    peak_per_second: Count
    normal_seconds: Count
    rise_seconds: Count
    peak_seconds: Count
    rounds: Annotated[int, Field(ge=MIN_ROUNDS)]

    def of(self, phase: PhaseName) -> tuple[int, int]:
        """The requests per second, and for how many seconds."""
        if phase == "normal":
            return self.normal_per_second, self.normal_seconds
        seconds = self.rise_seconds if phase == "rise" else self.peak_seconds
        return self.peak_per_second, seconds


class Client(Part):
    cpus: Positive
    requests: Count


class Replacement(Part):
    case: str
    before_seconds: Count
    window_seconds: Count


class Settings(Part):
    """`configs/serving.yaml`."""

    limits: Limits
    load: Load
    client: Client
    cases: dict[str, dict[str, Any]]
    replacement: Replacement

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.replacement.case not in self.cases:
            raise ValueError("The replacement needs one of the cases")
        # Otherwise the client would be the one that cannot follow, and not the service.
        if self.client.requests < self.load.peak_per_second * self.limits.timeout_ms / 1000:
            raise ValueError("The client has too few requests at once for the peak")
        return self


@dataclass(frozen=True)
class Answer:
    """The end is in milliseconds, by the clock of the containers."""

    end: float
    milliseconds: float
    outcome: str

    @property
    def start(self) -> float:
        return self.end - self.milliseconds


def read_answers(lines: Iterable[str]) -> tuple[list[Answer], int]:
    """From the CSV of k6. Also how many requests it could not even start."""
    answers, dropped = [], 0
    for row in csv.DictReader(lines):
        if row["metric_name"] == DROPPED:
            dropped += int(float(row["metric_value"]))
        elif row["metric_name"] == ANSWER:
            (outcome,) = parse_qs(row["extra_tags"])["outcome"]
            answers.append(Answer(float(row["timestamp"]), float(row["metric_value"]), outcome))
    return answers, dropped


class Counts(Part):
    """What the client saw. Each failure is in only one of the last four counts."""

    requests: Count
    predictions: CountOrZero
    timeouts: CountOrZero
    rejections: CountOrZero
    errors: CountOrZero
    # The client never sent them, because every earlier one was still waiting.
    dropped: CountOrZero
    # The same failures by code, of the service or of k6.
    codes: dict[str, Count]

    @property
    def failed(self) -> float:
        return (self.requests - self.predictions) / self.requests

    @model_validator(mode="after")
    def _adds_up(self) -> Self:
        seen = self.timeouts + self.rejections + self.errors
        if sum(self.codes.values()) != seen:
            raise ValueError("The codes are not the ones of the failures")
        if self.predictions + seen + self.dropped != self.requests:
            raise ValueError("The outcomes do not add up to the requests")
        return self


def count(answers: Sequence[Answer], dropped: int = 0) -> Counts:
    codes = Counter(answer.outcome for answer in answers)
    predictions = codes.pop(OK, 0)
    timeouts = sum(number for code, number in codes.items() if code in TIMEOUTS)
    rejections = sum(number for code, number in codes.items() if code in REJECTIONS)
    return Counts(
        requests=len(answers) + dropped,
        predictions=predictions,
        timeouts=timeouts,
        rejections=rejections,
        errors=codes.total() - timeouts - rejections,
        dropped=dropped,
        codes=dict(sorted(codes.items())),
    )


class Times(Part):
    """The percentiles are of the predictions, and the shares are of every request."""

    p50_ms: Positive
    p95_ms: Positive
    p99_ms: Positive
    within_p95_limit: Share
    within_p99_limit: Share


def times_of(answers: Sequence[Answer], requests: int, limits: Limits) -> Times | None:
    """None without any prediction. A failure is never within a limit, however fast it was."""
    times = np.array([answer.milliseconds for answer in answers if answer.outcome == OK])
    if not times.size:
        return None
    p50, p95, p99 = (float(value) for value in np.percentile(times, [50, 95, 99]))
    return Times(
        p50_ms=p50,
        p95_ms=p95,
        p99_ms=p99,
        within_p95_limit=int((times <= limits.p95_ms).sum()) / requests,
        within_p99_limit=int((times <= limits.p99_ms).sum()) / requests,
    )


class Pod(Part):
    """What one pod did in a phase. The memory is the peak since the pod started."""

    predictions: CountOrZero
    per_second: NotNegative
    cpu_seconds: NotNegative
    peak_memory_mb: Positive


class Phase(Part):
    name: PhaseName
    counts: Counts
    # Null when nothing was answered.
    times: Times | None
    per_second: NotNegative
    pods: Annotated[list[Pod], Field(min_length=1)]
    # For 1,000 predictions, over all the pods. Null when nothing was answered.
    cpu_seconds_per_1000: Positive | None
    memory_mb_seconds_per_1000: Positive | None

    @model_validator(mode="after")
    def _complete(self) -> Self:
        # A log that was cut would give fewer. More can be there, if the client had given up.
        if sum(pod.predictions for pod in self.pods) < self.counts.predictions:
            raise ValueError("The pods have fewer predictions than the client")
        return self


def phase_of(
    name: PhaseName,
    answers: Sequence[Answer],
    dropped: int,
    pods: Sequence[Pod],
    seconds: int,
    limits: Limits,
) -> Phase:
    counts = count(answers, dropped)
    thousands = counts.predictions / 1000
    memory = sum(pod.peak_memory_mb for pod in pods) * seconds
    return Phase(
        name=name,
        counts=counts,
        times=times_of(answers, counts.requests, limits),
        per_second=counts.predictions / seconds,
        pods=list(pods),
        cpu_seconds_per_1000=sum(pod.cpu_seconds for pod in pods) / thousands
        if thousands
        else None,
        memory_mb_seconds_per_1000=memory / thousands if thousands else None,
    )


class Run(Part):
    case: str
    round: Count
    phases: list[Phase]


class ReplacementRun(Part):
    event: Event
    round: Count
    # Until every pod was ready again and no old one was left.
    seconds: Positive
    counts: Counts


def in_window(answers: Iterable[Answer], start: float, seconds: int) -> list[Answer]:
    """The requests that had not ended when the window starts, until the ones sent at its end."""
    end = start + seconds * 1000
    return [answer for answer in answers if answer.end >= start and answer.start < end]


class Report(Part):
    format: Literal[1]
    level: Literal["cluster"]
    commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    image: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    model_digest: Sha256
    client: Annotated[str, Field(pattern=r"@sha256:[0-9a-f]{64}$")]
    split: Literal["validation"]
    # Different transactions. The client goes back to the first one after the last.
    rows: Count
    # Of the chart, for each pod.
    resources: dict[str, dict[str, str]]
    settings: Settings
    runs: list[Run]
    replacements: list[ReplacementRun]

    @model_validator(mode="after")
    def _complete(self) -> Self:
        load, rounds = self.settings.load, range(1, self.settings.load.rounds + 1)
        cases = [(run.case, run.round) for run in self.runs]
        if sorted(cases) != sorted((case, one) for case in self.settings.cases for one in rounds):
            raise ValueError("Each case needs one run in every round")
        events = [(run.event, run.round) for run in self.replacements]
        if sorted(events) != sorted((event, one) for event in EVENTS for one in rounds):
            raise ValueError("Each replacement needs one run in every round")
        for run in self.runs:
            if tuple(phase.name for phase in run.phases) != PHASES:
                raise ValueError("Each run needs every phase in order")
            for phase in run.phases:
                _require_load(phase.counts, *load.of(phase.name))
        window = self.settings.replacement.window_seconds
        for replaced in self.replacements:
            _require_load(replaced.counts, load.normal_per_second, window)
            if replaced.seconds > window:
                raise ValueError("A replacement did not end inside its window")
        return self


def _require_load(counts: Counts, per_second: int, seconds: int) -> None:
    if counts.requests < MIN_SENT * per_second * seconds:
        raise ValueError("The client sent fewer requests than the load")


def holds(phase: Phase, limits: Limits) -> bool:
    return (
        phase.times is not None
        and phase.times.within_p95_limit >= 0.95
        and phase.times.within_p99_limit >= 0.99
        and phase.counts.failed < limits.failed
    )


def problems(report: Report) -> list[str]:
    """What is not as the plan expects. One pod has to fail, or the load would prove nothing."""
    found = []
    limits = report.settings.limits
    for run in report.runs:
        held = {phase.name: holds(phase, limits) for phase in run.phases}
        if run.case == "one-pod" and held["peak"]:
            found.append(f"one-pod held the peak in round {run.round}")
        if run.case == "scaling":
            found += [
                f"scaling failed the limits of the {name} load in round {run.round}"
                for name in ("normal", "peak")
                if not held[name]
            ]
    for replaced in report.replacements:
        allowed = limits.failed_after_kill if replaced.event == "kill" else limits.failed
        if replaced.counts.failed > allowed:
            found.append(
                f"{replaced.counts.failed:.2%} failed in the {replaced.event} "
                f"of round {replaced.round}"
            )
    return found
