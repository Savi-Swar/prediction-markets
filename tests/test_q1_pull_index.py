"""q1_pull.market_index keeps only the frame's markets (the listing holds millions of others)."""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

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


# ---------------------------------------------------------------- the held-out guard and main()


class Reached(Exception):
    """Raised by a stand-in to show how far main() got."""


def run_main(monkeypatch: pytest.MonkeyPatch, window: str, tags: list[str]) -> None:
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sys, "argv", ["q1_pull.py", "--window", window])
    monkeypatch.setattr(q1p, "head_tags", lambda: tags)

    def no_client(*a: Any, **kw: Any) -> None:
        raise Reached("client")

    monkeypatch.setattr(q1p, "CachedClient", no_client)
    q1p.main()


@pytest.mark.parametrize("tags", [[], ["q1-heldout-pin"], ["q2-heldout-pin", "q3-heldout-pin"]])
def test_heldout_pull_is_refused_without_the_second_pin_tag(
    monkeypatch: pytest.MonkeyPatch, tags: list[str]
) -> None:
    """Prereg section 2 and addendum (6): the first tag's commit cannot run the held-out pull."""
    with pytest.raises(SystemExit, match="q1-heldout-pin-2"):
        run_main(monkeypatch, "heldout", tags)


def test_heldout_pull_passes_the_guard_on_the_second_pin_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(Reached):
        run_main(monkeypatch, "heldout", ["q1-heldout-pin", "q1-heldout-pin-2"])


def test_paper_and_dev_pulls_need_no_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    for window in ("paper", "dev"):
        with pytest.raises(Reached):
            run_main(monkeypatch, window, [])


def test_main_indexes_exactly_the_frames_tickers(monkeypatch: pytest.MonkeyPatch) -> None:
    """main() must hand market_index the frame's own tickers: an empty set would drop them all."""
    frame = json.loads((ROOT / "results/q1/frame_dev.json").read_text())
    seen: dict[str, Any] = {}

    class StubKalshi:
        def __init__(self, client: Any) -> None:
            pass

        def series_list(self) -> list[dict[str, Any]]:
            return []

        def fee_changes(self) -> list[dict[str, Any]]:
            return []

    def capture(k: Any, series: set[str], wanted: set[str]) -> dict[str, Any]:
        seen.update(series=series, wanted=wanted)
        raise Reached("index")

    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sys, "argv", ["q1_pull.py", "--window", "dev"])
    monkeypatch.setattr(q1p, "CachedClient", lambda *a, **kw: None)
    monkeypatch.setattr(q1p, "Kalshi", StubKalshi)
    monkeypatch.setattr(q1p, "market_index", capture)
    with pytest.raises(Reached):
        q1p.main()
    assert seen["wanted"] == {t for e in frame["events"] for t in e["tickers"]}
    assert len(seen["wanted"]) == 6002
    assert seen["series"] == {e["series_ticker"] for e in frame["events"]}
