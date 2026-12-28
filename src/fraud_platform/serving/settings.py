"""The settings of the service, from environment variables. Errors never carry a value."""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    Json,
    SecretStr,
    ValidationError,
    model_validator,
)

PREFIX = "FRAUD_API_"

Seconds = Annotated[float, Field(gt=0, le=60, allow_inf_nan=False)]
CallerName = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,32}$")]


def _fits_a_header(key: SecretStr) -> SecretStr:
    if not re.fullmatch(r"[!-~]+", key.get_secret_value()):
        raise ValueError("A key can only have visible ASCII characters")
    return key


# Shorter ones could be guessed.
ApiKey = Annotated[SecretStr, Field(min_length=32, max_length=256), AfterValidator(_fits_a_header)]


class SettingsError(RuntimeError):
    """The service cannot start with these settings."""


class Settings(BaseModel):
    """Each field is a variable with the prefix, such as FRAUD_API_PACKAGE.

    The limits are provisional, see ADR-014. Each process counts them on its own.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    # The folder written by `registry.pack`, and the digest that its model must have.
    package: Path
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    # A JSON object with the name of each caller and its key.
    keys: Json[Annotated[dict[CallerName, ApiKey], Field(min_length=1)]]

    store: str = Field(default="http://127.0.0.1:6566", pattern=r"^https?://[^\s/]+$")
    host: str = Field(default="127.0.0.1", min_length=1)
    port: int = Field(default=8000, ge=0, le=65535)

    # Connections to the store. Each one is a thread that makes one prediction at a time.
    connections: int = Field(default=4, ge=1, le=64)
    # Predictions that can wait for a connection. After that the answer is an error at once.
    waiting: int = Field(default=16, ge=0, le=1024)
    # From the end of the headers of a request to its answer.
    deadline_seconds: Seconds = 0.5
    store_seconds: Seconds = 0.3
    # Of each caller, and how many it can make at once after a pause.
    requests_per_second: float = Field(default=200, ge=0.001, allow_inf_nan=False)
    burst: int = Field(default=200, ge=1)
    max_body_bytes: int = Field(default=4096, ge=1)
    # How long new requests are still answered after a stop begins, until nobody sends them here.
    drain_seconds: int = Field(default=5, ge=0, le=300)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.store_seconds >= self.deadline_seconds:
            raise ValueError("store_seconds must be below deadline_seconds")
        keys = [key.get_secret_value() for key in self.keys.values()]
        if len(set(keys)) != len(keys):
            raise ValueError("Two callers have the same key")
        return self


def read_settings(environment: Mapping[str, str]) -> Settings:
    """A name with the prefix that is not a setting is an error, because it can be a typo."""
    values = {
        name.removeprefix(PREFIX).lower(): value
        for name, value in environment.items()
        if name.startswith(PREFIX)
    }
    try:
        return Settings.model_validate(values)
    except ValidationError as error:
        problems = [
            # Below a setting there are only names of callers and their keys.
            f"{PREFIX}{str(problem['loc'][0]).upper()}: {problem['msg']}"
            if problem["loc"]
            else problem["msg"]
            for problem in error.errors(include_url=False, include_input=False)
        ]
        raise SettingsError("; ".join(problems)) from None
