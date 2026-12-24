"""Polymarket public APIs: Gamma (events/markets metadata) and Data API v2 (trades). No auth."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .http import CachedClient

GAMMA = "https://gamma-api.polymarket.com"
DATA = "https://data-api.polymarket.com"

FED_TITLE = re.compile(r"^fed decision in (\w+)\??$", re.IGNORECASE)


def parse_pm_ts(s: str) -> float:
    """Gamma timestamps come as '2026-09-16T00:00:00Z' or '2026-09-16 20:02:43+00'."""
    s = s.strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    elif re.search(r"[+-]\d\d$", s):
        s += ":00"
    return datetime.fromisoformat(s).timestamp()


@dataclass(frozen=True)
class PmTrade:
    ts: float
    price: float
    size: float
    side: str  # taker side: BUY or SELL
    outcome_index: int

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> PmTrade:
        return cls(
            ts=float(d["timestamp"]),
            price=float(d["price"]),
            size=float(d["size"]),
            side=str(d["side"]),
            outcome_index=int(d["outcome_index"]),
        )


class Polymarket:
    def __init__(self, gamma: CachedClient | None = None, data: CachedClient | None = None) -> None:
        self.gamma = gamma or CachedClient(GAMMA, rate=4.0)
        self.data = data or CachedClient(DATA, rate=10.0)

    def iter_events(self, page: int = 100, **params: Any) -> Iterator[dict[str, Any]]:
        offset = 0
        while True:
            rows = self.gamma.get("events", {**params, "limit": page, "offset": offset})
            yield from rows
            if len(rows) < page:
                return
            offset += page

    def event_by_slug(self, slug: str) -> dict[str, Any] | None:
        rows = self.gamma.get("events", {"slug": slug})
        return rows[0] if rows else None

    def iter_trade_pages(self, condition_id: str) -> Iterator[list[dict[str, Any]]]:
        """Raw trade pages for one market, newest first; each fill once, on its taker side."""
        cursor: str | None = None
        while True:
            d = self.data.get("v2/trades", {"condition": condition_id, "limit": 1000, "cursor": cursor})
            yield d.get("data") or []
            pg = d.get("pagination") or {}
            cursor = pg.get("next_cursor")
            if not pg.get("has_more") or not cursor:
                return

    def iter_trades(self, condition_id: str, min_ts: float = 0.0) -> Iterator[PmTrade]:
        """Trades newest first, stopping once older than min_ts."""
        for page in self.iter_trade_pages(condition_id):
            for d in page:
                t = PmTrade.from_api(d)
                if t.ts < min_ts:
                    return
                yield t
