from prediction_markets import calendar
from prediction_markets.kalshi import parse_ts


def test_calendar_loads_and_drops_cancelled_and_notation_vote():
    rel = calendar.load_releases()
    kinds = {r.kind for r in rel}
    assert kinds == {"CPI", "EMPSIT", "FOMC"}
    assert all(r.ts > 0 for r in rel)
    assert not any(r.period == "2025-08-22" for r in rel)  # notation vote, no rate decision
    assert not any(r.kind == "CPI" and r.period == "2025-10" for r in rel)  # cancelled


def test_next_meeting_and_kalshi_ticker():
    rel = calendar.load_releases()
    meetings = calendar.fomc_decisions(rel)
    cpi_aug = next(r for r in rel if r.kind == "CPI" and r.period == "2025-08")
    m = calendar.next_meeting(cpi_aug, meetings)
    assert m is not None and m.ts == parse_ts("2025-09-17T18:00:00Z")
    assert calendar.kalshi_fed_event(m) == "KXFEDDECISION-25SEP"
    # an FOMC release maps to the following meeting, not itself
    sep = next(r for r in meetings if r.ts == m.ts)
    assert calendar.kalshi_fed_event(calendar.next_meeting(sep, meetings)) == "KXFEDDECISION-25OCT"
