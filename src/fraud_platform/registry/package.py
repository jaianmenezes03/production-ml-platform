"""One approved model in a folder, for a service that never talks to MLflow, see ADR-014."""

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from types import MappingProxyType
from typing import Any

import yaml

from fraud_platform.registry.policy import DecisionPolicy

DESCRIPTION = "package.json"
MODEL_FOLDER = "model"
# Marks a folder as written here, with the version of its format.
KIND = "fraud-platform-model"
FORMAT = 2
OFF = "off"
SHA256 = re.compile(r"[0-9a-f]{64}")
FORMATS = {
    "model_name": re.compile(r"\S+"),
    "digest": SHA256,
    "run_id": re.compile(r"[0-9a-f]{32}"),
    "git_commit": re.compile(r"[0-9a-f]{40}"),
}


class PackageError(RuntimeError):
    """The package is not complete, or is not the one that was asked for."""


@dataclass(frozen=True, kw_only=True)
class PackageOrigin:
    """The digest is of the model files, the same that the registry keeps."""

    model_name: str
    model_version: int
    digest: str
    run_id: str
    git_commit: str

    def __post_init__(self) -> None:
        for name, expected in FORMATS.items():
            value = getattr(self, name)
            if type(value) is not str or not expected.fullmatch(value):
                raise ValueError(f"{name} is not valid")
        if type(self.model_version) is not int or self.model_version < 1:
            raise ValueError("model_version must be a whole number from 1")


@dataclass(frozen=True)
class ModelPackage:
    """The model needs exactly these columns, in this order, each with its type in MLflow.

    `reference_score` is what the model gave to `registry.reference` when it was packed.
    """

    origin: PackageOrigin
    policy: DecisionPolicy
    reference_score: float
    columns: Mapping[str, str]
    model: Any


def digest_of(folder: Path) -> str:
    """SHA-256 of the path and the content of each file, in the order of the path as text."""
    files = {
        path.relative_to(folder).as_posix(): path for path in folder.rglob("*") if path.is_file()
    }
    total = hashlib.sha256()
    for name in sorted(files):
        # Both parts have a fixed size, so bytes cannot move from the name to the content.
        total.update(hashlib.sha256(name.encode()).digest())
        with files[name].open("rb") as content:
            total.update(hashlib.file_digest(content, "sha256").digest())
    return total.hexdigest()


def describe(origin: PackageOrigin, policy: DecisionPolicy, reference_score: float) -> str:
    """The text of the description. Its own checksum finds a value that was edited later."""
    content = {
        "kind": KIND,
        "format": FORMAT,
        "model_name": origin.model_name,
        "model_version": origin.model_version,
        "digest": origin.digest,
        "run_id": origin.run_id,
        "git_commit": origin.git_commit,
        "review_threshold": write_threshold(policy.review),
        "decline_threshold": write_threshold(policy.decline),
        "reference_score": reference_score,
    }
    return json.dumps({**content, "sha256": checksum_of(content)}, indent=2) + "\n"


def read_package(folder: Path, digest: str) -> ModelPackage:
    """The digest is given by who asks, so another model is refused even if it is complete."""
    if not SHA256.fullmatch(digest):
        raise PackageError("The digest that was asked for is not a SHA-256")
    try:
        origin, policy, reference_score = _parse((folder / DESCRIPTION).read_text(encoding="utf-8"))
        names = {path.name for path in folder.iterdir()}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise PackageError(f"{DESCRIPTION} is missing or is not valid: {error}") from error
    if names != {DESCRIPTION, MODEL_FOLDER}:
        raise PackageError(f"The package must have only {DESCRIPTION} and {MODEL_FOLDER}")
    if origin.digest != digest:
        raise PackageError(f"The package has the model {origin.digest} and not {digest}")
    columns, model = load_model(folder / MODEL_FOLDER, digest)
    return ModelPackage(origin, policy, reference_score, columns, model)


def load_model(files: Path, digest: str) -> tuple[Mapping[str, str], Any]:
    """The columns and the model, only if the files are the ones of the digest."""
    if digest_of(files) != digest:
        raise PackageError("The model files do not match the digest of the package")
    try:
        return _load(files)
    # skops refuses a type that is not trusted with a TypeError.
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
        raise PackageError(f"The model cannot be loaded: {error}") from error


def _parse(text: str) -> tuple[PackageOrigin, DecisionPolicy, float]:
    content = json.loads(text)
    if not isinstance(content, dict) or content.get("kind") != KIND:
        raise ValueError("it does not describe a model package")
    if content.get("format") != FORMAT:
        raise ValueError(f"the format must be {FORMAT}")
    origin = PackageOrigin(
        **{name: content[name] for name in PackageOrigin.__dataclass_fields__},
    )
    policy = DecisionPolicy(
        review=read_threshold(content, "review_threshold"),
        decline=read_threshold(content, "decline_threshold"),
    )
    score = content["reference_score"]
    if type(score) is not float or not 0 <= score <= 1:
        raise ValueError("reference_score must be a number from 0 to 1")
    # Anything extra, repeated or edited makes the text different.
    if describe(origin, policy, score) != text:
        raise ValueError("it was changed after it was written")
    return origin, policy, score


def _load(files: Path) -> tuple[Mapping[str, str], Any]:
    description = yaml.safe_load((files / "MLmodel").read_bytes())
    inputs = json.loads(description["signature"]["inputs"])
    columns = {column["name"]: column["type"] for column in inputs}
    if not columns or len(columns) != len(inputs):
        raise ValueError("the columns are missing or repeated")
    sklearn = description["flavors"]["sklearn"]
    if sklearn["serialization_format"] != "skops":
        raise ValueError("only models saved with skops are loaded")
    # It has no type information.
    model = import_module("skops.io").load(
        files / sklearn["pickled_model"], trusted=sklearn["skops_trusted_types"]
    )
    return MappingProxyType(columns), model


def checksum_of(content: Mapping[str, object]) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def write_threshold(threshold: float) -> float | str:
    # JSON has no infinity.
    return OFF if math.isinf(threshold) else threshold


def read_threshold(content: Mapping[str, Any], name: str) -> float:
    # `DecisionPolicy` refuses what is not a threshold.
    limit: float = math.inf if content[name] == OFF else content[name]
    return limit
