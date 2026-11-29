"""SQLite persistence for sessions, rounds, revealed seeds and the local wallet ledger."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger (
    tx_id    TEXT PRIMARY KEY,
    player   TEXT NOT NULL,
    kind     TEXT NOT NULL,        -- deposit | debit | credit | rollback
    amount   INTEGER NOT NULL,     -- signed effect on balance, minor units
    round_id TEXT,
    ref      TEXT,                 -- rollback: the tx_id it reverses
    created  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ledger_player ON ledger(player);

CREATE TABLE IF NOT EXISTS sessions (
    id            TEXT PRIMARY KEY,
    player        TEXT NOT NULL,
    product       TEXT NOT NULL,
    age           INTEGER,
    started       REAL NOT NULL,
    last_round_at REAL,
    rounds        INTEGER NOT NULL DEFAULT 0,
    total_bet     INTEGER NOT NULL DEFAULT 0,
    total_win     INTEGER NOT NULL DEFAULT 0,
    client_seed   TEXT,
    server_seed   TEXT,            -- hex, secret until rotated
    commitment    TEXT,
    nonce         INTEGER NOT NULL DEFAULT 0,
    active        INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS seeds_revealed (
    session     TEXT NOT NULL,
    commitment  TEXT NOT NULL,
    server_seed TEXT NOT NULL,
    client_seed TEXT NOT NULL,
    nonces_used INTEGER NOT NULL,
    revealed    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS rounds (
    id          TEXT PRIMARY KEY,
    session     TEXT NOT NULL,
    player      TEXT NOT NULL,
    product     TEXT NOT NULL,
    request_id  TEXT,
    status      TEXT NOT NULL,     -- NEW | DEBITED | COMPLETED | VOID
    void_reason TEXT,
    nonce       INTEGER,
    commitment  TEXT,
    line_bet    INTEGER NOT NULL,
    total_bet   INTEGER NOT NULL,
    win         INTEGER,
    config      TEXT NOT NULL,     -- game config fingerprint
    outcome     TEXT,              -- JSON view of the round (stops, windows, wins)
    created     REAL NOT NULL,
    completed   REAL,
    presented   INTEGER NOT NULL DEFAULT 0,
    UNIQUE (session, request_id)
);
CREATE INDEX IF NOT EXISTS rounds_session ON rounds(session, created);

-- slotengine games: player-scope state (persistent progression) per player, product and bet level
CREATE TABLE IF NOT EXISTS player_state (
    player   TEXT NOT NULL,
    product  TEXT NOT NULL,
    line_bet INTEGER NOT NULL,
    state    TEXT NOT NULL,
    updated  REAL NOT NULL,
    PRIMARY KEY (player, product, line_bet)
);

-- progressive jackpot pools per product and bet level (credits)
CREATE TABLE IF NOT EXISTS jackpot_pools (
    product  TEXT NOT NULL,
    line_bet INTEGER NOT NULL,
    tier     TEXT NOT NULL,
    value    INTEGER NOT NULL,
    frac     REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (product, line_bet, tier)
);
CREATE INDEX IF NOT EXISTS rounds_status ON rounds(status);
"""


class Store:
    def __init__(self, path: str | Path = ":memory:"):
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=FULL")
        self._conn.executescript(SCHEMA)
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(rounds)")}
        if "engine" not in cols:   # migration: engine round context (seed, snapshots, decisions)
            self._conn.execute("ALTER TABLE rounds ADD COLUMN engine TEXT")
        self.lock = threading.RLock()

    @contextmanager
    def tx(self):
        """Serialised, atomic transaction."""
        with self.lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def one(self, sql: str, args=()) -> sqlite3.Row | None:
        with self.lock:
            return self._conn.execute(sql, args).fetchone()

    def all(self, sql: str, args=()) -> list[sqlite3.Row]:
        with self.lock:
            return self._conn.execute(sql, args).fetchall()
