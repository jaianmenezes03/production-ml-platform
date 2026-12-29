"""The rows, the queries and the rule of the benchmark of the databases, without a database."""

import csv
import io
import re
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import pandas as pd
import pytest
from pydantic import ValidationError
from training_data import synthetic_transactions

import benchmark_database_stores as stores
import benchmark_databases
from benchmark_database_report import (
    DATABASES,
    QUERIES,
    Case,
    Database,
    Report,
    Run,
    Settings,
    Size,
    as_json,
    cases_of,
    compare,
    postgres_is_enough,
    readings,
)
from benchmark_database_rows import FEATURES, Rows
from fraud_platform.features.model_inputs import build_model_inputs

ROOT = Path(__file__).parents[2]
AS_OF = datetime(2026, 12, 29, 20)
SOURCE_ROWS = 2000


def make(size: int, seed: int = 7) -> Rows:
    source = synthetic_transactions()
    return Rows(source, size, seed, AS_OF, batch_rows=400, repeated_share=0.1)


def read(rows: Rows) -> dict[str, list[dict[str, str]]]:
    """Every row that is sent, by table and with the names of the columns."""
    found: dict[str, list[dict[str, str]]] = {}
    for batch in rows.batches():
        for table, content in batch.content.items():
            lines = csv.reader(io.StringIO(content.decode()))
            read = [dict(zip(batch.columns[table], line, strict=True)) for line in lines]
            assert len(read) == batch.rows[table]
            found.setdefault(table, []).extend(read)
    return found


@pytest.fixture(scope="module")
def large() -> tuple[Rows, dict[str, list[dict[str, str]]]]:
    """More rows than the source has, so there are two copies."""
    rows = make(3000)
    return rows, read(rows)


def unique(rows: list[dict[str, str]], key: str) -> dict[str, dict[str, str]]:
    return {row[key]: row for row in rows}


def test_the_same_seed_gives_the_same_rows() -> None:
    first, again, other = make(900), make(900), make(900, seed=8)
    assert read(first) == read(again)
    read(other)
    assert first.checksum == again.checksum != other.checksum
    # Reading twice is what the second database does.
    read(first)
    assert first.checksum == again.checksum
    assert first.parameters(5) == again.parameters(5)


def test_there_are_as_many_rows_as_asked_and_some_come_again(
    large: tuple[Rows, dict[str, list[dict[str, str]]]],
) -> None:
    _, sent = large
    predictions = unique(sent["predictions"], "request_id")
    assert len(predictions) == len(unique(sent["transactions"], "trans_num")) == 3000
    assert len(sent["batch_features"]) == 3000
    repeated = len(sent["predictions"]) - 3000
    # A tenth of the rows, except the ones of the last batch.
    assert 180 < repeated < 340
    assert len(sent["transactions"]) - 3000 == repeated
    # The same event with the same content.
    assert all(predictions[row["request_id"]] == row for row in sent["predictions"])
    ids = {row["transaction_id"] for row in predictions.values()}
    assert ids == set(unique(sent["transactions"], "trans_num"))
    assert ids == set(unique(sent["batch_features"], "transaction_id"))


def test_the_copies_have_new_ids_and_later_times(
    large: tuple[Rows, dict[str, list[dict[str, str]]]],
) -> None:
    source = synthetic_transactions()
    _, sent = large
    rows = unique(sent["transactions"], "trans_num")
    assert not rows.keys() & set(source["trans_num"])
    times = [datetime.fromisoformat(row["trans_date_trans_time"]) for row in rows.values()]
    old = {time.to_pydatetime() for time in source["trans_date_trans_time"]}
    # 105 weeks later, and one more for the second copy.
    assert {time - timedelta(weeks=105) for time in times} - old
    assert all(
        time - timedelta(weeks=105) in old or time - timedelta(weeks=106) in old for time in times
    )
    assert times == sorted(times)
    # 12 cards in the source, and the ones of the second copy are others.
    assert 12 < len({row["card_id"] for row in rows.values()}) <= 24


def test_a_smaller_size_has_fewer_cards_and_the_same_period() -> None:
    small, larger = make(500), make(2000)
    cards = [{row["card_id"] for row in read(rows)["transactions"]} for rows in (small, larger)]
    assert len(cards[0]) < len(cards[1]) == 12
    for rows in (small, larger):
        assert (rows.last - rows.first).item() > timedelta(days=38)


def test_the_features_are_still_the_ones_of_the_card() -> None:
    """The amounts of a card change by one factor, so counts stay and means follow the sums."""
    rows = make(SOURCE_ROWS)
    sent = unique(read(rows)["predictions"], "request_id")
    source = synthetic_transactions()
    expected = build_model_inputs(source)
    expected.index = pd.Index(source["trans_date_trans_time"] + timedelta(weeks=105))
    ratios = []
    for row in sent.values():
        right = expected.loc[pd.Timestamp(row["occurred_at"])]
        for window in ("1h", "1d", "7d", "30d"):
            count = int(row[f"card_count_{window}"])
            assert count == right[f"card_count_{window}"]
            mean = row[f"card_amount_mean_{window}"]
            # A card without a past has no mean, and the empty value is null.
            assert (mean == "") == (count == 0)
            if count:
                total = float(row[f"card_amount_sum_{window}"])
                assert float(mean) == pytest.approx(total / count)
                ratios.append(total / right[f"card_amount_sum_{window}"])
        assert int(row["hour_of_day"]) == right["hour_of_day"]
        assert (row["card_seconds_since_last"] == "") == (row["latest_known_transaction"] == "")
    assert 0.89 < min(ratios) < 0.98 < 1.02 < max(ratios) < 1.11


def test_a_few_rows_of_the_batch_are_different() -> None:
    sent = read(make(SOURCE_ROWS))
    service = unique(sent["predictions"], "transaction_id")
    different = [
        row["transaction_id"]
        for row in sent["batch_features"]
        if any(row[name] != service[row["transaction_id"]][name] for name in FEATURES)
    ]
    assert 2 <= len(different) <= 25


def test_a_label_waits_until_it_is_known(
    large: tuple[Rows, dict[str, list[dict[str, str]]]],
) -> None:
    rows, sent = large
    labels = sent["labels"]
    last = rows.last.item()
    assert labels
    assert all(datetime.fromisoformat(row["known_at"]) <= last for row in labels)
    assert all(row["known_at"] >= row["occurred_at"] for row in labels)
    transactions = unique(sent["transactions"], "trans_num")
    for row in labels:
        transaction = transactions[row["transaction_id"]]
        assert row["occurred_at"] >= transaction["trans_date_trans_time"]
    waiting = rows.live(0, 10, 5.0, 3)
    [first, *_] = csv.reader(io.StringIO(waiting.content["labels"].decode()))
    known = dict(zip(waiting.columns["labels"], first, strict=True))["known_at"]
    assert datetime.fromisoformat(known) > last


def test_what_arrives_later_is_new_every_time(
    large: tuple[Rows, dict[str, list[dict[str, str]]]],
) -> None:
    rows, sent = large
    predictions = set(unique(sent["predictions"], "request_id"))
    labels = {(row["transaction_id"], row["revision"]) for row in sent["labels"]}
    before = (len(predictions), len(labels))
    # More than the labels that wait, so some come with a new revision.
    for number in range(20):
        batch = rows.live(number, 10, 5.0, 60)
        assert batch.rows == dict.fromkeys(
            ("predictions", "transactions", "batch_features"), 10
        ) | {"labels": 60}
        found = {
            table: [
                dict(zip(batch.columns[table], line, strict=True))
                for line in csv.reader(io.StringIO(content.decode()))
            ]
            for table, content in batch.content.items()
        }
        assert all(row["occurred_at"] > str(rows.last.item()) for row in found["predictions"])
        predictions |= {row["request_id"] for row in found["predictions"]}
        labels |= {(row["transaction_id"], row["revision"]) for row in found["labels"]}
    assert (len(predictions), len(labels)) == (before[0] + 200, before[1] + 1200)
    assert rows.live(3, 10, 5.0, 3) == rows.live(3, 10, 5.0, 3)


def test_parameters_ask_for_something_that_exists(
    large: tuple[Rows, dict[str, list[dict[str, str]]]],
) -> None:
    rows, sent = large
    found = rows.parameters(20)
    cards = {row["card_id"] for row in sent["transactions"]}
    ids = {row["trans_num"] for row in sent["transactions"]}
    assert all(one["transaction"] in ids and str(one["card"]) in cards for one in found)
    assert found[0]["transaction"] in {row["transaction_id"] for row in sent["predictions"]}
    for one in found:
        assert (one["week"]["end"] - one["week"]["start"]).days == 7
        assert (one["month"]["end"] - one["month"]["start"]).days == 30
        assert one["month"]["end"] <= one["known"]
    assert len({one["week"]["start"] for one in found}) > 5
    with pytest.raises(ValueError, match="Read all the batches first"):
        make(500).parameters(1)


@pytest.mark.parametrize(
    ("size", "source"),
    [(0, synthetic_transactions()), (5, synthetic_transactions().iloc[:0])],
)
def test_rows_need_a_size_and_a_source(size: int, source: pd.DataFrame) -> None:
    with pytest.raises(ValueError, match="at least one row"):
        Rows(source, size, 1, AS_OF, batch_rows=10, repeated_share=0.1)


def test_a_source_out_of_order_is_refused() -> None:
    source = synthetic_transactions().iloc[::-1]
    with pytest.raises(ValueError, match="in the order of their times"):
        Rows(source, 5, 1, AS_OF, batch_rows=10, repeated_share=0.1)


# The queries and the tables.


def test_the_columns_arrive_in_the_order_of_both_databases() -> None:
    """COPY and CSV go by position, so another order would put a value in the wrong column."""
    sent: dict[str, list[str]] = {}
    for batch in make(500).batches():
        sent |= batch.columns
    script = (stores.SQL / "postgres.sql").read_text(encoding="utf-8")
    for table, columns in sent.items():
        body = re.search(rf"^CREATE TABLE {table} \((.*?)^\)", script, re.M | re.S)
        assert body is not None
        assert re.findall(r"^    ([a-z]\w*) ", body[1], re.M) == columns
        assert list(stores.clickhouse_columns()[table]) == columns


@pytest.mark.parametrize("database", DATABASES)
def test_every_query_is_there_for_both(database: Database) -> None:
    found = stores.read_queries(database, make(500).edges())
    assert set(found) == {"round_trip", *QUERIES}
    assert not any("{d" in query for query in found.values())
    # Without it, a repeated event would count twice in ClickHouse.
    if database == "clickhouse":
        for query in QUERIES:
            assert found[query].count("FROM events.predictions") == 1
            assert re.search(r"FROM events\.predictions (AS p )?FINAL", found[query])


def test_the_tables_of_the_values_that_arrive() -> None:
    text = stores.insert_of("predictions")
    assert text.startswith("INSERT INTO events.predictions (version, request_id, ")
    assert ", arrived_at, features) SELECT version, " in text
    assert "tuple(amt, category, card_count_1h, " in text
    assert "DateTime64(6, \\'UTC\\')" in text
    assert stores.insert_of("batch_features").startswith("INSERT INTO evaluation.batch_features (")


def test_answers_of_both_databases_are_compared_by_value() -> None:
    first = [
        (datetime(2021, 1, 5), "home", Decimal("1.5"), [0.1 + 0.2, 1.0], None),
        (datetime(2021, 1, 5, 3), "travel", 2, [1.0, 2.0], None),
    ]
    second = [
        ("2021-01-05 03:00:00", "travel", 2, [1, 2], None),
        ("2021-01-05", "home", 1.5, [0.3, 1], None),
    ]
    assert stores.same_answers(first, second)
    assert stores.plain(UUID(int=5)) == str(UUID(int=5))
    for changed in (
        second[:1],
        [second[0], ("2021-01-05", "home", 1.500001, [0.3, 1], None)],
        [second[0], ("2021-01-05", "home", 1.5, [0.3, 1.1], None)],
        [second[0], ("2021-01-05", "home", 1.5, [0.3], None)],
        [second[0], ("2021-01-05", "home", 1.5, [0.3, 1], 0.0)],
        [("2021-01-05 03:00:00", "travel", 3, [1, 2], None), second[1]],
        [("2021-01-05 03:00:01", "travel", 2, [1, 2], None), second[1]],
    ):
        assert not stores.same_answers(first, changed)
    # Whole numbers never get a tolerance.
    assert not stores.same_answers([(10**12,)], [(10**12 + 1,)])


def test_a_plan_does_not_keep_who_it_looked_for() -> None:
    plan = f"Index Cond: (card_id = '981'::bigint) Filter: (transaction_id = '{'a1' * 16}'::text)"
    assert stores.without_ids(plan) == (
        "Index Cond: (card_id = <card>::bigint) Filter: (transaction_id = '<transaction>'::text)"
    )


def test_the_same_answers_are_required() -> None:
    first: Any = {(query, False): [[(1, 2.0)], [(3, 4.0)]] for query in QUERIES}
    second = first | {("latest_of_card", True): [[(1, 2.0)], [(3, 4.0)]]}
    assert benchmark_databases.require_same_answers(first, second) == dict.fromkeys(QUERIES, 2)
    wrong = second | {("latest_of_card", True): [[(1, 2.0)], [(3, 5.0)]]}
    with pytest.raises(
        stores.StoreError, match=r"latest_of_card with the second index .* number 2"
    ):
        benchmark_databases.require_same_answers(first, wrong)
    empty = first | {("one_transaction", False): [[], []]}
    with pytest.raises(stores.StoreError, match="Every answer of one_transaction is empty"):
        benchmark_databases.require_same_answers(empty, empty)


# The rule, which was fixed before any number.


def run(database: str, number: int, p95: float | None, **changes: object) -> Run:
    return Run.model_validate(
        {
            "query": "latest_of_card",
            "database": database,
            "cache": "live",
            "clients": 1,
            "round": number,
            "queries": 10,
            "errors": {} if p95 else {"57014": 10},
            "seconds": 1.0,
            **dict.fromkeys(("p50_ms", "p95_ms", "p99_ms"), p95),
            "cpu_ms_per_query": 1.0,
        }
        | changes
    )


@pytest.mark.parametrize(
    ("postgres", "clickhouse", "faster", "times"),
    [
        ((80.0, 80.0, 80.0), (100.0, 100.0, 200.0), "postgres", 1.25),
        ((100.0, 100.0, 100.0), (50.0, 20.0, 10.0), "clickhouse", 2.0),
        # Under 20% in one round.
        ((81.0, 50.0, 50.0), (100.0, 100.0, 100.0), "tie", None),
        # Not in every round.
        ((50.0, 50.0, 200.0), (100.0, 100.0, 100.0), "tie", None),
        ((None, None, None), (100.0, 100.0, 100.0), "clickhouse", None),
        ((None, None, None), (None, None, None), "tie", None),
        ((None, 200.0, 200.0), (100.0, 100.0, 100.0), "clickhouse", 2.0),
    ],
)
def test_who_is_faster(
    postgres: tuple[float | None, ...],
    clickhouse: tuple[float | None, ...],
    faster: str,
    times: float | None,
) -> None:
    first = [run("postgres", number, one) for number, one in enumerate(postgres, 1)]
    second = [run("clickhouse", number, one) for number, one in enumerate(clickhouse, 1)]
    assert compare(first[::-1], second) == (faster, times)
    with pytest.raises(ValueError, match="nothing to compare"):
        compare([], [])


def test_a_run_says_what_failed() -> None:
    assert run("postgres", 1, None).p95_ms is None
    with pytest.raises(ValidationError, match="more errors than queries"):
        run("postgres", 1, 5.0, errors={"57014": 11})
    with pytest.raises(ValidationError, match="exactly when a query ended"):
        run("postgres", 1, None, errors={})
    assert run("clickhouse", 1, 5.0, second_index=True).second_index
    for database, query in (("postgres", "latest_of_card"), ("clickhouse", "sequence_gaps")):
        with pytest.raises(ValidationError, match="no second index"):
            run(database, 1, 5.0, second_index=True, query=query)


BACKGROUND = {"container_cpus": {}, "machine_cpus": 0.5, "of_cpus": 12}


def report(**changes: object) -> dict[str, Any]:
    settings = benchmark_databases.read_settings().model_copy(
        update={"sizes": [10_000_000], "clients": [1]}
    )
    rounds = range(1, settings.rounds + 1)
    size = {
        "predictions": 10_000_000,
        "as_of": AS_OF,
        "compared_answers": dict.fromkeys(QUERIES, 10),
        "loadings": [
            {
                "database": database,
                "checksum": "a" * 64,
                "rows_sent": 10,
                "batches": 1,
                "seconds": 1.0,
                "rows_per_second": 10.0,
                "slowest_batch_ms": 1000.0,
                "settle_seconds": 0.0,
                "cpu_seconds": 1.0,
                "peak_memory_mb": 100.0,
                "tables": [{"name": "labels", "rows": 5, "data_mb": 1.0, "index_mb": 0.0}],
                "plans": [],
            }
            for database in DATABASES
        ],
        "phases": [
            {
                "round": number,
                "waited_seconds": 0.0,
                "before": BACKGROUND,
                "during_machine_cpus": [5.0],
                "after": BACKGROUND,
                "database": database,
                "cache": cache,
            }
            for database in DATABASES
            for cache in ("warm", "cold", "live")
            for number in rounds
        ],
        "discarded": [],
        "runs": [
            run(database, number, 900.0, cache=cache, **case.model_dump())
            for database in DATABASES
            for cache in ("warm", "cold", "live")
            for case in cases_of(database, cache)
            for number in rounds
        ],
    }
    return {
        "format": 1,
        "level": "databases",
        "commit": "b" * 40,
        "is_official": True,
        "images": dict.fromkeys(DATABASES, "image"),
        "versions": dict.fromkeys(DATABASES, "1"),
        "database_settings": {database: {} for database in DATABASES},
        "source_sha256": "c" * 64,
        "machine": {
            "processor": "a",
            "system": "b",
            "docker": "c",
            "docker_cpus": 12,
            "docker_memory_mb": 100.0,
        },
        "settings": settings,
        "sizes": [size],
    } | changes


def with_size(**changes: object) -> dict[str, Any]:
    whole = report()
    whole["sizes"][0] |= changes
    return whole


def test_postgres_alone_is_enough_only_under_a_second_in_every_run() -> None:
    whole = Report.model_validate(report())
    assert postgres_is_enough(whole) is True
    slow = [
        one.model_copy(update={"p95_ms": 1000.0})
        if (one.database, one.cache, one.query, one.round)
        == ("postgres", "live", "sequence_gaps", 2)
        else one
        for one in whole.sizes[0].runs
    ]
    assert postgres_is_enough(Report.model_validate(with_size(runs=slow))) is False
    # The other caches and the other database do not decide it.
    others = [
        one.model_copy(update={"p95_ms": 5000.0})
        if one.database == "clickhouse" or one.cache != "live"
        else one
        for one in whole.sizes[0].runs
    ]
    assert postgres_is_enough(Report.model_validate(with_size(runs=others))) is True
    assert postgres_is_enough(Report.model_validate(report(is_official=False))) is None


def test_a_report_needs_every_run_and_every_phase() -> None:
    whole = Report.model_validate(report())
    size = whole.sizes[0]
    for changes in ({"runs": size.runs[1:]}, {"runs": [*size.runs, size.runs[0]]}):
        with pytest.raises(ValidationError, match="one run in every round"):
            Report.model_validate(with_size(**changes))
    with pytest.raises(ValidationError, match="load of the machine is needed"):
        Report.model_validate(with_size(phases=size.phases[1:]))
    with pytest.raises(ValidationError, match="Every size of the settings"):
        Report.model_validate(report(sizes=[size, size]))


def test_both_databases_need_the_same_rows() -> None:
    first, second = report()["sizes"][0]["loadings"]
    for changes, problem in (
        ([first, second | {"checksum": "d" * 64}], "did not get the same rows"),
        ([first, second | {"tables": []}], "do not have the same rows"),
        ([second, first], "loaded once"),
    ):
        with pytest.raises(ValidationError, match=problem):
            Report.model_validate(with_size(loadings=changes))
    with pytest.raises(ValidationError, match="answers compared"):
        Report.model_validate(with_size(compared_answers={"sequence_gaps": 1}))


def test_an_official_report_was_quiet() -> None:
    size = report()["sizes"][0]
    busy = BACKGROUND | {"machine_cpus": 3.1}
    # The database and its client have 5 CPUs, and the rest of this machine a quarter of 12.
    for changes in (
        {"before": busy},
        {"after": busy},
        {"during_machine_cpus": [5.0, 8.1]},
    ):
        phases = [size["phases"][0] | changes, *size["phases"][1:]]
        with pytest.raises(ValidationError, match="The machine was busy"):
            Report.model_validate(with_size(phases=phases))
        whole = with_size(phases=phases) | {"is_official": False}
        assert Report.model_validate(whole).is_official is False
    fine = [size["phases"][0] | {"during_machine_cpus": [8.0]}, *size["phases"][1:]]
    Report.model_validate(with_size(phases=fine))
    thrown = size["phases"][0] | {"reason": "during"}
    with pytest.raises(ValidationError, match="thrown away without a reason"):
        Report.model_validate(with_size(discarded=[thrown]))
    Report.model_validate(with_size(discarded=[thrown | {"during_machine_cpus": [8.1]}]))
    with pytest.raises(ValidationError, match="training split"):
        Report.model_validate(report(source_sha256=None))


def test_the_file_is_the_same_report() -> None:
    whole = Report.model_validate(report())
    text = as_json(whole)
    assert Report.model_validate_json(text) == whole
    # One line for each run, so that the file stays small enough for the repository.
    assert sum('"p95_ms"' in line for line in text.splitlines()) == len(whole.sizes[0].runs)


def test_the_summary_is_by_query_and_by_size() -> None:
    whole = Report.model_validate(report())
    found = readings(whole)
    # Eight queries and two second indexes in each cache, and the round trip.
    assert len(found) == 31
    assert {one.faster for one in found} == {"tie"}
    text = benchmark_databases.summary(whole)
    assert len(text.splitlines()) == 32
    assert text.endswith("PostgreSQL alone is enough for this volume: yes\n")


def test_the_settings_are_the_ones_of_the_plan() -> None:
    settings = benchmark_databases.read_settings()
    assert (settings.cpus, settings.memory_mb, settings.rounds) == (4.0, 4096, 3)
    assert settings.sizes == [100_000, 1_000_000, 10_000_000]
    assert settings.clients == [1, 4, 8]
    assert settings.batch_rows == 10_000
    found = stores.postgres_settings(settings)
    assert found["shared_buffers"] == "1024MB"
    assert found["effective_cache_size"] == "3072MB"
    for name in ("sizes", "clients"):
        with pytest.raises(ValidationError, match="smallest to the largest"):
            Settings.model_validate(settings.model_dump() | {name: [4, 1]})


def test_a_size_that_ended_is_not_measured_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    whole = Report.model_validate(report())
    asked: list[tuple[int, bool]] = []

    def run_size(
        _source: object,
        _settings: object,
        predictions: int,
        before: Size | None,
        *,
        is_draft: bool,
        about: dict[str, Any],
    ) -> Size:
        asked.append((predictions, before is not None))
        about["versions"] = dict.fromkeys(DATABASES, "1")
        about["database_settings"] = {database: {} for database in DATABASES}
        if len(asked) == 2:
            raise stores.StoreError("stopped")
        return whole.sizes[0].model_copy(update={"predictions": predictions})

    monkeypatch.setattr(benchmark_databases, "run_size", run_size)
    monkeypatch.setattr(benchmark_databases, "output_of", lambda *_: "b" * 40)
    monkeypatch.setattr(benchmark_databases, "machine", lambda: whole.machine)
    settings = whole.settings.model_copy(update={"sizes": [10, 100]})

    def start(seed: int = 5) -> Report:
        used = settings.model_copy(update={"seed": seed})
        source = synthetic_transactions()
        return benchmark_databases.run_all(source, "c" * 64, used, is_draft=False, partial=tmp_path)

    with pytest.raises(stores.StoreError, match="stopped"):
        start()
    assert [size.predictions for size in start().sizes] == [10, 100]
    assert asked == [(10, False), (100, True), (100, True)]
    # Another setting is another measurement.
    start(seed=1)
    assert asked[3:] == [(10, False), (100, True)]


def test_the_next_size_needs_enough_disk() -> None:
    class Disk:
        def __init__(self, free: int) -> None:
            self.free = free

        def free_mb(self) -> int:
            return self.free

    before = Report.model_validate(report()).sizes[0]
    # 1 MB now, so 2 MB for twice the rows, and three times that to be safe.
    benchmark_databases.require_space(cast(Any, Disk(6)), before, 20_000_000)
    benchmark_databases.require_space(cast(Any, Disk(0)), None, 20_000_000)
    with pytest.raises(stores.StoreError, match="need 6 MB, and 5 MB are free"):
        benchmark_databases.require_space(cast(Any, Disk(5)), before, 20_000_000)


def test_a_case_with_a_second_index_is_only_of_clickhouse() -> None:
    assert Case(query="round_trip") in cases_of("postgres", "warm")
    assert Case(query="round_trip") not in cases_of("postgres", "cold")
    assert not any(case.second_index for case in cases_of("postgres", "warm"))
    assert sum(case.second_index for case in cases_of("clickhouse", "live")) == 2


@pytest.mark.slow
def test_the_report_is_kept_in_mlflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import mlflow

    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}")
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "databases.json"
    path.write_text(as_json(Report.model_validate(report())), encoding="utf-8")
    found = mlflow.get_run(benchmark_databases.track(path))
    assert found.data.tags["mlflow.source.git.commit"] == "b" * 40
    assert found.data.tags["data.sha256.train"] == "c" * 64
    assert found.data.tags["mlflow.user"] == "not recorded"
    assert found.data.params["cpus"] == "4.0"
    assert found.data.metrics["postgres.10000000.disk_mb"] == 1.0
    kept = mlflow.artifacts.load_text(f"{found.info.artifact_uri}/files/databases.json")
    assert kept == path.read_text(encoding="utf-8")
