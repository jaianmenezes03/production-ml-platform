"""The format of the benchmark of the databases, and the rule to read it from docs/plans/phase-6.md.

The rule was written before any measurement. Nothing here gives one winner for everything.
"""

from collections.abc import Iterable
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from benchmark_report import MIN_ROUNDS, Count, Machine, Part, Positive, RoundLoad, Sha256

FORMAT = 1
# A difference under this is a tie. So is one that is not in every round.
DIFFERENCE = 0.2
# PostgreSQL alone is enough for the largest size if every query stays under it.
ENOUGH_SIZE, ENOUGH_MS = 10_000_000, 1000.0
# The part of the machine that the program that asks can use, besides the database.
CLIENT_CPUS = 1.0

Database = Literal["postgres", "clickhouse"]
Cache = Literal["warm", "cold", "live"]
Query = Literal[
    "round_trip",
    "scores_by_hour",
    "feature_distribution",
    "predictions_with_labels",
    "delay_of_last_hour",
    "one_transaction",
    "latest_of_card",
    "service_against_batch",
    "sequence_gaps",
]
Whole = Annotated[int, Field(ge=0)]
NotNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]

# The time to ask for nothing. It is in every other query too, and is only measured once.
ROUND_TRIP: Query = "round_trip"
QUERIES: tuple[Query, ...] = (
    "scores_by_hour",
    "feature_distribution",
    "predictions_with_labels",
    "delay_of_last_hour",
    "one_transaction",
    "latest_of_card",
    "service_against_batch",
    "sequence_gaps",
)
# ClickHouse also runs these with a second index, because its key does not help them.
INDEXED: tuple[Query, ...] = ("one_transaction", "latest_of_card")
DATABASES: tuple[Database, ...] = ("postgres", "clickhouse")


class Settings(Part):
    """configs/database-benchmark.yaml."""

    cpus: Positive
    memory_mb: Count
    sizes: Annotated[list[Count], Field(min_length=1)]
    clients: Annotated[list[Count], Field(min_length=1)]
    rounds: Count
    seed: Whole
    parameters: Count
    seconds: Positive
    least_queries: Count
    cold_starts: Count
    batch_rows: Count
    repeated_share: Annotated[float, Field(ge=0, lt=1)]
    live_events_per_second: Count
    live_batch_seconds: Positive
    live_labels: Count

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        for values in (self.sizes, self.clients):
            if values != sorted(set(values)):
                raise ValueError("Sizes and clients go from the smallest to the largest, once each")
        return self


class Case(Part):
    query: Query
    # Only for ClickHouse, if it could use the second index.
    second_index: bool = False


class Run(Case):
    """One query over and over, with some clients at once. The times are of the ones that ended."""

    database: Database
    cache: Cache
    clients: Count
    round: Count
    queries: Count
    # By the code that the database gives. They are not in the times.
    errors: dict[str, Count] = Field(default_factory=dict)
    seconds: Positive
    p50_ms: Positive | None = None
    p95_ms: Positive | None = None
    p99_ms: Positive | None = None
    cpu_ms_per_query: NotNegative

    @model_validator(mode="after")
    def _times_of_what_ended(self) -> Self:
        failed = sum(self.errors.values())
        times = (self.p50_ms, self.p95_ms, self.p99_ms)
        if failed > self.queries:
            raise ValueError("There are more errors than queries")
        if any((time is None) != (failed == self.queries) for time in times):
            raise ValueError("A run has times exactly when a query ended")
        if self.second_index and (self.database != "clickhouse" or self.query not in INDEXED):
            raise ValueError("This query has no second index")
        return self


class Table(Part):
    name: str
    rows: Whole
    data_mb: NotNegative
    index_mb: NotNegative


class Plan(Case):
    text: str
    # Only ClickHouse gives them. The plan of PostgreSQL has its own.
    read_rows: Whole | None = None
    read_mb: NotNegative | None = None


class Loading(Part):
    """The batches one after the other, from one client. Making the rows is not in the time."""

    database: Database
    checksum: Sha256
    # Also the ones that came again.
    rows_sent: Count
    batches: Count
    seconds: Positive
    rows_per_second: Positive
    slowest_batch_ms: Positive
    # Until the merges end or the vacuum is done.
    settle_seconds: NotNegative
    cpu_seconds: Positive
    peak_memory_mb: Positive
    tables: list[Table]
    plans: list[Plan]


class Phase(RoundLoad):
    """Every query of one database with one kind of cache, and what the machine did around it."""

    database: Database
    cache: Cache
    # What the processes of the database kept, without the files that the system has in memory.
    # A cold cache restarts the database for each query, so it has none.
    peak_memory_mb: Positive | None = None
    live_batches: Whole = 0
    live_slowest_batch_ms: Positive | None = None


class DiscardedPhase(Phase):
    reason: Literal["during", "after"]


class Size(Part):
    predictions: Count
    # The clock of the arrivals. The rows are the same at any other time.
    as_of: datetime
    # How many answers were compared for each query, with none different.
    compared_answers: dict[Query, Count]
    loadings: list[Loading]
    phases: list[Phase]
    discarded: list[DiscardedPhase]
    runs: list[Run]

    @model_validator(mode="after")
    def _same_rows(self) -> Self:
        if [found.database for found in self.loadings] != list(DATABASES):
            raise ValueError("Each database is loaded once")
        first, second = self.loadings
        if first.checksum != second.checksum:
            raise ValueError("The databases did not get the same rows")
        if [(one.name, one.rows) for one in first.tables] != [
            (one.name, one.rows) for one in second.tables
        ]:
            raise ValueError("The databases do not have the same rows")
        if set(self.compared_answers) != set(QUERIES):
            raise ValueError("Every query has its answers compared")
        return self


class Report(Part):
    format: Literal[1]
    level: Literal["databases"]
    commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    # False for a try, whose times say nothing.
    is_official: bool
    images: dict[Database, str]
    versions: dict[Database, str]
    # What is different from the values that each database comes with.
    database_settings: dict[Database, dict[str, str]]
    # The training split. It is None for the made-up rows of a test.
    source_sha256: Sha256 | None
    machine: Machine
    settings: Settings
    sizes: Annotated[list[Size], Field(min_length=1)]

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if [size.predictions for size in self.sizes] != self.settings.sizes:
            raise ValueError("Every size of the settings is needed, in the same order")
        for size in self.sizes:
            self._require_runs(size)
        if self.is_official:
            self._require_official()
        return self

    def _require_runs(self, size: Size) -> None:
        rounds = range(1, self.settings.rounds + 1)
        wanted = {
            (database, cache, case.query, case.second_index, clients, number)
            for database in DATABASES
            for cache in ("warm", "cold", "live")
            for case in cases_of(database, cache)
            for clients in self.settings.clients
            for number in rounds
        }
        found = [
            (run.database, run.cache, run.query, run.second_index, run.clients, run.round)
            for run in size.runs
        ]
        if len(found) != len(set(found)) or set(found) != wanted:
            raise ValueError("Each case needs one run in every round")
        phases = {
            (database, cache, number)
            for database in DATABASES
            for cache in ("warm", "cold", "live")
            for number in rounds
        }
        kept = [(phase.database, phase.cache, phase.round) for phase in size.phases]
        if len(kept) != len(set(kept)) or set(kept) != phases:
            raise ValueError("The load of the machine is needed for every phase")

    def _require_official(self) -> None:
        if self.settings.rounds < MIN_ROUNDS:
            raise ValueError(f"An official result has at least {MIN_ROUNDS} rounds")
        if self.source_sha256 is None:
            raise ValueError("An official result comes from the training split")
        budget = self.settings.cpus + CLIENT_CPUS
        for size in self.sizes:
            for phase in size.phases:
                if not phase.before.is_quiet or phase.problem(budget):
                    raise ValueError("The machine was busy in a phase that was kept")
            for phase in size.discarded:
                if phase.reason != phase.problem(budget):
                    raise ValueError("A phase was thrown away without a reason in its load")


def cases_of(database: Database, cache: Cache) -> list[Case]:
    """The same ones for both, and the second indexes of ClickHouse."""
    cases = [Case(query=ROUND_TRIP)] if cache == "warm" else []
    cases += [Case(query=query) for query in QUERIES]
    if database == "clickhouse":
        cases += [Case(query=query, second_index=True) for query in INDEXED]
    return cases


class Reading(Case):
    """Who was faster at P95 in every round, for one size, cache and number of clients."""

    predictions: Count
    cache: Cache
    clients: Count
    faster: Database | Literal["tie"]
    # How many times the slower one took, in the round where they were closest. None if the slower
    # one failed in every round.
    at_least_times: Positive | None


def slowness(run: Run) -> float:
    """A query that failed is slower than any other."""
    return float("inf") if run.errors or run.p95_ms is None else run.p95_ms


def compare(postgres: Iterable[Run], clickhouse: Iterable[Run]) -> tuple[str, float | None]:
    pairs = list(
        zip(
            [slowness(run) for run in sorted(postgres, key=lambda run: run.round)],
            [slowness(run) for run in sorted(clickhouse, key=lambda run: run.round)],
            strict=True,
        )
    )
    if not pairs:
        raise ValueError("There is nothing to compare")
    for name, ordered in (
        ("postgres", pairs),
        ("clickhouse", [(second, first) for first, second in pairs]),
    ):
        # Two that failed are equal, and `inf <= inf` would say the opposite.
        if all(fast < slow and fast <= slow * (1 - DIFFERENCE) for fast, slow in ordered):
            closest = min(slow / fast for fast, slow in ordered)
            return name, None if closest == float("inf") else closest
    return "tie", None


def readings(report: Report) -> list[Reading]:
    found = []
    for size in report.sizes:
        for cache in ("warm", "cold", "live"):
            for case in cases_of("clickhouse", cache):
                for clients in report.settings.clients:
                    same = [
                        run
                        for run in size.runs
                        if (run.query, run.cache, run.clients) == (case.query, cache, clients)
                    ]
                    faster, times = compare(
                        [run for run in same if run.database == "postgres"],
                        [
                            run
                            for run in same
                            if run.database == "clickhouse"
                            and run.second_index == case.second_index
                        ],
                    )
                    found.append(
                        Reading.model_validate(
                            {
                                "query": case.query,
                                "second_index": case.second_index,
                                "predictions": size.predictions,
                                "cache": cache,
                                "clients": clients,
                                "faster": faster,
                                "at_least_times": times,
                            }
                        )
                    )
    return found


def postgres_is_enough(report: Report) -> bool | None:
    """If this volume alone does not need ClickHouse. None if the report cannot say it."""
    largest = [size for size in report.sizes if size.predictions == ENOUGH_SIZE]
    if not report.is_official or not largest:
        return None
    return all(
        slowness(run) < ENOUGH_MS
        for run in largest[0].runs
        if run.database == "postgres" and run.cache == "live"
    )


def as_json(report: Report) -> str:
    """Like `model_dump_json`, with each run in one line, because there are over a thousand."""
    lines = {
        size.predictions: [run.model_dump_json(exclude_defaults=True) for run in size.runs]
        for size in report.sizes
    }
    small = report.model_copy(
        update={"sizes": [size.model_copy(update={"runs": []}) for size in report.sizes]}
    )
    text = small.model_dump_json(indent=1)
    for found in lines.values():
        text = text.replace('"runs": []', '"runs": [\n' + ",\n".join(found) + "\n   ]", 1)
    return text + "\n"
