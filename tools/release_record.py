"""The record of each release, one JSON file in `artifacts/releases`. See docs/prediction-api.md.

What it says about the served version comes from the pods that are running, and never from the
champion or from what the command meant to do.
"""

import json
import time
import uuid
from collections.abc import Iterable, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import check_job
import cluster
from fraud_platform.registry.answers import read_expected
from fraud_platform.serving.contract import ModelAnswer, shown_threshold

FORMAT = 1
FOLDER = cluster.ROOT / "artifacts" / "releases"
MODEL_PATH = "/v1/model"
ASK_SECONDS = 5
ASK_TRIES = 3
PAUSE_SECONDS = 1.0
# To list the pods, and then to ask all of them. A release keeps its lock until then.
LIST_SECONDS = 30
READ_SECONDS = 60
# On Windows, a program that has the file open for a moment does not let it be replaced.
WRITE_TRIES = 10
WRITE_PAUSE_SECONDS = 0.2
# The service refuses shorter ones, and looking for them would change other text.
MIN_KEY_LENGTH = 32


class Result(StrEnum):
    # Still running, or killed.
    UNFINISHED = "unfinished"
    # It stopped before the cluster changed.
    REFUSED = "refused"
    RELEASED = "released"
    WENT_BACK = "went_back"
    # The first release, which had nothing to go back to.
    REMOVED = "removed"
    # Nobody knows the state of the cluster, apart from what the pods say.
    FAILED = "failed"


class Step(StrEnum):
    PACKED = "packed"
    CHECK_BUILT = "check_built"
    RECOVERING = "recovering"
    UPGRADING = "upgrading"
    READY = "ready"
    NOT_READY = "not_ready"
    RIGHT = "answers_right"
    WRONG = "answers_wrong"
    GOING_BACK = "going_back"
    BACK = "back"


@dataclass(frozen=True)
class ServedVersion:
    """`image` is a digest. The rest is None when a pod does not say it, as an older image."""

    image: str
    model_version: int | None = None
    model_digest: str | None = None
    # None too when the decision is off, as in the API.
    review_threshold: float | None = None
    decline_threshold: float | None = None


@dataclass(frozen=True)
class ServingPod:
    name: str
    version: ServedVersion


@dataclass
class Record:
    folder: Path
    secrets: set[str] = field(default_factory=set)
    commit: str | None = None
    result: Result = Result.UNFINISHED
    reason: str | None = None
    tried: ServedVersion | None = None
    # None when nobody asked, which is not the same as no pod.
    pods: list[ServingPod] | None = None
    checks: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started: datetime = field(default_factory=lambda: datetime.now(UTC))
    _start: float = field(default_factory=time.monotonic)

    @property
    def path(self) -> Path:
        return self.folder / f"{self.started:%Y%m%dT%H%M%SZ}-{self.id[:8]}.json"

    def add_event(self, step: Step) -> None:
        self.events.append({"step": step.value, "seconds": self._seconds()})
        self._save_if_possible()

    def add_check(self, image: str, report: dict[str, Any]) -> None:
        self.checks.append({"image": image, **report})
        self._save_if_possible()

    def end(self, reason: str | None = None) -> None:
        """Raises OSError when the file cannot be written."""
        if self.result is Result.UNFINISHED:
            changed = any(event["step"] == Step.RECOVERING for event in self.events)
            self.result = Result.FAILED if changed else Result.REFUSED
        self.reason = reason
        for _ in range(WRITE_TRIES - 1):
            with suppress(PermissionError):
                self.save()
                return
            time.sleep(WRITE_PAUSE_SECONDS)
        self.save()

    def save(self) -> None:
        """Whoever reads it never sees half of a file."""
        self.folder.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        part.write_text(self._text(), encoding="utf-8", newline="\n")
        part.replace(self.path)

    def _save_if_possible(self) -> None:
        # A full disk, or a file that is open, must not stop a release halfway.
        with suppress(OSError):
            self.save()

    def _seconds(self) -> float:
        return round(time.monotonic() - self._start, 3)

    def _text(self) -> str:
        content = {
            "format": FORMAT,
            "id": self.id,
            "started": self.started.isoformat(timespec="seconds"),
            "seconds": self._seconds(),
            "commit": self.commit,
            "result": self.result.value,
            "reason": self.reason,
            "tried": asdict(self.tried) if self.tried else None,
            "served": _served(self.pods),
            "pods": None if self.pods is None else [asdict(pod) for pod in self.pods],
            "checks": self.checks,
            "events": self.events,
        }
        text = json.dumps(content, indent=2)
        # The longest first, because one key can be the start of another.
        for secret in sorted(self.secrets, key=len, reverse=True):
            # As JSON writes it. The reason can have the logs of a broken pod.
            text = text.replace(json.dumps(secret)[1:-1], "[key]")
        return text + "\n"


def keys_of(text: str) -> list[str]:
    """The keys in a secret of the cluster. One that the service would refuse has none."""
    try:
        values = json.loads(text).values()
    except (ValueError, AttributeError):
        return []
    return [key for key in values if isinstance(key, str) and len(key) >= MIN_KEY_LENGTH]


def _served(pods: Sequence[ServingPod] | None) -> dict[str, Any] | None:
    """The version of every pod, or None when they are not all the same or there is none."""
    versions = {pod.version for pod in pods or ()}
    return asdict(versions.pop()) if len(versions) == 1 else None


def version_of(image: str, expected: Path, number: int | None) -> ServedVersion:
    """The one that a release tries, from its expected answers."""
    answers = read_expected(expected)
    return ServedVersion(
        image=image,
        model_version=number,
        model_digest=answers.digest,
        review_threshold=shown_threshold(answers.policy.review),
        decline_threshold=shown_threshold(answers.policy.decline),
    )


def serving_pods(namespace: str, keys: Iterable[str]) -> list[ServingPod]:
    """Every pod that gets requests now. After a failed release they can still have the old key."""
    candidates = list(dict.fromkeys(keys))
    found = check_job.pods_with_traffic(namespace, LIST_SECONDS)
    limit = time.monotonic() + READ_SECONDS
    return [
        ServingPod(pod["metadata"]["name"], _version_in(pod, candidates, limit)) for pod in found
    ]


def _version_in(pod: dict[str, Any], keys: Sequence[str], limit: float) -> ServedVersion:
    image = check_job.image_of(pod).rpartition("@")[2]
    address = f"{pod['status']['podIP']}:{check_job.PORT}"
    for attempt in range(ASK_TRIES):
        if attempt:
            time.sleep(PAUSE_SECONDS)
        for key in keys:
            if time.monotonic() > limit:
                return ServedVersion(image)
            with suppress(cluster.ClusterError, ValueError):
                answer = ModelAnswer.model_validate_json(_ask(address, key))
                return ServedVersion(
                    image=image,
                    model_version=answer.model.version,
                    model_digest=answer.model.digest,
                    review_threshold=answer.thresholds.review,
                    decline_threshold=answer.thresholds.decline,
                )
    return ServedVersion(image)


def _ask(address: str, key: str) -> str:
    """From the node, because this machine cannot reach the address of a pod."""
    escaped = key.replace("\\", "\\\\").replace('"', '\\"')
    return cluster.run(
        *("docker", "exec", "--interactive", cluster.NODE, "curl", "--silent", "--show-error"),
        *("--fail", "--noproxy", "*", "--max-time", str(ASK_SECONDS)),
        # Not an argument, which anyone in the node could see.
        *("--config", "-", f"http://{address}{MODEL_PATH}"),
        text=f'header = "X-API-Key: {escaped}"\n',
        seconds=ASK_SECONDS + 10,
    )
