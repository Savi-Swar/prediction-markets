from __future__ import annotations

import gzip
import json
from pathlib import Path

import httpx
import pytest

from prediction_markets.http import CachedClient, RateLimiter, build_url


def test_build_url_sorts_and_drops_empty() -> None:
    assert (
        build_url("https://x/api/", "/a", {"b": 2, "a": 1, "c": None, "d": ""}) == "https://x/api/a?a=1&b=2"
    )


def test_rate_limiter_slows_on_throttle_and_recovers() -> None:
    rl = RateLimiter(4.0, floor=1.0, recover_every=2)
    rl.throttled()
    assert rl.rate == pytest.approx(2.8)
    for _ in range(10):
        rl.throttled()
    assert rl.rate == 1.0  # floor
    for _ in range(200):
        rl.succeeded()
    assert rl.rate == 4.0  # back to the cap, never above


def test_cache_replays_and_counts_compressed_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    body = {"x": "y" * 5000}
    raw = gzip.compress(json.dumps(body).encode())

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, stream=httpx.ByteStream(raw), headers={"Content-Encoding": "gzip"})

    monkeypatch.setattr("prediction_markets.http.time.sleep", lambda s: None)
    c = CachedClient("https://api.test", rate=1000, cache_dir=tmp_path)
    c._client = httpx.Client(transport=httpx.MockTransport(handler))
    assert c.get("p", {"q": 1}) == body
    assert c.stats.retries == 1
    assert 0 < c.stats.network_bytes <= len(raw) + 64  # compressed size, not the 5 kB body
    assert c.limiter.rate < 1000  # the 429 slowed the limiter
    assert c.get("p", {"q": 1}) == body  # replayed from disk
    assert len(calls) == 2
    assert c.stats.cache_hits == 1
