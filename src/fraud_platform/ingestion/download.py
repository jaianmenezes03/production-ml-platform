"""Reproducible download of the Sparkov transactions dataset."""

import argparse
import hashlib
import logging
import shutil
import tempfile
import zipfile
from collections.abc import Mapping
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

SPARKOV_URL = "https://www.kaggle.com/api/v1/datasets/download/kartik2112/fraud-detection"
SPARKOV_SHA256 = {
    "fraudTrain.csv": "fd7139200dbfcbed0b6742bbe05a4f1abce532c4fef20918228a651647a3e75d",
    "fraudTest.csv": "12d553ab19440c752d2531ee1af44bb64f12cc3d3839f1649f19e81c230545f0",
}
DEFAULT_TARGET = Path("data/raw/sparkov")
TIMEOUT = httpx.Timeout(60.0, connect=10.0)


class DatasetIntegrityError(RuntimeError):
    """The downloaded content is not the pinned dataset."""


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def is_complete(target: Path, checksums: Mapping[str, str]) -> bool:
    return all(
        (target / name).is_file() and file_sha256(target / name) == expected
        for name, expected in checksums.items()
    )


def download_archive(client: httpx.Client, url: str, destination: Path) -> None:
    with client.stream("GET", url, follow_redirects=True) as response:
        response.raise_for_status()
        with destination.open("wb") as output:
            for chunk in response.iter_bytes():
                output.write(chunk)


def extract_verified(archive: Path, target: Path, checksums: Mapping[str, str]) -> None:
    if not zipfile.is_zipfile(archive):
        raise DatasetIntegrityError("The source did not return a zip archive")
    with zipfile.ZipFile(archive) as bundle:
        missing = checksums.keys() - set(bundle.namelist())
        if missing:
            raise DatasetIntegrityError(f"Files missing from the archive: {sorted(missing)}")
        for name, expected in checksums.items():
            with bundle.open(name) as source, (target / name).open("wb") as output:
                shutil.copyfileobj(source, output)
            if file_sha256(target / name) != expected:
                raise DatasetIntegrityError(f"Checksum mismatch for {name}")


def fetch_dataset(
    target: Path,
    client: httpx.Client,
    url: str = SPARKOV_URL,
    checksums: Mapping[str, str] = SPARKOV_SHA256,
) -> bool:
    """Return whether a download was needed. Files reach the target only after verification."""
    if is_complete(target, checksums):
        return False
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target) as name:
        staging = Path(name)
        archive = staging / "archive.zip"
        download_archive(client, url, archive)
        extract_verified(archive, staging, checksums)
        for file_name in checksums:
            (staging / file_name).replace(target / file_name)
    return True


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # httpx logs redirect targets at INFO, and those are signed URLs.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    target: Path = parser.parse_args().target
    configure_logging()
    with httpx.Client(timeout=TIMEOUT) as client:
        downloaded = fetch_dataset(target, client)
    logger.info("Dataset %s in %s", "downloaded" if downloaded else "already verified", target)


if __name__ == "__main__":
    main()
