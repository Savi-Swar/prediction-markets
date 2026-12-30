"""Rate-limited, disk-cached JSON GET client for the public market-data APIs.

Every response is cached on disk (gzip JSON) keyed by the full URL, so a re-run of
any script replays the same bytes instead of re-downloading them. The client also
counts the bytes it actually pulled over the network, because large downloads
(over ~1 GB) need a human OK before they start.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import random
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx

DEFAULT_CACHE = Path(os.environ.get("PM_CACHE_DIR", "data/cache"))
USER_AGENT = "prediction-markets-research/0.1 (academic, read-only)"
MAX_RETRIES = 20


class DownloadCapExceeded(RuntimeError):
    """Raised before a network fetch once the client has downloaded its byte cap."""


@dataclass
class Stats:
    requests: int = 0
    cache_hits: int = 0
    network_bytes: int = 0
    retries: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, *, hit: bool, nbytes: int = 0, retries: int = 0) -> None:
        with self.lock:
            self.requests += 1
            self.cache_hits += int(hit)
            self.network_bytes += nbytes
            self.retries += retries


class RateLimiter:
    """Token bucket shared across threads, with multiplicative slow-down on throttling.

    Starts at `rate` requests per second. `throttled()` (a 429) cuts the rate by 30%, down to
    `floor`; every `recover_every` successful requests raise it by 5%, back up to `rate`.
    """

    def __init__(self, rate: float, burst: int = 1, floor: float = 0.25, recover_every: int = 100) -> None:
        self.max_rate = rate
        self.rate = rate
        self.floor = min(floor, rate)
        self.recover_every = recover_every
        self.capacity = float(burst)
        self.tokens = float(burst)
        self.last = time.monotonic()
        self.ok_since_change = 0
        self.lock = threading.Lock()

    def acquire(self) -> None:
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
                self.last = now
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return
                wait = (1.0 - self.tokens) / self.rate
            time.sleep(wait)

    def throttled(self) -> None:
        with self.lock:
            self.rate = max(self.floor, self.rate * 0.7)
            self.tokens = 0.0
            self.ok_since_change = 0

    def succeeded(self) -> None:
        with self.lock:
            self.ok_since_change += 1
            if self.ok_since_change >= self.recover_every and self.rate < self.max_rate:
                self.rate = min(self.max_rate, self.rate * 1.05)
                self.ok_since_change = 0


def cache_key(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()


def build_url(base: str, path: str, params: dict[str, Any] | None = None) -> str:
    # Escape each path segment: Kalshi tickers can hold "%", ",", "&", "(" and ">".
    url = base.rstrip("/") + "/" + quote(path.lstrip("/"), safe="/")
    if params:
        clean = {k: v for k, v in sorted(params.items()) if v is not None and v != ""}
        if clean:
            url += "?" + urlencode(clean)
    return url


class CachedClient:
    def __init__(
        self,
        base: str,
        *,
        rate: float = 8.0,
        cache_dir: Path = DEFAULT_CACHE,
        offline: bool = False,
        timeout: float = 30.0,
        max_network_bytes: float | None = None,
        stats: Stats | None = None,
    ) -> None:
        self.base = base
        # Checked before every network fetch, in whichever thread makes it, so a stalled
        # caller cannot let other workers run past it (overshoot <= one page per worker).
        self.max_network_bytes = max_network_bytes
        self.cache_dir = cache_dir
        self.offline = offline
        self.limiter = RateLimiter(rate)
        # Clients given the same Stats share one download total, and so one cap.
        self.stats = stats or Stats()
        self._client = httpx.Client(
            timeout=timeout,
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"},
            http2=False,
        )

    def _path(self, url: str) -> Path:
        k = cache_key(url)
        return self.cache_dir / k[:2] / f"{k}.json.gz"

    def get(self, path: str, params: dict[str, Any] | None = None, *, use_cache: bool = True) -> Any:
        url = build_url(self.base, path, params)
        p = self._path(url)
        if use_cache and p.exists():
            with gzip.open(p, "rt") as f:
                payload = json.load(f)
            self.stats.add(hit=True)
            return payload["body"]
        if self.offline:
            raise FileNotFoundError(f"offline and not cached: {url}")
        if self.max_network_bytes is not None:
            with self.stats.lock:
                done = self.stats.network_bytes
            if done >= self.max_network_bytes:
                raise DownloadCapExceeded(
                    f"downloaded {done / 1e6:.1f} MB, cap {self.max_network_bytes / 1e6:.0f} MB: stop and ask"
                )
        body, nbytes, retries = self._fetch(url)
        p.parent.mkdir(parents=True, exist_ok=True)
        # One temp file per write: two threads fetching the same uncached URL must not share it.
        tmp = p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        with gzip.open(tmp, "wt") as f:
            json.dump({"url": url, "fetched_at": time.time(), "body": body}, f)
        tmp.replace(p)
        self.stats.add(hit=False, nbytes=nbytes, retries=retries)
        return body

    def _fetch(self, url: str) -> tuple[Any, int, int]:
        retries = 0
        backoff = 2.0
        while True:
            self.limiter.acquire()
            try:
                r = self._client.get(url)
            except httpx.HTTPError:
                if retries >= MAX_RETRIES:
                    raise
                retries += 1
                time.sleep(backoff + random.random())
                backoff = min(backoff * 2, 120)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                if r.status_code == 429:
                    self.limiter.throttled()
                if retries >= MAX_RETRIES:
                    r.raise_for_status()
                retries += 1
                ra = r.headers.get("Retry-After")
                wait = max(float(ra) if ra and ra.replace(".", "", 1).isdigit() else 0.0, backoff)
                time.sleep(wait + random.random())
                backoff = min(backoff * 2, 120)
                continue
            r.raise_for_status()
            self.limiter.succeeded()
            # Bytes actually pulled off the network (compressed), not the decoded body size.
            nbytes = int(r.num_bytes_downloaded)
            return r.json(), nbytes, retries
