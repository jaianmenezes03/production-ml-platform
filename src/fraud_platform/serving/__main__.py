"""Run the service: `python -m fraud_platform.serving`. The settings are in `settings.py`."""

import json
import logging
import os
import sys
import traceback
import warnings
from datetime import UTC, datetime
from types import FrameType
from typing import TextIO

import uvicorn

from fraud_platform.serving.api import create_app
from fraud_platform.serving.scorer import Scorer
from fraud_platform.serving.settings import Settings, SettingsError, read_settings

logger = logging.getLogger(__name__)

# After the deadline of the last request that was accepted.
EXTRA_STOP_SECONDS = 5


class JsonLines(logging.Formatter):
    """One JSON object in each line. The text of an exception can have data, so it is left out."""

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info and record.exc_info[0]:
            line["exception"] = record.exc_info[0].__name__
            line["where"] = [
                f"{frame.filename}:{frame.lineno} {frame.name}"
                for frame in traceback.extract_tb(record.exc_info[2])
            ]
        return json.dumps(line)


def log_warning(
    message: Warning | str,
    category: type[Warning],
    filename: str,
    lineno: int,
    file: TextIO | None = None,
    line: str | None = None,
) -> None:
    """In the place of `warnings.showwarning`, which writes plain text. The text can have data too.

    scikit-learn gives one now and then when two threads predict at once, because each changes the
    filters of the whole process for a moment. The score is not affected.
    """
    fields = {"warning": category.__name__, "where": f"{filename}:{lineno}"}
    logger.warning("A library gave a warning", extra={"fields": fields})


class Server(uvicorn.Server):
    """Says that it is not ready as soon as a stop begins, and goes on answering for a while."""

    def __init__(self, settings: Settings) -> None:
        self.failed = False
        self._scorer = Scorer(settings, self._fail)
        super().__init__(
            uvicorn.Config(
                create_app(settings, self._scorer),
                host=settings.host,
                port=settings.port,
                http="h11",
                ws="none",
                log_config=None,
                # It would have the address as the caller wrote it.
                access_log=False,
                server_header=False,
                timeout_lame_duck=settings.drain_seconds,
                timeout_graceful_shutdown=int(settings.deadline_seconds) + EXTRA_STOP_SECONDS,
            )
        )

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        self._scorer.begin_stop()
        super().handle_exit(sig, frame)

    def _fail(self) -> None:
        self.failed = True
        # Nobody was ever told to send requests here.
        self.config.timeout_lame_duck = 0
        self.should_exit = True


def main() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLines())
    logging.basicConfig(level=logging.WARNING, handlers=[handler])
    for name in ("fraud_platform", "uvicorn", __name__):
        logging.getLogger(name).setLevel(logging.INFO)
    warnings.showwarning = log_warning
    try:
        settings = read_settings(os.environ)
    except SettingsError as error:
        logger.error("%s", error)
        sys.exit(1)
    server = Server(settings)
    server.run()
    if server.failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
