"""The records of the releases that the tests in CI made, from the artifact of one run of `main`.

They are releases of a small model, so whoever shows them has to say it.
"""

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from fraud_platform.registry.export import ExportRefusedError

ROOT = Path(__file__).parents[1]
REPOSITORY = "jaianmenezes03/production-ml-platform"
ARTIFACT = "release-records"
TESTS = ROOT / "tests/cluster/test_rollback.py"
SECONDS = 120
# The folder of a test in pytest has only the start of its name, and then a number.
NAME_LENGTH = 30


@dataclass(frozen=True)
class CiRun:
    url: str
    commit: str


def download(number: int, folder: Path) -> CiRun:
    """Puts every record of the run in the folder."""
    fields = "event,headBranch,headSha,status,url,workflowName"
    found = json.loads(_github("run", "view", str(number), "--json", fields))
    wanted = {
        "event": "push",
        "headBranch": "main",
        "status": "completed",
        "workflowName": "CI",
    }
    # The commit of a pull request is a merge that is never on `main`. The conclusion does not
    # matter, because a run is not chosen by how it went.
    wrong = [f"{name} is {found[name]}" for name, value in wanted.items() if found[name] != value]
    if wrong:
        raise ExportRefusedError(f"Run {number} is not a finished run of main. {', '.join(wrong)}")
    _github("run", "download", str(number), "--name", ARTIFACT, "--dir", str(folder))
    return CiRun(url=found["url"], commit=found["headSha"])


def name_of_test(record: Path, folder: Path) -> str:
    """The whole name of the test that left the record."""
    start = re.sub(r"\d+$", "", record.relative_to(folder).parts[0])
    text = TESTS.read_text(encoding="utf-8")
    names: list[str] = re.findall(r"^def (test_\w+)\(", text, re.MULTILINE)
    found = [name for name in names if name[:NAME_LENGTH] == start]
    if len(found) != 1:
        raise ExportRefusedError(f"{start} is the start of {len(found)} tests of {TESTS.name}")
    return found[0]


def _github(*arguments: str) -> str:
    try:
        return subprocess.run(
            ["gh", *arguments, "--repo", REPOSITORY],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=SECONDS,
        ).stdout
    except subprocess.CalledProcessError as error:
        raise ExportRefusedError(f"gh failed: {error.stderr.strip()}") from None
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ExportRefusedError(f"gh did not run: {error}") from None
