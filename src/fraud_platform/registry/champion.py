"""Load the champion and show where it came from, see ADR-012."""

import argparse
import logging
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Turns the MLflow telemetry off, so it has to come before MLflow.
from fraud_platform.registry.promotion import (
    APPROVED_BY,
    CHAMPION,
    PromotionRefusedError,
    approved_report,
    champion_number,
)
from fraud_platform.registry.server import TrackingUnavailableError, known_loss
from fraud_platform.registry.versions import (
    MODEL_NAME,
    ModelVersion,
    VersionRefusedError,
    _connect,
    read_version,
    stored_files,
)

# isort: split
import mlflow.sklearn
from mlflow.models import Model

logger = logging.getLogger(__name__)


class ChampionRefusedError(VersionRefusedError):
    """There is no champion, or the version with the alias cannot be trusted as one."""


@dataclass(frozen=True)
class Champion:
    """The attempt is the promotion that approved the version."""

    version: ModelVersion
    attempt_id: str


@dataclass(frozen=True)
class LoadedChampion:
    """The model needs exactly these columns, and its scores only make sense with its thresholds."""

    champion: Champion
    model: Any
    columns: tuple[str, ...]


def load_files(folder: Path) -> tuple[Any, tuple[str, ...]]:
    """The model and its input columns. One trained without some features knows only the others."""
    columns = Model.load(str(folder)).signature.inputs.input_names()
    return mlflow.sklearn.load_model(str(folder)), tuple(columns)


@known_loss()
def current_champion() -> Champion | None:
    """Anyone can move the alias by hand, so the version also needs a record that approves it."""
    client = _connect()
    number = champion_number(client)
    if number is None:
        return None
    try:
        version = read_version(number)
        attempt_id = client.get_model_version(MODEL_NAME, str(number)).tags.get(APPROVED_BY)
        if not attempt_id:
            raise ChampionRefusedError("no promotion approved it")
        approved_report(client, attempt_id, version)
    except (PromotionRefusedError, VersionRefusedError) as error:
        raise ChampionRefusedError(
            f"Version {number} has the alias {CHAMPION} and was refused: {error}"
        ) from error
    return Champion(version, attempt_id)


@known_loss()
def load_champion() -> LoadedChampion:
    champion = current_champion()
    if champion is None:
        raise ChampionRefusedError("There is no champion yet")
    version = champion.version
    with stored_files(version) as (folder, digest):
        # The files can change after the first check, and these are the ones that get loaded.
        if digest != version.digest:
            raise ChampionRefusedError(
                f"The files of version {version.number} do not match its digest"
            )
        model, columns = load_files(folder)
    return LoadedChampion(champion, model, columns)


def _threshold(value: float) -> str:
    return "off" if math.isinf(value) else repr(value)


def trace(champion: Champion) -> list[str]:
    version = champion.version
    return [
        f"version: {version.name} {version.number}",
        f"digest: {version.digest}",
        f"run: {version.run_id}",
        f"commit: {version.git_commit}",
        *(f"data: {name} {sha}" for name, sha in sorted(version.data_checksums.items())),
        f"review threshold: {_threshold(version.review_threshold)}",
        f"decline threshold: {_threshold(version.decline_threshold)}",
        f"approved by attempt: {champion.attempt_id}",
    ]


def main() -> None:
    argparse.ArgumentParser(description=__doc__).parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        loaded = load_champion()
    except (TrackingUnavailableError, VersionRefusedError) as error:
        logger.error("%s", error)
        sys.exit(1)
    for line in trace(loaded.champion):
        logger.info("%s", line)


if __name__ == "__main__":
    main()
