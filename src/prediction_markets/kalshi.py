"""Kalshi public market-data API (no account or key needed for these endpoints).

Live and historical tiers: trades before `GET /historical/cutoff` -> trades_created_ts
are only served by `/historical/trades`; markets settled before market_settled_ts only by
`/historical/markets`. `Kalshi.trades_endpoint(ts)` picks the right one.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .http import CachedClient

BASE = "https://api.elections.kalshi.com/trade-api/v2"


def parse_ts(s: str) -> float:
    """ISO-8601 'Z' timestamp -> unix seconds (float, microsecond precision kept)."""
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True)
class Trade:
    ticker: str
    ts: float
    yes_price: float
    no_price: float
    count: float
    taker_side: str  # "yes" or "no": the outcome the taker bought
    is_block: bool
    trade_id: str

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> Trade:
        side = d.get("taker_outcome_side") or d["taker_side"]
        return cls(
            ticker=d["ticker"],
            ts=parse_ts(d["created_time"]),
            yes_price=float(d["yes_price_dollars"]),
            no_price=float(d["no_price_dollars"]),
            count=float(d["count_fp"]),
            taker_side=side,
            is_block=bool(d.get("is_block_trade", False)),
            trade_id=d["trade_id"],
        )


def path_ticker(ticker: str) -> str:
    """A ticker ready to sit in a URL path (the client then percent-encodes the path).

    Kalshi unescapes path parameters twice, so a literal "%" in a ticker (GPT%-23DEC31) must
    reach the wire as "%2525": "%25" alone is rejected with "invalid URL escape".
    """
    return ticker.replace("%", "%25")


class Kalshi:
    def __init__(self, client: CachedClient | None = None, *, rate: float = 8.0) -> None:
        self.c = client or CachedClient(BASE, rate=rate)
        self._cutoff: dict[str, float] | None = None
        self._cutoff_lock = threading.Lock()

    def cutoff(self) -> dict[str, float]:
        with self._cutoff_lock:  # fetched once, even when worker threads ask at the same time
            if self._cutoff is None:
                body = self.c.get("historical/cutoff", use_cache=False)
                self._cutoff = {k: parse_ts(v) for k, v in body.items()}
            return self._cutoff

    def trades_endpoint(self, max_ts: float) -> str:
        return "historical/trades" if max_ts <= self.cutoff()["trades_created_ts"] else "markets/trades"

    def series(self, ticker: str) -> dict[str, Any]:
        return dict(self.c.get(f"series/{ticker}")["series"])

    def series_list(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        cursor = None
        while True:
            body = self.c.get("series", {"limit": 1000, "cursor": cursor})
            out.extend(body.get("series") or [])
            cursor = body.get("cursor")
            if not cursor:
                return out

    def fee_changes(self) -> list[dict[str, Any]]:
        body = self.c.get("series/fee_changes", {"show_historical": "true"})
        return list(body.get("series_fee_change_arr") or [])

    def iter_markets(self, *, historical: bool, **params: Any) -> Iterator[dict[str, Any]]:
        path = "historical/markets" if historical else "markets"
        cursor = None
        while True:
            body = self.c.get(path, {"limit": 1000, "cursor": cursor, **params})
            yield from body.get("markets") or []
            cursor = body.get("cursor")
            if not cursor:
                return

    def iter_events(self, **params: Any) -> Iterator[dict[str, Any]]:
        cursor = None
        while True:
            body = self.c.get("events", {"limit": 200, "cursor": cursor, **params})
            yield from body.get("events") or []
            cursor = body.get("cursor")
            if not cursor:
                return

    def trades_before(self, ticker: str, max_ts: float, limit: int = 5) -> list[Trade]:
        """Most recent trades with created_time <= max_ts (newest first)."""
        body = self.c.get(
            self.trades_endpoint(max_ts),
            {"ticker": ticker, "max_ts": int(max_ts), "limit": limit},
        )
        return [Trade.from_api(t) for t in body.get("trades") or []]

    def iter_trades(
        self, ticker: str, *, min_ts: float | None = None, max_ts: float | None = None
    ) -> Iterator[Trade]:
        """All trades of one market in [min_ts, max_ts], newest first, across both tiers."""
        cut = self.cutoff()["trades_created_ts"]
        tiers = []
        if max_ts is None or max_ts > cut:
            tiers.append("markets/trades")
        if min_ts is None or min_ts <= cut:
            tiers.append("historical/trades")
        for path in tiers:
            cursor = None
            while True:
                params = {
                    "ticker": ticker,
                    "limit": 1000,
                    "cursor": cursor,
                    "min_ts": int(min_ts) if min_ts is not None else None,
                    "max_ts": int(max_ts) + 1 if max_ts is not None else None,
                }
                body = self.c.get(path, params)
                for t in body.get("trades") or []:
                    yield Trade.from_api(t)
                cursor = body.get("cursor")
                if not cursor:
                    break


def candle_close(side: dict[str, Any] | None) -> float | None:
    """A candlestick side's close in dollars, or None if absent.

    The live tier spells it `close_dollars`; the historical tier (`/historical/markets/...
    /candlesticks`) spells it `close`. Both are dollar strings such as "0.0200".
    """
    if not side:
        return None
    v = side.get("close_dollars")
    if v is None:
        v = side.get("close")
    return None if v is None or v == "" else float(v)
