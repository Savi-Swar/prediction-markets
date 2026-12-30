"""The order-book recorder: which markets it may ask for, what it stores, and that the file
it writes cannot be read without the private key."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import httpx
import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from prediction_markets import recorder
from prediction_markets.kalshi import iso, parse_ts

ROOT = Path(__file__).resolve().parents[1]
CFG = recorder.load_config(ROOT / recorder.CONFIG_PATH)
FLOOR = parse_ts("2027-02-01T00:00:00Z")
DAY = 86400.0
JAN5, FEB10 = parse_ts("2027-01-05T00:00:00Z"), parse_ts("2027-02-10T00:00:00Z")


def script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def keys() -> tuple[bytes, bytes]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    pub = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return priv, pub


def market(ticker: str, close: float, status: str = "active", **kw: Any) -> dict[str, Any]:
    return {
        "ticker": ticker,
        "event_ticker": ticker.rsplit("-", 1)[0],
        "close_time": iso(close),
        "status": status,
        "yes_bid_dollars": "0.4200",
        "result": "",
        **kw,
    }


class Api:
    """A fake Kalshi: serves a list of markets by close time and a book for any ticker."""

    def __init__(self, markets: list[dict[str, Any]], page: int = 1000) -> None:
        self.markets, self.page = markets, page
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail_books = False
        self.fail_listing = False
        self.ignore_filter = False

    def __call__(self, path: str, params: Any) -> Any:
        multi: dict[str, Any] = {}
        for k, v in params:
            multi.setdefault(k, []).append(v)
        self.calls.append((path, multi))
        if path == "/markets":
            if self.fail_listing:
                return None
            lo, hi = multi["min_close_ts"][0], multi["max_close_ts"][0]
            rows = sorted(self.markets, key=lambda m: m["close_time"], reverse=True)
            if not self.ignore_filter:
                rows = [m for m in rows if lo <= parse_ts(m["close_time"]) <= hi]
            start = int(multi.get("cursor", ["0"])[0])
            nxt = start + self.page
            return {"markets": rows[start:nxt], "cursor": str(nxt) if nxt < len(rows) else ""}
        assert path == "/markets/orderbooks"
        if self.fail_books:
            return None
        return {
            "orderbooks": [
                {"ticker": t, "orderbook_fp": {"yes_dollars": [["0.0700", "13.00"]], "no_dollars": []}}
                for t in multi["tickers"]
            ]
        }

    def listings(self) -> list[dict[str, Any]]:
        return [p for path, p in self.calls if path == "/markets"]

    def asked(self) -> list[str]:
        return [t for path, p in self.calls if path == "/markets/orderbooks" for t in p["tickers"]]


def pick(api: Any, now: float, cfg: recorder.Config) -> list[dict[str, Any]] | None:
    found = recorder.discover(api, now, cfg)
    return None if found is None else found.markets


def sampled(n: int, fraction: float = CFG.sample_fraction, inside: bool = True) -> list[str]:
    out, i = [], 0
    while len(out) < n:
        ev = f"KXEV-{i}"
        if recorder.in_sample(ev, fraction) == inside:
            out.append(ev)
        i += 1
    return out


# ---------------------------------------------------------------- the committed setup


def test_the_committed_config_is_the_shake_down_setup() -> None:
    assert recorder.FLOOR_CLOSE_UTC == "2027-02-01T00:00:00Z"
    assert CFG.sample_fraction == 0.1 and CFG.cadence_s == 1800 and CFG.batch == 40
    assert CFG.max_markets == 200  # raised only once the traffic is cleared with the owner
    assert (CFG.lead_min_s, CFG.lead_max_s) == (12 * 3600, 11 * 86400)
    # stored: one release a week, so a 31-day month holds at most 31/7 weekly caps
    assert CFG.week_store_cap_bytes == 330_000_000
    assert CFG.week_store_cap_bytes * 31 / 7 < 1_500_000_000 < 2_000_000_000
    assert CFG.week_asset_cap == 900 < 1000  # GitHub's limit of files per release
    # traffic: six jobs a day, each stopped at its cap
    assert CFG.job_net_cap_bytes == 16_000_000 and 6 * 31 * CFG.job_net_cap_bytes < 3_000_000_000


def test_the_window_named_by_the_floor_is_the_forward_runs_window() -> None:
    q1f = json.loads((ROOT / "prereg/q1f-claims.json").read_text())
    text = json.dumps(q1f)
    assert "2027-02-01T00:00:00Z" in text  # the forward window ends where the recorder may begin


def test_the_committed_key_is_a_public_rsa_key_and_no_private_key_is_tracked() -> None:
    pem = (ROOT / recorder.PUBLIC_KEY_PATH).read_bytes()
    key = serialization.load_pem_public_key(pem)
    assert isinstance(key, rsa.RSAPublicKey) and key.key_size >= 3072
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    for f in tracked:
        p = ROOT / f
        if (
            p.is_file()
            and p.stat().st_size < 200_000
            and not f.startswith(("tests/", "scripts/recorder_keygen"))
        ):
            assert b"PRIVATE KEY-----" not in p.read_bytes(), f


def test_the_workflow_runs_on_a_schedule_with_only_the_repo_token() -> None:
    wf = (ROOT / ".github/workflows/record-books.yml").read_text()
    assert 'cron: "7 */4 * * *"' in wf and "workflow_dispatch" in wf
    assert "contents: write" in wf and "secrets." not in wf
    assert "scripts/record_books.py" in wf and "--upload" in wf
    minutes = 280  # 40 minutes past the next start, so a late start leaves no gap
    assert f"'{minutes}'" in wf and minutes * 60 >= 4 * 3600 + 40 * 60
    # a pull request that changes the recorder runs it for one minute and uploads nothing
    assert "github.event_name == 'pull_request' && '1'" in wf
    assert "UPLOAD: ${{ github.event_name != 'pull_request' && '--upload' || '' }}" in wf
    assert '--minutes "$MINUTES" $UPLOAD --run-tag' in wf
    assert "timeout-minutes: 300" in wf and minutes < 300
    # files per week: an hourly file for each clock hour a job touches, plus its status file
    per_job = -(-(minutes + 60) // 60) + 1
    assert per_job * 6 * 7 < CFG.week_asset_cap


# ---------------------------------------------------------------- the sample


def test_event_hash_is_fixed_by_the_ticker_and_spreads_evenly() -> None:
    assert recorder.event_hash("KXNBAGAME-27FEB03BOSLAL") == recorder.event_hash("KXNBAGAME-27FEB03BOSLAL")
    hs = [recorder.event_hash(f"E-{i}") for i in range(20000)]
    assert all(0 <= h < 1 for h in hs)
    assert 0.09 < sum(h < 0.1 for h in hs) / len(hs) < 0.11
    assert recorder.in_sample("E", 1.0) and not recorder.in_sample("E", 0.0)


# ---------------------------------------------------------------- which markets


def test_no_listing_request_reaches_below_the_floor() -> None:
    api = Api([market(f"{ev}-A", FLOOR + 5 * DAY) for ev in sampled(5)])
    for now in (JAN5, FLOOR - 11 * DAY - 1, FLOOR - 5 * DAY, FLOOR - 3600, FEB10):
        pick(api, now, CFG)
    assert api.listings() and all(p["min_close_ts"][0] >= FLOOR for p in api.listings())
    assert all(p["mve_filter"] == ["exclude"] and "status" not in p for p in api.listings())


def test_before_the_window_opens_only_the_shake_down_listing_is_asked() -> None:
    api = Api([market(f"{ev}-A", FLOOR + 5 * DAY) for ev in sampled(3)])
    sel = pick(api, JAN5, CFG)
    assert len(api.listings()) == 1
    assert api.listings()[0]["max_close_ts"] == [int(FLOOR + CFG.shakedown_span_s)]
    assert sel is not None and {m["set"] for m in sel} == {"shakedown"} and len(sel) == 3


def test_a_listing_asked_from_below_the_floor_is_refused() -> None:
    api = Api([])
    with pytest.raises(recorder.FloorViolation):
        recorder.list_markets(api, FLOOR - 1, FLOOR + DAY)
    assert api.calls == []


def test_a_row_below_the_floor_stops_discovery() -> None:
    api = Api([market("KXA-1", FLOOR + DAY), market("KXB-1", FLOOR - 60)])
    api.ignore_filter = True
    with pytest.raises(recorder.FloorViolation):
        pick(api, JAN5, CFG)


def test_the_window_set_is_sampled_active_markets_in_the_lead_range_lowest_hash_first() -> None:
    now = FEB10
    ins, outs = sampled(6), sampled(3, inside=False)
    ms = [market(f"{ev}-A", now + 2 * DAY) for ev in ins + outs]
    ms += [market(f"{ins[0]}-B", now + 2 * DAY, status="inactive")]
    ms += [market(f"{ins[1]}-C", now + 3600)]  # closes inside the last 12 hours
    ms += [market(f"{ins[2]}-D", now + 12 * DAY)]  # more than 11 days out
    ms += [market(f"{ins[3]}-E", now + 2 * DAY, mve_collection_ticker="KXMVE")]
    cfg = replace(CFG, shakedown_markets=0)
    sel = pick(Api(ms), now, cfg)
    assert sel is not None
    assert [m["ticker"] for m in sel] == [f"{ev}-A" for ev in sorted(ins, key=recorder.event_hash)]
    assert {m["set"] for m in sel} == {"window"}
    assert set(sel[0]) == {"ticker", "event_ticker", "close_ts", "status", "set"}  # no price field kept
    capped = pick(Api(ms), now, replace(cfg, max_markets=2))
    assert capped is not None and [m["ticker"] for m in capped] == [m["ticker"] for m in sel[:2]]


def test_over_the_limit_whole_events_are_left_out_and_the_cut_is_reported() -> None:
    now = FEB10
    evs = sorted(sampled(4), key=recorder.event_hash)
    ms = [market(f"{ev}-{x}", now + 2 * DAY) for ev in evs for x in "ABC"]  # 12 markets, 4 events
    ms += [market(f"{ev}-A", now + 2 * DAY) for ev in sampled(5, inside=False)]
    cfg = replace(CFG, shakedown_markets=0)
    full = recorder.discover(Api(ms), now, cfg)
    assert full is not None and len(full.markets) == 12 and full.cut is None
    assert (full.listed, full.sampled) == (17, 12)
    cutting = recorder.discover(Api(ms), now, replace(cfg, max_markets=7))
    assert cutting is not None
    # seven fit two events and one market of the third: the third is left out whole
    assert [m["event_ticker"] for m in cutting.markets] == [evs[0]] * 3 + [evs[1]] * 3
    assert cutting.cut == recorder.event_hash(evs[2]) and cutting.sampled == 12
    exact = recorder.discover(Api(ms), now, replace(cfg, max_markets=9))
    assert exact is not None and len(exact.markets) == 9 and exact.cut == recorder.event_hash(evs[3])
    assert all(recorder.event_hash(m["event_ticker"]) < exact.cut for m in exact.markets)


def test_the_shake_down_set_only_fills_the_room_the_window_set_leaves() -> None:
    now = FLOOR - 2 * DAY  # window: markets closing from the floor to nine days after it
    ins = sampled(4)
    ms = [market(f"{ev}-A", FLOOR + DAY) for ev in ins]
    ms += [market(f"KXFAR-{i}-A", FLOOR + 20 * DAY) for i in range(10)]
    sel = pick(Api(ms), now, replace(CFG, shakedown_markets=6))
    assert sel is not None and [m["set"] for m in sel] == ["window"] * 4 + ["shakedown"] * 2
    assert len({m["ticker"] for m in sel}) == 6
    full = pick(Api(ms), now, replace(CFG, shakedown_markets=3))
    assert full is not None and [m["set"] for m in full] == ["window"] * 4


def test_the_shake_down_set_takes_active_markets_only() -> None:
    ms = [market(f"KXFAR-{i}-A", FLOOR + 5 * DAY, "active" if i % 2 else "closed") for i in range(6)]
    sel = pick(Api(ms), JAN5, CFG)
    assert sel is not None and sorted(m["ticker"] for m in sel) == ["KXFAR-1-A", "KXFAR-3-A", "KXFAR-5-A"]
    assert {m["status"] for m in sel} == {"active"}


def test_a_row_outside_the_asked_range_is_never_selected() -> None:
    now = FEB10
    ins = sampled(3)
    ms = [market(f"{ins[0]}-A", now + 2 * DAY)]
    ms += [market(f"{ins[1]}-A", now + 3600)]  # inside the last 12 hours
    ms += [market(f"{ins[2]}-A", now + 30 * DAY)]  # far beyond 11 days
    api = Api(ms)
    api.ignore_filter = True  # the server sends rows the request did not ask for
    sel = pick(api, now, replace(CFG, shakedown_markets=0))
    assert sel is not None and [m["ticker"] for m in sel] == [f"{ins[0]}-A"]


def test_listings_are_paged_and_a_failed_page_gives_no_selection() -> None:
    now = FEB10
    ms = [market(f"{ev}-A", now + 2 * DAY) for ev in sampled(7)]
    api = Api(ms, page=3)
    sel = pick(api, now, replace(CFG, shakedown_markets=0))
    assert sel is not None and len(sel) == 7 and len(api.listings()) == 3
    api.fail_listing = True
    assert pick(api, now, replace(CFG, shakedown_markets=0)) is None


# ---------------------------------------------------------------- one cycle


def selection(n: int, close: float = FLOOR + DAY) -> list[dict[str, Any]]:
    return [
        {
            "ticker": f"KXS-{i}-A",
            "event_ticker": f"KXS-{i}",
            "close_ts": close,
            "status": "active",
            "set": "window",
        }
        for i in range(n)
    ]


def test_a_cycle_asks_for_the_selected_markets_in_batches_and_keeps_each_book_as_served() -> None:
    api = Api([])
    sel = selection(95)
    books, failed = recorder.poll_books(api, sel, CFG, lambda: 1234.5)
    assert [len(p["tickers"]) for _, p in api.calls] == [40, 40, 15]
    assert api.asked() == [m["ticker"] for m in sel] and failed == []
    assert books[0] == {
        "k": "book",
        "t": 1234.5,
        "ticker": "KXS-0-A",
        "set": "window",
        "yes": [["0.0700", "13.00"]],
        "no": [],
    }


def test_each_book_carries_the_set_of_its_market() -> None:
    sel = selection(3)
    sel[1]["set"] = "shakedown"
    books, _ = recorder.poll_books(Api([]), sel, CFG, time.time)
    assert [(b["ticker"], b["set"]) for b in books] == [
        ("KXS-0-A", "window"),
        ("KXS-1-A", "shakedown"),
        ("KXS-2-A", "window"),
    ]


def test_a_cycle_never_asks_for_a_market_below_the_floor_and_lists_what_failed() -> None:
    api = Api([])
    sel = selection(2) + selection(1, close=FLOOR - 1)[:1]
    sel[2]["ticker"] = "KXOLD-1-A"
    books, _ = recorder.poll_books(api, sel, CFG, time.time)
    assert "KXOLD-1-A" not in api.asked() and len(books) == 2
    api.fail_books = True
    books, failed = recorder.poll_books(api, selection(3), CFG, time.time)
    assert books == [] and failed == ["KXS-0-A", "KXS-1-A", "KXS-2-A"]


# ---------------------------------------------------------------- the file


def test_a_sealed_file_round_trips_only_with_the_private_key(keys: tuple[bytes, bytes]) -> None:
    priv, pub = keys
    recs = [{"k": "book", "ticker": "KXSECRET-1-A", "yes": [["0.0700", "13.00"]]}] * 50
    blob = recorder.seal(recs, pub)
    assert blob.startswith(recorder.MAGIC)
    assert b"KXSECRET" not in blob and b"0.0700" not in blob
    assert recorder.unseal(blob, priv) == recs
    assert recorder.seal(recs, pub) != blob  # a fresh key and nonce each time
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    with pytest.raises(ValueError):
        recorder.unseal(blob, other)
    with pytest.raises(InvalidTag):
        recorder.unseal(blob[:-1] + bytes([blob[-1] ^ 1]), priv)
    with pytest.raises(ValueError, match="not a recorder file"):
        recorder.decrypt(b"x" + blob, priv)


# ---------------------------------------------------------------- the loop


class Clock:
    def __init__(self, t: float) -> None:
        self.t = t

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += max(s, 0.0)


def record(
    api: Api, keys: tuple[bytes, bytes], start: float, seconds: float, cfg: recorder.Config = CFG
) -> tuple[recorder.Summary, dict[str, list[dict[str, Any]]]]:
    clock, files = Clock(start), {}

    def sink(name: str, blob: bytes, ts: float) -> None:
        files[name] = recorder.unseal(blob, keys[0])

    s = recorder.run(cfg, api, keys[1], sink, seconds=seconds, run_tag="t1", now=clock.now, sleep=clock.sleep)
    return s, files


def test_a_job_polls_on_the_shared_clock_and_writes_an_hourly_file(keys: tuple[bytes, bytes]) -> None:
    start = FEB10 + 420  # seven minutes past the hour
    ms = [market(f"{ev}-A", start + 2 * DAY) for ev in sampled(3)]
    s, files = record(Api(ms), keys, start, 2 * 3600 + 600, replace(CFG, shakedown_markets=0))
    cycles = [r for recs in files.values() for r in recs if r["k"] == "cycle"]
    assert [c["t0"] for c in cycles] == [start, *[FEB10 + 1800 * i for i in range(1, 5)]]
    assert s.cycles == 5 and s.cycles_with_a_book == 5 and s.books == 15 and s.exit_code() == 0
    assert s.selected_window == 3 and s.selected_shakedown == 0
    assert len(files) == 3 and list(files) == [c["name"] for c in s.chunks]
    assert all(n.startswith("books-2027021") and n.endswith(".pmrec") and "-t1-" in n for n in files)
    for recs in files.values():  # every file names the markets its books belong to
        assert recs[0]["k"] == "sel" and len(recs[0]["markets"]) == 3
        assert (recs[0]["cut"], recs[0]["listed"], recs[0]["sampled"]) == (None, 3, 3)
        assert {r["k"] for r in recs} == {"sel", "book", "cycle"}
    assert (s.discoveries_cut, s.listed_last, s.sampled_last) == (0, 3, 3)
    assert sum(c["records"] for c in s.chunks) == sum(len(r) for r in files.values())


def test_a_cut_is_written_into_every_file_and_counted(keys: tuple[bytes, bytes]) -> None:
    evs = sorted(sampled(3), key=recorder.event_hash)
    ms = [market(f"{ev}-{x}", FEB10 + 2 * DAY) for ev in evs for x in "AB"]
    cfg = replace(CFG, shakedown_markets=0, max_markets=4)
    s, files = record(Api(ms), keys, FEB10, 2 * 3600 + 600, cfg)
    assert len(files) == 3 and s.discoveries_cut == 1 and s.selected_window == 4 and s.sampled_last == 6
    for recs in files.values():
        assert recs[0]["k"] == "sel" and recs[0]["cut"] == recorder.event_hash(evs[2])
        assert {m["event_ticker"] for m in recs[0]["markets"]} == set(evs[:2])


def test_markets_are_listed_again_every_six_hours(keys: tuple[bytes, bytes]) -> None:
    ms = [market(f"{ev}-A", FEB10 + 3 * DAY) for ev in sampled(2)]
    api = Api(ms)
    s, _ = record(api, keys, FEB10, 13 * 3600, replace(CFG, shakedown_markets=0))
    assert s.discoveries == 3 and len(api.listings()) == 3


def test_a_job_that_gets_no_book_fails_and_writes_no_book(keys: tuple[bytes, bytes]) -> None:
    api = Api([market(f"{ev}-A", FEB10 + 2 * DAY) for ev in sampled(2)])
    api.fail_books = True
    s, files = record(api, keys, FEB10, 3700, replace(CFG, shakedown_markets=0))
    assert s.cycles == 3 and s.cycles_with_a_book == 0 and s.failed_books == 6 and s.exit_code() == 2
    assert all(r["k"] != "book" for recs in files.values() for r in recs)


def test_a_failed_listing_keeps_the_job_alive_with_nothing_selected(keys: tuple[bytes, bytes]) -> None:
    api = Api([])
    api.fail_listing = True
    s, files = record(api, keys, FEB10, 3700)
    assert {r["k"] for recs in files.values() for r in recs} == {"cycle"}  # it still logs that it ran
    assert s.discoveries_failed == 1 and s.books == 0 and s.exit_code() == 2
    assert api.asked() == []


def test_a_row_below_the_floor_stops_the_job_before_any_book_is_asked_for(keys: tuple[bytes, bytes]) -> None:
    api = Api([market("KXA-1", FLOOR + DAY), market("KXB-1", FLOOR - 60)])
    api.ignore_filter = True
    s, files = record(api, keys, JAN5, 7200)
    assert s.stopped == "floor_violation" and s.exit_code() == 3
    assert api.asked() == [] and files == {}


def test_the_byte_cap_ends_the_job_and_keeps_what_it_has(keys: tuple[bytes, bytes]) -> None:
    ms = [market(f"{ev}-A", FEB10 + 2 * DAY) for ev in sampled(2)]
    api = Api(ms)
    n = {"books": 0}

    def get(path: str, params: Any) -> Any:
        if path == "/markets/orderbooks":
            n["books"] += 1
            if n["books"] > 2:
                raise recorder.NetCapReached("cap")
        return api(path, params)

    clock, files = Clock(FEB10), {}
    s = recorder.run(
        replace(CFG, shakedown_markets=0), get, keys[1], lambda name, blob, ts: files.update({name: blob}),
        seconds=4 * 3600, run_tag="t", now=clock.now, sleep=clock.sleep,
    )  # fmt: skip
    assert s.stopped == "net_cap" and s.cycles == 2 and len(files) == 1 and s.exit_code() == 0


# ---------------------------------------------------------------- the HTTP wrapper


class FakeClient:
    def __init__(self, replies: list[Any]) -> None:
        self.replies, self.urls = replies, []

    def get(self, url: str, params: Any) -> Any:
        self.urls.append((url, params))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return SimpleNamespace(status_code=r[0], num_bytes_downloaded=r[1], json=lambda: r[2])


def http(replies: list[Any], cap: int = 10_000) -> tuple[recorder.Http, FakeClient, list[float]]:
    client, slept = FakeClient(replies), []
    h = recorder.Http(rate_per_s=2.0, net_cap_bytes=cap, client=client, sleep=slept.append, clock=lambda: 0.0)
    return h, client, slept


def test_http_retries_then_gives_up_without_raising() -> None:
    h, client, _ = http([(500, 10, {}), httpx.ConnectError("x"), (200, 30, {"ok": 1})])
    assert h.get("/markets", [("limit", 1)]) == {"ok": 1}
    assert h.requests == 3 and h.net_bytes == 40
    assert h.failures == {"http_500": 1, "ConnectError": 1}
    assert client.urls[0][0].endswith("/trade-api/v2/markets") and client.urls[0][1] == [("limit", 1)]
    h, _, _ = http([(429, 5, {})] * 3)
    assert h.get("/markets", []) is None and h.failures == {"http_429": 3}


def test_http_stops_at_its_byte_cap_and_keeps_to_its_rate() -> None:
    h, _, slept = http([(200, 600, {}), (200, 600, {}), (200, 1, {})], cap=1000)
    h.get("/a", [])
    h.get("/a", [])
    assert 0.5 in slept  # two requests a second
    with pytest.raises(recorder.NetCapReached):
        h.get("/a", [])
    assert h.requests == 2


# ---------------------------------------------------------------- the run script


@pytest.fixture
def rec(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    mod = script("record_books")
    calls: list[tuple[str, ...]] = []
    state: dict[str, Any] = {"release": False, "assets": [], "fail": ""}

    def gh(*args: str) -> Any:
        calls.append(args)
        rc, out = 0, ""
        if args[:2] == ("release", "view"):
            rc = 0 if state["release"] else 1
            out = json.dumps({"databaseId": 4242})
        elif args[0] == "api":
            assert args[1] == "repos/{owner}/{repo}/releases/4242/assets" and "--paginate" in args
            rc = 1 if state["fail"] == "list" else 0
            out = "".join(f"{n}\n" for n in state["assets"])
        elif args[:2] == ("release", "create"):
            state["release"] = True
        elif args[:2] == ("release", "upload"):
            rc = 1 if state["fail"] == "upload" else 0
            if rc == 0:
                state["assets"].append(Path(args[3]).stat().st_size)
        return SimpleNamespace(returncode=rc, stdout=out, stderr="boom")

    monkeypatch.setattr(mod, "gh", gh)
    mod.calls, mod.state = calls, state  # type: ignore[attr-defined]
    return mod


def test_a_file_goes_to_its_weeks_draft_release(rec: ModuleType, tmp_path: Path) -> None:
    f = tmp_path / "books-x.pmrec"
    f.write_bytes(b"x" * 100)
    ts = parse_ts("2027-02-28T23:59:00Z")  # a Sunday: the last minute of ISO week 8
    assert rec.release_tag(ts) == "book-recordings-2027-W08"
    assert rec.release_tag(ts + 60) == "book-recordings-2027-W09"
    assert rec.release_tag(parse_ts("2027-01-01T12:00:00Z")) == "book-recordings-2026-W53"
    assert rec.upload(f, ts, 1000, 10) == ""
    create = next(c for c in rec.calls if c[:2] == ("release", "create"))
    assert create[2] == "book-recordings-2027-W08" and "--draft" in create
    assert rec.calls[-1] == ("release", "upload", "book-recordings-2027-W08", str(f))
    assert rec.upload(f, ts, 1000, 10) == ""  # the release exists now: no second create
    assert sum(c[:2] == ("release", "create") for c in rec.calls) == 1
    assert rec.stored("book-recordings-2027-W08") == (200, 2)


def test_nothing_is_uploaded_past_the_weeks_caps_and_a_failure_is_reported(
    rec: ModuleType, tmp_path: Path
) -> None:
    f = tmp_path / "books-x.pmrec"
    f.write_bytes(b"x" * 100)
    rec.state.update(release=True, assets=[900])
    assert rec.upload(f, FEB10, 1000, 10) == ""  # exactly at the byte cap is allowed
    rec.state.update(assets=[901])
    assert rec.upload(f, FEB10, 1000, 10).startswith("week cap: 901 bytes")
    rec.state.update(assets=[1] * 10)
    assert rec.upload(f, FEB10, 1000, 10).startswith("week cap: 10 files")
    rec.state.update(assets=[1] * 9, fail="list")
    assert rec.upload(f, FEB10, 1000, 10).startswith("listing failed")  # unknown size: no upload
    assert sum(c[:2] == ("release", "upload") for c in rec.calls) == 1
    rec.state.update(assets=[0], fail="upload")
    assert rec.upload(f, FEB10, 1000, 10).startswith("upload failed")


def run_main(rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, api: Api, keys: Any) -> int:
    (tmp_path / "data_static").mkdir(exist_ok=True)
    (tmp_path / "data_static/recorder.json").write_text((ROOT / recorder.CONFIG_PATH).read_text())
    (tmp_path / "data_static/recorder_public_key.txt").write_bytes(keys[1])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        rec.recorder, "Http", lambda **kw: SimpleNamespace(get=api, requests=0, net_bytes=0, failures={})
    )
    monkeypatch.setattr(
        sys, "argv", ["record_books.py", "--minutes", "0.01", "--upload", "--run-tag", "77-1"]
    )
    return int(rec.main())


def test_the_script_writes_encrypted_files_and_a_status_of_counts_only(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    api = Api([market(f"{ev}-A", FLOOR + 5 * DAY) for ev in sampled(3)])
    assert run_main(rec, monkeypatch, tmp_path, api, keys) == 0
    out = tmp_path / "data/recorder"
    books = list(out.glob("books-*-77-1-000.pmrec"))
    status = json.loads(next(out.glob("status-77-1-*.json")).read_text())
    assert len(books) == 1 and len(recorder.unseal(books[0].read_bytes(), keys[0])) == 5
    assert status["summary"]["books"] == 3 and status["summary"]["selected_shakedown"] == 3
    assert status["floor_close_utc"] == "2027-02-01T00:00:00Z" and status["not_uploaded"] == {}
    text = json.dumps(status)
    assert "0.0700" not in text and "13.00" not in text and "KXEV" not in text  # no book content, no tickers
    uploaded = [Path(c[3]).name for c in rec.calls if c[:2] == ("release", "upload")]
    assert uploaded == [books[0].name, next(out.glob("status-*.json")).name]


def test_the_script_exits_4_when_a_file_could_not_be_uploaded(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    rec.state.update(release=True, fail="upload")
    api = Api([market(f"{ev}-A", FLOOR + 5 * DAY) for ev in sampled(2)])
    assert run_main(rec, monkeypatch, tmp_path, api, keys) == 4
    assert len(list((tmp_path / "data/recorder").glob("books-*.pmrec"))) == 1  # still on disk


def test_the_script_exits_2_when_no_book_came_back(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    api = Api([market(f"{ev}-A", FLOOR + 5 * DAY) for ev in sampled(2)])
    api.fail_books = True
    assert run_main(rec, monkeypatch, tmp_path, api, keys) == 2


# ---------------------------------------------------------------- the key maker


def test_keygen_refuses_a_git_work_tree_and_never_overwrites(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    kg = script("recorder_keygen")
    inside = ROOT / "data_static" / "never_written_key.pem"
    monkeypatch.setattr(sys, "argv", ["k", "--private", str(inside), "--public", str(tmp_path / "pub.txt")])
    try:
        with pytest.raises(SystemExit, match="inside a git work tree"):
            kg.main()
        assert not inside.exists() and not (tmp_path / "pub.txt").exists()
    finally:
        inside.unlink(missing_ok=True)  # a broken check must not leave a key in the work tree
    priv = tmp_path / "keys/priv.pem"
    real = rsa.generate_private_key
    monkeypatch.setattr(
        kg.rsa, "generate_private_key", lambda **kw: real(public_exponent=65537, key_size=2048)
    )
    monkeypatch.setattr(sys, "argv", ["k", "--private", str(priv), "--public", str(tmp_path / "pub.txt")])
    kg.main()
    assert priv.stat().st_mode & 0o777 == 0o600
    blob = recorder.encrypt(b"hello", (tmp_path / "pub.txt").read_bytes())
    assert recorder.decrypt(blob, priv.read_bytes()) == b"hello"
    with pytest.raises(SystemExit, match="never overwritten"):
        kg.main()
