"""Asks each new pod for predictions with a known answer, see ADR-015.

It runs in an image of its own, as a Job of tools/check_job.py or of the canary, which only gives
the hash of the pods. The last line that it writes is the report. It never has the key, and never a
value of a request.
"""

import argparse
import asyncio
import json
import math
import os
import re
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path

import httpx

import check_pods
from fraud_platform.registry.answers import ExpectedAnswer, ExpectedAnswers, read_expected
from fraud_platform.registry.package import PackageError

PATH = "/v1/predictions"
KEY = "RELEASE_CHECK_KEY"
# The parity of ADR-014.
SCORE_TOLERANCE = 1e-6
# Of each pod, for all its answers. One late read of the store is not a bad version, and a pod that
# fails often is.
TRIES_AGAIN = 2
PAUSE_SECONDS = 1.0
# The caller can try these again.
TEMPORARY = {429, 503}
STORE = "store_unavailable"
# The store or the machine can cause these in any version. With the store down and other traffic,
# the pods also say that they are full or late.
SHARED = {STORE, "connections_busy", "service_full", "prediction_late"}


class Verdict(StrEnum):
    GOOD = "good"
    BAD = "bad"
    # Both versions have the same problem.
    SHARED = "shared"
    # Nothing says if the version is the cause.
    UNKNOWN = "unknown"


EXIT_CODES = {Verdict.GOOD: 0, Verdict.BAD: 1, Verdict.SHARED: 3, Verdict.UNKNOWN: 4}


class CheckEndedError(Exception):
    def __init__(self, verdict: Verdict, reason: str) -> None:
        super().__init__(reason)
        self.verdict = verdict
        self.reason = reason


@dataclass(frozen=True)
class NoAnswer:
    """`code` is the one of the API, or None when the pod did not answer at all."""

    code: str | None
    text: str


@dataclass
class PodReport:
    """The times are recorded and not judged."""

    address: str
    right: int = 0
    tried_again: int = 0
    slowest_milliseconds: float = 0.0


@dataclass
class Report:
    verdict: Verdict = Verdict.UNKNOWN
    reason: str = ""
    seconds: float = 0.0
    digest: str | None = None
    pods: list[PodReport] = field(default_factory=list)


class ReleaseCheck:
    def __init__(
        self,
        client: httpx.AsyncClient,
        expected: ExpectedAnswers,
        old: Sequence[str],
        request_seconds: float,
        pause_seconds: float = PAUSE_SECONDS,
    ) -> None:
        self._client = client
        self._expected = expected
        self._old = old
        self._request_seconds = request_seconds
        self._pause_seconds = pause_seconds

    async def run(self, new: Sequence[str], seconds: float) -> Report:
        """Stops at the first problem, because one is enough to go back."""
        report = Report(digest=self._expected.digest)
        start = time.perf_counter()
        try:
            async with asyncio.timeout(seconds):
                for address in new:
                    report.pods.append(PodReport(address))
                    await self._check_pod(report.pods[-1])
        except CheckEndedError as end:
            report.verdict, report.reason = end.verdict, end.reason
        except TimeoutError:
            report.reason = f"The check did not end in {seconds:g} seconds"
        else:
            report.verdict = Verdict.GOOD
            report.reason = "Every new pod gave the expected answers"
        report.seconds = round(time.perf_counter() - start, 3)
        return report

    async def _check_pod(self, pod: PodReport) -> None:
        for number, answer in enumerate(self._expected.answers, start=1):
            where = f"{pod.address}, answer {number} of {len(self._expected.answers)}"
            given = await self._ask_patiently(pod, answer, where)
            problem = difference(self._expected, answer, given)
            if problem:
                raise CheckEndedError(Verdict.BAD, f"{where}: {problem}")
            pod.right += 1

    async def _ask_patiently(
        self, pod: PodReport, answer: ExpectedAnswer, where: str
    ) -> httpx.Response:
        given = await self._ask_and_time(pod, answer)
        while isinstance(given, NoAnswer):
            if pod.tried_again == TRIES_AGAIN:
                verdict, reason = await self._blame(given, answer)
                raise CheckEndedError(verdict, f"{where}: {reason}")
            pod.tried_again += 1
            await asyncio.sleep(self._pause_seconds)
            given = await self._ask_and_time(pod, answer)
        return given

    async def _ask_and_time(
        self, pod: PodReport, answer: ExpectedAnswer
    ) -> httpx.Response | NoAnswer:
        start = time.perf_counter()
        given = await self._ask(pod.address, answer)
        milliseconds = round((time.perf_counter() - start) * 1000, 3)
        pod.slowest_milliseconds = max(pod.slowest_milliseconds, milliseconds)
        return given

    async def _blame(self, problem: NoAnswer, answer: ExpectedAnswer) -> tuple[Verdict, str]:
        """The old version tells a bad version from a store that is down for both."""
        if problem.code not in SHARED:
            return Verdict.BAD, problem.text
        found = [await self._ask(address, answer) for address in self._old]
        if any(not isinstance(one, NoAnswer) and one.status_code == 200 for one in found):
            return Verdict.BAD, f"{problem.text}, and the old version answers"
        codes = {one.code for one in found if isinstance(one, NoAnswer)}
        if problem.code == STORE and STORE in codes:
            return Verdict.SHARED, "The store is down for the old version too"
        if codes & SHARED:
            return Verdict.SHARED, f"{problem.text}, and the old version cannot answer either"
        return Verdict.UNKNOWN, f"{problem.text}, and no old version could tell if it is the cause"

    async def _ask(self, address: str, answer: ExpectedAnswer) -> httpx.Response | NoAnswer:
        try:
            # The limits of the client are for each step, and a slow pod could pass all of them.
            async with asyncio.timeout(self._request_seconds):
                response = await self._client.post(f"http://{address}{PATH}", json=answer.request)
        except TimeoutError:
            return NoAnswer(None, f"no answer in {self._request_seconds:g} seconds")
        except httpx.RequestError as error:
            return NoAnswer(None, f"no answer, {type(error).__name__}")
        if response.status_code in TEMPORARY:
            code = code_of(response)
            return NoAnswer(code, f"status {response.status_code}, {code}")
        return response


def difference(
    expected: ExpectedAnswers, answer: ExpectedAnswer, response: httpx.Response
) -> str | None:
    """What is wrong with the answer of the service, or None if it is the expected one."""
    if response.status_code != 200:
        return f"status {response.status_code}, {code_of(response)}"
    try:
        given = response.json()
        digest = given["model"]["digest"]
        thresholds = (given["thresholds"]["review"], given["thresholds"]["decline"])
        score, decision = given["score"], given["decision"]
    except (ValueError, KeyError, TypeError):
        return "the answer is not a prediction"
    policy = expected.policy
    if digest != expected.digest:
        return "the answer is of another model"
    if thresholds != (_shown(policy.review), _shown(policy.decline)):
        return "the thresholds are not the expected ones"
    # Written so that NaN is refused.
    if type(score) is not float or not math.isclose(
        score, answer.score, rel_tol=0, abs_tol=SCORE_TOLERANCE
    ):
        return "the score is not the expected one"
    if decision != answer.decision.value:
        return "the decision is not the expected one"
    return None


def _shown(threshold: float) -> float | None:
    # The API shows a decision that is off as null.
    return None if math.isinf(threshold) else threshold


def code_of(response: httpx.Response) -> str:
    try:
        code = response.json()["code"]
    except (ValueError, KeyError, TypeError):
        code = None
    known = isinstance(code, str) and re.fullmatch(r"[a-z_]{1,40}", code)
    return code if known else "without a code"


async def check(arguments: argparse.Namespace, key: str) -> Report:
    expected = read_expected(arguments.expected)
    new, old = arguments.new, arguments.old
    if arguments.new_hash is not None:
        async with check_pods.open_kubernetes() as kubernetes:
            new = await check_pods.new_addresses(kubernetes, arguments.new_hash)
            old = await check_pods.old_addresses(kubernetes, arguments.old_hash)
    async with httpx.AsyncClient(
        headers={"X-API-Key": key}, timeout=arguments.request_seconds, trust_env=False
    ) as client:
        one = ReleaseCheck(client, expected, old, arguments.request_seconds)
        return await one.run(new, arguments.seconds)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected", type=Path, help="The file written by registry.pack")
    new = parser.add_mutually_exclusive_group(required=True)
    new.add_argument("--new", action="append", help="Address and port of a pod")
    new.add_argument("--new-hash", help="The one that Argo Rollouts gives to the new pods")
    parser.add_argument("--old", action="append", default=[], help="One of the old version")
    parser.add_argument("--old-hash", help="The one of the old pods, with --new-hash")
    parser.add_argument("--seconds", type=float, default=60, help="Limit of the whole check")
    parser.add_argument("--request-seconds", type=float, default=5, help="Limit of each request")
    arguments = parser.parse_args()
    key = os.environ.get(KEY)
    if not key:
        parser.error(f"{KEY} is not set")
    if (arguments.new_hash is None) != (arguments.old_hash is None):
        parser.error("--new-hash and --old-hash go together")
    try:
        report = asyncio.run(check(arguments, key))
    except (PackageError, check_pods.PodsError) as error:
        report = Report(reason=str(error))
    sys.stdout.write(json.dumps(asdict(report)) + "\n")
    return EXIT_CODES[report.verdict]


if __name__ == "__main__":
    raise SystemExit(main())
