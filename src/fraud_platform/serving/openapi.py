"""Write the description of the API for the console: `python -m fraud_platform.serving.openapi`."""

import json
from pathlib import Path

from pydantic import SecretStr

from fraud_platform.serving.api import create_app
from fraud_platform.serving.scorer import Scorer
from fraud_platform.serving.settings import Settings

TARGET = Path(__file__).with_suffix(".json")


def describe_api() -> str:
    # The description does not depend on the settings, and nothing starts here.
    settings = Settings.model_construct(
        keys={"nobody": SecretStr("")}, connections=1, waiting=0, requests_per_second=1.0, burst=1
    )
    app = create_app(settings, Scorer(settings, lambda: None))
    return json.dumps(app.openapi(), indent=2) + "\n"


def main() -> None:
    TARGET.write_text(describe_api(), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
