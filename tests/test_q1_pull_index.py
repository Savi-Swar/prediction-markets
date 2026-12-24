"""q1_pull.market_index keeps only the frame's markets (the listing holds millions of others)."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("q1_pull", ROOT / "scripts/q1_pull.py")
assert spec and spec.loader
q1p = importlib.util.module_from_spec(spec)
sys.modules["q1_pull"] = q1p
spec.loader.exec_module(q1p)


class FakeKalshi:
    def __init__(self) -> None:
        self.asked: list[str] = []

    def iter_markets(self, *, historical: bool, series_ticker: str) -> Iterator[dict[str, Any]]:
        assert historical
        self.asked.append(series_ticker)
        for i in range(5):
            yield {"ticker": f"{series_ticker}-M{i}", "event_ticker": f"{series_ticker}-E", "result": "yes"}


def test_index_holds_only_the_wanted_tickers_with_their_series() -> None:
    k = FakeKalshi()
    idx = q1p.market_index(k, {"B", "A"}, {"A-M1", "B-M4", "C-M0", "A-M9"})
    assert k.asked == ["A", "B"]  # each frame series once, in sorted order
    assert sorted(idx) == ["A-M1", "B-M4"]  # other markets of those series are not kept
    assert idx["A-M1"] == {"ticker": "A-M1", "event_ticker": "A-E", "result": "yes", "series_ticker": "A"}
    assert idx["B-M4"]["series_ticker"] == "B"
