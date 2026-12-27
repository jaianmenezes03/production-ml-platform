"""One MLflow run per training, with what is needed to trace a model back to its origin."""

import logging
import math
import os
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, Self

import httpx
from git import Git, GitCommandError

# MLflow creates its telemetry client while it is imported, so this has to come first.
os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")

import mlflow
import mlflow.sklearn
from mlflow.models import infer_signature

import fraud_platform

if TYPE_CHECKING:
    import numpy as np
    from matplotlib.figure import Figure

logger = logging.getLogger(__name__)

DEFAULT_TRACKING_URI = "http://127.0.0.1:5000"
OFFICIAL_EXPERIMENT = "fraud-training"
DEVELOPMENT_EXPERIMENT = "fraud-training-dev"
# They single out a person, a card or a transaction, so a model could memorise labels through them.
IDENTIFYING_COLUMNS = frozenset(
    {"card_id", "cc_num", "first", "last", "street", "dob", "trans_num", "zip"}
)
# Formats for reports and plots. Tabular formats stay out because they can hold transactions.
REPORT_SUFFIXES = frozenset({".html", ".json", ".md", ".png", ".svg", ".txt", ".yaml"})
SIGNATURE_ROWS = 100
HEALTH_TIMEOUT = httpx.Timeout(5.0)
# MLflow retries for about four minutes by default, too long to report a lost server.
MAX_RETRIES = "2"
# Seconds without any answer, MLflow waits 120. It limits each silence and not the whole transfer,
# so a large model still uploads as long as the server stores it within this time.
REQUEST_TIMEOUT = "30"


class OfficialRunError(RuntimeError):
    """The code in use is not the reviewed code on main."""


class IncompleteRunError(RuntimeError):
    """An official run ended without its results."""


class TrackingUnavailableError(RuntimeError):
    """The tracking server did not answer."""


class Table(Protocol):
    """The part of a pandas DataFrame used here."""

    @property
    def columns(self) -> Iterable[str]: ...

    def head(self, n: int, /) -> Self: ...


class Classifier(Protocol):
    def predict_proba(self, features: Table, /) -> "np.ndarray": ...


def require_aggregates(report: Mapping[str, Any], parent: str = "") -> None:
    """Refuse anything that can hold rows. Errors name the entry and never show its content."""
    for key, value in report.items():
        if not isinstance(key, str):
            raise ValueError(
                f"Validation report entry '{parent}' has a key of type {type(key).__name__}, "
                "only text keys are accepted"
            )
        place = f"{parent}.{key}" if parent else key
        if isinstance(value, Mapping):
            require_aggregates(value, place)
        elif value is not None and not isinstance(value, str | int | float | datetime):
            raise ValueError(
                f"Validation report entry '{place}' is of type {type(value).__name__}, "
                "only single values and nested mappings are accepted"
            )


@dataclass(frozen=True)
class RunIdentity:
    """What identifies a training."""

    data_checksums: Mapping[str, str]
    git_commit: str
    validation_report: Mapping[str, Any]
    rows: Mapping[str, int]
    frauds: Mapping[str, int]
    feature_names: Sequence[str]
    parameters: Mapping[str, Any]
    seed: int

    def __post_init__(self) -> None:
        require_aggregates(self.validation_report)
        if not self.data_checksums:
            raise ValueError("At least one data checksum is required")
        if not self.feature_names or len(set(self.feature_names)) != len(self.feature_names):
            raise ValueError("The feature names must be present and unique")
        identifying = [name for name in self.feature_names if name.lower() in IDENTIFYING_COLUMNS]
        if identifying:
            raise ValueError(
                "Columns that identify a person, card or transaction "
                f"cannot be features: {identifying}"
            )
        if not self.rows or self.rows.keys() != self.frauds.keys():
            raise ValueError("Rows and frauds must describe the same splits")
        if any(not 0 <= self.frauds[split] <= rows for split, rows in self.rows.items()):
            raise ValueError("Frauds must be between 0 and the rows of their split")
        reserved = sorted(self.parameters.keys() & self._own_params().keys())
        if reserved:
            raise ValueError(f"These parameter names are reserved: {reserved}")

    def _own_params(self) -> dict[str, int]:
        return {
            "seed": self.seed,
            **{f"rows.{split}": count for split, count in self.rows.items()},
            **{f"frauds.{split}": count for split, count in self.frauds.items()},
        }

    def params(self) -> dict[str, Any]:
        return {**self.parameters, **self._own_params()}

    def tags(self) -> dict[str, str]:
        checksums = {f"data.sha256.{name}": value for name, value in self.data_checksums.items()}
        return {
            **checksums,
            "mlflow.source.git.commit": self.git_commit,
            # MLflow would record the local user name and a path from this machine.
            "mlflow.user": "not recorded",
            "mlflow.source.name": "fraud_platform.training",
        }


@dataclass(frozen=True)
class TrackedRun:
    """Logging functions for the run opened by `track_run`."""

    run_id: str
    identity: RunIdentity
    _logged: set[str] = field(default_factory=set, init=False, repr=False, compare=False)

    def require_results(self) -> None:
        missing = [item for item in ("metric", "model") if item not in self._logged]
        if missing:
            raise IncompleteRunError(f"The official run ended without {' and '.join(missing)}")

    def log_metric(
        self, name: str, value: float, *, lower: float | None = None, upper: float | None = None
    ) -> None:
        candidates = {name: value, f"{name}_lower": lower, f"{name}_upper": upper}
        metrics = {key: number for key, number in candidates.items() if number is not None}
        if not all(math.isfinite(number) for number in metrics.values()):
            raise ValueError(f"Metric {name} has a value that is not finite")
        if lower is not None and upper is not None and lower > upper:
            raise ValueError(f"Metric {name} has its lower bound above the upper bound")
        mlflow.log_metrics(metrics, run_id=self.run_id)
        self._logged.add("metric")

    def log_figure(self, name: str, figure: "Figure") -> None:
        mlflow.log_figure(figure, f"figures/{name}.png")

    def log_file(self, path: Path) -> None:
        if path.suffix.lower() not in REPORT_SUFFIXES:
            raise ValueError(f"{path.name} is not a report, use one of {sorted(REPORT_SUFFIXES)}")
        mlflow.log_artifact(str(path), "files", run_id=self.run_id)

    def log_model(
        self, model: Classifier, features: Table, *, trusted_types: Sequence[str] = ()
    ) -> str:
        """Return the model URI. Only column names and types of the features are stored.

        Models are saved with skops, which refuses types it does not know unless they are listed
        in `trusted_types`. Do not log models that keep training rows, such as nearest neighbours.
        """
        if list(features.columns) != list(self.identity.feature_names):
            raise ValueError("The model inputs do not match the declared features")
        sample = features.head(SIGNATURE_ROWS)
        info = mlflow.sklearn.log_model(
            model,
            name="model",
            signature=infer_signature(sample, model.predict_proba(sample)),
            pyfunc_predict_fn="predict_proba",
            serialization_format=mlflow.sklearn.SERIALIZATION_FORMAT_SKOPS,
            skops_trusted_types=list(trusted_types),
            tags=self.identity.tags(),
        )
        self._logged.add("model")
        return str(info.model_uri)


def require_reviewed_code(repository: Path, commit: str) -> None:
    """Compare with the local copy of origin/main, so fetch before an official run."""
    # `Repo` forces two garbage collections when it closes on Windows, plain commands do not.
    git = Git(repository)
    try:
        root = Path(git.rev_parse("--show-toplevel")).resolve()
    except GitCommandError as error:
        raise OfficialRunError(
            f"Official runs need the code history, {repository} is not a git repository"
        ) from error
    git = Git(root)
    package = Path(fraud_platform.__file__).resolve()
    # Being inside the folder is not enough, a virtual environment or a nested worktree also is.
    if not package.is_relative_to(root) or not git.ls_files("--", package.relative_to(root)):
        raise OfficialRunError(f"The running code, {package}, is not tracked by {root}")
    if git.status("--porcelain", "--untracked-files=normal"):
        raise OfficialRunError("Official runs are refused with uncommitted changes")
    if git.rev_parse("--abbrev-ref", "HEAD") != "main":
        raise OfficialRunError("Official runs are refused because HEAD is not on main")
    head = git.rev_parse("HEAD")
    if head != git.for_each_ref("refs/remotes/origin/main", format="%(objectname)"):
        raise OfficialRunError("Official runs are refused because main differs from origin/main")
    if head != commit:
        raise OfficialRunError(f"The declared commit {commit} is not HEAD, which is {head}")


def require_server(uri: str) -> None:
    if not uri.startswith(("http://", "https://")):
        return
    url = httpx.URL(uri)
    try:
        httpx.get(f"{uri.rstrip('/')}/health", timeout=HEALTH_TIMEOUT).raise_for_status()
    except httpx.HTTPError as error:
        # The URI can carry a password, so only the host and port are shown.
        raise TrackingUnavailableError(
            f"No MLflow server answered at {url.host}:{url.port or url.scheme} "
            f"({type(error).__name__}). Start it or set MLFLOW_TRACKING_URI"
        ) from None


@contextmanager
def track_run(
    identity: RunIdentity, *, official: bool = False, repository: Path = Path()
) -> Iterator[TrackedRun]:
    """Open a run, log its identity and close it as finished or failed."""
    if official:
        require_reviewed_code(repository, identity.git_commit)
    uri = os.environ.get("MLFLOW_TRACKING_URI") or DEFAULT_TRACKING_URI
    require_server(uri)
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", MAX_RETRIES)
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", REQUEST_TIMEOUT)
    # The links start with an emoji, which crashes the run when Windows redirects the output.
    os.environ["MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT"] = "true"
    mlflow.set_tracking_uri(uri)
    experiment = mlflow.set_experiment(OFFICIAL_EXPERIMENT if official else DEVELOPMENT_EXPERIMENT)
    run = mlflow.start_run(
        experiment_id=experiment.experiment_id,
        tags={**identity.tags(), "run_type": "official" if official else "development"},
        log_system_metrics=False,
    )
    try:
        mlflow.log_params(identity.params())
        mlflow.log_dict(asdict(identity), "identity.json")
        tracked = TrackedRun(run.info.run_id, identity)
        yield tracked
        if official:
            tracked.require_results()
    except BaseException:
        try:
            mlflow.end_run("FAILED")
        except Exception:
            logger.warning("Run %s could not be marked as failed", run.info.run_id)
        raise
    mlflow.end_run()
