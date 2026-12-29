"""Measure the memory of the running services, idle and while a command uses them."""

import argparse
import json
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

UNITS = {"B": 1, "KiB": 2**10, "MiB": 2**20, "GiB": 2**30}
SIZE = re.compile(r"([\d.]+)([KMG]i)?B")


@dataclass(frozen=True)
class Peak:
    """The highest use that was seen, and the limit, in MiB."""

    used: float
    limit: float


def mebibytes(size: str) -> float:
    match = SIZE.fullmatch(size)
    if match is None:
        raise ValueError(f"Not a size of docker stats: {size!r}")
    return float(match[1]) * UNITS[f"{match[2] or ''}B"] / UNITS["MiB"]


def highest(peaks: dict[str, Peak], output: str) -> dict[str, Peak]:
    """The peaks after one more output of docker stats."""
    result = dict(peaks)
    for line in output.splitlines():
        row = json.loads(line)
        used, limit = (mebibytes(size) for size in row["MemUsage"].split(" / "))
        # A container that has just stopped shows zero for both.
        if limit:
            before = result.get(row["Name"], Peak(0, limit))
            result[row["Name"]] = Peak(max(before.used, used), limit)
    return result


def docker(*arguments: str) -> str:
    result = subprocess.run(
        ["docker", *arguments], capture_output=True, encoding="utf-8", timeout=60, check=False
    )
    if result.returncode:
        raise RuntimeError(f"docker {arguments[0]} failed: {result.stderr.strip()}")
    return result.stdout


def sample(peaks: dict[str, Peak], project: str) -> dict[str, Peak]:
    label = f"label=com.docker.compose.project={project}"
    names = docker("ps", "--filter", label, "--format", "{{.Names}}").split()
    if not names:
        raise RuntimeError(f"No container of {project} is running")
    return highest(peaks, docker("stats", "--no-stream", "--format", "json", *names))


def table(idle: dict[str, Peak], busy: dict[str, Peak]) -> str:
    lines = [f"{'MiB':<32}{'idle':>8}{'load':>8}{'limit':>8}"]
    for name in sorted(idle | busy):
        cells = [f"{peaks[name].used:.0f}" if name in peaks else "-" for peaks in (idle, busy)]
        limit = (busy.get(name) or idle[name]).limit
        lines.append(f"{name:<32}{cells[0]:>8}{cells[1]:>8}{limit:>8.0f}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default="fraud-platform")
    parser.add_argument("--idle", type=float, default=20, help="seconds before the command")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    arguments = parser.parse_args()
    if not arguments.command:
        parser.error("give the command that uses the services")

    idle: dict[str, Peak] = {}
    end = time.monotonic() + arguments.idle
    while not idle or time.monotonic() < end:
        idle = sample(idle, arguments.project)

    busy: dict[str, Peak] = {}
    problems: list[Exception] = []
    finished = threading.Event()

    def watch() -> None:
        nonlocal busy
        try:
            while not finished.is_set():
                busy = sample(busy, arguments.project)
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
            problems.append(error)

    watcher = threading.Thread(target=watch)
    watcher.start()
    try:
        code = subprocess.run(arguments.command, check=False).returncode
    finally:
        finished.set()
        watcher.join()
    sys.stdout.write(table(idle, busy))
    if problems:
        sys.stderr.write(f"The memory was not measured to the end. {problems[0]}\n")
        return code or 1
    return code


if __name__ == "__main__":
    raise SystemExit(main())
