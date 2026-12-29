"""Write the champion to a folder that a service can read without MLflow, see ADR-014.

The answers that the service has to give go to a file beside it, see ADR-015.
"""

import argparse
import logging
import shutil
import sys
import tempfile
from pathlib import Path

# Turns the MLflow telemetry off, so it has to come before MLflow.
from fraud_platform.registry.answers import SUFFIX, describe_expected, read_expected
from fraud_platform.registry.champion import ChampionRefusedError, current_champion
from fraud_platform.registry.expected import expected_answers
from fraud_platform.registry.package import (
    DESCRIPTION,
    MODEL_FOLDER,
    PackageError,
    PackageOrigin,
    describe,
    load_model,
    read_package,
)
from fraud_platform.registry.policy import DecisionPolicy
from fraud_platform.registry.reference import reference_score
from fraud_platform.registry.server import TrackingUnavailableError, known_loss
from fraud_platform.registry.versions import ModelVersion, VersionRefusedError, stored_files

logger = logging.getLogger(__name__)


def _require_champion(number: int, digest: str) -> ModelVersion:
    champion = current_champion()
    if champion is None:
        raise ChampionRefusedError("There is no champion yet")
    version = champion.version
    if (version.number, version.digest) != (number, digest):
        raise ChampionRefusedError(
            f"The champion is version {version.number} with the digest {version.digest}, "
            f"and not version {number} with {digest}"
        )
    return version


@known_loss()
def write_package(number: int, digest: str, target: Path) -> None:
    """The version and the digest are both given, so a promotion in between is noticed.

    The expected answers go to a file beside the target, with the same name and `SUFFIX`. Neither
    can exist before. Both appear complete and checked, or not at all.
    """
    answers = target.with_name(target.name + SUFFIX)
    for path in (target, answers):
        if path.exists():
            raise PackageError(f"{path} already exists, choose another folder")
    version = _require_champion(number, digest)
    origin = PackageOrigin(
        model_name=version.name,
        model_version=version.number,
        digest=digest,
        run_id=version.run_id,
        git_commit=version.git_commit,
    )
    policy = DecisionPolicy(review=version.review_threshold, decline=version.decline_threshold)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Beside the target, because a folder cannot be renamed to another disk.
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=f".{target.name}-") as temporary:
        folder = Path(temporary) / "package"
        with stored_files(version) as (files, _):
            shutil.copytree(files, folder / MODEL_FOLDER)
        # Files that changed since the check are refused here.
        _, model = load_model(folder / MODEL_FOLDER, digest)
        text = describe(origin, policy, reference_score(model))
        (folder / DESCRIPTION).write_text(text, encoding="utf-8", newline="\n")
        package = read_package(folder, digest)
        written = Path(temporary) / answers.name
        written.write_text(
            describe_expected(expected_answers(package)), encoding="utf-8", newline="\n"
        )
        read_expected(written).require_same(package)
        written.rename(answers)
        try:
            folder.rename(target)
        except OSError:
            answers.unlink()
            raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", type=int, help="number of the champion")
    parser.add_argument("digest", help="SHA-256 of its files, as the champion command shows it")
    parser.add_argument("target", type=Path, help="folder to create")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        write_package(arguments.version, arguments.digest, arguments.target)
    except (PackageError, TrackingUnavailableError, VersionRefusedError) as error:
        logger.error("%s", error)
        sys.exit(1)
    logger.info("Version %s is in %s", arguments.version, arguments.target)


if __name__ == "__main__":
    main()
