import hashlib
import io
import logging
import zipfile
from pathlib import Path

import httpx
import pytest

from fraud_platform.ingestion.download import (
    DatasetIntegrityError,
    configure_logging,
    fetch_dataset,
)

CONTENT = b"amt,is_fraud\n10.0,0\n"
CHECKSUMS = {"a.csv": hashlib.sha256(CONTENT).hexdigest()}
URL = "https://example.com/dataset"


def zipped(name: str, content: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr(name, content)
    return buffer.getvalue()


class Source:
    def __init__(self, body: bytes, status: int = 200) -> None:
        self.requests = 0
        self.body = body
        self.status = status

    def handle(self, _: httpx.Request) -> httpx.Response:
        self.requests += 1
        return httpx.Response(self.status, content=self.body)

    def fetch(self, target: Path) -> bool:
        with httpx.Client(transport=httpx.MockTransport(self.handle)) as client:
            return fetch_dataset(target, client, URL, CHECKSUMS)


def test_downloads_once_and_leaves_only_the_dataset(tmp_path: Path) -> None:
    source = Source(zipped("a.csv", CONTENT))
    assert source.fetch(tmp_path)
    assert not source.fetch(tmp_path)
    assert source.requests == 1
    assert [path.name for path in tmp_path.iterdir()] == ["a.csv"]


def test_replaces_a_corrupted_local_file(tmp_path: Path) -> None:
    (tmp_path / "a.csv").write_bytes(b"corrupted")
    assert Source(zipped("a.csv", CONTENT)).fetch(tmp_path)
    assert (tmp_path / "a.csv").read_bytes() == CONTENT


@pytest.mark.parametrize(
    "body", [zipped("a.csv", b"tampered"), zipped("b.csv", CONTENT), b"<html>login</html>"]
)
def test_rejects_unexpected_content(tmp_path: Path, body: bytes) -> None:
    with pytest.raises(DatasetIntegrityError):
        Source(body).fetch(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_does_not_log_request_urls(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    configure_logging()
    with caplog.at_level(logging.INFO):
        Source(zipped("a.csv", CONTENT)).fetch(tmp_path)
    assert URL not in caplog.text


def test_reports_http_errors(tmp_path: Path) -> None:
    with pytest.raises(httpx.HTTPStatusError):
        Source(b"", status=403).fetch(tmp_path)
    assert list(tmp_path.iterdir()) == []
