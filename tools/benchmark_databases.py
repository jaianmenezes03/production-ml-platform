"""PostgreSQL against ClickHouse, with the queries of the monitoring, from docs/plans/phase-6.md.

For each size, both databases get the same rows and have to give the same answers. Then each query
is timed with a warm cache, with an empty one, and while events and labels arrive. One database runs
at a time. A size that ended is kept in artifacts/, and a new start with the same commit goes on
from it.
Leave the machine free while it runs.
"""

import argparse
import hashlib
import json
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import numpy as np
import pandas as pd
import yaml

from benchmark_database_report import (
    CLIENT_CPUS,
    DATABASES,
    FORMAT,
    QUERIES,
    Cache,
    Case,
    Database,
    DiscardedPhase,
    Loading,
    Phase,
    Plan,
    Query,
    Report,
    Run,
    Settings,
    Size,
    as_json,
    cases_of,
    postgres_is_enough,
    readings,
)
from benchmark_database_rows import Rows
from benchmark_database_stores import (
    Answer,
    MemoryWatch,
    QueryError,
    Store,
    StoreError,
    images,
    private_stores,
    same_answers,
)
from benchmark_model import machine, output_of, quiet_rounds
from fraud_platform.ingestion.splits import TRAIN, manifest_checksums, read_split

ROOT = Path(__file__).parents[1]
CONFIG = ROOT / "configs" / "database-benchmark.yaml"
TARGET = ROOT / "benchmarks" / "databases.json"
# Out of Git.
PARTIAL = ROOT / "artifacts" / "benchmark-databases"
EXPERIMENT = "fraud-benchmarks"
# A slow query goes on until it has enough times, but not for longer than this.
LONGEST_SECONDS = 120.0
# The next size needs this many times the space that its rows should take, for the log and merges.
SPARE_DISK = 3
Parameters = Sequence[dict[str, Any]]


def read_settings(path: Path = CONFIG) -> Settings:
    return Settings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


@dataclass
class Times:
    milliseconds: list[float] = field(default_factory=list)
    errors: Counter[str] = field(default_factory=Counter)
    seconds: float = 0.0
    cpu_seconds: float = 0.0


def ask_together(
    store: Store,
    case: Case,
    clients: int,
    parameters: Parameters,
    *,
    seconds: float,
    least: int,
    is_over: Callable[[], bool],
    times: Times,
) -> None:
    """Every client has its own connection, and all of them start at the same moment."""
    barrier = threading.Barrier(clients + 1)
    lock = threading.Lock()
    problems: list[BaseException] = []

    def work(number: int) -> None:
        try:
            client = store.client()
            client.ask(Case(query="round_trip"), {})
            barrier.wait(60)
            start = time.perf_counter()
            done = 0
            while not is_over():
                passed = time.perf_counter() - start
                if (passed >= seconds and done >= least) or passed >= LONGEST_SECONDS:
                    break
                values = parameters[(number + done) % len(parameters)]
                before = time.perf_counter()
                try:
                    client.ask(case, values)
                except QueryError as error:
                    with lock:
                        times.errors[str(error)] += 1
                else:
                    took = (time.perf_counter() - before) * 1000
                    with lock:
                        times.milliseconds.append(took)
                done += 1
            client.close()
        except BaseException as error:
            problems.append(error)
            barrier.abort()

    threads = [threading.Thread(target=work, args=(number,)) for number in range(clients)]
    for thread in threads:
        thread.start()
    cpu = store.cpu_seconds()
    # The client that broke it left its reason in `problems`.
    with suppress(threading.BrokenBarrierError):
        barrier.wait(60)
    start = time.perf_counter()
    for thread in threads:
        thread.join()
    times.seconds += time.perf_counter() - start
    times.cpu_seconds += store.cpu_seconds() - cpu
    if problems:
        raise StoreError(f"A client of {store.database} stopped") from problems[0]


def as_run(store: Store, case: Case, cache: Cache, clients: int, times: Times) -> dict[str, Any]:
    queries = len(times.milliseconds) + times.errors.total()
    found: dict[str, Any] = {
        **case.model_dump(),
        "database": store.database,
        "cache": cache,
        "clients": clients,
        "queries": queries,
        "errors": dict(times.errors),
        "seconds": round(times.seconds, 2),
        "cpu_ms_per_query": round(times.cpu_seconds * 1000 / queries, 3) if queries else 0.0,
    }
    if times.milliseconds:
        percentiles = np.percentile(times.milliseconds, [50, 95, 99])
        names = ("p50_ms", "p95_ms", "p99_ms")
        found |= {name: round(float(one), 3) for name, one in zip(names, percentiles, strict=True)}
    return found


class Live:
    """Events and labels that go on arriving, in a thread, as the ingestion will send them."""

    def __init__(self, store: Store, rows: Rows, settings: Settings, first: int) -> None:
        self.next = first
        self.slowest_ms = 0.0
        self.batches = 0
        self._store, self._rows, self._settings = store, rows, settings
        self._stop = threading.Event()
        self._problem: BaseException | None = None
        self._thread = threading.Thread(target=self._write)

    def __enter__(self) -> "Live":
        self._thread.start()
        return self

    def __exit__(self, kind: object, *_: object) -> None:
        self._stop.set()
        self._thread.join()
        if self._problem is not None and kind is None:
            raise StoreError("The rows stopped arriving") from self._problem

    def _write(self) -> None:
        span = self._settings.live_batch_seconds
        count = round(self._settings.live_events_per_second * span)
        try:
            client = self._store.client()
            start = time.monotonic()
            while True:
                batch = self._rows.live(self.next, count, span, self._settings.live_labels)
                before = time.perf_counter()
                for table, content in batch.content.items():
                    client.load(table, content)
                took = (time.perf_counter() - before) * 1000
                self.slowest_ms = max(self.slowest_ms, took)
                self.next += 1
                self.batches += 1
                # A slow batch makes the next one start at once, and none is left out.
                if self._stop.wait(max(start + self.batches * span - time.monotonic(), 0)):
                    break
            client.close()
        except BaseException as error:
            self._problem = error


@dataclass
class Timing:
    """The phases of one size, for both databases."""

    settings: Settings
    rows: Rows
    parameters: Parameters
    is_draft: bool
    runs: list[Run] = field(default_factory=list)
    phases: list[Phase] = field(default_factory=list)
    discarded: list[DiscardedPhase] = field(default_factory=list)
    # The next batch that arrives in each database, so that both get the same ones.
    live: dict[Database, int] = field(default_factory=dict)

    def phase(self, store: Store, cache: Cache, number: int) -> None:
        """It is made again if something else used the machine, and only the load decides that."""
        extra: dict[str, Any] = {}

        @contextmanager
        def ready() -> Iterator[Callable[..., list[dict[str, Any]]]]:
            yield lambda cases, is_over: self._run(store, cache, cases, is_over, extra)

        cases = [case.model_dump() for case in cases_of(store.database, cache)]
        # The other way round each time, as in the benchmark of the model.
        found = quiet_rounds(
            ready,
            cases if number % 2 else cases[::-1],
            1,
            self.settings.cpus + CLIENT_CPUS,
            self.is_draft,
            own=(store.name(),),
        )
        place = {"round": number, "database": store.database, "cache": cache}
        self.runs += [Run.model_validate({**run, **place}) for run in found.runs]
        self.phases += [
            Phase.model_validate({**load.model_dump(), **place, **extra}) for load in found.rounds
        ]
        self.discarded += [
            DiscardedPhase.model_validate({**load.model_dump(), **place})
            for load in found.discarded
        ]

    def _run(
        self,
        store: Store,
        cache: Cache,
        cases: list[dict[str, Any]],
        is_over: Callable[[], bool],
        extra: dict[str, Any],
    ) -> list[dict[str, Any]]:
        extra.clear()
        ordered = [Case.model_validate(case) for case in cases]
        if cache == "cold":
            return self._cold(store, ordered, is_over)
        with MemoryWatch(store.container) as memory:
            if cache == "warm":
                runs = self._warm(store, cache, ordered, is_over)
            else:
                first = self.live.get(store.database, 0)
                with Live(store, self.rows, self.settings, first) as live:
                    runs = self._warm(store, cache, ordered, is_over)
                self.live[store.database] = live.next
                extra["live_batches"] = live.batches
                extra["live_slowest_batch_ms"] = round(live.slowest_ms, 1)
        extra["peak_memory_mb"] = round(memory.peak_mb, 1)
        return runs

    def _warm(
        self, store: Store, cache: Cache, cases: list[Case], is_over: Callable[[], bool]
    ) -> list[dict[str, Any]]:
        runs = []
        for case in cases:
            client = store.client()
            for values in self.parameters:
                if is_over():
                    return []
                try:
                    client.ask(case, values)
                except QueryError:
                    # It is counted below, where it fails again.
                    continue
            client.close()
            for clients in self.settings.clients:
                times = Times()
                ask_together(
                    store,
                    case,
                    clients,
                    self.parameters,
                    seconds=self.settings.seconds,
                    least=self.settings.least_queries,
                    is_over=is_over,
                    times=times,
                )
                if is_over():
                    return []
                runs.append(as_run(store, case, cache, clients, times))
        return runs

    def _cold(
        self, store: Store, cases: list[Case], is_over: Callable[[], bool]
    ) -> list[dict[str, Any]]:
        runs = []
        for case in cases:
            for clients in self.settings.clients:
                times = Times()
                for start in range(self.settings.cold_starts):
                    store.forget()
                    if is_over():
                        return []
                    # Other periods in each start, and the same ones in both databases.
                    shift = start * clients % len(self.parameters)
                    parameters = [*self.parameters[shift:], *self.parameters[:shift]]
                    ask_together(
                        store,
                        case,
                        clients,
                        parameters,
                        seconds=0,
                        least=1,
                        is_over=is_over,
                        times=times,
                    )
                if is_over():
                    return []
                runs.append(as_run(store, case, "cold", clients, times))
        return runs


def load(store: Store, rows: Rows) -> dict[str, Any]:
    client = store.client()
    seconds, slowest, sent, count = 0.0, 0.0, 0, 0
    cpu = store.cpu_seconds()
    with MemoryWatch(store.container) as memory:
        for batch in rows.batches():
            before = time.perf_counter()
            for table, content in batch.content.items():
                client.load(table, content)
            took = time.perf_counter() - before
            seconds, slowest = seconds + took, max(slowest, took)
            sent, count = sent + sum(batch.rows.values()), count + 1
        client.close()
        before = time.perf_counter()
        store.settle()
        settled = time.perf_counter() - before
    return {
        "database": store.database,
        "checksum": rows.checksum,
        "rows_sent": sent,
        "batches": count,
        "seconds": round(seconds, 2),
        "rows_per_second": round(sent / seconds, 1),
        "slowest_batch_ms": round(slowest * 1000, 1),
        "settle_seconds": round(settled, 1),
        "cpu_seconds": round(store.cpu_seconds() - cpu, 2),
        "peak_memory_mb": round(memory.peak_mb, 1),
        "tables": store.tables(),
    }


def answers_of(store: Store, parameters: Parameters) -> dict[tuple[Query, bool], list[Answer]]:
    client = store.client()
    try:
        return {
            (case.query, case.second_index): [client.ask(case, values) for values in parameters]
            for case in cases_of(store.database, "live")
        }
    except QueryError as error:
        raise StoreError(f"{store.database} did not answer a query, code {error}") from None
    finally:
        client.close()


def require_same_answers(
    first: dict[tuple[Query, bool], list[Answer]], second: dict[tuple[Query, bool], list[Answer]]
) -> dict[Query, int]:
    """Nothing is timed before this. The answers of the second index are compared too."""
    for (query, second_index), answers in second.items():
        for number, (ours, theirs) in enumerate(
            zip(first[query, False], answers, strict=True), start=1
        ):
            if not same_answers(ours, theirs):
                index = " with the second index" if second_index else ""
                raise StoreError(f"The answers of {query}{index} are different, number {number}")
    for query in QUERIES:
        if not any(any(value for row in answer for value in row) for answer in first[query, False]):
            raise StoreError(f"Every answer of {query} is empty, so nothing was compared")
    return {query: len(first[query, False]) for query in QUERIES}


def require_space(store: Store, before: Size | None, predictions: int) -> None:
    """The size before says how much space the next one needs."""
    if before is None:
        return
    largest = max(
        sum(table.data_mb + table.index_mb for table in one.tables) for one in before.loadings
    )
    needed = largest * predictions / before.predictions * SPARE_DISK
    free = store.free_mb()
    if free < needed:
        raise StoreError(f"{predictions} predictions need {needed:.0f} MB, and {free} MB are free")


def run_size(
    source: pd.DataFrame,
    settings: Settings,
    predictions: int,
    before: Size | None,
    *,
    is_draft: bool,
    about: dict[str, Any],
) -> Size:
    as_of = datetime.now(UTC).replace(second=0, microsecond=0, tzinfo=None)
    rows = Rows(
        source,
        predictions,
        settings.seed,
        as_of,
        batch_rows=settings.batch_rows,
        repeated_share=settings.repeated_share,
    )
    with (
        tempfile.TemporaryDirectory() as folder,
        private_stores(Path(folder), settings, rows.edges()) as stores,
    ):
        loadings, answers = [], []
        for database in DATABASES:
            store = stores[database]
            store.create()
            require_space(store, before, predictions)
            loading = load(store, rows)
            say(f"{database} has {predictions} predictions, {loading['seconds']} s of load")
            parameters = rows.parameters(settings.parameters)
            answers.append(answers_of(store, parameters))
            plans: list[Plan] = [
                store.plan(case, parameters[0]) for case in cases_of(database, "live")
            ]
            loadings.append(Loading.model_validate({**loading, "plans": plans}))
            about.setdefault("versions", {})[database] = store.version()
            about.setdefault("database_settings", {})[database] = store.changed_settings()
            store.stop()
        compared = require_same_answers(*answers)
        say(f"The answers of {len(compared)} queries are the same")
        timing = Timing(settings, rows, parameters, is_draft)
        # The rows that arrive change the tables, so they come after everything else.
        for caches in (("warm", "cold"), ("live",)):
            for number in range(1, settings.rounds + 1):
                for database in DATABASES if number % 2 else DATABASES[::-1]:
                    store = stores[database]
                    store.start()
                    for cache in cast(tuple[Cache, ...], caches):
                        timing.phase(store, cache, number)
                        say(f"{predictions} {database} {cache} {number}/{settings.rounds}")
                    store.stop()
    return Size(
        predictions=predictions,
        as_of=as_of,
        compared_answers=compared,
        loadings=loadings,
        phases=timing.phases,
        discarded=timing.discarded,
        runs=timing.runs,
    )


def say(text: str) -> None:
    sys.stderr.write(f"{datetime.now():%H:%M:%S} {text}\n")
    sys.stderr.flush()


def run_all(
    source: pd.DataFrame,
    source_sha256: str | None,
    settings: Settings,
    *,
    is_draft: bool,
    partial: Path = PARTIAL,
) -> Report:
    commit = output_of("git", "rev-parse", "HEAD")
    about: dict[str, Any] = {}
    key = json.dumps([commit, source_sha256, is_draft, settings.model_dump(exclude={"sizes"})])
    folder = partial / hashlib.sha256(key.encode()).hexdigest()[:16]
    sizes: list[Size] = []
    for predictions in settings.sizes:
        path = folder / f"{predictions}.json"
        if path.exists() and not is_draft:
            kept = json.loads(path.read_text(encoding="utf-8"))
            size, about = Size.model_validate_json(json.dumps(kept["size"])), kept["about"]
            say(f"{predictions} predictions were measured before, in {path}")
        else:
            before = sizes[-1] if sizes else None
            size = run_size(source, settings, predictions, before, is_draft=is_draft, about=about)
            if not is_draft:
                folder.mkdir(parents=True, exist_ok=True)
                text = json.dumps({"size": size.model_dump(mode="json"), "about": about})
                path.write_text(text, encoding="utf-8")
        sizes.append(size)
    return Report.model_validate(
        {
            "format": FORMAT,
            "level": "databases",
            "commit": commit,
            "is_official": not is_draft,
            "images": images(),
            **about,
            "source_sha256": source_sha256,
            "machine": machine(),
            "settings": settings,
            "sizes": sizes,
        }
    )


def summary(report: Report) -> str:
    """By query and by size, and never one winner."""
    lines = []
    for one in readings(report):
        index = " with the second index" if one.second_index else ""
        times = f", at least {one.at_least_times:.1f} times" if one.at_least_times else ""
        lines.append(
            f"{one.predictions:>9} {one.cache} {one.clients} clients, {one.query}{index}: "
            f"{one.faster}{times}"
        )
    enough = postgres_is_enough(report)
    lines.append(
        "This report cannot say if PostgreSQL alone is enough"
        if enough is None
        else f"PostgreSQL alone is enough for this volume: {'yes' if enough else 'no'}"
    )
    return "\n".join(lines) + "\n"


def track(path: Path) -> str:
    """The same file in MLflow. The report has no row, card or transaction."""
    from fraud_platform.registry.server import connect

    connect()
    import mlflow

    report = Report.model_validate_json(path.read_text(encoding="utf-8"))
    experiment = mlflow.set_experiment(EXPERIMENT)
    tags = {
        "mlflow.source.git.commit": report.commit,
        "mlflow.user": "not recorded",
        "mlflow.source.name": "tools/benchmark_databases.py",
        "run_type": "official" if report.is_official else "development",
        "data.sha256.train": report.source_sha256 or "made up",
    }
    with mlflow.start_run(
        experiment_id=experiment.experiment_id, tags=tags, log_system_metrics=False
    ) as run:
        mlflow.log_params(report.settings.model_dump())
        for size in report.sizes:
            for loading in size.loadings:
                name = f"{loading.database}.{size.predictions}"
                mlflow.log_metric(f"{name}.rows_per_second", loading.rows_per_second)
                disk = sum(table.data_mb + table.index_mb for table in loading.tables)
                mlflow.log_metric(f"{name}.disk_mb", disk)
        mlflow.log_artifact(str(path), "files")
        mlflow.log_text(summary(report), "files/summary.txt")
    return str(run.info.run_id)


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--splits", type=Path, default=ROOT / "data/processed/sparkov")
    kind = parser.add_mutually_exclusive_group(required=True)
    kind.add_argument("--draft", type=Path, help="write a try here, also on a busy machine")
    kind.add_argument("--official", action="store_true", help="replace the committed result")
    kind.add_argument("--track", type=Path, help="only send this report to MLflow")
    options = parser.parse_args(arguments)
    if options.track:
        sys.stdout.write(f"{track(options.track)}\n")
        return 0
    changed = output_of("git", "status", "--porcelain", "--", ".", ":!benchmarks/databases.json")
    if options.official and changed:
        raise SystemExit("Commit the changes first, because the result names the commit")
    settings = read_settings(options.config)
    checksum = manifest_checksums(options.splits, (TRAIN,))[TRAIN]
    source = read_split(options.splits, TRAIN, checksum)
    try:
        report = run_all(source, checksum, settings, is_draft=not options.official)
    except StoreError as error:
        raise SystemExit(str(error)) from error
    target = TARGET if options.official else options.draft
    target.write_text(as_json(report), encoding="utf-8", newline="\n")
    sys.stderr.write(summary(report))
    say(f"written to {target}. Send it to MLflow with --track")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
