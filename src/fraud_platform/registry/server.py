"""Connection to the MLflow server. Import it before MLflow, because it turns telemetry off."""

import logging
import os

import httpx

# MLflow creates its telemetry client while it is imported, so this has to come first.
os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")

import mlflow

DEFAULT_TRACKING_URI = "http://127.0.0.1:5000"
OFFICIAL_EXPERIMENT = "fraud-training"
HEALTH_TIMEOUT = httpx.Timeout(5.0)
# MLflow retries for about four minutes by default, too long to report a lost server.
MAX_RETRIES = "2"
# Seconds without any answer, MLflow waits 120. It limits each silence and not the whole transfer,
# so a large model still uploads as long as the server stores it within this time.
REQUEST_TIMEOUT = "30"


class TrackingUnavailableError(RuntimeError):
    """The tracking server did not answer."""


def require_server(uri: str) -> None:
    if not uri.startswith(("http://", "https://")):
        return
    # httpx logs the whole address at INFO, with the password if there is one.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    url = httpx.URL(uri)
    try:
        httpx.get(f"{uri.rstrip('/')}/health", timeout=HEALTH_TIMEOUT).raise_for_status()
    except httpx.HTTPError as error:
        # The URI can carry a password, so only the host and port are shown.
        raise TrackingUnavailableError(
            f"No MLflow server answered at {url.host}:{url.port or url.scheme} "
            f"({type(error).__name__}). Start it or set MLFLOW_TRACKING_URI"
        ) from None


def connect() -> str:
    """Point MLflow at the chosen server, with a limit on every request, and return its URI."""
    uri = os.environ.get("MLFLOW_TRACKING_URI") or DEFAULT_TRACKING_URI
    require_server(uri)
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", MAX_RETRIES)
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", REQUEST_TIMEOUT)
    # The links start with an emoji, which crashes the run when Windows redirects the output.
    os.environ["MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT"] = "true"
    mlflow.set_tracking_uri(uri)
    return uri
