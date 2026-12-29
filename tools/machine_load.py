"""What else the machine was doing around a benchmark."""

import json
import os
import platform
import subprocess
import sys
import threading
import time
from importlib import import_module
from pathlib import Path
from typing import Self

# Docker measures each one over about a second, and a container can rest for that long.
SAMPLES = 3
# Docker can fail to answer once. Only a reading that worked is used.
TRIES, PAUSE_SECONDS = 4, 2.0


def container_cpus(samples: list[str]) -> dict[str, float]:
    """The average CPUs of each container, from the lines of `docker stats`."""
    found: dict[str, list[float]] = {}
    for sample in samples:
        for line in sample.splitlines():
            row = json.loads(line)
            found.setdefault(row["Name"], []).append(float(row["CPUPerc"].rstrip("%")) / 100)
    # One that was not there in a sample used nothing.
    return {name: sum(values) / len(samples) for name, values in sorted(found.items())}


def processor_times() -> tuple[float, float]:
    """The time that every processor was idle, and the total. Only the difference has a meaning."""
    if platform.system() == "Windows":
        ctypes = import_module("ctypes")
        idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
        if not ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        ):
            raise OSError("Windows did not give the times of the processors")
        # The time of the kernel already has the idle one.
        return float(idle.value), float(kernel.value + user.value)
    times = [float(value) for value in Path("/proc/stat").read_text().split("\n")[0].split()[1:9]]
    return times[3] + times[4], sum(times)


def cpus_between(before: tuple[float, float], after: tuple[float, float]) -> float:
    """The CPUs that the whole machine used between two readings."""
    busy = 1 - (after[0] - before[0]) / (after[1] - before[1])
    return min(max(busy, 0.0), 1.0) * (os.cpu_count() or 1)


class LoadSampler:
    """Reads the load of the machine in a thread, every few seconds, until it ends.

    It only reads two counters of the system, so it does not disturb what is timed.
    """

    def __init__(self, every: float) -> None:
        self._every = every
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._sample, daemon=True)
        self.samples: list[float] = []

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()

    def _sample(self) -> None:
        before = processor_times()
        is_over = False
        while not is_over:
            # The last one is shorter, so that the end is never left out.
            is_over = self._stop.wait(self._every)
            after = processor_times()
            if after[1] > before[1]:
                self.samples.append(cpus_between(before, after))
            before = after


def docker_stats() -> str:
    command = ["docker", "stats", "--no-stream", "--format", "{{json .}}"]
    for number in range(1, TRIES + 1):
        result = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False
        )
        if result.returncode == 0:
            return result.stdout
        problem = result.stderr.strip()
        sys.stderr.write(f"docker stats failed, {number} of {TRIES}: {problem}\n")
        time.sleep(PAUSE_SECONDS)
    raise RuntimeError(f"Docker did not give the load of the containers: {problem}")


def background_load() -> dict[str, object]:
    """Measured while no container of the benchmark runs."""
    before = processor_times()
    samples = [docker_stats() for _ in range(SAMPLES)]
    cpus = cpus_between(before, processor_times())
    return {
        "container_cpus": container_cpus(samples),
        "machine_cpus": cpus,
        "of_cpus": os.cpu_count() or 1,
    }
