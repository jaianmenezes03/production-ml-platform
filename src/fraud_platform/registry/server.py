"""Connection to the MLflow server. Import it before MLflow, because it turns telemetry off."""

import logging
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import SplitResult, unquote, urlsplit

import httpx

# MLflow creates its telemetry client while it is imported, so this has to come first.
os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")

import mlflow
from mlflow.exceptions import MlflowException
from requests.exceptions import RequestException

DEFAULT_TRACKING_URI = "http://127.0.0.1:5000"
# Read by MLflow, which sends them with every request.
CREDENTIALS = ("MLFLOW_TRACKING_USERNAME", "MLFLOW_TRACKING_PASSWORD")
OFFICIAL_EXPERIMENT = "fraud-training"
HEALTH_TIMEOUT = httpx.Timeout(5.0)
# MLflow retries for about four minutes by default, too long to report a lost server.
MAX_RETRIES = "2"
# Seconds without any answer, MLflow waits 120. It limits each silence and not the whole transfer,
# so a large model still uploads as long as the server stores it within this time.
REQUEST_TIMEOUT = "30"


class TrackingUnavailableError(RuntimeError):
    """The tracking server did not answer."""


def _split_address(uri: str) -> SplitResult:
    """Errors never show the address, because any part of it can be a piece of a password."""
    try:
        parts = urlsplit(uri.strip())
        # Reading the port is what checks it.
        valid = parts.hostname is not None and parts.port != 0
    except ValueError:
        valid = False
    # A password with one of / ? # ends the host early and leaves its @ in the rest.
    if not valid or "@" in f"{parts.path}{parts.query}{parts.fragment}":
        raise TrackingUnavailableError(
            "MLFLOW_TRACKING_URI cannot be used, it is not a valid address. "
            "Percent-encode special characters, such as @ and /"
        )
    return parts


def _without_credentials(uri: str) -> tuple[str, tuple[str, str] | None]:
    """The address, and the user and password that were in it."""
    parts = _split_address(uri)
    credentials, _, host = parts.netloc.rpartition("@")
    address = parts._replace(netloc=host).geturl()
    if not credentials:
        return address, None
    if not parts.username or not parts.password:
        # Apart from the address, MLflow ignores one that comes without the other.
        raise TrackingUnavailableError(
            "MLFLOW_TRACKING_URI cannot be used, it needs both a user and a password"
        )
    return address, (unquote(parts.username), unquote(parts.password))


def _is_server(uri: str) -> bool:
    # MLflow also shows an address with a space, a quote or a missing slash.
    return re.match(r"\W*https?:", uri, re.IGNORECASE) is not None


def require_server(uri: str) -> None:
    if not _is_server(uri):
        return
    address, credentials = _without_credentials(uri)
    if credentials is None:
        user, password = (os.environ.get(name) for name in CREDENTIALS)
        credentials = (user, password) if user and password else None
    # httpx writes a line for every request at INFO.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        httpx.get(
            f"{address.rstrip('/')}/health", auth=credentials, timeout=HEALTH_TIMEOUT
        ).raise_for_status()
    except httpx.HTTPError as error:
        raise TrackingUnavailableError(
            f"No MLflow server answered at {urlsplit(address).netloc} "
            f"({type(error).__name__}). Start it or set MLFLOW_TRACKING_URI"
        ) from None


def connect() -> str:
    """Point MLflow at the chosen server, with a limit on every request, and return its URI.

    MLflow shows the whole address in its errors, so it gets the user and password apart from it.
    """
    uri = os.environ.get("MLFLOW_TRACKING_URI") or DEFAULT_TRACKING_URI
    require_server(uri)
    if _is_server(uri):
        uri, credentials = _without_credentials(uri)
        if credentials:
            os.environ.update(zip(CREDENTIALS, credentials, strict=True))
        os.environ["MLFLOW_TRACKING_URI"] = uri
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", MAX_RETRIES)
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", REQUEST_TIMEOUT)
    # The links start with an emoji, which crashes the run when Windows redirects the output.
    os.environ["MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT"] = "true"
    mlflow.set_tracking_uri(uri)
    return uri


@contextmanager
def known_loss() -> Iterator[None]:
    """Says that the server was lost in the middle. Any other error of MLflow stays as it is.

    A download that loses the server can say that the file does not exist.
    """
    try:
        yield
    except MlflowException as error:
        if not _lost_connection(error):
            # Some errors of a download do not keep their cause, so this asks the server.
            require_server(mlflow.get_tracking_uri())
            raise
        raise TrackingUnavailableError(
            "MLflow stopped answering in the middle. Start it, see which version is the champion "
            "and repeat the command"
        ) from None


def _lost_connection(error: BaseException | None) -> bool:
    while error is not None:
        if isinstance(error, RequestException):
            return True
        error = error.__cause__ or error.__context__
    return False
