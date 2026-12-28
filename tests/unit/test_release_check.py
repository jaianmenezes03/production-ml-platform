"""The verdict of a release, against pods whose answers are chosen by the test."""

import asyncio
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

import release_check
from fraud_platform.registry.answers import ExpectedAnswer, ExpectedAnswers, describe_expected
from fraud_platform.registry.policy import Decision, DecisionPolicy
from release_check import ReleaseCheck, Report, Verdict

DIGEST = "d" * 64
NEW, OTHER_NEW, OLD = "10.0.0.1:8000", "10.0.0.2:8000", "10.0.0.9:8000"
KEY = "secret-key-of-the-check"
EXPECTED = ExpectedAnswers(
    DIGEST,
    DecisionPolicy(review=0.3, decline=math.inf),
    (
        ExpectedAnswer({"card_id": 123456789, "amount": 77.25}, 0.1, Decision.APPROVE),
        ExpectedAnswer({"card_id": 987654321, "amount": 88.75}, 0.9, Decision.REVIEW),
    ),
)
RIGHT: dict[str, dict[str, Any]] = {
    "approve": {
        "score": 0.1,
        "decision": "approve",
        "thresholds": {"review": 0.3, "decline": None},
        "model": {"digest": DIGEST},
    },
    "review": {
        "score": 0.9,
        "decision": "review",
        "thresholds": {"review": 0.3, "decline": None},
        "model": {"digest": DIGEST},
    },
}
Pod = Callable[[httpx.Request], httpx.Response]


def right(request: httpx.Request) -> httpx.Response:
    small = json.loads(request.content)["amount"] == 77.25
    return httpx.Response(200, json=RIGHT["approve" if small else "review"])


def failing(status: int, code: str) -> Pod:
    return lambda _: httpx.Response(status, json={"code": code, "message": "x"})


def changed(**values: object) -> Pod:
    """Right about everything else."""
    return lambda request: httpx.Response(200, json={**right(request).json(), **values})


def refused(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("refused", request=request)


def in_turn(*pods: Pod) -> Pod:
    """The last one goes on for ever."""
    left = list(pods)
    return lambda request: (left.pop(0) if len(left) > 1 else left[0])(request)


def run(pods: dict[str, Pod], old: tuple[str, ...] = (), seconds: float = 10) -> Report:
    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/predictions"
        return pods[f"{request.url.host}:{request.url.port}"](request)

    async def check() -> Report:
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            one = ReleaseCheck(client, EXPECTED, old, request_seconds=1, pause_seconds=0)
            return await one.run([address for address in pods if address != OLD], seconds)

    return asyncio.run(check())


def test_a_good_version_passes_in_every_pod() -> None:
    report = run({NEW: right, OTHER_NEW: right})
    assert report.verdict is Verdict.GOOD
    assert [(pod.address, pod.right) for pod in report.pods] == [(NEW, 2), (OTHER_NEW, 2)]


def test_one_wrong_pod_is_enough() -> None:
    report = run({NEW: right, OTHER_NEW: changed(score=0.5)})
    assert report.verdict is Verdict.BAD
    assert OTHER_NEW in report.reason


def test_only_the_second_answer_is_wrong() -> None:
    report = run({NEW: in_turn(right, changed(decision="approve"))})
    assert (report.verdict, report.pods[0].right) == (Verdict.BAD, 1)
    assert "answer 2 of 2: the decision" in report.reason


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ({"model": {"digest": "e" * 64}}, "another model"),
        ({"thresholds": {"review": 0.30000000000000004, "decline": None}}, "thresholds"),
        ({"thresholds": {"review": 0.3, "decline": 1.0}}, "thresholds"),
        ({"score": 0.1 + 2e-6}, "score"),
        ({"score": 0.1 - 2e-6}, "score"),
        ({"score": True}, "score"),
        ({"score": None}, "score"),
        ({"score": "0.1"}, "score"),
        ({"decision": "decline"}, "decision"),
        ({"model": None}, "not a prediction"),
        ({"thresholds": {}}, "not a prediction"),
    ],
)
def test_a_wrong_answer_is_a_bad_version(values: dict[str, Any], reason: str) -> None:
    report = run({NEW: changed(**values), OLD: right}, (OLD,))
    assert report.verdict is Verdict.BAD
    assert reason in report.reason
    # It is not asked again, because it could be right the second time.
    assert report.pods[0].tried_again == 0


@pytest.mark.parametrize("text", ["", "[]", "null", '{"score": NaN}', "<html>"])
def test_an_answer_that_is_not_one_is_a_bad_version(text: str) -> None:
    report = run({NEW: lambda _: httpx.Response(200, text=text)})
    assert (report.verdict, report.reason) == (
        Verdict.BAD,
        f"{NEW}, answer 1 of 2: the answer is not a prediction",
    )


def test_a_score_that_is_not_a_number_is_a_bad_version() -> None:
    text = json.dumps({**RIGHT["approve"], "score": math.nan})
    report = run({NEW: lambda _: httpx.Response(200, text=text)})
    assert "the score is not" in report.reason


def test_a_score_within_the_parity_is_right() -> None:
    first = {**RIGHT["approve"], "score": 0.1 + 5e-7}
    assert run({NEW: in_turn(lambda _: httpx.Response(200, json=first), right)}).verdict == "good"


@pytest.mark.parametrize(
    ("status", "code"),
    [(401, "unauthorized"), (422, "invalid_request"), (500, "internal_error"), (404, "not_found")],
)
def test_an_error_that_does_not_go_away_is_a_bad_version(status: int, code: str) -> None:
    report = run({NEW: failing(status, code), OLD: failing(status, code)}, (OLD,))
    assert report.verdict is Verdict.BAD
    assert f"status {status}, {code}" in report.reason


@pytest.mark.parametrize("problem", [failing(503, "not_ready"), failing(429, "caller_limit")])
def test_a_pod_that_keeps_refusing_is_a_bad_version(problem: Pod) -> None:
    assert run({NEW: problem, OLD: right}, (OLD,)).verdict is Verdict.BAD


def test_a_pod_that_cannot_be_reached_is_a_bad_version() -> None:
    report = run({NEW: refused, OLD: refused}, (OLD,))
    assert (report.verdict, report.pods[0].tried_again) == (Verdict.BAD, 2)
    assert "no answer, ConnectError" in report.reason


@pytest.mark.parametrize("problem", [failing(503, "store_unavailable"), refused])
def test_a_problem_that_goes_away_is_not_a_bad_version(problem: Pod) -> None:
    report = run({NEW: in_turn(problem, right, problem, right)})
    assert (report.verdict, report.pods[0].tried_again) == (Verdict.GOOD, 2)


def test_a_pod_that_fails_often_is_a_bad_version() -> None:
    problem = failing(503, "not_ready")
    report = run({NEW: in_turn(problem, right, problem, problem, right)})
    assert (report.verdict, report.pods[0].right) == (Verdict.BAD, 1)


@pytest.mark.parametrize(
    ("old", "verdict", "reason"),
    [
        (right, Verdict.BAD, "the old version answers"),
        (failing(503, "store_unavailable"), Verdict.SHARED, "The store is down for the old"),
        (failing(503, "service_full"), Verdict.SHARED, "cannot answer either"),
        (failing(401, "unauthorized"), Verdict.UNKNOWN, "no old version could tell"),
        (failing(503, "not_ready"), Verdict.UNKNOWN, "no old version could tell"),
        (refused, Verdict.UNKNOWN, "no old version could tell"),
    ],
)
def test_the_old_version_tells_who_is_the_cause(old: Pod, verdict: Verdict, reason: str) -> None:
    report = run({NEW: failing(503, "store_unavailable"), OLD: old}, (OLD,))
    assert report.verdict is verdict
    assert reason in report.reason


def test_without_an_old_version_nobody_can_tell() -> None:
    assert run({NEW: failing(503, "store_unavailable")}).verdict is Verdict.UNKNOWN


@pytest.mark.parametrize("code", ["connections_busy", "service_full", "prediction_late"])
def test_a_pod_that_is_full_can_be_the_store_too(code: str) -> None:
    pods = {NEW: failing(503, code), OLD: failing(503, "store_unavailable")}
    assert run(pods, (OLD,)).verdict is Verdict.SHARED
    assert run({**pods, OLD: right}, (OLD,)).verdict is Verdict.BAD


def test_the_text_of_an_unknown_code_is_not_shown() -> None:
    report = run({NEW: lambda _: httpx.Response(500, json={"code": "Card 123456789"})})
    assert "123456789" not in report.reason


def test_a_pod_that_stops_answering_is_a_bad_version() -> None:
    """A real connection that is accepted and never gets a byte."""

    async def check() -> Report:
        async def silent(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await stop.wait()
            writer.close()

        stop = asyncio.Event()
        server = await asyncio.start_server(silent, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with httpx.AsyncClient(trust_env=False) as client:
            one = ReleaseCheck(client, EXPECTED, (), request_seconds=0.1, pause_seconds=0)
            report = await one.run([f"127.0.0.1:{port}"], 10)
        stop.set()
        server.close()
        return report

    report = asyncio.run(check())
    assert report.verdict is Verdict.BAD
    assert "no answer in 0.1 seconds" in report.reason
    assert report.pods[0].slowest_milliseconds >= 90


def test_the_whole_check_has_a_limit() -> None:
    async def check() -> Report:
        async with httpx.AsyncClient(transport=httpx.MockTransport(refused)) as client:
            one = ReleaseCheck(client, EXPECTED, (), request_seconds=1, pause_seconds=30)
            return await one.run([NEW], 0.1)

    report = asyncio.run(check())
    assert (report.verdict, report.reason) == (
        Verdict.UNKNOWN,
        "The check did not end in 0.1 seconds",
    )


def start(monkeypatch: pytest.MonkeyPatch, expected: Path) -> int:
    monkeypatch.setattr("sys.argv", ["release_check.py", str(expected), "--new", NEW])
    monkeypatch.setenv(release_check.KEY, KEY)
    return release_check.main()


@pytest.mark.parametrize(("verdict", "code"), [("good", 0), ("bad", 1), ("shared", 3)])
def test_the_command_ends_with_the_verdict(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    verdict: str,
    code: int,
) -> None:
    async def run(_: ReleaseCheck, new: list[str], seconds: float) -> Report:
        assert (new, seconds) == ([NEW], 60)
        return Report(verdict=Verdict(verdict))

    monkeypatch.setattr(ReleaseCheck, "run", run)
    path = tmp_path / "expected.json"
    path.write_text(describe_expected(EXPECTED), encoding="utf-8", newline="\n")
    assert start(monkeypatch, path) == code
    assert json.loads(capsys.readouterr().out)["verdict"] == verdict


def test_a_file_that_was_edited_ends_the_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    path = tmp_path / "expected.json"
    text = describe_expected(EXPECTED).replace("77.25", "77.5")
    path.write_text(text, encoding="utf-8", newline="\n")
    assert start(monkeypatch, path) == 4
    assert "was changed after it was written" in json.loads(capsys.readouterr().out)["reason"]


def test_the_report_has_no_key_and_no_value_of_a_request(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    keys = []

    async def post(client: httpx.AsyncClient, url: str, json: object) -> httpx.Response:
        keys.append(client.headers["X-API-Key"])
        return httpx.Response(422, json={"code": "invalid_request", "sent": json})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    path = tmp_path / "expected.json"
    path.write_text(describe_expected(EXPECTED), encoding="utf-8", newline="\n")
    assert start(monkeypatch, path) == 1
    written = capsys.readouterr().out
    assert keys == [KEY]
    for secret in (KEY, "123456789", "77.25"):
        assert secret not in written
