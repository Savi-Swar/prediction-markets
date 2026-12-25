"""q1_pull: the market index keeps only the frame's markets, the held-out guard, and a market
Kalshi answers 404 for is dropped and counted (prereg Q1 addendum 8)."""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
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


@pytest.mark.parametrize(
    "tags",
    [[], ["q1-heldout-pin"], ["q1-heldout-pin", "q1-heldout-pin-2"], ["q2-heldout-pin", "q3-heldout-pin"]],
)
def test_heldout_pull_is_refused_without_the_third_pin_tag(
    monkeypatch: pytest.MonkeyPatch, tags: list[str]
) -> None:
    """Prereg section 2 and addendum (8): the earlier tags' commits cannot run the held-out pull."""
    with pytest.raises(SystemExit, match="q1-heldout-pin-3"):
        run_main(monkeypatch, "heldout", tags)


def test_heldout_pull_passes_the_guard_on_the_third_pin_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(Reached):
        run_main(monkeypatch, "heldout", ["q1-heldout-pin-3"])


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


# ---------------------------------------------------------------- a market the API answers 404 for

MARKET = {
    "ticker": "S-E-M",
    "event_ticker": "S-E",
    "series_ticker": "S",
    "open_time": "2025-10-01T00:00:00Z",
    "close_time": "2025-10-25T14:00:00Z",
    "result": "yes",
    "volume_fp": "5000",
}
CANDLE = {
    "end_period_ts": 1761397200,  # 2025-10-25T13:00:00Z, before the close
    "yes_bid": {"close_dollars": "0.40"},
    "yes_ask": {"close_dollars": "0.44"},
}


def status_error(code: int, path: str) -> httpx.HTTPStatusError:
    req = httpx.Request("GET", f"https://api.example/trade-api/v2/{path}")
    return httpx.HTTPStatusError(f"{code}", request=req, response=httpx.Response(code, request=req))


class Client404:
    def __init__(self, candle_error: httpx.HTTPStatusError | None) -> None:
        self.candle_error = candle_error

    def get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        if self.candle_error:
            raise self.candle_error
        return {"candlesticks": [CANDLE]}


class Kalshi404:
    """Candles answer (or fail) as told; every trades request fails with `trade_error`."""

    def __init__(
        self,
        trade_error: httpx.HTTPStatusError | None,
        candle_error: httpx.HTTPStatusError | None = None,
    ) -> None:
        self.c = Client404(candle_error)
        self.trade_error = trade_error

    def trades_before(self, ticker: str, max_ts: float, limit: int = 5) -> list[Any]:
        if self.trade_error:
            raise self.trade_error
        return []


def test_a_market_whose_trades_answer_404_is_dropped_with_its_reason() -> None:
    k = Kalshi404(status_error(404, "historical/trades?ticker=S-E-M"))
    rec, rows = q1p.one_market(k, dict(MARKET), None, "Sports")
    assert rows == []
    assert rec["drop_reason"] == "api_404:trades"
    assert rec["n_snapshots"] == 0
    assert rec["ticker"] == "S-E-M" and rec["result"] == "yes"


def test_a_market_whose_candles_answer_404_is_dropped_with_its_reason() -> None:
    k = Kalshi404(None, status_error(404, "historical/markets/S-E-M/candlesticks"))
    rec, rows = q1p.one_market(k, dict(MARKET), None, "Sports")
    assert rows == []
    assert rec["drop_reason"] == "api_404:candlesticks"
    assert rec["spread"] is None


@pytest.mark.parametrize("code", [400, 401, 403, 429, 500, 503])
def test_any_other_http_error_still_stops_the_pull(code: int) -> None:
    with pytest.raises(httpx.HTTPStatusError):
        q1p.one_market(Kalshi404(status_error(code, "historical/trades")), dict(MARKET), None, "")
    with pytest.raises(httpx.HTTPStatusError):
        q1p.one_market(
            Kalshi404(None, status_error(code, "historical/markets/S-E-M/candlesticks")),
            dict(MARKET),
            None,
            "",
        )


@pytest.mark.parametrize("exc", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
def test_an_error_with_no_http_response_still_stops_the_pull(exc: httpx.HTTPError) -> None:
    """Only an answered 404 drops a market: a connection failure or a timeout is not one."""

    class Broken(Kalshi404):
        def trades_before(self, ticker: str, max_ts: float, limit: int = 5) -> list[Any]:
            raise exc

    with pytest.raises(type(exc)):
        q1p.one_market(Broken(None), dict(MARKET), None, "")

    class BrokenCandles:
        def get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
            raise exc

    k = Kalshi404(None)
    k.c = BrokenCandles()  # type: ignore[assignment]
    with pytest.raises(type(exc)):
        q1p.one_market(k, dict(MARKET), None, "")


def test_a_market_with_no_trades_and_no_404_is_not_marked_dropped() -> None:
    rec, rows = q1p.one_market(Kalshi404(None), dict(MARKET), None, "")
    assert rec["drop_reason"] == "" and rows == [] and rec["n_snapshots"] == 0
