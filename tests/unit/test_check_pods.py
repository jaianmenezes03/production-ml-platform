"""The pods that a check of the canary finds, with the answers of Kubernetes chosen by the test."""

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

import check_pods
import release_check
from fraud_platform.registry.answers import ExpectedAnswer, ExpectedAnswers, describe_expected
from fraud_platform.registry.policy import Decision, DecisionPolicy

HASH = "abc123"


def pod(
    address: str, ready: bool = True, phase: str = "Running", **metadata: str
) -> dict[str, Any]:
    condition = {"type": "Ready", "status": "True" if ready else "False"}
    # A pod that has just been created has no address and no conditions.
    status = {"podIP": address, "conditions": [condition]} if address else {}
    return {"metadata": metadata, "status": {"phase": phase, **status}}


def kubernetes(*answers: list[dict[str, Any]]) -> httpx.AsyncClient:
    """One answer after the other. The last one goes on for ever."""
    left = list(answers)

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/namespaces/fraud/pods"
        assert dict(request.url.params) == {"labelSelector": f"rollouts-pod-template-hash={HASH}"}
        return httpx.Response(200, json={"items": left.pop(0) if len(left) > 1 else left[0]})

    base = "https://kubernetes/api/v1/namespaces/fraud/"
    return httpx.AsyncClient(base_url=base, transport=httpx.MockTransport(answer))


def find_new(client: httpx.AsyncClient, seconds: float = 5) -> list[str]:
    return asyncio.run(check_pods.new_addresses(client, HASH, seconds, pause_seconds=0))


def test_every_new_pod_is_found() -> None:
    assert find_new(kubernetes([pod("10.0.0.1"), pod("10.0.0.2")])) == [
        "10.0.0.1:8000",
        "10.0.0.2:8000",
    ]


def test_it_waits_for_the_pod_that_is_not_ready() -> None:
    late = [pod("10.0.0.1"), pod("10.0.0.2", ready=False)]
    client = kubernetes([], [pod("")], late, [pod("10.0.0.1"), pod("10.0.0.2")])
    assert len(find_new(client)) == 2


def test_a_pod_that_is_never_ready_is_not_left_out() -> None:
    client = kubernetes([pod("10.0.0.1"), pod("10.0.0.2", ready=False)])
    with pytest.raises(check_pods.PodsError, match="Only 1 of 2 new pods are ready"):
        find_new(client, seconds=0)


def test_without_pods_there_is_nothing_good_to_say() -> None:
    with pytest.raises(check_pods.PodsError, match="Only 0 of 0"):
        find_new(kubernetes([]), seconds=0)


def test_the_pods_that_are_ending_do_not_count() -> None:
    gone = [
        pod("10.0.0.7", deletionTimestamp="2026-12-29T10:00:00Z"),
        pod("10.0.0.8", ready=False, phase="Failed"),
        pod("10.0.0.9", ready=False, phase="Succeeded"),
    ]
    assert find_new(kubernetes([*gone, pod("10.0.0.1")])) == ["10.0.0.1:8000"]


def test_only_the_old_pods_that_are_ready_are_asked() -> None:
    client = kubernetes([pod("10.0.0.1"), pod("10.0.0.2", ready=False)])
    assert asyncio.run(check_pods.old_addresses(client, HASH)) == ["10.0.0.1:8000"]


def test_an_empty_hash_is_refused() -> None:
    with pytest.raises(check_pods.PodsError, match="hash of the pods is empty"):
        asyncio.run(check_pods.old_addresses(kubernetes([pod("10.0.0.1")]), ""))


@pytest.mark.parametrize(
    "answer", [httpx.Response(403, json={}), httpx.Response(200, json={}), httpx.Response(200)]
)
def test_an_answer_without_the_pods_is_a_problem(answer: httpx.Response) -> None:
    transport = httpx.MockTransport(lambda _: answer)
    client = httpx.AsyncClient(base_url="https://kubernetes/", transport=transport)
    with pytest.raises(check_pods.PodsError, match="Kubernetes did not give the pods"):
        find_new(client)


def start(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> int:
    monkeypatch.setattr("sys.argv", ["release_check.py", *arguments])
    monkeypatch.setenv(release_check.KEY, "key")
    return release_check.main()


@pytest.fixture
def expected(tmp_path: Path) -> str:
    path = tmp_path / "expected.json"
    answer = ExpectedAnswer({"card_id": 1}, 0.1, Decision.APPROVE)
    policy = DecisionPolicy(review=float("inf"), decline=float("inf"))
    text = describe_expected(ExpectedAnswers("d" * 64, policy, (answer,)))
    path.write_text(text, encoding="utf-8", newline="\n")
    return str(path)


def test_the_check_asks_the_pods_of_each_hash(
    monkeypatch: pytest.MonkeyPatch, expected: str
) -> None:
    async def new(_: httpx.AsyncClient, pod_hash: str) -> list[str]:
        return [f"new-{pod_hash}"]

    async def old(_: httpx.AsyncClient, pod_hash: str) -> list[str]:
        return [f"old-{pod_hash}"]

    asked: list[Any] = []

    async def run(
        one: release_check.ReleaseCheck, addresses: list[str], _: float
    ) -> release_check.Report:
        asked.append((addresses, one._old))
        return release_check.Report(verdict=release_check.Verdict.GOOD)

    monkeypatch.setattr(check_pods, "open_kubernetes", httpx.AsyncClient)
    monkeypatch.setattr(check_pods, "new_addresses", new)
    monkeypatch.setattr(check_pods, "old_addresses", old)
    monkeypatch.setattr(release_check.ReleaseCheck, "run", run)
    assert start(monkeypatch, expected, "--new-hash=a", "--old-hash=b") == 0
    assert asked == [(["new-a"], ["old-b"])]


def test_pods_that_are_not_known_never_pass(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], expected: str
) -> None:
    monkeypatch.setattr(check_pods, "open_kubernetes", httpx.AsyncClient)
    assert start(monkeypatch, expected, "--new-hash=", "--old-hash=b") == 4
    assert "hash of the pods is empty" in capsys.readouterr().out


@pytest.mark.parametrize("arguments", [["--new-hash=a"], ["--new=a", "--old-hash=b"], []])
def test_half_of_the_arguments_is_refused(
    monkeypatch: pytest.MonkeyPatch, expected: str, arguments: list[str]
) -> None:
    with pytest.raises(SystemExit) as end:
        start(monkeypatch, expected, *arguments)
    assert end.value.code == 2
