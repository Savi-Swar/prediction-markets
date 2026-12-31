"""Recorder for Kalshi order books (public endpoints, no account).

What it does: every `cadence_s` it asks `GET /markets/orderbooks` for a fixed sample of
markets and appends each book, as served, to an hourly file. Each file is compressed and
encrypted to the public key in `data_static/recorder_public_key.txt` before it leaves the
process, so a recording cannot be read without the private key, which is kept outside git.

Rules that hold whatever the config says:

- **Floor.** No request names a market closing before `FLOOR_CLOSE_UTC`. Q1-F and Q3-F are
  pinned to markets closing 2026-11-01 to 2027-01-31 and say nothing is requested for that
  window before their runs. Every listing request carries `min_close_ts >= floor`, every row
  that comes back is checked, and a row below the floor stops the job before any book is asked
  for (`FloorViolation`).
- **Start.** No request of any kind is made before `FLOOR_CLOSE_UTC` either. A market listed
  to close after the floor can close early (on 2026-12-30 every one of 24,000 listed markets
  had `can_close_early` true), and one that closed early in January would then be inside the
  forward window after its book had been asked for. From the floor on no market can close
  before it. A job that ends before the floor exits at once; one that spans it waits for it.
- **Sample.** An event is in the sample if `event_hash(event_ticker) < sample_fraction`. The
  hash is of the ticker alone, so the sample does not depend on prices, volume or time.
- **Window set.** Sampled, active, non-combo markets closing from `lead_min_s` to `lead_max_s`
  ahead. If there are more than `max_markets`, whole events are left out from the highest hash
  down, and the hash of the first event left out (the cut) is written with the selection, so a
  later analysis can keep to the events no selection ever cut.
- **No reading.** Nothing here computes a statistic from a book. The process keeps counts
  (requests, books, bytes, failures) and nothing else outside the encrypted file.
"""

from __future__ import annotations

import hashlib
import json
import lzma
import os
import struct
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from prediction_markets.http import USER_AGENT
from prediction_markets.kalshi import BASE, parse_ts

FLOOR_CLOSE_UTC = "2027-02-01T00:00:00Z"
CONFIG_PATH = Path("data_static/recorder.json")
PUBLIC_KEY_PATH = Path("data_static/recorder_public_key.txt")
MAGIC = b"PMREC1\n"
PAGE = 1000
MAX_PAGES = 400

Params = Sequence[tuple[str, Any]]
Get = Callable[[str, Params], Any]


class FloorViolation(RuntimeError):
    """A listing returned a market closing before the floor, or a request was about to go out
    before the start: stop before asking for any book."""


class NetCapReached(RuntimeError):
    """The job has downloaded its byte cap."""


@dataclass(frozen=True)
class Config:
    sample_fraction: float
    max_markets: int
    cadence_s: int
    lead_min_s: int
    lead_max_s: int
    batch: int
    rate_per_s: float
    discovery_every_s: int
    chunk_s: int
    job_net_cap_bytes: int
    week_net_cap_bytes: int
    week_store_cap_bytes: int
    week_asset_cap: int


def load_config(path: Path = CONFIG_PATH) -> Config:
    return Config(**json.loads(path.read_text()))


def floor_ts() -> float:
    return parse_ts(FLOOR_CLOSE_UTC)


def event_hash(event_ticker: str) -> float:
    """A number in [0, 1) fixed by the event ticker alone."""
    return int.from_bytes(hashlib.sha256(event_ticker.encode()).digest()[:8], "big") / 2**64


def in_sample(event_ticker: str, fraction: float) -> bool:
    return event_hash(event_ticker) < fraction


# ---------------------------------------------------------------- HTTP


@dataclass
class Http:
    """Uncached GETs with a rate limit, a few retries and a byte cap. Never raises on a bad
    response: the caller gets None and the failure is counted."""

    rate_per_s: float
    net_cap_bytes: int
    base: str = BASE
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    client: Any = None
    net_bytes: int = 0
    requests: int = 0
    failures: dict[str, int] = field(default_factory=dict)
    _last: float = -1e18

    def __post_init__(self) -> None:
        if self.client is None:
            self.client = httpx.Client(
                timeout=30.0, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
            )

    def get(self, path: str, params: Params) -> Any:
        for attempt in range(3):
            if self.net_bytes >= self.net_cap_bytes:
                raise NetCapReached(f"{self.net_bytes} bytes downloaded, cap {self.net_cap_bytes}")
            wait = self._last + 1.0 / self.rate_per_s - self.clock()
            if wait > 0:
                self.sleep(wait)
            self._last = self.clock()
            self.requests += 1
            try:
                r = self.client.get(self.base + path, params=list(params))
                self.net_bytes += int(r.num_bytes_downloaded)
                if r.status_code == 200:
                    return r.json()
                why = f"http_{r.status_code}"
            except (httpx.HTTPError, ValueError) as e:
                why = type(e).__name__
            self.failures[why] = self.failures.get(why, 0) + 1
            if attempt < 2:
                self.sleep(2.0 * (attempt + 1))
        return None


# ---------------------------------------------------------------- which markets


def list_markets(get: Get, lo: float, hi: float, max_pages: int = MAX_PAGES) -> list[dict[str, Any]] | None:
    """Non-combo markets closing in [lo, hi], structural fields only. None if a page failed
    or held a row without a ticker, an event or a readable close time.

    Raises FloorViolation, before returning anything, if any row closes before the floor.
    """
    floor = floor_ts()
    if lo < floor:
        raise FloorViolation(f"listing asked from {lo}, below the floor {floor}")
    out: dict[str, dict[str, Any]] = {}
    cursor = ""
    for _ in range(max_pages):
        params: list[tuple[str, Any]] = [
            ("min_close_ts", int(lo)),
            ("max_close_ts", int(hi)),
            ("mve_filter", "exclude"),
            ("limit", PAGE),
        ]
        if cursor:
            params.append(("cursor", cursor))
        body = get("/markets", params)
        if body is None:
            return None
        rows = body.get("markets", [])
        page: list[dict[str, Any]] = []
        malformed = False
        for m in rows:
            try:
                row = {
                    "ticker": m["ticker"],
                    "event_ticker": m["event_ticker"],
                    "close_ts": parse_ts(m["close_time"]),
                    "status": m.get("status", ""),
                }
                combo = bool(m.get("mve_collection_ticker"))
            except (KeyError, TypeError, ValueError, AttributeError):
                malformed = True
                continue
            if not (isinstance(row["ticker"], str) and isinstance(row["event_ticker"], str)):
                malformed = True
            elif row["close_ts"] < floor:
                raise FloorViolation("a listed market closes before the floor: the close-time filter failed")
            elif not combo:
                page.append(row)
        if malformed:  # a row that cannot be checked against the floor: use nothing from this listing
            return None
        out.update({m["ticker"]: m for m in page if lo <= m["close_ts"] <= hi})
        cursor = body.get("cursor") or ""
        if not cursor or not rows:
            break
    return list(out.values())


def _ordered(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda m: (event_hash(m["event_ticker"]), m["ticker"]))


@dataclass(frozen=True)
class Selection:
    markets: list[dict[str, Any]]
    cut: float | None = None  # hash of the first sampled event left out by max_markets, if any
    listed: int = 0  # non-combo markets listed in the lead range (a count; no price is kept)
    sampled: int = 0  # of those, the active markets of sampled events, before any cut

    def head(self) -> dict[str, Any]:
        return {"cut": self.cut, "listed": self.listed, "sampled": self.sampled}


def discover(get: Get, now: float, cfg: Config) -> Selection | None:
    """The markets to poll until the next discovery (the window set)."""
    floor = floor_ts()
    if now < floor:
        raise FloorViolation("a listing was about to be asked for before the start")
    lo, hi = max(now + cfg.lead_min_s, floor), now + cfg.lead_max_s
    window: list[dict[str, Any]] = []
    cut: float | None = None
    n_listed = n_sampled = 0
    if lo <= hi:
        listed = list_markets(get, lo, hi)
        if listed is None:
            return None
        window = _ordered(
            m for m in listed if m["status"] == "active" and in_sample(m["event_ticker"], cfg.sample_fraction)
        )
        n_listed, n_sampled = len(listed), len(window)
        if len(window) > cfg.max_markets:  # leave out whole events, highest hash first
            cut = event_hash(window[cfg.max_markets]["event_ticker"])
            window = [m for m in window if event_hash(m["event_ticker"]) < cut]
    return Selection([{**m, "set": "window"} for m in window], cut, n_listed, n_sampled)


def poll_books(
    get: Get, selection: list[dict[str, Any]], cfg: Config, now: Callable[[], float]
) -> tuple[list[dict[str, Any]], list[str]]:
    """One cycle: every selected market's book as served, and the tickers that failed."""
    floor = floor_ts()
    records: list[dict[str, Any]] = []
    failed: list[str] = []
    sets = {m["ticker"]: m["set"] for m in selection if m["close_ts"] >= floor}
    tickers = list(sets)
    for i in range(0, len(tickers), cfg.batch):
        part = tickers[i : i + cfg.batch]
        if now() < floor:
            raise FloorViolation("a book was about to be asked for before the start")
        body = get("/markets/orderbooks", [("tickers", t) for t in part])
        t = now()
        got = {ob.get("ticker"): ob for ob in (body or {}).get("orderbooks", [])}
        for tk in part:
            ob = got.get(tk)
            if ob is None:
                failed.append(tk)
                continue
            book = ob.get("orderbook_fp") or {}
            records.append(
                {
                    "k": "book",
                    "t": round(t, 3),
                    "ticker": tk,
                    "set": sets[tk],
                    "yes": book.get("yes_dollars", []),
                    "no": book.get("no_dollars", []),
                }
            )
    return records, failed


# ---------------------------------------------------------------- files nobody can read yet


def encrypt(data: bytes, public_key_pem: bytes) -> bytes:
    """MAGIC, the RSA-OAEP-wrapped AES key, a nonce, then AES-256-GCM of `data`."""
    pub = serialization.load_pem_public_key(public_key_pem)
    if not isinstance(pub, rsa.RSAPublicKey):
        raise ValueError("the recorder key must be an RSA public key")
    key, nonce = AESGCM.generate_key(bit_length=256), os.urandom(12)
    oaep = padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None)
    wrapped = pub.encrypt(key, oaep)
    return MAGIC + struct.pack(">H", len(wrapped)) + wrapped + nonce + AESGCM(key).encrypt(nonce, data, MAGIC)


def decrypt(blob: bytes, private_key_pem: bytes) -> bytes:
    """The inverse of `encrypt`. Needs the private key, which is not in this repository."""
    if not blob.startswith(MAGIC):
        raise ValueError("not a recorder file")
    priv = serialization.load_pem_private_key(private_key_pem, password=None)
    if not isinstance(priv, rsa.RSAPrivateKey):
        raise ValueError("the recorder key must be an RSA private key")
    off = len(MAGIC)
    (n,) = struct.unpack(">H", blob[off : off + 2])
    wrapped, rest = blob[off + 2 : off + 2 + n], blob[off + 2 + n :]
    oaep = padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None)
    key = priv.decrypt(wrapped, oaep)
    return AESGCM(key).decrypt(rest[:12], rest[12:], MAGIC)


def seal(records: list[dict[str, Any]], public_key_pem: bytes) -> bytes:
    lines = "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records)
    return encrypt(lzma.compress(lines.encode(), preset=6), public_key_pem)


def unseal(blob: bytes, private_key_pem: bytes) -> list[dict[str, Any]]:
    text = lzma.decompress(decrypt(blob, private_key_pem)).decode()
    return [json.loads(ln) for ln in text.splitlines()]


# ---------------------------------------------------------------- the loop


@dataclass
class Summary:
    """Counts only. Nothing in here comes from inside a book."""

    started: float = 0.0
    ended: float = 0.0
    cycles: int = 0
    cycles_with_a_book: int = 0
    books: int = 0
    failed_books: int = 0
    discoveries: int = 0
    discoveries_failed: int = 0
    selected_window: int = 0
    discoveries_cut: int = 0
    listed_last: int = 0
    sampled_last: int = 0
    chunks: list[dict[str, Any]] = field(default_factory=list)
    stopped: str = ""

    def exit_code(self) -> int:
        if self.stopped == "floor_violation":
            return 3
        if self.stopped == "before_start":
            return 0
        if self.cycles_with_a_book == 0:
            return 2
        return 0


def chunk_name(start: float, run_tag: str, seq: int) -> str:
    return f"books-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(start))}-{run_tag}-{seq:03d}.pmrec"


def run(
    cfg: Config,
    get: Get,
    public_key_pem: bytes,
    sink: Callable[[str, bytes, float], None],
    *,
    seconds: float,
    run_tag: str,
    now: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
) -> Summary:
    """Record for `seconds`, polling on multiples of `cadence_s` so overlapping jobs agree."""
    s = Summary(started=now())
    end = s.started + seconds
    floor = floor_ts()
    if end <= floor:  # the whole job is before the start: no request of any kind
        s.stopped, s.ended = "before_start", now()
        return s
    while now() < floor:  # the job that spans the start waits for it, however the clock wakes
        sleep(floor - now())
    selection: list[dict[str, Any]] = []
    head: dict[str, Any] = Selection([]).head()
    records: list[dict[str, Any]] = []
    chunk_start, seq, next_discovery = now(), 0, 0.0

    def flush() -> None:
        nonlocal records, chunk_start, seq  # selection and head are read, not rebound
        if any(r["k"] != "sel" for r in records):
            blob = seal(records, public_key_pem)
            name = chunk_name(chunk_start, run_tag, seq)
            sink(name, blob, chunk_start)
            s.chunks.append(
                {
                    "name": name,
                    "bytes": len(blob),
                    "sha256": hashlib.sha256(blob).hexdigest(),
                    "records": len(records),
                }
            )
            seq += 1
        records, chunk_start = [], now()
        if selection:  # every file names the markets its books belong to
            records.append({"k": "sel", "t": round(chunk_start, 3), **head, "markets": selection})

    try:
        while True:
            t = now()
            if t >= next_discovery:
                s.discoveries += 1
                found = discover(get, t, cfg)
                if found is None:
                    s.discoveries_failed += 1
                else:
                    selection, head = found.markets, found.head()
                    s.selected_window = len(selection)
                    s.discoveries_cut += found.cut is not None
                    s.listed_last, s.sampled_last = found.listed, found.sampled
                    records.append({"k": "sel", "t": round(t, 3), **head, "markets": selection})
                next_discovery = t + cfg.discovery_every_s
            tick = (int(now() // cfg.cadence_s) + 1) * cfg.cadence_s if s.cycles else now()
            if tick >= end:
                break
            if tick > now():
                sleep(tick - now())
            t0 = now()
            if int(t0 // cfg.chunk_s) != int(chunk_start // cfg.chunk_s):
                flush()  # one file per clock hour
            books, failed = poll_books(get, selection, cfg, now)
            s.cycles += 1
            s.cycles_with_a_book += bool(books)
            s.books += len(books)
            s.failed_books += len(failed)
            records += books
            records.append(
                {"k": "cycle", "t0": round(t0, 3), "t1": round(now(), 3), "n": len(books), "failed": failed}
            )
    except FloorViolation:
        s.stopped = "floor_violation"
    except NetCapReached:
        s.stopped = "net_cap"
    flush()
    s.ended = now()
    return s
