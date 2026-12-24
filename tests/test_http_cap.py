"""The download cap is enforced inside the client, on every fetch, in every thread."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from prediction_markets.http import CachedClient, DownloadCapExceeded


def client(tmp_path: Path, cap: float | None, page: int) -> CachedClient:
    c = CachedClient("https://example.invalid", cache_dir=tmp_path, max_network_bytes=cap)

    def fake_fetch(url: str) -> tuple[Any, int, int]:
        return {"url": url}, page, 0

    c._fetch = fake_fetch  # type: ignore[method-assign]
    return c


def test_stops_before_the_fetch_that_would_start_past_the_cap(tmp_path: Path) -> None:
    c = client(tmp_path, cap=1000, page=600)
    c.get("a")
    c.get("b")  # 600 < 1000 when it starts
    with pytest.raises(DownloadCapExceeded):
        c.get("c")  # 1200 >= 1000
    assert c.stats.network_bytes == 1200


def test_cached_pages_are_free_after_the_cap(tmp_path: Path) -> None:
    c = client(tmp_path, cap=1000, page=600)
    c.get("a")
    c.get("b")
    assert c.get("a") == {"url": "https://example.invalid/a"}


def test_no_cap_by_default(tmp_path: Path) -> None:
    c = client(tmp_path, cap=None, page=10**9)
    for u in "abc":
        c.get(u)
    assert c.stats.network_bytes == 3 * 10**9


def test_threads_cannot_run_past_the_cap(tmp_path: Path) -> None:
    """Every worker checks before every fetch, so overshoot is at most one page per worker."""
    workers, page, cap = 8, 100, 1000
    c = client(tmp_path, cap=cap, page=page)
    stopped = threading.Event()

    def work(i: int) -> None:
        try:
            c.get(f"p{i}")
        except DownloadCapExceeded:
            stopped.set()

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(work, range(500)))
    assert stopped.is_set()
    assert c.stats.network_bytes <= cap + workers * page


def test_same_url_from_many_threads_does_not_collide(tmp_path: Path) -> None:
    """Uncached fetches of one URL at once (the cutoff call) must each write their own temp file."""
    c = CachedClient("https://example.invalid", cache_dir=tmp_path)
    gate = threading.Barrier(8)

    def slow_fetch(url: str) -> tuple[Any, int, int]:
        gate.wait(timeout=5)  # all eight are past the cache check before any writes
        return {"url": url}, 10, 0

    c._fetch = slow_fetch  # type: ignore[method-assign]
    with ThreadPoolExecutor(8) as ex:
        out = list(ex.map(lambda _: c.get("cutoff", use_cache=False), range(8)))
    assert out == [{"url": "https://example.invalid/cutoff"}] * 8
    assert not list(tmp_path.rglob("*.tmp"))
