"""The benchmark of the databases on both of them, with few rows. Its times say nothing."""

import json
import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime
from importlib import import_module
from pathlib import Path

import pandas as pd
import pytest

import benchmark_databases
from benchmark_database_report import (
    DATABASES,
    QUERIES,
    Case,
    Database,
    Query,
    Report,
    Settings,
    as_json,
)
from benchmark_database_rows import Rows
from benchmark_database_stores import (
    VOLUMES,
    PostgresClient,
    QueryError,
    Store,
    StoreError,
    images,
    private_stores,
    same_answers,
)
from benchmark_model import output_of

pytestmark = pytest.mark.monitoring

SIZE = 3000
# Only the ones with an effect on the time are different from the real settings.
SETTINGS = benchmark_databases.read_settings().model_copy(
    update={
        "cpus": 2.0,
        "sizes": [SIZE],
        "clients": [2],
        "rounds": 1,
        "parameters": 4,
        "seconds": 0.2,
        "least_queries": 2,
        "cold_starts": 1,
        "batch_rows": 500,
        "repeated_share": 0.1,
        "live_batch_seconds": 0.5,
    }
)


@pytest.fixture(scope="module")
def source() -> pd.DataFrame:
    # The folder of the unit tests is only there when both are collected.
    rows: pd.DataFrame = import_module("training_data").synthetic_transactions()
    return rows


@pytest.fixture(scope="module")
def loaded(
    source: pd.DataFrame, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[tuple[dict[Database, Store], Rows]]:
    as_of = datetime.now().replace(second=0, microsecond=0)
    rows = Rows(source, SIZE, 7, as_of, batch_rows=500, repeated_share=0.1)
    with private_stores(tmp_path_factory.mktemp("databases"), SETTINGS, rows.edges()) as stores:
        for store in stores.values():
            store.create()
            benchmark_databases.load(store, rows)
        yield stores, rows


def answers(stores: dict[Database, Store], rows: Rows) -> dict[Query, int]:
    found = [benchmark_databases.answers_of(stores[one], rows.parameters(8)) for one in DATABASES]
    return benchmark_databases.require_same_answers(*found)


def test_both_give_the_same_answers(loaded: tuple[dict[Database, Store], Rows]) -> None:
    stores, rows = loaded
    assert answers(stores, rows) == dict.fromkeys(QUERIES, 8)
    # Loading everything again is what a broker does after a failure.
    before = {
        name: [(one.name, one.rows) for one in store.tables()] for name, store in stores.items()
    }
    for store in stores.values():
        benchmark_databases.load(store, rows)
        assert [(one.name, one.rows) for one in store.tables()] == before[store.database]
    assert before["postgres"] == before["clickhouse"]
    assert dict(before["postgres"])["predictions"] == SIZE
    assert answers(stores, rows) == dict.fromkeys(QUERIES, 8)


# One change for each query that no other one of these would show.
CHANGES = {
    "scores_by_hour": "UPDATE predictions SET score = score + 0.0001",
    "feature_distribution": "UPDATE predictions SET card_count_30d = card_count_30d + 1",
    "predictions_with_labels": "UPDATE labels SET status = 'withdrawn'",
    "delay_of_last_hour": "UPDATE predictions SET sent_at = sent_at - interval '1 ms'",
    "one_transaction": "UPDATE transactions SET merch_lat = merch_lat + 0.0001",
    "latest_of_card": "UPDATE predictions SET amt = amt + 0.01",
    "service_against_batch": "UPDATE batch_features SET distance_to_merchant_km = 0",
    "sequence_gaps": "DELETE FROM predictions WHERE sequence = 5",
}


@pytest.mark.parametrize("query", QUERIES)
def test_a_wrong_row_changes_the_answer(
    loaded: tuple[dict[Database, Store], Rows], query: str
) -> None:
    stores, rows = loaded
    case = Case.model_validate({"query": query})
    client = stores["postgres"].client()
    other = stores["clickhouse"].client()
    assert isinstance(client, PostgresClient)

    def is_same() -> bool:
        return all(
            same_answers(client.ask(case, values), other.ask(case, values))
            for values in rows.parameters(8)
        )

    assert is_same()
    client.run("BEGIN")
    client.run(CHANGES[query])
    assert not is_same()
    client.run("ROLLBACK")
    assert is_same()
    client.close()
    other.close()


def test_the_second_index_reads_less(loaded: tuple[dict[Database, Store], Rows]) -> None:
    """If it were off in both, the report would compare the same query with itself."""
    stores, rows = loaded
    parameters = rows.parameters(1)[0]
    with_index, without = (
        stores["clickhouse"].plan(Case(query="one_transaction", second_index=one), parameters)
        for one in (True, False)
    )
    assert "by_transaction" in with_index.text
    assert "by_transaction" not in without.text
    assert with_index.read_rows is not None
    assert without.read_rows is not None
    assert with_index.read_rows <= without.read_rows


def test_a_cold_start_has_nothing_in_memory(loaded: tuple[dict[Database, Store], Rows]) -> None:
    """The files that the system has in memory, before the database opens them again."""
    stores, _ = loaded
    for store in stores.values():
        store.stop()
        kept = cached_bytes(store)
        store.start()
        store.forget()
        store.stop()
        assert kept > 1_000_000
        assert cached_bytes(store) < kept / 2, store.database
        store.start()


def cached_bytes(store: Store) -> int:
    """`fincore` is in the image of ClickHouse, and any container can see the volume."""
    command = f"find {VOLUMES[store.database]} -type f -size +0 -exec fincore -nb -o RES {{}} +"
    text = output_of(
        *("docker", "run", "--rm", "--network", "none", "--volumes-from", store.container),
        *("--user", "0", "--entrypoint", "sh", images()["clickhouse"]),
        *("-c", command),
    )
    return sum(int(line) for line in text.split())


def test_a_query_that_fails_is_counted(loaded: tuple[dict[Database, Store], Rows]) -> None:
    stores, rows = loaded
    for store, setting in ((stores["postgres"], "57014"), (stores["clickhouse"], "159")):
        client = store.client()
        slow = (
            "SELECT pg_sleep(70)"
            if isinstance(client, PostgresClient)
            else "SELECT sleepEachRow(3) FROM numbers(3) SETTINGS max_execution_time = 1, "
            "max_block_size = 1"
        )
        if isinstance(client, PostgresClient):
            client.run("SET statement_timeout = '1s'")
        with pytest.raises(QueryError, match=f"^{setting}$"):
            client.run(slow)
        client.close()
    missing: dict[Query, str] = {
        "round_trip": "SELECT 1",
        "sequence_gaps": "SELECT * FROM missing",
    }
    broken = replace(stores["clickhouse"], queries=missing)
    times = benchmark_databases.Times()
    benchmark_databases.ask_together(
        broken,
        Case(query="sequence_gaps"),
        2,
        rows.parameters(2),
        seconds=0,
        least=3,
        is_over=lambda: False,
        times=times,
    )
    assert (times.milliseconds, dict(times.errors)) == ([], {"60": 6})
    gone = replace(stores["clickhouse"], password="wrong")  # noqa: S106
    with pytest.raises(StoreError, match="A client of clickhouse stopped"):
        benchmark_databases.ask_together(
            gone,
            Case(query="sequence_gaps"),
            2,
            rows.parameters(2),
            seconds=0,
            least=1,
            is_over=lambda: False,
            times=times,
        )


def test_the_whole_benchmark(source: pd.DataFrame, tmp_path: Path) -> None:
    settings = Settings.model_validate(SETTINGS.model_dump())
    report = benchmark_databases.run_all(source, None, settings, is_draft=True, partial=tmp_path)
    [size] = report.sizes
    assert not any(run.errors for run in size.runs)
    assert all(run.queries >= 2 for run in size.runs)
    assert all(phase.live_batches for phase in size.phases if phase.cache == "live")
    for loading in size.loadings:
        assert {table.name: table.rows for table in loading.tables}["predictions"] == SIZE
        assert loading.rows_sent > 3 * SIZE
        assert all(plan.text for plan in loading.plans)
    settings_found = report.database_settings
    assert settings_found["postgres"]["shared_buffers"] == "1GB"
    assert settings_found["clickhouse"]["max_memory_usage"] == "1500000000"
    text = as_json(report)
    assert Report.model_validate_json(text) == report
    # No id of a transaction or a card, and no password.
    plans = json.dumps([plan.text for loading in size.loadings for plan in loading.plans])
    assert not re.search(r"\b[0-9a-f]{32}\b|card_id = '?\d", plans)
    assert not re.search(r"password", text, re.I)
    assert benchmark_databases.summary(report).endswith(
        "cannot say if PostgreSQL alone is enough\n"
    )
    # Nothing of it stays in Docker.
    names = output_of("docker", "ps", "--all", "--format", "{{.Names}}")
    assert names.count("fraud-databases-") <= 2
