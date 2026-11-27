"""Reference (pure Python) spin evaluator — the code path used for live play.

The vectorised full-cycle evaluator in ``analysis.py`` is an independent
re-implementation of the same rules; the test suite checks they agree.
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import GameConfig


@dataclass(frozen=True)
class LineWin:
    line: int          # 0-based payline index
    symbol: str        # symbol paid (the wild itself for a pure-wild win)
    count: int         # number of consecutive reels from the left
    credits: int       # pay in line-bet units


@dataclass(frozen=True)
class SpinOutcome:
    stops: tuple[int, ...]
    window: list[list[str]]
    line_wins: tuple[LineWin, ...]
    scatter_count: int
    scatter_credits: int   # in line-bet units (already x n_lines)

    @property
    def line_credits(self) -> int:
        return sum(w.credits for w in self.line_wins)

    @property
    def total_credits(self) -> int:
        """Total win in line-bet units. Multiply by line bet for money."""
        return self.line_credits + self.scatter_credits


def evaluate_line(cfg: GameConfig, symbols: list[str] | tuple[str, ...]) -> tuple[int, str | None, int]:
    """Return (credits, paid_symbol, count) for one payline's symbols, left to right."""
    wild, scatter = cfg.wild, cfg.scatter
    target: str | None = None
    lead_wilds = 0
    run = 0
    for sym in symbols:
        if wild is not None and sym == wild:
            run += 1
            if target is None:
                lead_wilds += 1
            continue
        if sym == scatter:
            break
        if target is None:
            target = sym
            run += 1
            continue
        if sym == target:
            run += 1
        else:
            break

    wild_pay = cfg.line_pay(wild, lead_wilds) if wild is not None and lead_wilds else 0
    sub_pay = cfg.line_pay(target, run) if target is not None else 0
    if sub_pay >= wild_pay and sub_pay > 0:
        return sub_pay, target, run
    if wild_pay > 0:
        return wild_pay, wild, lead_wilds
    return 0, None, 0


def evaluate_spin(cfg: GameConfig, stops: tuple[int, ...] | list[int]) -> SpinOutcome:
    stops = tuple(stops)
    window = cfg.window(stops)
    wins = []
    for j, line in enumerate(cfg.paylines):
        credits, sym, count = evaluate_line(cfg, [window[r][i] for i, r in enumerate(line)])
        if credits:
            wins.append(LineWin(j, sym, count, credits))  # type: ignore[arg-type]
    sc = 0
    if cfg.scatter is not None:
        sc = sum(row.count(cfg.scatter) for row in window)
    sc_credits = cfg.scatter_pays.get(sc, 0) * cfg.n_lines
    return SpinOutcome(stops, window, tuple(wins), sc, sc_credits)
