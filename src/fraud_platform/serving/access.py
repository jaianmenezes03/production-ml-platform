"""Who is calling, and how many requests each caller can still make."""

import hashlib
import hmac
from collections.abc import Mapping
from dataclasses import dataclass


class ApiKeys:
    """Only digests are kept. They have one size, so comparing says nothing about a key."""

    def __init__(self, keys: Mapping[str, str]) -> None:
        self._digests = {caller: _digest(key) for caller, key in keys.items()}

    def caller_of(self, key: str) -> str | None:
        given = _digest(key)
        found = None
        # Every key is compared, so the time does not say which one was close.
        for caller, digest in self._digests.items():
            if hmac.compare_digest(given, digest):
                found = caller
        return found


@dataclass
class _Bucket:
    left: float
    updated: float


class CallerLimit:
    """A burst of requests, refilled at a steady rate. For a single thread."""

    def __init__(self, requests_per_second: float, burst: int) -> None:
        self._rate = requests_per_second
        self._burst = burst
        self._buckets: dict[str, _Bucket] = {}

    def wait_of(self, caller: str, now: float) -> float:
        """Zero when the request is accepted, or the seconds until the next one would be."""
        bucket = self._buckets.setdefault(caller, _Bucket(self._burst, now))
        bucket.left = min(self._burst, bucket.left + (now - bucket.updated) * self._rate)
        bucket.updated = now
        if bucket.left < 1:
            return (1 - bucket.left) / self._rate
        bucket.left -= 1
        return 0.0


def _digest(key: str) -> bytes:
    return hashlib.sha256(key.encode()).digest()
