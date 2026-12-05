"""Per-host pacing. Shared by all sources inside one process."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

# host: (requests, seconds). Values are deliberately conservative.
RATES = {
    "eutils.ncbi.nlm.nih.gov": (3, 1.0),
    "www.ebi.ac.uk": (5, 1.0),
    "export.arxiv.org": (1, 3.0),
    "api.openalex.org": (10, 1.0),
    "api.crossref.org": (5, 1.0),
    "api.semanticscholar.org": (1, 1.0),
    "api.biorxiv.org": (2, 1.0),
    "api.unpaywall.org": (5, 1.0),
    "icite.od.nih.gov": (5, 1.0),
    "clinicaltrials.gov": (5, 1.0),
}


@dataclass
class _Bucket:
    rate: float
    capacity: float
    tokens: float
    updated: float


class RateLimiter:
    def __init__(self) -> None:
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def configure(self, host: str, rate: float, capacity: float | None = None) -> None:
        with self._lock:
            self._buckets[host] = _Bucket(rate, capacity or max(1.0, rate),
                                          capacity or max(1.0, rate), time.monotonic())

    def wait(self, host: str, *, key: str | None = None) -> float:
        """Block until a token is available; return the time slept."""
        bucket_key = key or host
        with self._lock:
            if bucket_key not in self._buckets:
                rate, per = RATES.get(host, (5, 1.0))
                capacity = max(1.0, rate * per)
                self._buckets[bucket_key] = _Bucket(rate / per, capacity, capacity, time.monotonic())
            bucket = self._buckets[bucket_key]
            now = time.monotonic()
            elapsed = now - bucket.updated
            bucket.tokens = min(bucket.capacity, bucket.tokens + elapsed * bucket.rate)
            bucket.updated = now
            if bucket.tokens >= 1.0:
                bucket.tokens -= 1.0
                return 0.0
            needed = (1.0 - bucket.tokens) / bucket.rate
            # Reserve the token now; the caller sleeps outside the lock.
            bucket.tokens -= 1.0
            bucket.updated = now + needed
        time.sleep(max(0.0, needed))
        return needed


LIMITER = RateLimiter()
