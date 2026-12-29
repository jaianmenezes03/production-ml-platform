"""The releases for the console, from the records that `poe release` leaves in this machine.

The full reason of a record can have the logs of a broken pod, so it stays out of this public file.
"""

import argparse
import json
import logging
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

from fraud_platform.registry.export import ExportRefusedError, write_history

ROOT = Path(__file__).parents[1]
KIND = "fraud-platform-releases"
SCHEMA_VERSION = 1
SOURCE = ROOT / "artifacts/releases"
OUTPUT = ROOT / "frontend/src/evidence/history-releases.json"

Seconds = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Threshold = Annotated[float, Field(ge=0, le=1)]
Image = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]

logger = logging.getLogger(__name__)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Version(_Strict):
    image: Image
    model_version: Annotated[int, Field(gt=0)] | None
    model_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None
    review_threshold: Threshold | None
    decline_threshold: Threshold | None


class Pod(_Strict):
    name: str
    version: Version


class CheckedPod(_Strict):
    address: str
    right: Annotated[int, Field(ge=0)]
    tried_again: Annotated[int, Field(ge=0)]
    slowest_milliseconds: Seconds


class Check(_Strict):
    image: Image
    verdict: Literal["good", "bad", "shared", "unknown"]
    reason: str
    seconds: Seconds
    digest: str | None
    pods: list[CheckedPod]


class Event(_Strict):
    step: Literal[
        "packed",
        "check_built",
        "recovering",
        "upgrading",
        "ready",
        "not_ready",
        "answers_right",
        "answers_wrong",
        "going_back",
        "back",
    ]
    seconds: Seconds


class Release(_Strict):
    """The format is described in docs/prediction-api.md."""

    format: Literal[1]
    id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    started: AwareDatetime
    seconds: Seconds
    commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")] | None
    result: Literal["unfinished", "refused", "released", "went_back", "removed", "failed"]
    reason: str | None
    tried: Version | None
    served: Version | None
    pods: list[Pod] | None
    checks: list[Check]
    events: list[Event]

    @model_validator(mode="after")
    def _served_is_what_every_pod_says(self) -> Self:
        versions = {pod.version for pod in self.pods or ()}
        if self.served != (versions.pop() if len(versions) == 1 else None):
            raise ValueError("the served version is not the one of its pods")
        return self


def read_releases(folder: Path) -> list[Release]:
    releases = []
    for path in sorted(folder.glob("*.json")):
        try:
            releases.append(Release.model_validate_json(path.read_bytes()))
        except ValidationError as error:
            # Without the values, because one of them can be the text that stays out.
            problems = "; ".join(
                f"{'.'.join(map(str, one['loc'])) or 'record'}: {one['msg']}"
                for one in error.errors(include_input=False, include_url=False)
            )
            raise ExportRefusedError(f"{path.name} is not a record. {problems}") from None
    if not releases:
        raise ExportRefusedError(f"There is no record of a release in {folder}")
    return releases


def build_releases(releases: Sequence[Release]) -> dict[str, Any]:
    if len({release.id for release in releases}) != len(releases):
        raise ExportRefusedError("A release is repeated")
    newest_first = sorted(releases, key=lambda one: (one.started, one.id), reverse=True)
    return {
        "kind": KIND,
        "schema_version": SCHEMA_VERSION,
        "releases": [_release(release) for release in newest_first],
    }


def _release(release: Release) -> dict[str, Any]:
    content = release.model_dump(
        exclude={
            "format": True,
            "started": True,
            "reason": True,
            # The address is only of the network of the cluster, and `tried` has the digest.
            "checks": {"__all__": {"digest": True, "pods": {"__all__": {"address"}}}},
        }
    )
    return {"started_at": _instant(release.started), **content}


def _instant(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _require_no_loss(releases: dict[str, Any], output: Path) -> None:
    """The records stay in the machine that made the release, so another one has others."""
    if not output.exists():
        return
    try:
        published = json.loads(output.read_bytes())
    except ValueError:
        published = None
    if not isinstance(published, dict) or published.get("kind") != KIND:
        raise ExportRefusedError(f"{output} is not an export of the releases")
    lost = {one["id"] for one in published["releases"]} - {
        one["id"] for one in releases["releases"]
    }
    if lost:
        raise ExportRefusedError(
            f"{len(lost)} releases of {output.name} have no record here, such as {min(lost)}"
        )


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    options = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        releases = build_releases(read_releases(options.source))
        _require_no_loss(releases, options.output)
        write_history(releases, options.output)
    except (ExportRefusedError, OSError) as error:
        logger.error("%s", error)
        return 1
    logger.info("%d releases in %s", len(releases["releases"]), options.output)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
