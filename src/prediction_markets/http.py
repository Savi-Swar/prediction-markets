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
from urllib.parse import urlencode

import httpx

DEFAULT_CACHE = Path(os.environ.get("PM_CACHE_DIR", "data/cache"))
USER_AGENT = "prediction-markets-research/0.1 (academic, read-only)"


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
    """Token bucket shared across threads: at most `rate` requests per second."""

    def __init__(self, rate: float, burst: int = 1) -> None:
        self.rate = rate
        self.capacity = float(burst)
        self.tokens = float(burst)
        self.last = time.monotonic()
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


def cache_key(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()


def build_url(base: str, path: str, params: dict[str, Any] | None = None) -> str:
    url = base.rstrip("/") + "/" + path.lstrip("/")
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
    ) -> None:
        self.base = base
        self.cache_dir = cache_dir
        self.offline = offline
        self.limiter = RateLimiter(rate, burst=max(1, int(rate)))
        self.stats = Stats()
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
        body, nbytes, retries = self._fetch(url)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        with gzip.open(tmp, "wt") as f:
            json.dump({"url": url, "fetched_at": time.time(), "body": body}, f)
        tmp.replace(p)
        self.stats.add(hit=False, nbytes=nbytes, retries=retries)
        return body

    def _fetch(self, url: str) -> tuple[Any, int, int]:
        retries = 0
        backoff = 1.0
        while True:
            self.limiter.acquire()
            try:
                r = self._client.get(url)
            except httpx.HTTPError:
                if retries >= 8:
                    raise
                retries += 1
                time.sleep(backoff + random.random())
                backoff = min(backoff * 2, 60)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                if retries >= 8:
                    r.raise_for_status()
                retries += 1
                ra = r.headers.get("Retry-After")
                time.sleep(float(ra) if ra else backoff + random.random())
                backoff = min(backoff * 2, 60)
                continue
            r.raise_for_status()
            # Bytes actually pulled off the network (compressed), not the decoded body size.
            nbytes = int(r.num_bytes_downloaded)
            return r.json(), nbytes, retries
