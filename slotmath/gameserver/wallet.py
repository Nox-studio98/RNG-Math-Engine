"""Wallet interface (seamless-wallet style) and a local SQLite implementation.

Every call carries a unique ``tx_id`` and MUST be idempotent: repeating a call
with the same ``tx_id`` returns the same result without moving money twice.
That is what makes retries and crash recovery safe. An operator integration
implements the same four methods against the operator's wallet API.
"""

from __future__ import annotations

import time
from typing import Protocol

from .store import Store


class WalletError(Exception):
    """Transient / unknown failure (network, timeout). Safe to retry with the same tx_id."""


class InsufficientFunds(Exception):
    pass


class Wallet(Protocol):
    def balance(self, player: str) -> int: ...
    def debit(self, player: str, amount: int, tx_id: str, round_id: str) -> int: ...
    def credit(self, player: str, amount: int, tx_id: str, round_id: str) -> int: ...
    def rollback(self, player: str, tx_id: str, round_id: str) -> int: ...


class LocalWallet:
    """Ledger in the game database. Balance = sum of signed ledger amounts."""

    def __init__(self, store: Store):
        self.store = store

    def balance(self, player: str) -> int:
        row = self.store.one("SELECT COALESCE(SUM(amount), 0) AS b FROM ledger WHERE player = ?", (player,))
        return int(row["b"])

    def _apply(self, player: str, kind: str, amount: int, tx_id: str, round_id: str | None, ref: str | None = None) -> int:
        if amount < 0:
            raise ValueError("amount must be non-negative")
        with self.store.tx() as c:
            if c.execute("SELECT 1 FROM ledger WHERE tx_id = ?", (tx_id,)).fetchone():
                pass  # idempotent replay
            else:
                bal = c.execute("SELECT COALESCE(SUM(amount), 0) FROM ledger WHERE player = ?", (player,)).fetchone()[0]
                signed = -amount if kind == "debit" else amount
                if bal + signed < 0:
                    raise InsufficientFunds(f"balance {bal} < {amount}")
                c.execute(
                    "INSERT INTO ledger (tx_id, player, kind, amount, round_id, ref, created) VALUES (?,?,?,?,?,?,?)",
                    (tx_id, player, kind, signed, round_id, ref, time.time()),
                )
        return self.balance(player)

    def deposit(self, player: str, amount: int, tx_id: str) -> int:
        return self._apply(player, "deposit", amount, tx_id, None)

    def debit(self, player: str, amount: int, tx_id: str, round_id: str) -> int:
        return self._apply(player, "debit", amount, tx_id, round_id)

    def credit(self, player: str, amount: int, tx_id: str, round_id: str) -> int:
        return self._apply(player, "credit", amount, tx_id, round_id)

    def rollback(self, player: str, tx_id: str, round_id: str) -> int:
        """Reverse a debit if it was applied; no-op otherwise. Idempotent."""
        orig = self.store.one("SELECT amount FROM ledger WHERE tx_id = ? AND kind = 'debit'", (tx_id,))
        if orig is None:
            return self.balance(player)
        return self._apply(player, "rollback", -int(orig["amount"]), f"rb:{tx_id}", round_id, ref=tx_id)
