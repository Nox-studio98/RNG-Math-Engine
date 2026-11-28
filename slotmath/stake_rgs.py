"""Local Stake Engine RGS emulator, for testing a Stake frontend against exported books.

It implements the endpoints a Stake frontend calls (references: stake-engine/rgs-api.md):

    POST /wallet/authenticate   {sessionID, language}
    POST /wallet/balance        {sessionID}
    POST /wallet/play           {sessionID, amount, mode, currency}
    POST /wallet/end-round      {sessionID}
    POST /bet/event             {sessionID, event}
    GET  /bet/replay/{game}/{version}/{mode}/{event}

Money is integers with 6 decimals (1_000_000 = 1.00). A book is chosen by weight
from the mode's lookup table with the OS CSPRNG (cumulative weights + binary
search), as the real RGS does. Balances live in memory (demo wallet).

This is a development tool, not the real RGS: check every behaviour against
Stake's staging environment before submitting.
"""

from __future__ import annotations

import bisect
import csv
import json
import mimetypes
import secrets
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


MONEY = 1_000_000
DEFAULT_BET_LEVELS = [100_000, 200_000, 500_000, 1_000_000, 2_000_000, 5_000_000, 10_000_000, 20_000_000,
                      50_000_000, 100_000_000, 250_000_000, 500_000_000, 1_000_000_000]


class RGSError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass
class Mode:
    """Books are decompressed once to a cache file; only byte offsets stay in memory."""

    name: str
    cost: float
    ids: list[int]          # book ids with weight > 0, in LUT order
    cum: list[int]          # cumulative weights - 1 (for bisect)
    total: int
    path: Path              # uncompressed cache .jsonl
    offsets: dict[int, int]  # book id -> byte offset

    def book(self, book_id: int) -> dict[str, Any]:
        with open(self.path, "rb") as fh:
            fh.seek(self.offsets[book_id])
            return json.loads(fh.readline())

    def pick(self) -> dict[str, Any]:
        x = secrets.randbelow(self.total)
        return self.book(self.ids[bisect.bisect_right(self.cum, x)])


def _cache_books(src: Path, cache_dir: Path) -> tuple[Path, dict[int, int]]:
    cache_dir.mkdir(exist_ok=True)
    dst = cache_dir / (src.name[:-4] if src.name.endswith(".zst") else src.name)
    offsets: dict[int, int] = {}
    fresh = dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime
    if not fresh:
        if src.suffix == ".zst":
            import zstandard

            with open(src, "rb") as fi, open(dst, "wb") as fo:
                zstandard.ZstdDecompressor().copy_stream(fi, fo)
        else:
            dst.write_bytes(src.read_bytes())
    with open(dst, "rb") as fh:
        pos = 0
        for line in fh:
            if line.strip():
                # ids are written first: {"id":123,...
                head = line[:40].decode("ascii", "ignore")
                bid = int(head.split(":", 1)[1].split(",", 1)[0])
                offsets[bid] = pos
            pos += len(line)
    return dst, offsets


@dataclass
class Session:
    balance: int
    currency: str = "USD"
    round: dict[str, Any] | None = None
    last_event: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)


class StakeRGS:
    def __init__(self, export_dir: str | Path, start_balance: int = 1_000 * MONEY, game_id: str = "local"):
        self.dir = Path(export_dir)
        self.game_id = game_id
        self.start_balance = start_balance
        index = json.loads((self.dir / "index.json").read_text())
        self.modes: dict[str, Mode] = {}
        for m in index["modes"]:
            path, offsets = _cache_books(self.dir / m["events"], self.dir / ".rgs_cache")
            ids, cum, t = [], [], 0
            with open(self.dir / m["weights"], newline="") as fh:
                for row in csv.reader(fh):
                    if row and int(row[1]) > 0:
                        t += int(row[1])
                        ids.append(int(row[0]))
                        cum.append(t - 1)  # x in [cum[i-1]+1, cum[i]] -> book i via bisect_right
            self.modes[m["name"]] = Mode(m["name"], float(m["cost"]), ids, cum, t, path, offsets)
        self.sessions: dict[str, Session] = {}
        self.lock = threading.Lock()

    def _session(self, sid: str | None) -> Session:
        if not sid:
            raise RGSError("ERR_IS", "invalid session")
        with self.lock:
            if sid not in self.sessions:
                self.sessions[sid] = Session(self.start_balance)
            return self.sessions[sid]

    def _bal(self, s: Session) -> dict[str, Any]:
        return {"amount": s.balance, "currency": s.currency}

    # ------------------------------------------------------------- API
    def authenticate(self, body: dict) -> dict:
        s = self._session(body.get("sessionID"))
        return {
            "balance": self._bal(s),
            "round": s.round,
            "config": {
                "gameID": self.game_id,
                "minBet": DEFAULT_BET_LEVELS[0], "maxBet": DEFAULT_BET_LEVELS[-1], "stepBet": 10_000,
                "defaultBetLevel": 1_000_000, "betLevels": DEFAULT_BET_LEVELS,
                "betModes": {name: {"cost": m.cost} for name, m in self.modes.items()},
            },
        }

    def balance(self, body: dict) -> dict:
        return {"balance": self._bal(self._session(body.get("sessionID")))}

    def play(self, body: dict) -> dict:
        s = self._session(body.get("sessionID"))
        mode = self.modes.get(body.get("mode") or "base")
        if mode is None:
            raise RGSError("ERR_VAL", f"unknown mode {body.get('mode')}")
        amount = body.get("amount")
        if not isinstance(amount, int) or amount not in DEFAULT_BET_LEVELS:
            raise RGSError("ERR_VAL", "amount must be one of config.betLevels")
        with self.lock:
            if s.round and s.round.get("active"):
                raise RGSError("ERR_VAL", "previous round still active: call /wallet/end-round")
            debit = int(round(amount * mode.cost))
            if s.balance < debit:
                raise RGSError("ERR_IPB", "insufficient balance")
            s.balance -= debit
            book = mode.pick()
            payout = book["payoutMultiplier"] / 100
            s.round = {"betID": secrets.randbelow(10**12), "amount": amount, "payout": int(round(amount * payout)),
                       "payoutMultiplier": payout, "costMultiplier": mode.cost, "active": payout > 0,
                       "mode": mode.name, "event": str(book["id"]), "state": book["events"]}
            s.history.append({"mode": mode.name, "event": book["id"], "amount": amount, "payout": payout})
            return {"balance": self._bal(s), "round": s.round}

    def end_round(self, body: dict) -> dict:
        s = self._session(body.get("sessionID"))
        with self.lock:
            r = s.round
            if r and r.get("active"):
                s.balance += r["payout"]
                r["active"] = False
            return {"balance": self._bal(s)}

    def bet_event(self, body: dict) -> dict:
        s = self._session(body.get("sessionID"))
        s.last_event = str(body.get("event"))
        return {"event": s.last_event}

    def replay(self, mode: str, event: str) -> dict:
        try:
            b = self.modes[mode].book(int(event))
        except (KeyError, ValueError):
            raise RGSError("ERR_VAL", "unknown replay event", 404)
        return {"payoutMultiplier": b["payoutMultiplier"] / 100, "costMultiplier": self.modes[mode].cost,
                "state": b["events"]}


def make_handler(rgs: StakeRGS, frontend: Path | None):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, obj) -> None:
            self._send(status, json.dumps(obj).encode(), "application/json")

        def do_OPTIONS(self):
            self._send(204, b"", "text/plain")

        def do_POST(self):
            path = urlparse(self.path).path.rstrip("/")
            routes = {"/wallet/authenticate": rgs.authenticate, "/wallet/balance": rgs.balance,
                      "/wallet/play": rgs.play, "/wallet/end-round": rgs.end_round, "/bet/event": rgs.bet_event}
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n <= 65536 else {}
                if path not in routes:
                    raise RGSError("ERR_VAL", "unknown endpoint", 404)
                self._json(200, routes[path](body))
            except RGSError as e:
                self._json(e.status, {"error": e.code, "message": e.message})
            except (ValueError, TypeError):
                self._json(400, {"error": "ERR_VAL", "message": "invalid request"})

        def do_GET(self):
            parts = [p for p in urlparse(self.path).path.split("/") if p]
            if parts[:2] == ["bet", "replay"] and len(parts) == 6:
                try:
                    return self._json(200, rgs.replay(parts[4], parts[5]))
                except RGSError as e:
                    return self._json(e.status, {"error": e.code, "message": e.message})
            if frontend is None:
                return self._send(404, b"no frontend configured (--frontend)", "text/plain")
            rel = "/".join(parts) or "index.html"
            target = (frontend / rel).resolve()
            if frontend.resolve() not in target.parents or not target.is_file():
                target = frontend / "index.html" if "." not in rel.rsplit("/", 1)[-1] else None
                if target is None or not target.is_file():
                    return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            self._send(200, target.read_bytes(), ctype)

    return H


def serve_rgs(export_dir: str | Path, host: str = "127.0.0.1", port: int = 8100, frontend: str | Path | None = None,
              tls: tuple[str, str] | None = None) -> ThreadingHTTPServer:
    rgs = StakeRGS(export_dir)
    httpd = ThreadingHTTPServer((host, port), make_handler(rgs, Path(frontend) if frontend else None))
    if tls:
        import ssl

        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(*tls)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    httpd.rgs = rgs  # type: ignore[attr-defined]
    return httpd
