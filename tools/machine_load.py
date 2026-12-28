"""What else the machine was doing around a benchmark."""

import json
import os
import platform
import subprocess
from importlib import import_module
from pathlib import Path

# Docker measures each one over about a second, and a container can rest for that long.
SAMPLES = 3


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


def background_load() -> dict[str, object]:
    """Measured while no container of the benchmark runs."""
    command = ["docker", "stats", "--no-stream", "--format", "{{json .}}"]
    idle, total = processor_times()
    samples = [
        subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", timeout=60, check=True
        ).stdout
        for _ in range(SAMPLES)
    ]
    idle_after, total_after = processor_times()
    processors = os.cpu_count() or 1
    busy = 1 - (idle_after - idle) / (total_after - total)
    return {
        "container_cpus": container_cpus(samples),
        "machine_cpus": min(max(busy, 0.0), 1.0) * processors,
        "of_cpus": processors,
    }
