"""Release calendar (BLS CPI and Employment Situation, FOMC statements) and FOMC mapping."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .kalshi import parse_ts

CALENDAR = Path(__file__).resolve().parents[2] / "data_static" / "release_calendar.csv"
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


@dataclass(frozen=True)
class Release:
    kind: str  # CPI, EMPSIT, FOMC
    period: str
    ts: float  # unix seconds, UTC

    @property
    def label(self) -> str:
        return f"{self.kind}:{self.period}"


def load_releases(path: Path = CALENDAR) -> list[Release]:
    """Releases that happened, excluding cancelled rows and non-policy FOMC notation votes."""
    df = pd.read_csv(path, dtype=str)
    df = df[df.release_datetime_utc.notna() & (df.release_datetime_utc != "")]
    df = df[~df.note.fillna("").str.contains("NOT a policy-rate statement")]
    out = [
        Release(str(kind), str(period), parse_ts(str(ts)))
        for kind, period, ts in zip(
            df.release_type, df.reference_period, df.release_datetime_utc, strict=True
        )
    ]
    return sorted(out, key=lambda r: r.ts)


def fomc_decisions(releases: list[Release]) -> list[Release]:
    return [r for r in releases if r.kind == "FOMC"]


def next_meeting(release: Release, meetings: list[Release]) -> Release | None:
    """First FOMC statement strictly after the release (for an FOMC release, the next one)."""
    later = [m for m in meetings if m.ts > release.ts]
    return later[0] if later else None


def kalshi_fed_event(meeting: Release) -> str:
    """Kalshi KXFEDDECISION event ticker for a meeting, e.g. 2025-09-17 -> KXFEDDECISION-25SEP."""
    t = pd.Timestamp(meeting.ts, unit="s", tz="UTC")
    return f"KXFEDDECISION-{t.year % 100:02d}{MONTHS[t.month - 1]}"
