"""Tamper-evident game-round audit log (append-only JSON Lines, SHA-256 hash chain).

Each record stores what a lab or regulator needs to reconstruct the round:
config fingerprint, RNG mode, bet, every reel stop, wins, and (provably fair)
the commitment + nonce. ``record_hash = SHA256(canonical JSON without the hash)``
and every record carries the previous record's hash, so editing, deleting or
re-ordering any record breaks the chain from that point on.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Iterator

from .engine import RoundResult

GENESIS = "0" * 64


def _canon(obj: dict[str, Any]) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def round_record(
    result: RoundResult,
    config_fingerprint: str,
    rng_mode: str,
    round_id: str,
    commitment: str | None = None,
    client_seed: str | None = None,
) -> dict[str, Any]:
    o = result.outcome
    return {
        "round_id": round_id,
        "ts": time.time(),
        "config": config_fingerprint,
        "rng": rng_mode,
        "commitment": commitment,
        "client_seed": client_seed,
        "nonce": result.nonce,
        "line_bet": result.line_bet,
        "total_bet": result.total_bet,
        "base_stops": list(o.base.stops),
        "free_stops": [list(s.stops) for s in o.free_spins],
        "multiplier": o.multiplier,
        "win_credits": o.total_credits,
        "win": result.win,
        "capped": o.capped,
    }


class AuditLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._last = GENESIS
        if self.path.exists():
            for rec in self.records():
                self._last = rec["record_hash"]

    def append(self, record: dict[str, Any]) -> dict[str, Any]:
        body = {k: v for k, v in record.items() if k not in ("prev_hash", "record_hash")}
        body["prev_hash"] = self._last
        body["record_hash"] = hashlib.sha256(_canon(body)).hexdigest()
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(body, sort_keys=True) + "\n")
            fh.flush()
        self._last = body["record_hash"]
        return body

    def records(self) -> Iterator[dict[str, Any]]:
        with open(self.path, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    yield json.loads(line)


def verify_chain(path: str | Path) -> tuple[bool, int, str]:
    """Return (ok, records_checked, message)."""
    prev = GENESIS
    n = 0
    if not Path(path).exists():
        return False, 0, "log file not found"
    with open(path, encoding="utf-8") as fh:
        recs = [json.loads(line) for line in fh if line.strip()]
    for n, rec in enumerate(recs, 1):
        claimed = rec.get("record_hash")
        body = {k: v for k, v in rec.items() if k != "record_hash"}
        if body.get("prev_hash") != prev:
            return False, n, f"record {n}: prev_hash does not link to record {n - 1}"
        if hashlib.sha256(_canon(body)).hexdigest() != claimed:
            return False, n, f"record {n}: content altered (hash mismatch)"
        prev = claimed
    return True, n, "chain intact"
