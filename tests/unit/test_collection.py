"""Pytest imports the tests of the stack and of the cluster also when they are not selected."""

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.slow

ROOT = Path(__file__).parents[2]
COLLECT = """
import confluent_kafka
import confluent_kafka.admin
import pytest

class Refused:
    def __init__(self, *_: object, **__: object) -> None:
        raise RuntimeError("a Kafka client was made during the import")

confluent_kafka.Producer = confluent_kafka.Consumer = Refused
confluent_kafka.admin.AdminClient = Refused
folders = ["tests/stack", "tests/cluster"]
raise SystemExit(pytest.main(["--collect-only", "-q", "-p", "no:cacheprovider", *folders]))
"""


def test_importing_a_test_never_opens_a_kafka_client() -> None:
    """Without a broker, a client writes its errors from a thread for as long as it lives. On
    Windows they went to the handle of a file that was closed, which SQLite had by then."""
    result = subprocess.run(
        [sys.executable, "-c", COLLECT],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-3000:]
    assert "tests/stack/test_feature_updates.py::" in result.stdout
