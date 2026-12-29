"""Says if the benchmark of the model agrees with the committed one, also from another machine.

It judges what should hold anywhere, which is the parity and the CPU of each runtime against the
saved model. The times depend on the machine, so they are only shown.
"""

import argparse
import sys
from pathlib import Path
from statistics import median

from pydantic import ValidationError

from benchmark_model import LOCAL, TARGET
from benchmark_report import Report, Run, best_threads

# The most CPU that a runtime can use in any round, as a share of the saved model. The committed
# result has at most 0.12, so this leaves room for other processors and not for another conclusion.
MAX_CPU_SHARE = 0.5


def best_runs(report: Report, runtime: str) -> dict[tuple[int, int], Run]:
    """By clients and round, with the threads that use the least CPU."""
    runs = [run for run in report.runs if run.runtime == runtime]
    if not runs:
        return {}
    threads = best_threads(runs, runtime)
    return {(run.clients, run.round): run for run in runs if run.threads == threads}


def cpu_shares(report: Report, runtime: str) -> dict[tuple[int, int], float]:
    """The CPU of a prediction over the one of the saved model, in the same round and load."""
    saved = best_runs(report, "saved")
    return {
        case: run.cpu_seconds_per_prediction / saved[case].cpu_seconds_per_prediction
        for case, run in best_runs(report, runtime).items()
        if case in saved
    }


def runtimes_of(report: Report) -> list[str]:
    return list(dict.fromkeys(one.runtime for one in report.parity))


def parity_problems(ours: Report, found: Report) -> list[str]:
    compared = {(one.runtime, one.threads): one for one in found.parity}
    problems = []
    for expected in ours.parity:
        name = f"{expected.runtime} with threads={expected.threads}"
        one = compared.get((expected.runtime, expected.threads))
        if one is None:
            problems.append(f"{name} was not compared with the saved model")
        elif one.rows != expected.rows:
            problems.append(f"{name} was compared on {one.rows} rows and not on {expected.rows}")
        elif not one.passes:
            problems.append(
                f"{name} changed {one.different_decisions} decisions, "
                f"and a score by {one.largest_difference:.1e}"
            )
    return problems


def cpu_problems(ours: Report, found: Report) -> list[str]:
    clients = {run.clients for run in ours.runs}
    problems = []
    for runtime in runtimes_of(ours):
        shares = cpu_shares(found, runtime)
        if {asked for asked, _ in shares} != clients:
            problems.append(f"{runtime} was not timed beside the saved model in every load")
        elif max(shares.values()) > MAX_CPU_SHARE:
            problems.append(
                f"{runtime} used {max(shares.values()):.0%} of the CPU of the saved model in a "
                f"round, and the limit is {MAX_CPU_SHARE:.0%}"
            )
    return problems


def problems_of(ours: Report, found: Report) -> list[str]:
    busy = [] if found.is_quiet else ["The machine was busy, so the times mean nothing"]
    return [*busy, *parity_problems(ours, found), *cpu_problems(ours, found)]


def conditions(report: Report) -> dict[str, object]:
    return {
        "commit": report.commit,
        "model": report.model_digest,
        **report.machine.model_dump(),
        **{f"limit of {name}": value for name, value in report.limits.model_dump().items()},
        **report.load.model_dump(),
    }


def differences(ours: Report, found: Report) -> list[str]:
    theirs = conditions(found)
    return [
        f"{name}: {value} in ours, {theirs[name]} in yours"
        for name, value in conditions(ours).items()
        if value != theirs[name]
    ]


def measures(ours: Report, found: Report) -> list[str]:
    """The medians with one client."""
    lines = []
    for runtime in ("saved", *runtimes_of(ours)):
        for whose, report in (("ours", ours), ("yours", found)):
            shares = [
                share for (clients, _), share in cpu_shares(report, runtime).items() if clients == 1
            ]
            times = [
                run.p50_ms
                for (clients, _), run in best_runs(report, runtime).items()
                if clients == 1
            ]
            if shares:
                lines.append(
                    f"{runtime}, {whose}: {median(shares):.1%} of the CPU of the saved model, "
                    f"{median(times):.2f} ms"
                )
    return lines


def text_of(title: str, lines: list[str]) -> str:
    return "\n".join([title, *(f"  {line}" for line in lines or ["nothing"])]) + "\n"


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path, nargs="?", default=LOCAL)
    options = parser.parse_args(arguments)
    try:
        ours = Report.model_validate_json(TARGET.read_bytes())
        found = Report.model_validate_json(options.result.read_bytes())
    except (OSError, ValidationError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    if found == ours:
        sys.stderr.write("This is the committed result, so there is nothing to compare\n")
        return 1
    problems = problems_of(ours, found)
    sys.stdout.write(text_of("Different, and not judged", differences(ours, found)))
    sys.stdout.write(text_of("Measured with one client, and not judged", measures(ours, found)))
    if problems:
        sys.stdout.write(text_of("It does not agree with the committed result", problems))
        return 1
    sys.stdout.write("It agrees with the committed result\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
