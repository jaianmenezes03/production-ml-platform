"""The tools of level 2 against the running service, and the format of its result."""

import json
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError
from small_package import write_small_package
from test_api import KEY, environment, running
from test_benchmarks import a_load, a_report
from test_contract import GOOD
from test_online_store import FakeFeast
from training_data import synthetic_transactions

import benchmark_client
import benchmark_server
import benchmark_service
from benchmark_client import Address, Seen, ask_all, differences, measure, order_of, parity
from benchmark_server import PARTS, VERSIONS, BatchedXGBoost
from benchmark_service_report import ServiceReport, cpu_savings, enters, p95_savings
from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.features.online_store import final_histories
from fraud_platform.registry.package import ModelPackage, read_package
from fraud_platform.serving.contract import parse_request
from fraud_platform.serving.prediction import NativeXGBoost, Predictor

# They train a model and run the service.
pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def packed(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    folder = tmp_path_factory.mktemp("package") / "small"
    return folder, write_small_package(folder)


@pytest.fixture(scope="module")
def package(packed: tuple[Path, str]) -> ModelPackage:
    return read_package(*packed)


@pytest.fixture
def feast() -> Iterator[FakeFeast]:
    with FakeFeast() as server:
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        yield server
        server.shutdown()


def requests_of(package: ModelPackage) -> list[dict[str, Any]]:
    """Of new cards, which need no history."""
    found = []
    for amount in (12.5, 900.0, 3.25):
        body = {**GOOD, "amount": amount}
        request = parse_request(json.dumps(body).encode())
        expected = Predictor(package).predict(request, CardHistory(request.transaction.card_id))
        found.append(
            {
                "body": body,
                "bytes": json.dumps(body).encode(),
                "score": expected.score,
                "decision": expected.decision.value,
            }
        )
    return found


@pytest.fixture
def serve(
    packed: tuple[Path, str], feast: FakeFeast, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[str], Address]]:
    # Only Linux has it, and the image is Linux.
    monkeypatch.setattr(benchmark_server, "peak_memory_mb", lambda: 100.0)
    opened: list[Any] = []

    def start(version: str) -> Address:
        settings = environment(
            packed, feast.address, connections=4, requests_per_second=100000, burst=100000
        )
        managers: tuple[Any, ...] = (benchmark_server.replaced(version), running(settings))
        for manager in managers:
            entered = manager.__enter__()
            opened.append(manager)
        port: int = entered.base_url.port
        return "127.0.0.1", port, KEY, 20.0

    yield start
    for manager in reversed(opened):
        manager.__exit__(None, None, None)


@pytest.mark.parametrize("version", VERSIONS)
def test_every_version_answers_as_the_service(
    serve: Callable[[str], Address], package: ModelPackage, version: str
) -> None:
    requests = requests_of(package) * 20
    address = serve(version)
    found = parity(address, requests)
    batch = found.pop("rows_per_batch")
    assert found.pop("largest_difference") <= 1e-6
    assert found == {"rows": 60, "different_decisions": 0}
    assert (batch is None) == (not version.startswith("batch"))


def test_parts_add_up_to_what_the_service_took(
    serve: Callable[[str], Address], package: ModelPackage, feast: FakeFeast
) -> None:
    def late(body: object) -> object:
        time.sleep(0.06)
        return body

    feast.edit = late
    case = {"version": "xgboost", "clients": 2, "rate": None}
    found = measure(serve("xgboost"), requests_of(package), case, seconds=1.0)
    parts = found["parts_ms"]
    assert list(parts) == list(PARTS)
    assert sum(parts.values()) == pytest.approx(found["service_mean_ms"], rel=0.05)
    # The delay is only in the part that has it.
    assert parts["store"] > 60
    assert max(time for part, time in parts.items() if part != "store") < 60
    assert found["slow_reads"] == found["predictions"]
    # A caller also waits for the network and the server, but not for the log.
    assert found["mean_ms"] > found["service_mean_ms"] - parts["log"]
    assert (found["failures"], found["seconds"] >= 1.0) == ({}, True)
    assert found["per_second"] == pytest.approx(found["predictions"] / found["seconds"])


def test_failures_are_counted_by_their_cause(
    serve: Callable[[str], Address],
    package: ModelPackage,
    feast: FakeFeast,
) -> None:
    address = serve("xgboost")
    requests = requests_of(package)

    def ask(where: Address) -> Seen:
        [seen] = ask_all(where, requests, 1, iter([(0, None)]))
        return seen

    assert len(ask(address).scores) == 1
    assert ask((*address[:2], "x" * 32, 20.0)).failures == {"unauthorized": 1}
    feast.status = 500
    refused = ask(address)
    assert (refused.failures, refused.seconds) == ({"store_unavailable": 1}, [])
    feast.status = 200
    assert ask(("127.0.0.1", 9, KEY, 20.0)).failures.total() == 1
    released = threading.Event()
    feast.edit = lambda body: (released.wait(20), body)[1]
    assert ask((*address[:3], 0.2)).failures == {"timeout": 1}
    released.set()


def test_wrong_answers_are_found() -> None:
    requests = [{"score": 0.5, "decision": "decline"}, {"score": 0.25, "decision": "review"}]
    seen = [Seen(scores=[(0, 0.5, "decline")]), Seen(scores=[(1, 0.5, "decline")])]
    assert differences(requests, seen) == {
        "rows": 2,
        "different_decisions": 1,
        "largest_difference": 0.25,
    }
    with pytest.raises(RuntimeError, match="Wrong answers"):
        benchmark_client.require_expected(requests, seen)


def test_fixed_rate_counts_the_wait_for_a_slow_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    # A real clock also counts how late a busy machine is.
    now = 0.0

    def sleep(seconds: float) -> None:
        nonlocal now
        now += seconds

    class Slow:
        def __init__(self, *_: object) -> None:
            pass

        def ask(self, _: bytes) -> tuple[int, dict[str, Any]]:
            sleep(0.1)
            return 200, {"score": 0.5, "decision": "review"}

        def close(self) -> None:
            pass

    monkeypatch.setattr(benchmark_client, "Caller", Slow)
    monkeypatch.setattr(benchmark_client, "clock", lambda: now)
    monkeypatch.setattr(benchmark_client, "time", SimpleNamespace(sleep=sleep))
    case = {"clients": None, "rate": 50.0}
    # One caller for a request every 20 ms, so each one waits 80 ms more than the one before.
    [seen] = ask_all(("", 0, "", 1.0), [{"bytes": b""}], 1, order_of(1, case, 0.1))
    assert len(seen.seconds) == 5
    assert seen.seconds[0] == pytest.approx(0.1, abs=0.05)
    assert seen.seconds[4] > 0.4
    assert seen.seconds == pytest.approx([0.1, 0.18, 0.26, 0.34, 0.42])


def test_scores_that_wait_together_are_one_batch(package: ModelPackage) -> None:
    rows = build_model_inputs(synthetic_transactions()).tail(40)
    values = list(zip(*(rows[name].tolist() for name in rows), strict=True))
    trees = BatchedXGBoost(package, pause=0.05)
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(trees.score, values))
    alone = NativeXGBoost(package)
    assert found == [alone.score(row) for row in values]
    assert trees.rows == 40
    assert trees.batches <= 20


def test_batch_that_fails_is_an_error_for_every_score(
    package: ModelPackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    trees = BatchedXGBoost(package, pause=0.05)
    monkeypatch.setattr(trees, "trees", None)
    with ThreadPoolExecutor(2) as pool:
        asked = [pool.submit(trees.uncalibrated, np.zeros((1, 30))) for _ in range(2)]
        assert all(one.exception(10) for one in asked)


def test_rows_have_only_their_past_and_the_ones_close_to_a_threshold(
    package: ModelPackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(benchmark_service, "ROWS", 30)
    monkeypatch.setattr(benchmark_service, "CLOSEST", 3)
    rows = synthetic_transactions()
    train, validation = rows.head(1000), rows.iloc[1000:1400].reset_index(drop=True)
    asked = benchmark_service.asked_rows(package, train, validation)
    assert (len(asked.rows), asked.timed) == (36, 30)
    assert len({row["body"]["card_id"] for row in asked.rows}) == 36
    histories = {history.card_id: history for history in asked.histories}
    assert len(histories) > 20
    predictor = Predictor(package)
    for row in asked.rows:
        card = row["body"]["card_id"]
        request = parse_request(json.dumps(row["body"]).encode())
        found = predictor.predict(request, histories.get(card, CardHistory(card)))
        assert found.score == pytest.approx(row["score"], rel=0, abs=1e-6)
        assert found.decision.value == row["decision"]
    scores = np.array([row["score"] for row in asked.rows])
    every = package.model.predict_proba(build_model_inputs(rows.head(1400)))[1000:, 1]
    for start, limit in ((30, package.policy.review), (33, package.policy.decline)):
        closest = np.sort(np.abs(every - limit))[:3]
        assert np.abs(scores[start : start + 3] - limit) == pytest.approx(closest)


@pytest.mark.parametrize("days", [[0, 40, 80, 80], [0, 1, 2, 3], [5], [5, 5], [0, 50, 50, 50]])
def test_shorter_past_gives_the_same_history(days: list[int]) -> None:
    start = pd.Timestamp("2020-01-01")
    past = pd.DataFrame(
        {
            "trans_num": pd.Series([f"t{number}" for number in range(len(days))], dtype="str"),
            "card_id": 7,
            "trans_date_trans_time": pd.Series(
                [start + pd.Timedelta(days=day) for day in days], dtype="datetime64[us]"
            ),
            "amt": 1.5,
        }
    )
    [whole] = final_histories(past)
    assert final_histories(benchmark_service.recent(past)) == [whole]
    assert isinstance(whole.transactions[0], CardTransaction)


def a_service_run(version: str, number: int, cpu: float, p95: float) -> dict[str, Any]:
    return {
        "version": version,
        "clients": 1,
        "rate": None,
        "round": number,
        "predictions": 100,
        "failures": {},
        "warm_up_failures": {},
        "seconds": 1.0,
        "per_second": 100.0,
        **{name: 1.0 for name in ("p50_ms", "p99_ms", "longest_ms", "mean_ms")},
        "p95_ms": p95,
        "service_mean_ms": 11.0,
        "parts_ms": dict.fromkeys(PARTS, 1.0),
        "slow_reads": 0,
        "cpu_seconds_per_prediction": cpu,
        "cpus_used": 1.0,
        "peak_memory_mb": 200.0,
        "rows_per_batch": None,
    }


def a_service_report(cpu: float = 0.79, p95: float = 0.89) -> dict[str, Any]:
    base = a_report()
    numbers = (1, 2, 3)
    runs = [a_service_run("xgboost", number, 1.0, 1.0) for number in numbers]
    # Good twice. Only the last round is on the limit.
    runs += [
        a_service_run(version, number, cpu if number == 3 else 0.1, p95 if number == 3 else 0.1)
        for version in ("onnx", "batch")
        for number in numbers
    ]
    return {
        **{name: base[name] for name in ("commit", "image", "model_digest", "machine")},
        "format": 1,
        "level": "service",
        "limits": {"cpus": 1.0, "memory_mb": 512},
        "around": {"client": {"cpus": 1.0, "memory_mb": 256}},
        "load": {**base["load"], "sample_seconds": 5.0},
        "rounds": [a_load(number) for number in numbers],
        "discarded": [{**a_load(2, during=9.0), "reason": "during"}],
        "parity": [
            {
                "version": version,
                "rows": 9,
                "different_decisions": 0,
                "largest_difference": 0.0,
                "rows_per_batch": None,
            }
            for version in ("xgboost", "onnx", "batch")
        ],
        "runs": runs,
    }


def test_version_enters_only_if_it_saves_enough_in_every_run() -> None:
    report = ServiceReport.model_validate(a_service_report())
    assert min(cpu_savings(report, "batch")) == pytest.approx(0.21)
    assert min(p95_savings(report, "batch")) == pytest.approx(0.11)
    assert enters(report, "onnx")
    assert enters(report, "batch")
    slow = ServiceReport.model_validate(a_service_report(p95=0.91))
    assert not enters(slow, "onnx")
    assert not enters(slow, "batch")
    # The CPU of ONNX Runtime was judged in level 1.
    dear = ServiceReport.model_validate(a_service_report(cpu=0.81))
    assert enters(dear, "onnx")
    assert not enters(dear, "batch")
    failed = a_service_report()
    failed["runs"][-1]["failures"] = {"timeout": 1}
    assert not enters(ServiceReport.model_validate(failed), "batch")
    assert not enters(report, "batch-2ms")


def test_incomplete_service_report_is_refused() -> None:
    changes: tuple[tuple[Callable[[dict[str, Any]], object], str], ...] = (
        (lambda content: content["runs"].pop(), "every load in every round"),
        (lambda content: content["runs"].append(content["runs"][0]), "every load in every round"),
        (lambda content: content.update(runs=content["runs"][3:]), "every load in every round"),
        (lambda content: content["parity"].pop(), "is not timed"),
        (lambda content: content["parity"].append(content["parity"][0]), "more than once"),
        (lambda content: content["parity"][1].update(largest_difference=2e-6), "is not timed"),
        (lambda content: content["parity"][1].update(different_decisions=1), "is not timed"),
        (lambda content: content["rounds"].pop(), "for every round"),
        (lambda content: content["discarded"][0].update(a_load(2)), "without a reason"),
        (lambda content: content["runs"][0].update(rate=5.0), "clients or a rate"),
        (lambda content: content["runs"][0].update(service_mean_ms=11.6), "do not add up"),
        (lambda content: content["runs"][0].update(service_mean_ms=10.4), "do not add up"),
        (lambda content: content["runs"][0].update(p95_ms=float("nan")), "finite number"),
    )
    for change, message in changes:
        content = a_service_report()
        change(content)
        with pytest.raises(ValidationError, match=message):
            ServiceReport.model_validate(content)
