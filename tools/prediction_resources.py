"""The CPU and memory of 1,000 predictions, used and reserved, from the load test in the cluster.

It follows ADR-016 and measures nothing. The numbers come from the file that `benchmark_cluster.py`
wrote, and the reservations of the services around the API from `configs/prediction-cost.yaml`.
"""

import argparse
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from statistics import fmean, median
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from benchmark_cluster import TARGET as SOURCE
from benchmark_cluster_report import (
    Case,
    ClusterReport,
    ClusterRun,
    LoadSettings,
    Whole,
    is_within_limits,
)
from benchmark_model import ROOT
from benchmark_report import Count, Limits, Machine, Part, Positive, Sha256
from fraud_platform.evaluation.prediction_cost import (
    PredictionPremises,
    ResourceHours,
    Resources,
    hours_per_thousand,
    load_premises,
)

TARGET = ROOT / "benchmarks" / "prediction-resources.json"
PREMISES = ROOT / "configs" / "prediction-cost.yaml"
# From ADR-014, in predictions per second.
NORMAL, PEAK = 50, 150
# The groups of ADR-016. The first one also has the pods.
ANSWER, HISTORY = ("feast", "redis"), ("redpanda", "updater")
API = "api"


class Hours(Part):
    """Of 1,000 predictions answered in time and correctly."""

    cpu_hours: Positive
    memory_gib_hours: Positive


class RoundResources(Part):
    round: Count
    predictions: Count
    failures: Whole
    is_within_limits: bool
    average_pods: Positive
    reserved_answer: Hours
    reserved_history: Hours
    # The memory is an upper limit. Its peak is since the container started, so it can come from an
    # earlier case.
    used_answer: Hours
    # The load test does not run the broker and the updater. Unknown is not zero.
    used_history: None = None


class Spread(Part):
    median: Positive
    lowest: Positive
    highest: Positive


class CaseResources(Part):
    case: str
    # None is automatic scaling.
    pods: Count | None
    rate: Count
    seconds: Count
    rounds: Annotated[list[RoundResources], Field(min_length=1)]
    # Of both groups.
    reserved_cpu_hours: Spread
    reserved_memory_gib_hours: Spread
    used_answer_cpu_hours: Spread
    used_answer_memory_gib_hours: Spread


class Held(Part):
    cpus: Positive
    memory_gib: Positive


class Reservation(Part):
    """What one pod or service reserves, beside the most that it used in any case."""

    origin: Literal["chart", "premise"]
    reserved: Held
    # The CPUs are the average of a run, and the memory is a peak. None was not measured.
    most_used: Held | None


class ResourceReport(Part):
    format: Literal[1]
    kind: Literal["prediction-resources"]
    # Of the load test.
    commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    model_digest: Sha256
    machine: Machine
    settings: LoadSettings
    reservations: dict[str, Reservation]
    cases: list[CaseResources]
    # With automatic scaling, in every round. ADR-016 expects it, because the pods wait for traffic.
    normal_reserves_more: bool
    explanation: str | None

    @model_validator(mode="after")
    def _explained(self) -> Self:
        if not self.normal_reserves_more and not (self.explanation or "").strip():
            raise ValueError(
                "1,000 predictions do not reserve more at the normal load than at the peak. "
                "Say why with --explanation"
            )
        return self


def require_quiet(report: ClusterReport) -> None:
    """A draft keeps every round, also the ones that a real run throws away."""
    for load in report.rounds:
        if not load.before.is_quiet or load.problem(report.cpus) is not None:
            raise ValueError(f"The machine was busy in round {load.round}")


def pod_of(requests: Limits) -> Resources:
    return Resources(cpus=requests.cpus, memory_gib=requests.memory_mb / 1024)


def used_by(run: ClusterRun, seconds: int) -> dict[str, Resources]:
    """The average CPUs and the peak of the memory. The API has all its pods together."""
    used = {
        name: Resources(cpus=use.cpu_seconds / seconds, memory_gib=use.peak_memory_mb / 1024)
        for name, use in run.services.items()
    }
    used[API] = Resources(
        cpus=sum(pod.cpu_seconds for pod in run.pods) / seconds,
        memory_gib=sum(pod.peak_memory_mb for pod in run.pods) / 1024,
    )
    return used


def _hours(held: Iterable[Resources], seconds: int, predictions: int) -> Hours:
    found: ResourceHours = hours_per_thousand(list(held), seconds, predictions)
    return Hours(cpu_hours=found.cpu_hours, memory_gib_hours=found.memory_gib_hours)


def round_of(
    case: Case, run: ClusterRun, requests: Limits, reserved: Mapping[str, Resources]
) -> RoundResources:
    if not run.predictions:
        raise ValueError(f"{case.name} answered nothing in round {run.round}, so it has no cost")
    if run.services.keys() != set(ANSWER):
        raise ValueError(f"{case.name} needs the use of {' and '.join(ANSWER)}, and nothing else")
    pods, one = fmean(run.pod_counts), pod_of(requests)
    api = Resources(cpus=one.cpus * pods, memory_gib=one.memory_gib * pods)
    time = (case.seconds, run.predictions)
    return RoundResources(
        round=run.round,
        predictions=run.predictions,
        failures=sum(run.failures.values()),
        is_within_limits=is_within_limits(case, run),
        average_pods=pods,
        reserved_answer=_hours([api, *(reserved[name] for name in ANSWER)], *time),
        reserved_history=_hours([reserved[name] for name in HISTORY], *time),
        used_answer=_hours(used_by(run, case.seconds).values(), *time),
    )


def _spread(values: Iterable[float]) -> Spread:
    found = list(values)
    return Spread(median=median(found), lowest=min(found), highest=max(found))


def case_of(
    case: Case, runs: Iterable[ClusterRun], requests: Limits, reserved: Mapping[str, Resources]
) -> CaseResources:
    ordered = sorted(runs, key=lambda run: run.round)
    rounds = [round_of(case, run, requests, reserved) for run in ordered]
    return CaseResources(
        case=case.name,
        pods=case.pods,
        rate=case.rate,
        seconds=case.seconds,
        rounds=rounds,
        reserved_cpu_hours=_spread(
            one.reserved_answer.cpu_hours + one.reserved_history.cpu_hours for one in rounds
        ),
        reserved_memory_gib_hours=_spread(
            one.reserved_answer.memory_gib_hours + one.reserved_history.memory_gib_hours
            for one in rounds
        ),
        used_answer_cpu_hours=_spread(one.used_answer.cpu_hours for one in rounds),
        used_answer_memory_gib_hours=_spread(one.used_answer.memory_gib_hours for one in rounds),
    )


def reservations_of(
    steady: Mapping[str, Case],
    runs: Iterable[ClusterRun],
    pod: Resources,
    premises: Mapping[str, Resources],
) -> dict[str, Reservation]:
    most: dict[str, list[Resources]] = {}
    for run in runs:
        seconds = steady[run.case].seconds
        for name, used in used_by(run, seconds).items():
            if name != API:
                most.setdefault(name, []).append(used)
        most.setdefault(API, []).extend(
            Resources(cpus=one.cpu_seconds / seconds, memory_gib=one.peak_memory_mb / 1024)
            for one in run.pods
            # A pod that started at the end can have no time of CPU yet.
            if one.cpu_seconds
        )
    return {
        name: Reservation(
            origin="chart" if name == API else "premise",
            reserved=Held(cpus=held.cpus, memory_gib=held.memory_gib),
            most_used=Held(
                cpus=max(used.cpus for used in most[name]),
                memory_gib=max(used.memory_gib for used in most[name]),
            )
            if name in most
            else None,
        )
        for name, held in {API: pod, **premises}.items()
    }


def _scaling(cases: Iterable[CaseResources], rate: int) -> CaseResources:
    found = [case for case in cases if case.pods is None and case.rate == rate]
    if len(found) != 1:
        raise ValueError(f"The load test needs one case with automatic scaling at {rate} a second")
    return found[0]


def build(
    source: ClusterReport, premises: PredictionPremises, explanation: str | None = None
) -> ResourceReport:
    require_quiet(source)
    steady = {case.name: case for case in source.settings.cases if case.event is None}
    runs = [run for run in source.runs if run.case in steady]
    cases = [
        case_of(
            case,
            [run for run in runs if run.case == case.name],
            source.requests,
            premises.reserved,
        )
        for case in steady.values()
    ]
    normal, peak = _scaling(cases, NORMAL), _scaling(cases, PEAK)
    return ResourceReport(
        format=1,
        kind="prediction-resources",
        commit=source.commit,
        model_digest=source.model_digest,
        machine=source.machine,
        settings=source.settings,
        reservations=reservations_of(steady, runs, pod_of(source.requests), premises.reserved),
        cases=cases,
        normal_reserves_more=(
            normal.reserved_cpu_hours.lowest > peak.reserved_cpu_hours.highest
            and normal.reserved_memory_gib_hours.lowest > peak.reserved_memory_gib_hours.highest
        ),
        explanation=explanation,
    )


def lines_of(report: ResourceReport) -> list[str]:
    lines = ["For 1,000 predictions, the median of the rounds"]
    lines += [
        f"  {case.case}: {case.reserved_cpu_hours.median:.5f} CPU hours reserved, and "
        f"{case.used_answer_cpu_hours.median:.5f} used without the broker and the updater"
        for case in report.cases
    ]
    lines.append("Reserved, and the most used in a run")
    for name, one in report.reservations.items():
        used = "not measured"
        if one.most_used is not None:
            used = f"{one.most_used.cpus:.2f} CPUs, {one.most_used.memory_gib:.2f} GiB"
        lines.append(
            f"  {name}, {one.origin}: {one.reserved.cpus:g} CPUs, "
            f"{one.reserved.memory_gib:g} GiB. Used: {used}"
        )
    return lines


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=TARGET)
    parser.add_argument("--explanation", help="why the normal load does not reserve more")
    options = parser.parse_args(arguments)
    if options.output.resolve() == options.source.resolve():
        parser.error("The output would replace the measurements")
    try:
        source = ClusterReport.model_validate_json(options.source.read_bytes())
        report = build(source, load_premises(PREMISES), options.explanation)
        text = report.model_dump_json(indent=2) + "\n"
        options.output.write_text(text, encoding="utf-8", newline="\n")
    except (OSError, ValueError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write("\n".join(lines_of(report)) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
