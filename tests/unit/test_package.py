import hashlib
import json
import math
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from sklearn.linear_model import LogisticRegression

from fraud_platform.registry.package import (
    PackageError,
    PackageOrigin,
    describe,
    digest_of,
    read_package,
)
from fraud_platform.registry.policy import DecisionPolicy

ROWS = np.array([[1.0, 0.0], [2.0, 1.0], [3.0, 0.0], [4.0, 1.0]])
INPUTS = [{"name": "amt", "type": "double"}, {"name": "hour", "type": "integer"}]
Change = Callable[[dict[str, Any]], object]


def origin_of(digest: str) -> PackageOrigin:
    return PackageOrigin(
        model_name="fraud-model",
        model_version=3,
        digest=digest,
        run_id="a" * 32,
        git_commit="c" * 40,
    )


def write(
    folder: Path, change: Change = lambda _: None, policy: DecisionPolicy | None = None
) -> str:
    """A package of a small model on made-up rows, with the description of MLflow changed."""
    files = folder / "model"
    files.mkdir(parents=True)
    model = LogisticRegression().fit(ROWS, [0, 0, 1, 1])
    import_module("skops.io").dump(model, files / "model.skops")
    description: dict[str, Any] = {
        "signature": {"inputs": INPUTS},
        "flavors": {
            "sklearn": {
                "pickled_model": "model.skops",
                "serialization_format": "skops",
                "skops_trusted_types": [],
            }
        },
    }
    change(description)
    signature = description["signature"]
    signature["inputs"] = json.dumps(signature["inputs"])
    (files / "MLmodel").write_text(yaml.safe_dump(description), encoding="utf-8")
    digest = digest_of(files)
    chosen = policy or DecisionPolicy(review=0.1 + 0.2, decline=0.7)
    (folder / "package.json").write_text(
        describe(origin_of(digest), chosen, 0.1 + 0.7), encoding="utf-8", newline="\n"
    )
    return digest


@pytest.mark.parametrize("decline", [0.7, math.inf])
def test_package_gives_back_the_model_and_the_exact_thresholds(
    tmp_path: Path, decline: float
) -> None:
    policy = DecisionPolicy(review=0.1 + 0.2, decline=decline)
    digest = write(tmp_path, policy=policy)
    package = read_package(tmp_path, digest)
    assert package.origin == origin_of(digest)
    assert package.policy == policy
    assert package.reference_score == 0.1 + 0.7
    assert list(package.columns.items()) == [("amt", "double"), ("hour", "integer")]
    expected = LogisticRegression().fit(ROWS, [0, 0, 1, 1]).predict_proba(ROWS)
    np.testing.assert_array_equal(package.model.predict_proba(ROWS), expected)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("model_name", ""),
        ("model_name", "two words"),
        ("digest", "D" * 64),
        ("digest", "d" * 63),
        ("run_id", "a" * 31),
        ("run_id", None),
        ("git_commit", "c" * 41),
        ("git_commit", b"c" * 40),
        ("model_version", 0),
        ("model_version", True),
        ("model_version", "3"),
    ],
)
def test_origin_with_a_bad_value_is_refused(name: str, value: object) -> None:
    changed: dict[str, Any] = {name: value}
    with pytest.raises(ValueError, match=name):
        replace(origin_of("d" * 64), **changed)


def test_other_format_is_named_in_the_error(tmp_path: Path) -> None:
    digest = write(tmp_path)
    path = tmp_path / "package.json"
    text = path.read_text(encoding="utf-8").replace('"format": 2', '"format": 1')
    path.write_text(text, encoding="utf-8", newline="\n")
    with pytest.raises(PackageError, match="the format must be 2"):
        read_package(tmp_path, digest)


def test_digest_covers_the_names_and_the_content(tmp_path: Path) -> None:
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "two").write_bytes(b"2")
    (tmp_path / "a").write_bytes(b"1")
    parts = [b"a", b"1", b"b/two", b"2"]
    joined = b"".join(hashlib.sha256(part).digest() for part in parts)
    assert digest_of(tmp_path) == hashlib.sha256(joined).hexdigest()


def test_another_model_is_refused_even_when_it_is_complete(tmp_path: Path) -> None:
    write(tmp_path)
    with pytest.raises(PackageError, match="and not " + "e" * 64):
        read_package(tmp_path, "e" * 64)


@pytest.mark.parametrize("digest", ["", "a" * 63, "A" * 64, "a" * 64 + "\n"])
def test_digest_that_is_not_one_is_refused(tmp_path: Path, digest: str) -> None:
    write(tmp_path)
    with pytest.raises(PackageError, match="not a SHA-256"):
        read_package(tmp_path, digest)


def change_model(folder: Path) -> None:
    path = folder / "model" / "model.skops"
    path.write_bytes(path.read_bytes() + b"\0")


def add_to_model(folder: Path) -> None:
    (folder / "model" / "more").touch()


def remove_model(folder: Path) -> None:
    (folder / "model" / "model.skops").unlink()


@pytest.mark.parametrize("damage", [change_model, add_to_model, remove_model])
def test_changed_model_files_are_refused(tmp_path: Path, damage: Callable[[Path], None]) -> None:
    digest = write(tmp_path)
    damage(tmp_path)
    with pytest.raises(PackageError, match="do not match the digest"):
        read_package(tmp_path, digest)


def test_other_files_in_the_package_are_refused(tmp_path: Path) -> None:
    digest = write(tmp_path)
    (tmp_path / "notes.txt").touch()
    with pytest.raises(PackageError, match="must have only"):
        read_package(tmp_path, digest)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("kind", "other"),
        ("format", 1),
        ("format", True),
        ("model_name", ""),
        ("model_version", 4),
        ("model_version", 0),
        ("run_id", "b" * 32),
        ("run_id", None),
        ("git_commit", "short"),
        ("review_threshold", 0.31),
        ("review_threshold", None),
        ("review_threshold", 0),
        ("review_threshold", math.nan),
        ("decline_threshold", 0.1),
        ("decline_threshold", "off"),
        ("reference_score", 0.5),
        ("reference_score", 1),
        ("reference_score", 1.5),
        ("reference_score", math.nan),
        ("reference_score", "0.8"),
        ("sha256", "0" * 64),
        ("extra", 1),
    ],
)
def test_edited_description_is_refused(tmp_path: Path, name: str, value: object) -> None:
    digest = write(tmp_path)
    path = tmp_path / "package.json"
    content = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**content, name: value}, indent=2) + "\n", encoding="utf-8")
    with pytest.raises(PackageError, match=r"package\.json is missing or is not valid"):
        read_package(tmp_path, digest)


@pytest.mark.parametrize(
    "name",
    ["digest", "run_id", "review_threshold", "decline_threshold", "reference_score", "sha256"],
)
def test_description_without_a_value_is_refused(tmp_path: Path, name: str) -> None:
    digest = write(tmp_path)
    path = tmp_path / "package.json"
    content = json.loads(path.read_text(encoding="utf-8"))
    del content[name]
    path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    with pytest.raises(PackageError, match=r"package\.json is missing or is not valid"):
        read_package(tmp_path, digest)


@pytest.mark.parametrize("score", [-0.1, 1.5, math.nan, math.inf, 1])
def test_reference_score_that_is_not_a_score_is_refused(tmp_path: Path, score: float) -> None:
    digest = write(tmp_path)
    # With a checksum that is right, so only the value is wrong.
    text = describe(origin_of(digest), DecisionPolicy(review=0.2, decline=0.7), score)
    (tmp_path / "package.json").write_text(text, encoding="utf-8", newline="\n")
    with pytest.raises(PackageError, match="reference_score must be"):
        read_package(tmp_path, digest)


@pytest.mark.parametrize("score", [0.0, 1.0])
def test_reference_score_can_be_at_the_limits(tmp_path: Path, score: float) -> None:
    digest = write(tmp_path)
    text = describe(origin_of(digest), DecisionPolicy(review=0.2, decline=0.7), score)
    (tmp_path / "package.json").write_text(text, encoding="utf-8", newline="\n")
    assert read_package(tmp_path, digest).reference_score == score


@pytest.mark.parametrize("text", [None, "", "[]", "{"])
def test_folder_without_a_description_is_refused(tmp_path: Path, text: str | None) -> None:
    digest = write(tmp_path)
    path = tmp_path / "package.json"
    path.unlink()
    if text is not None:
        path.write_text(text, encoding="utf-8")
    with pytest.raises(PackageError, match=r"package\.json is missing or is not valid"):
        read_package(tmp_path, digest)


@pytest.mark.parametrize(
    "change",
    [
        lambda found: found.pop("signature") and found.update(signature={"inputs": []}),
        lambda found: found["signature"].update(inputs=[INPUTS[0], INPUTS[0]]),
        lambda found: found["signature"].update(inputs=[{"name": "amt"}]),
        lambda found: found["flavors"].pop("sklearn"),
        lambda found: found["flavors"]["sklearn"].update(serialization_format="cloudpickle"),
        lambda found: found["flavors"]["sklearn"].update(pickled_model="missing.skops"),
    ],
)
def test_model_with_a_bad_description_is_refused(tmp_path: Path, change: Change) -> None:
    digest = write(tmp_path, change)
    with pytest.raises(PackageError, match="cannot be loaded"):
        read_package(tmp_path, digest)


class Unknown(LogisticRegression):
    pass


def test_type_that_is_not_trusted_is_not_loaded(tmp_path: Path) -> None:
    write(tmp_path)
    files = tmp_path / "model"
    model = Unknown().fit(ROWS, [0, 0, 1, 1])
    import_module("skops.io").dump(model, files / "model.skops")
    digest = digest_of(files)
    policy = DecisionPolicy(review=0.2, decline=0.7)
    text = describe(origin_of(digest), policy, 0.5)
    (tmp_path / "package.json").write_text(text, encoding="utf-8", newline="\n")
    with pytest.raises(PackageError, match="Untrusted types"):
        read_package(tmp_path, digest)


def test_reading_a_package_never_imports_mlflow(tmp_path: Path) -> None:
    digest = write(tmp_path)
    code = (
        "import sys; from pathlib import Path;"
        "from fraud_platform.registry.package import read_package;"
        "read_package(Path(sys.argv[1]), sys.argv[2]);"
        "sys.exit('mlflow' in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code, str(tmp_path), digest], check=True, timeout=60)
