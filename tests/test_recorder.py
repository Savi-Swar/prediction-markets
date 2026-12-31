"""The order-book recorder: which markets it may ask for, what it stores, and that the file
it writes cannot be read without the private key."""

from __future__ import annotations

import importlib.util
import json
import shutil
import struct
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import httpx
import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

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


def test_the_committed_config_keeps_the_agreed_limits() -> None:
    assert recorder.FLOOR_CLOSE_UTC == "2027-02-01T00:00:00Z"
    assert CFG.sample_fraction == 0.1 and CFG.cadence_s == 1800 and CFG.batch == 40
    assert CFG.max_markets == 1300  # fits the traffic cleared (below)
    assert (CFG.lead_min_s, CFG.lead_max_s) == (12 * 3600, 11 * 86400)
    # stored: one release a week, so a 31-day month holds at most 31/7 weekly caps
    assert CFG.week_store_cap_bytes == 330_000_000
    assert CFG.week_store_cap_bytes * 31 / 7 < 1_500_000_000 < 2_000_000_000
    assert CFG.week_asset_cap == 900 < 1000  # GitHub's limit of files per release
    # traffic: about 3 GB a month cleared; the week's cap holds it at an even rate
    assert CFG.week_net_cap_bytes == 650_000_000 and CFG.week_net_cap_bytes * 31 / 7 < 3_000_000_000
    assert CFG.job_net_cap_bytes == 24_000_000 < CFG.week_net_cap_bytes


def test_the_market_limit_fits_the_traffic_caps_at_the_measured_sizes() -> None:
    # 2026-12-30: 24 listing pages of 1,000 rows took 3,692,249 bytes; one page plus one batch of
    # 40 books took 194,509. The book bytes are the remainder, the larger of the two readings
    # (the 200-book test runs, 498,064 bytes for three pages and five batches, give less).
    page = 3_692_249 / 24
    per_book = (194_509 - page) / 40
    assert 1000 < per_book < 1020
    pages = 30  # a listing of the lead range: at least 5 pages on 2026-12-30, assumed under 30
    cycles = -(-280 * 60 // CFG.cadence_s)  # polls in one 280-minute job
    job = CFG.max_markets * cycles * per_book + pages * page
    assert job < CFG.job_net_cap_bytes
    jobs_a_week = 7 * 24 * 60 / 280 + 7  # back to back, and a few cut short
    week = CFG.max_markets * 7 * 86400 / CFG.cadence_s * per_book + jobs_a_week * pages * page
    assert week < CFG.week_net_cap_bytes
    # stored: about 49 bytes a book after compression (test runs: 9,705 and 9,921 for 200)
    assert CFG.max_markets * 31 * 86400 / CFG.cadence_s * 50 < 0.35e9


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
    assert 'cron: "7 * * * *"' in wf and "workflow_dispatch" in wf
    assert "contents: write" in wf and "actions: read" in wf and "secrets." not in wf
    assert "scripts/record_books.py" in wf and "--upload" in wf
    minutes = 280  # recording stops only if no scheduled run starts for this long
    assert f"'{minutes}'" in wf
    # no pull-request trigger: nothing but the schedule and a manual start may ask Kalshi
    assert "pull_request" not in wf and "push:" not in wf
    assert "MINUTES: ${{ github.event_name == 'schedule' && '280' || inputs.minutes }}" in wf
    assert "SELFTEST: ${{ inputs.selftest && '--selftest' || '' }}" in wf
    assert '--minutes "$MINUTES" $SELFTEST --upload --run-tag' in wf
    assert "timeout-minutes: 300" in wf and minutes < 300
    # files per week: one a clock hour, one more for the hour each job starts in, and a status
    # file per job; at most one job a scheduled run
    runs = 24 * 7
    assert 24 * 7 + runs + runs < CFG.week_asset_cap


def test_one_job_records_at_a_time_and_an_older_run_leaves_the_slot_to_a_newer_one() -> None:
    wf = (ROOT / ".github/workflows/record-books.yml").read_text()
    head, steps = wf.split("    steps:\n", 1)
    assert (
        "concurrency:\n  group: ${{ inputs.selftest && 'record-books-selftest' || 'record-books' }}" in head
    )
    assert "  queue: max\n  cancel-in-progress: false\n" in head  # waiting runs are never cancelled
    first, rest = steps.split("      - uses: actions/checkout@v4\n", 1)
    assert "id: newer" in first and "if: github.event_name == 'schedule'" in first
    assert "event=schedule" in first and "select(.id > $RUN_ID" in first
    for status in ("queued", "pending", "waiting", "requested"):
        assert f'.status == \\"{status}\\"' in first
    assert 'echo "skip=true" >> "$GITHUB_OUTPUT"' in first and "n=0" in first  # unknown: record
    # every later step is skipped when a newer scheduled run is waiting
    later = ["checkout", *rest.split("\n      - ")[1:]]
    assert len(later) == 6
    assert rest.split("\n      - ")[0].strip() == "if: steps.newer.outputs.skip != 'true'"
    for step in rest.split("\n      - ")[1:]:
        if "Keep the encrypted files" in step:
            assert "if: failure()" in step
        else:
            assert "if: steps.newer.outputs.skip != 'true'" in step, step[:60]


def handover_step(tmp_path: Path, runs: list[tuple[int, str]] | None, run_id: int = 100) -> tuple[bool, str]:
    """Run the workflow's hand-over script with a fake gh that applies its jq filter to `runs`
    (None: the listing fails). Returns (skip, printed)."""
    wf = (ROOT / ".github/workflows/record-books.yml").read_text()
    step = wf.split("        id: newer\n", 1)[1].split("        run: |\n", 1)[1].split("      - uses:", 1)[0]
    script = "\n".join(line[10:] for line in step.splitlines())
    (tmp_path / "runs.json").write_text(
        json.dumps({"workflow_runs": [{"id": i, "status": st} for i, st in runs or []]})
    )
    fake = tmp_path / "bin/gh"
    fake.parent.mkdir(exist_ok=True)
    fail = "echo 'HTTP 502' >&2; exit 1" if runs is None else ""
    fake.write_text(
        f'#!/bin/sh\n{fail}\n[ "$1" = api ] && [ "$3" = --jq ] || exit 9\nexec jq -r "$4" {tmp_path}/runs.json\n'
    )
    fake.chmod(0o755)
    out = tmp_path / "out.txt"
    out.write_text("")
    env = {
        "PATH": f"{fake.parent}:/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin",
        "RUN_ID": str(run_id), "GITHUB_REPOSITORY": "o/r", "GITHUB_OUTPUT": str(out),
    }  # fmt: skip
    r = subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return out.read_text() == "skip=true\n", r.stdout


@pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq, as GitHub's runners have")
def test_the_handover_script_skips_only_for_a_newer_waiting_scheduled_run(tmp_path: Path) -> None:
    assert handover_step(tmp_path, []) == (False, "newer scheduled runs waiting: 0\n")
    for status in ("queued", "pending", "waiting", "requested"):
        assert handover_step(tmp_path, [(101, status)])[0], status
    assert handover_step(tmp_path, [(101, "pending"), (102, "queued")]) == (
        True,
        "newer scheduled runs waiting: 2\n",
    )
    assert not handover_step(tmp_path, [(99, "pending"), (100, "in_progress")])[0]  # older, or itself
    assert not handover_step(tmp_path, [(101, "in_progress"), (102, "completed")])[0]
    skip, said = handover_step(tmp_path, None)  # the listing failed: record rather than leave a gap
    assert not skip and said.startswith("could not list runs (HTTP 502)")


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
    for now in (FLOOR, FLOOR + 3600, FEB10):
        pick(api, now, CFG)
    assert api.listings() and all(p["min_close_ts"][0] >= FLOOR for p in api.listings())
    assert all(p["mve_filter"] == ["exclude"] and "status" not in p for p in api.listings())


def test_nothing_is_listed_before_the_start() -> None:
    # a market listed to close after the floor can close early, into the forward window
    api = Api([market(f"{ev}-A", FLOOR + 5 * DAY) for ev in sampled(3)])
    for now in (JAN5, FLOOR - 11 * DAY, FLOOR - 1):
        with pytest.raises(recorder.FloorViolation, match="before the start"):
            pick(api, now, CFG)
    assert api.calls == []
    assert pick(api, FLOOR, CFG) is not None and len(api.listings()) == 1


def test_a_listing_asked_from_below_the_floor_is_refused() -> None:
    api = Api([])
    with pytest.raises(recorder.FloorViolation):
        recorder.list_markets(api, FLOOR - 1, FLOOR + DAY)
    assert api.calls == []


def test_a_row_below_the_floor_stops_discovery() -> None:
    api = Api([market("KXA-1", FLOOR + DAY), market("KXB-1", FLOOR - 60)])
    api.ignore_filter = True
    with pytest.raises(recorder.FloorViolation, match="closes before the floor"):
        pick(api, FEB10, CFG)


@pytest.mark.parametrize(
    "bad",
    [
        {"event_ticker": "KXB", "close_time": "2027-02-12T00:00:00Z"},  # no ticker
        {"ticker": "KXB-1", "close_time": "2027-02-12T00:00:00Z"},  # no event
        {"ticker": "KXB-1", "event_ticker": "KXB"},  # no close time
        {"ticker": "KXB-1", "event_ticker": "KXB", "close_time": "soon"},
        {"ticker": None, "event_ticker": "KXB", "close_time": "2027-02-12T00:00:00Z"},
        "not a row",
    ],
)
def test_a_listing_with_a_row_that_cannot_be_checked_is_not_used(bad: Any) -> None:
    ev = sampled(1)[0]
    good = market(f"{ev}-A", FEB10 + 2 * DAY)
    assert pick(lambda path, params: {"markets": [good], "cursor": ""}, FEB10, CFG) is not None
    assert pick(lambda path, params: {"markets": [good, bad], "cursor": ""}, FEB10, CFG) is None
    below = market("KXOLD-1", FLOOR - 60)
    with pytest.raises(recorder.FloorViolation):  # a row below the floor still stops the job
        pick(lambda path, params: {"markets": [bad, below], "cursor": ""}, FEB10, CFG)


def test_the_window_set_is_sampled_active_markets_in_the_lead_range_lowest_hash_first() -> None:
    now = FEB10
    ins, outs = sampled(6), sampled(3, inside=False)
    ms = [market(f"{ev}-A", now + 2 * DAY) for ev in ins + outs]
    ms += [market(f"{ins[0]}-B", now + 2 * DAY, status="inactive")]
    ms += [market(f"{ins[1]}-C", now + 3600)]  # closes inside the last 12 hours
    ms += [market(f"{ins[2]}-D", now + 12 * DAY)]  # more than 11 days out
    ms += [market(f"{ins[3]}-E", now + 2 * DAY, mve_collection_ticker="KXMVE")]
    cfg = CFG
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
    cfg = CFG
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


def test_a_row_outside_the_asked_range_is_never_selected() -> None:
    now = FEB10
    ins = sampled(3)
    ms = [market(f"{ins[0]}-A", now + 2 * DAY)]
    ms += [market(f"{ins[1]}-A", now + 3600)]  # inside the last 12 hours
    ms += [market(f"{ins[2]}-A", now + 30 * DAY)]  # far beyond 11 days
    api = Api(ms)
    api.ignore_filter = True  # the server sends rows the request did not ask for
    sel = pick(api, now, CFG)
    assert sel is not None and [m["ticker"] for m in sel] == [f"{ins[0]}-A"]


def test_listings_are_paged_and_a_failed_page_gives_no_selection() -> None:
    now = FEB10
    ms = [market(f"{ev}-A", now + 2 * DAY) for ev in sampled(7)]
    api = Api(ms, page=3)
    sel = pick(api, now, CFG)
    assert sel is not None and len(sel) == 7 and len(api.listings()) == 3
    api.fail_listing = True
    assert pick(api, now, CFG) is None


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
    books, failed = recorder.poll_books(api, sel, CFG, lambda: FEB10 + 0.5)
    assert [len(p["tickers"]) for _, p in api.calls] == [40, 40, 15]
    assert api.asked() == [m["ticker"] for m in sel] and failed == []
    assert books[0] == {
        "k": "book",
        "t": FEB10 + 0.5,
        "ticker": "KXS-0-A",
        "set": "window",
        "yes": [["0.0700", "13.00"]],
        "no": [],
    }


def test_each_book_carries_the_set_of_its_market() -> None:
    sel = selection(3)
    sel[1]["set"] = "other"
    books, _ = recorder.poll_books(Api([]), sel, CFG, lambda: FEB10)
    assert [(b["ticker"], b["set"]) for b in books] == [
        ("KXS-0-A", "window"),
        ("KXS-1-A", "other"),
        ("KXS-2-A", "window"),
    ]


def test_a_cycle_before_the_start_asks_for_nothing() -> None:
    api = Api([])
    for now in (JAN5, FLOOR - 0.001):
        with pytest.raises(recorder.FloorViolation, match="before the start"):
            recorder.poll_books(api, selection(3), CFG, lambda now=now: now)
    assert api.calls == []
    books, _ = recorder.poll_books(api, selection(3), CFG, lambda: FLOOR)
    assert len(books) == 3


def test_a_cycle_never_asks_for_a_market_below_the_floor_and_lists_what_failed() -> None:
    api = Api([])
    sel = selection(2) + selection(1, close=FLOOR - 1)[:1]
    sel[2]["ticker"] = "KXOLD-1-A"
    books, _ = recorder.poll_books(api, sel, CFG, lambda: FEB10)
    assert "KXOLD-1-A" not in api.asked() and len(books) == 2
    api.fail_books = True
    books, failed = recorder.poll_books(api, selection(3), CFG, lambda: FEB10)
    assert books == [] and failed == ["KXS-0-A", "KXS-1-A", "KXS-2-A"]


# ---------------------------------------------------------------- the file


def file_parts(blob: bytes, private_key_pem: bytes) -> tuple[bytes, bytes]:
    """The AES key (unwrapped with the private key) and the nonce of one sealed file."""
    off = len(recorder.MAGIC)
    (n,) = struct.unpack(">H", blob[off : off + 2])
    priv = serialization.load_pem_private_key(private_key_pem, password=None)
    assert isinstance(priv, rsa.RSAPrivateKey)
    oaep = padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None)
    return priv.decrypt(blob[off + 2 : off + 2 + n], oaep), blob[off + 2 + n : off + 2 + n + 12]


def test_a_sealed_file_round_trips_only_with_the_private_key(keys: tuple[bytes, bytes]) -> None:
    priv, pub = keys
    recs = [{"k": "book", "ticker": "KXSECRET-1-A", "yes": [["0.0700", "13.00"]]}] * 50
    blob = recorder.seal(recs, pub)
    assert blob.startswith(recorder.MAGIC)
    assert b"KXSECRET" not in blob and b"0.0700" not in blob
    assert recorder.unseal(blob, priv) == recs
    assert recorder.seal(recs, pub) != blob  # a fresh key and nonce each time
    parts = [file_parts(recorder.seal(recs, pub), priv) for _ in range(3)]
    assert all(len(key) == 32 and len(nonce) == 12 for key, nonce in parts)  # AES-256, 96-bit nonce
    assert len({key for key, _ in parts}) == 3 and len({nonce for _, nonce in parts}) == 3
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
    s, files = record(Api(ms), keys, start, 2 * 3600 + 600)
    cycles = [r for recs in files.values() for r in recs if r["k"] == "cycle"]
    assert [c["t0"] for c in cycles] == [start, *[FEB10 + 1800 * i for i in range(1, 5)]]
    assert s.cycles == 5 and s.cycles_with_a_book == 5 and s.books == 15 and s.exit_code() == 0
    assert s.selected_window == 3 and s.stopped == ""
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
    cfg = replace(CFG, max_markets=4)
    s, files = record(Api(ms), keys, FEB10, 2 * 3600 + 600, cfg)
    assert len(files) == 3 and s.discoveries_cut == 1 and s.selected_window == 4 and s.sampled_last == 6
    for recs in files.values():
        assert recs[0]["k"] == "sel" and recs[0]["cut"] == recorder.event_hash(evs[2])
        assert {m["event_ticker"] for m in recs[0]["markets"]} == set(evs[:2])


def test_markets_are_listed_again_every_six_hours(keys: tuple[bytes, bytes]) -> None:
    ms = [market(f"{ev}-A", FEB10 + 3 * DAY) for ev in sampled(2)]
    api = Api(ms)
    s, _ = record(api, keys, FEB10, 13 * 3600)
    assert s.discoveries == 3 and len(api.listings()) == 3


def test_a_job_that_gets_no_book_fails_and_writes_no_book(keys: tuple[bytes, bytes]) -> None:
    api = Api([market(f"{ev}-A", FEB10 + 2 * DAY) for ev in sampled(2)])
    api.fail_books = True
    s, files = record(api, keys, FEB10, 3700)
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
    s, files = record(api, keys, FEB10, 7200)
    assert s.stopped == "floor_violation" and s.exit_code() == 3
    assert api.asked() == [] and files == {}


def test_a_job_that_ends_before_the_start_asks_for_nothing(keys: tuple[bytes, bytes]) -> None:
    for start, seconds in ((JAN5, 7200.0), (FLOOR - 7200, 7200.0), (FLOOR - 280 * 60 - 1, 280 * 60.0)):
        api = Api([market(f"{ev}-A", FLOOR + 5 * DAY) for ev in sampled(3)])
        s, files = record(api, keys, start, seconds)
        assert s.stopped == "before_start" and s.exit_code() == 0  # not a failed job: nothing was due
        assert api.calls == [] and files == {} and s.cycles == 0 and s.discoveries == 0


def test_a_job_that_spans_the_start_waits_for_it(keys: tuple[bytes, bytes]) -> None:
    api = Api([market(f"{ev}-A", FLOOR + 2 * DAY) for ev in sampled(3)])
    clock, files, asked_at = Clock(FLOOR - 3600), {}, []

    def get(path: str, params: Any) -> Any:
        asked_at.append(clock.t)
        return api(path, params)

    s = recorder.run(
        CFG, get, keys[1], lambda name, blob, ts: files.update({name: recorder.unseal(blob, keys[0])}),
        seconds=2 * 3600 + 600, run_tag="t", now=clock.now, sleep=clock.sleep,
    )  # fmt: skip
    assert asked_at and min(asked_at) >= FLOOR  # the first request of any kind is at the start
    cycles = [r for recs in files.values() for r in recs if r["k"] == "cycle"]
    assert [c["t0"] for c in cycles] == [FLOOR, FLOOR + 1800, FLOOR + 3600]
    assert s.stopped == "" and s.books == 9 and s.exit_code() == 0
    assert all(n.startswith("books-20270201T0") for n in files) and len(files) == 2


def test_a_clock_that_wakes_early_does_not_start_the_job_before_the_start(keys: tuple[bytes, bytes]) -> None:
    api = Api([market(f"{ev}-A", FLOOR + 2 * DAY) for ev in sampled(3)])
    clock, asked_at, early = Clock(FLOOR - 3600), [], [0.5]

    def sleep(s: float) -> None:  # the first wake comes half a second early
        clock.sleep(s - (early.pop() if early else 0.0))

    def get(path: str, params: Any) -> Any:
        asked_at.append(clock.t)
        return api(path, params)

    s = recorder.run(
        CFG, get, keys[1], lambda name, blob, ts: None,
        seconds=2 * 3600, run_tag="t", now=clock.now, sleep=sleep,
    )  # fmt: skip
    assert early == [] and asked_at and min(asked_at) >= FLOOR
    assert s.stopped == "" and s.books == 6 and s.exit_code() == 0


def test_a_listing_that_cannot_be_checked_counts_as_a_failed_listing(keys: tuple[bytes, bytes]) -> None:
    api = Api([market("KXA-1", FEB10 + DAY), {**market("KXB-1", FEB10 + DAY), "event_ticker": None}])
    s, _ = record(api, keys, FEB10, 3700)
    assert s.discoveries_failed == 1 and s.books == 0 and api.asked() == [] and s.exit_code() == 2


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
        CFG, get, keys[1], lambda name, blob, ts: files.update({name: blob}),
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
            assert args[-2:] == ("--jq", '.[] | "\\(.size) \\(.name)"')
            rows = [
                a if isinstance(a, tuple) else (a, f"books-{i}.pmrec") for i, a in enumerate(state["assets"])
            ]
            out = "".join(f"{n} {name}\n" for n, name in rows)
        elif args[:2] == ("release", "create"):
            if state["fail"] == "create":
                rc = 1
            elif state["fail"] == "create_race":  # another job made the release a moment earlier
                rc, state["release"] = 1, True
            else:
                state["release"] = True
        elif args[:2] == ("release", "upload"):
            rc = 1 if state["fail"] == "upload" else 0
            if rc == 0:
                state["assets"].append((Path(args[3]).stat().st_size, Path(args[3]).name))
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


def test_two_jobs_making_the_same_weeks_release_both_upload(rec: ModuleType, tmp_path: Path) -> None:
    f = tmp_path / "books-x.pmrec"
    f.write_bytes(b"x" * 100)
    rec.state.update(fail="create_race")
    assert rec.upload(f, FEB10, 1000, 10) == ""  # the create failed, the release is there: go on
    assert rec.calls[-1][:2] == ("release", "upload") and rec.state["assets"] == [(100, "books-x.pmrec")]
    rec.state.update(release=False, fail="create")
    assert rec.upload(f, FEB10, 1000, 10).startswith("create failed")
    assert sum(c[:2] == ("release", "upload") for c in rec.calls) == 1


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


def run_main(
    rec: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    api: Api,
    keys: Any,
    *,
    start: float = FEB10,
    argv: tuple[str, ...] = ("--minutes", "0.01", "--upload"),
    downloaded: int = 0,
) -> int:
    clock = Clock(start)
    monkeypatch.setattr(rec, "now", clock.now)
    monkeypatch.setattr(rec, "sleep", clock.sleep)
    (tmp_path / "data_static").mkdir(exist_ok=True)
    (tmp_path / "data_static/recorder.json").write_text((ROOT / recorder.CONFIG_PATH).read_text())
    (tmp_path / "data_static/recorder_public_key.txt").write_bytes(keys[1])
    monkeypatch.chdir(tmp_path)

    def http(**kw: Any) -> Any:
        rec.http_kw = kw  # type: ignore[attr-defined]
        return SimpleNamespace(get=api, requests=0, net_bytes=downloaded, failures={})

    monkeypatch.setattr(rec.recorder, "Http", http)
    monkeypatch.setattr(sys, "argv", ["record_books.py", *argv, "--run-tag", "77-1"])
    return int(rec.main())


def at_feb10(n: int) -> Api:
    return Api([market(f"{ev}-A", FEB10 + 2 * DAY) for ev in sampled(n)])


def test_the_script_writes_encrypted_files_and_a_status_of_counts_only(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    api = at_feb10(3)
    assert run_main(rec, monkeypatch, tmp_path, api, keys) == 0
    out = tmp_path / "data/recorder"
    books = list(out.glob("books-*-77-1-000.pmrec"))
    status = json.loads(next(out.glob("status-77-1-*.json")).read_text())
    assert len(books) == 1 and len(recorder.unseal(books[0].read_bytes(), keys[0])) == 5
    assert status["summary"]["books"] == 3 and status["summary"]["selected_window"] == 3
    # the status is a fixed set of counts: a new key has to be added here, in the open
    assert set(status) == {"run_tag", "floor_close_utc", "config", "summary", "http", "not_uploaded"}
    assert set(status["summary"]) == {
        "started", "ended", "cycles", "cycles_with_a_book", "books", "failed_books", "discoveries",
        "discoveries_failed", "selected_window", "discoveries_cut", "listed_last", "sampled_last",
        "chunks", "stopped",
    }  # fmt: skip
    assert all(type(v) in (int, float, str) for k, v in status["summary"].items() if k != "chunks")
    assert [set(c) for c in status["summary"]["chunks"]] == [{"name", "bytes", "sha256", "records"}]
    assert set(status["http"]) == {"requests", "network_bytes", "failures"}
    assert set(status["config"]) == set(json.loads((ROOT / recorder.CONFIG_PATH).read_text()))
    assert status["floor_close_utc"] == "2027-02-01T00:00:00Z" and status["not_uploaded"] == {}
    text = json.dumps(status)
    assert "0.0700" not in text and "13.00" not in text and "KXEV" not in text  # no book content, no tickers
    uploaded = [Path(c[3]).name for c in rec.calls if c[:2] == ("release", "upload")]
    assert uploaded == [books[0].name, next(out.glob("status-*.json")).name]


def test_the_script_exits_4_when_a_file_could_not_be_uploaded(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    rec.state.update(release=True, fail="upload")
    api = at_feb10(2)
    assert run_main(rec, monkeypatch, tmp_path, api, keys) == 4
    assert len(list((tmp_path / "data/recorder").glob("books-*.pmrec"))) == 1  # still on disk


def test_the_script_exits_2_when_no_book_came_back(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    api = at_feb10(2)
    api.fail_books = True
    assert run_main(rec, monkeypatch, tmp_path, api, keys) == 2


def test_the_status_file_carries_the_bytes_downloaded_and_goes_to_the_jobs_week(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    assert run_main(rec, monkeypatch, tmp_path, at_feb10(2), keys, downloaded=12_345) == 0
    status = next((tmp_path / "data/recorder").glob("status-*.json"))
    assert status.name.startswith("status-77-1-") and status.name.endswith("-n12345.json")
    assert json.loads(status.read_text())["http"]["network_bytes"] == 12_345
    up = [c for c in rec.calls if c[:2] == ("release", "upload")]
    assert up[-1][2] == "book-recordings-2027-W06" and up[-1][3].endswith(status.name)
    assert rec.week_traffic("book-recordings-2027-W06") == 12_345
    rec.state.update(release=False)
    assert rec.week_traffic("book-recordings-2027-W07") == 0  # no release that week


def test_a_job_asks_for_no_more_than_the_weeks_traffic_cap_leaves(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    cap = CFG.week_net_cap_bytes
    others = [(9, "books-x.pmrec"), (9, "status-5-1-n100.json"), (9, "selftest-n999.pmrec")]
    rec.state.update(release=True, assets=[*others, (9, f"status-6-1-n{cap - 1_000_100}.json")])
    assert rec.week_traffic("book-recordings-2027-W06") == cap - 1_000_000
    assert run_main(rec, monkeypatch, tmp_path, at_feb10(2), keys) == 0
    assert rec.http_kw["net_cap_bytes"] == 1_000_000  # what the week has left, under the job's cap
    rec.state.update(assets=[(9, "status-6-1-n1000.json")])
    assert run_main(rec, monkeypatch, tmp_path, at_feb10(2), keys) == 0
    assert rec.http_kw["net_cap_bytes"] == CFG.job_net_cap_bytes


def test_a_week_at_its_traffic_cap_asks_kalshi_for_nothing(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes], capsys: Any
) -> None:
    rec.state.update(release=True, assets=[(9, f"status-6-1-n{CFG.week_net_cap_bytes}.json")])
    api = at_feb10(2)
    assert run_main(rec, monkeypatch, tmp_path, api, keys) == 0
    assert api.calls == [] and not hasattr(rec, "http_kw") and "week traffic cap" in capsys.readouterr().out
    assert not [c for c in rec.calls if c[:2] == ("release", "upload")]


def test_an_unknown_week_traffic_leaves_the_job_its_own_cap(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    rec.state.update(release=True, assets=[(9, "status-6-1-n1.json")], fail="list")
    assert run_main(rec, monkeypatch, tmp_path, at_feb10(2), keys, argv=("--minutes", "0.01")) == 0
    assert not hasattr(rec, "http_kw") or rec.http_kw["net_cap_bytes"] == CFG.job_net_cap_bytes
    assert not [c for c in rec.calls if c[0] == "api"]  # without --upload GitHub is not asked
    assert run_main(rec, monkeypatch, tmp_path, at_feb10(2), keys) == 4  # its files could not go up
    assert rec.http_kw["net_cap_bytes"] == CFG.job_net_cap_bytes


def test_the_job_that_spans_the_start_counts_against_the_starts_week(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    api = Api([market(f"{ev}-A", FLOOR + 2 * DAY) for ev in sampled(2)])
    argv = ("--minutes", "70", "--upload")
    assert run_main(rec, monkeypatch, tmp_path, api, keys, start=FLOOR - 3600, argv=argv) == 0
    views = [c[2] for c in rec.calls if c[:2] == ("release", "view")]
    assert views and set(views) == {"book-recordings-2027-W05"}  # 2027-02-01 is a Monday


def test_the_script_before_the_start_asks_for_nothing_and_uploads_nothing(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    api = Api([market(f"{ev}-A", FLOOR + 5 * DAY) for ev in sampled(3)])
    argv = ("--minutes", "280", "--upload")
    assert run_main(rec, monkeypatch, tmp_path, api, keys, start=FLOOR - 280 * 60, argv=argv) == 0
    assert api.calls == [] and rec.calls == []  # not Kalshi, not GitHub
    assert list((tmp_path / "data/recorder").iterdir()) == []


def test_the_self_test_uploads_a_made_up_file_and_asks_kalshi_for_nothing(
    rec: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    api = at_feb10(3)
    argv = ("--minutes", "280", "--selftest", "--upload")
    assert run_main(rec, monkeypatch, tmp_path, api, keys, start=JAN5, argv=argv) == 0
    assert api.calls == []
    f = tmp_path / "data/recorder/selftest-77-1.pmrec"
    assert recorder.unseal(f.read_bytes(), keys[0]) == [{"k": "selftest", "t": JAN5}]
    assert rec.calls[-1] == (
        "release",
        "upload",
        "book-recordings-selftest",
        "data/recorder/selftest-77-1.pmrec",
    )
    assert not list((tmp_path / "data/recorder").glob("books-*"))  # nothing the scorer would read
    rec.state.update(fail="upload")
    assert run_main(rec, monkeypatch, tmp_path, api, keys, start=JAN5, argv=argv) == 4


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
