"""Game configuration: reel strips, paylines, paytable — with strict validation.

Units
-----
All pays are integers so every calculation stays exact:

* ``paytable[symbol][count]`` is a multiple of the **line bet**.
* ``scatter_pays[count]`` is a multiple of the **total bet**
  (total bet = line bet x number of paylines).

Internally a win is measured in *credits* where 1 credit = 1 line bet, so a
scatter pay of ``m`` is worth ``m * n_lines`` credits.

Rules implemented by the evaluator
----------------------------------
* Reel ``i`` stopping at index ``s`` shows ``strip[(s + r) % len(strip)]`` on
  row ``r`` (circular strip, row 0 is the top row).
* Line wins pay left to right, starting on reel 1, consecutive reels only.
* The wild substitutes for every symbol except the scatter.
* A line pays only its single highest win: max(pure-wild run, substituted run).
* Scatters pay anywhere in the window, by total count, times total bet.
* Line wins and the scatter win are added together.

Free spins (optional ``free_spins`` block)
------------------------------------------
* ``awards[k]`` free spins are awarded when ``k`` scatters land (base game, and
  in free spins too if ``retrigger`` is true).
* Every free spin win (lines and scatter) is multiplied by ``multiplier``.
* Free spins play at the triggering line bet, on ``reels`` if given, otherwise
  on the base reels.

Max win cap (optional ``max_win_x``)
------------------------------------
* A round (base spin + all free spins) pays at most ``max_win_x`` x total bet.
  When the cap is reached the round ends immediately (remaining free spins are
  forfeited) and exactly the cap is paid.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any


class ConfigError(ValueError):
    """Raised when a game configuration is mathematically or structurally invalid."""


@dataclass(frozen=True)
class FreeSpins:
    awards: dict[int, int]                       # scatter count -> free spins awarded
    multiplier: int = 1
    retrigger: bool = True
    reels: tuple[tuple[str, ...], ...] | None = None

    def award(self, scatter_count: int) -> int:
        return self.awards.get(scatter_count, 0)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "awards": {str(k): v for k, v in sorted(self.awards.items())},
            "multiplier": self.multiplier,
            "retrigger": self.retrigger,
        }
        if self.reels is not None:
            d["reels"] = [list(s) for s in self.reels]
        return d


@dataclass(frozen=True)
class GameConfig:
    name: str
    rows: int
    reels: tuple[tuple[str, ...], ...]
    paylines: tuple[tuple[int, ...], ...]
    paytable: dict[str, dict[int, int]]
    wild: str | None = None
    scatter: str | None = None
    scatter_pays: dict[int, int] = field(default_factory=dict)
    free_spins: FreeSpins | None = None
    max_win_x: int | None = None  # round win cap, x total bet (None = uncapped)

    # ------------------------------------------------------------------ build
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "GameConfig":
        try:
            cfg = cls(
                name=str(data["name"]),
                rows=int(data["rows"]),
                reels=tuple(tuple(str(s) for s in strip) for strip in data["reels"]),
                paylines=tuple(tuple(int(r) for r in line) for line in data["paylines"]),
                paytable={
                    str(sym): {int(k): int(v) for k, v in pays.items()}
                    for sym, pays in data["paytable"].items()
                },
                wild=data.get("wild"),
                scatter=data.get("scatter"),
                scatter_pays={int(k): int(v) for k, v in data.get("scatter_pays", {}).items()},
                free_spins=_parse_free_spins(data.get("free_spins")),
                max_win_x=int(data["max_win_x"]) if data.get("max_win_x") is not None else None,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ConfigError(f"malformed config: {exc!r}") from exc
        cfg.validate()
        return cfg

    @classmethod
    def load(cls, path: str | Path) -> "GameConfig":
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "rows": self.rows,
            "reels": [list(s) for s in self.reels],
            "paylines": [list(l) for l in self.paylines],
            "paytable": {s: {str(k): v for k, v in sorted(p.items())} for s, p in sorted(self.paytable.items())},
            "wild": self.wild,
            "scatter": self.scatter,
            "scatter_pays": {str(k): v for k, v in sorted(self.scatter_pays.items())},
            **({"free_spins": self.free_spins.to_dict()} if self.free_spins else {}),
            **({"max_win_x": self.max_win_x} if self.max_win_x is not None else {}),
        }

    # ------------------------------------------------------------- properties
    @property
    def n_reels(self) -> int:
        return len(self.reels)

    @property
    def n_lines(self) -> int:
        return len(self.paylines)

    @property
    def reel_lengths(self) -> tuple[int, ...]:
        return tuple(len(s) for s in self.reels)

    @property
    def cycle(self) -> int:
        """Number of equally likely reel-stop combinations (the full cycle)."""
        n = 1
        for length in self.reel_lengths:
            n *= length
        return n

    @property
    def symbols(self) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for strip in self.reels:
            for s in strip:
                seen.setdefault(s, None)
        for s in self.paytable:
            seen.setdefault(s, None)
        return tuple(seen)

    def free_game(self) -> "GameConfig":
        """The game played during free spins (its own reels if configured).
        Multiplier and awards stay on ``self.free_spins``."""
        if self.free_spins is None:
            raise ValueError("game has no free spins")
        reels = self.free_spins.reels if self.free_spins.reels is not None else self.reels
        return replace(self, name=self.name + " [free spins]", reels=reels, free_spins=None)

    @property
    def cap_credits(self) -> int | None:
        """Round win cap in credits (line-bet units)."""
        return None if self.max_win_x is None else self.max_win_x * self.n_lines

    def line_pay(self, symbol: str, count: int) -> int:
        return self.paytable.get(symbol, {}).get(count, 0)

    def fingerprint(self) -> str:
        """SHA-256 of the canonical config. Lock this value in certification docs:
        any change to strips, lines or pays changes the hash."""
        canon = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canon.encode()).hexdigest()

    # ------------------------------------------------------------- validation
    def validate(self) -> None:
        errors: list[str] = []
        if self.rows < 1:
            errors.append("rows must be >= 1")
        if self.n_reels < 1:
            errors.append("at least one reel required")
        for i, strip in enumerate(self.reels):
            if len(strip) < self.rows:
                errors.append(f"reel {i + 1}: strip length {len(strip)} < rows {self.rows}")
        if not self.paylines:
            errors.append("at least one payline required")
        seen_lines: set[tuple[int, ...]] = set()
        for j, line in enumerate(self.paylines):
            if len(line) != self.n_reels:
                errors.append(f"payline {j + 1}: has {len(line)} positions, expected {self.n_reels}")
            if any(not 0 <= r < self.rows for r in line):
                errors.append(f"payline {j + 1}: row index out of range 0..{self.rows - 1}")
            if line in seen_lines:
                errors.append(f"payline {j + 1}: duplicate of an earlier payline")
            seen_lines.add(line)

        strip_symbols = {s for strip in self.reels for s in strip}
        for sym, pays in self.paytable.items():
            if sym == self.scatter:
                errors.append(f"scatter '{sym}' must not appear in the line paytable (use scatter_pays)")
            for count, pay in pays.items():
                if not 1 <= count <= self.n_reels:
                    errors.append(f"paytable {sym}: count {count} outside 1..{self.n_reels}")
                if pay < 0:
                    errors.append(f"paytable {sym}: negative pay {pay}")
            if sym not in strip_symbols:
                errors.append(f"paytable symbol '{sym}' never appears on any reel")

        if self.wild is not None:
            if self.wild not in strip_symbols:
                errors.append(f"wild '{self.wild}' never appears on any reel")
            if self.wild == self.scatter:
                errors.append("wild and scatter must be different symbols")
        if self.scatter is not None:
            if self.scatter not in strip_symbols:
                errors.append(f"scatter '{self.scatter}' never appears on any reel")
            max_sc = self.n_reels * self.rows
            for count, pay in self.scatter_pays.items():
                if not 1 <= count <= max_sc:
                    errors.append(f"scatter_pays: count {count} outside 1..{max_sc}")
                if pay < 0:
                    errors.append(f"scatter_pays: negative pay {pay}")
        elif self.scatter_pays:
            errors.append("scatter_pays given but no scatter symbol defined")

        if self.max_win_x is not None and self.max_win_x < 1:
            errors.append("max_win_x must be >= 1")

        fs = self.free_spins
        if fs is not None:
            if self.scatter is None:
                errors.append("free_spins require a scatter symbol")
            if fs.multiplier < 1:
                errors.append("free_spins.multiplier must be >= 1")
            if not fs.awards or any(v < 1 for v in fs.awards.values()):
                errors.append("free_spins.awards must map scatter counts to >= 1 spins")
            if any(not 1 <= k <= self.n_reels * self.rows for k in fs.awards):
                errors.append("free_spins.awards: scatter count out of range")
            if fs.reels is not None:
                if len(fs.reels) != self.n_reels:
                    errors.append("free_spins.reels must have one strip per reel")
                elif any(len(s) < self.rows for s in fs.reels):
                    errors.append("free_spins.reels: strip shorter than rows")

        if errors:
            raise ConfigError("invalid game config:\n  - " + "\n  - ".join(errors))

    def warnings(self) -> list[str]:
        """Design issues that are legal but usually unintended."""
        out: list[str] = []
        if self.scatter is not None:
            for i, strip in enumerate(self.reels):
                n = len(strip)
                for s in range(n):
                    window = [strip[(s + r) % n] for r in range(self.rows)]
                    if window.count(self.scatter) > 1:
                        out.append(f"reel {i + 1}: more than one scatter can show in one window (stop {s})")
                        break
        for sym, pays in self.paytable.items():
            ordered = [pays[k] for k in sorted(pays)]
            if ordered != sorted(ordered):
                out.append(f"paytable {sym}: pays are not non-decreasing in count")
        return out

    def window(self, stops: tuple[int, ...] | list[int]) -> list[list[str]]:
        """Visible symbols as window[row][reel]."""
        if len(stops) != self.n_reels:
            raise ValueError("one stop per reel required")
        cols = []
        for strip, s in zip(self.reels, stops):
            n = len(strip)
            if not 0 <= s < n:
                raise ValueError(f"stop {s} outside 0..{n - 1}")
            cols.append([strip[(s + r) % n] for r in range(self.rows)])
        return [[cols[i][r] for i in range(self.n_reels)] for r in range(self.rows)]


def _parse_free_spins(d: dict[str, Any] | None) -> FreeSpins | None:
    if not d:
        return None
    reels = d.get("reels")
    return FreeSpins(
        awards={int(k): int(v) for k, v in d["awards"].items()},
        multiplier=int(d.get("multiplier", 1)),
        retrigger=bool(d.get("retrigger", True)),
        reels=tuple(tuple(str(s) for s in strip) for strip in reels) if reels else None,
    )
