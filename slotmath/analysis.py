"""Exact game math.

Two independent methods, both using integer arithmetic (no floating point):

1. ``analytic`` — RTP from symbol counts.
   Each payline takes exactly one cell from every reel. Because a reel stop is
   uniform over a circular strip, each cell's symbol has the strip's symbol
   distribution, and reels are independent. So every payline has the same pay
   distribution, which a small dynamic program over reels computes exactly.
   Scatters: per-reel distribution of scatter count in the window, convolved.

2. ``full_cycle`` — brute force over every reel-stop combination
   (``prod(len(strip))`` outcomes, each equally likely) using the live-play
   evaluator (via a lookup table). This gives the exact distribution of total
   win per spin, and so exact RTP, hit frequency, variance and max win.

RTP from (1) and (2) must match **exactly** (as fractions). Any difference
means a bug in the evaluator or in the math.
"""

from __future__ import annotations

import itertools
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from fractions import Fraction

import numpy as np

from .config import GameConfig
from .evaluator import evaluate_line


# ============================================================ analytic method
@dataclass
class AnalyticResult:
    cycle: int
    rtp_lines: Fraction
    rtp_scatter: Fraction
    line_hit_probability: Fraction          # P(a given payline pays > 0)
    scatter_distribution: dict[int, int]    # scatter count -> # of combos
    contributions: dict[tuple[str, int], tuple[int, int]] = field(default_factory=dict)
    # (symbol, count) -> (combos per line, pay)

    @property
    def rtp(self) -> Fraction:
        return self.rtp_lines + self.rtp_scatter


def _resolve(cfg: GameConfig, target: str | None, lead: int, run: int) -> tuple[int, str | None, int]:
    wild_pay = cfg.line_pay(cfg.wild, lead) if cfg.wild is not None and lead else 0
    sub_pay = cfg.line_pay(target, run) if target is not None else 0
    if sub_pay >= wild_pay and sub_pay > 0:
        return sub_pay, target, run
    if wild_pay > 0:
        return wild_pay, cfg.wild, lead
    return 0, None, 0


def analytic(cfg: GameConfig) -> AnalyticResult:
    counts = [Counter(strip) for strip in cfg.reels]
    lengths = cfg.reel_lengths
    rest = [1] * (cfg.n_reels + 1)  # rest[i] = product of lengths[i:]
    for i in range(cfg.n_reels - 1, -1, -1):
        rest[i] = rest[i + 1] * lengths[i]

    outcome: dict[tuple[int, str | None, int], int] = defaultdict(int)
    # alive state: (target symbol or None, leading wilds, run length) -> combos
    states: dict[tuple[str | None, int, int], int] = {(None, 0, 0): 1}
    for i in range(cfg.n_reels):
        nxt: dict[tuple[str | None, int, int], int] = defaultdict(int)
        for (target, lead, run), w in states.items():
            for sym, c in counts[i].items():
                wc = w * c
                if cfg.wild is not None and sym == cfg.wild:
                    nxt[(target, lead + (target is None), run + 1)] += wc
                elif sym == cfg.scatter or (target is not None and sym != target):
                    outcome[_resolve(cfg, target, lead, run)] += wc * rest[i + 1]
                else:  # first non-wild symbol, or continues the run
                    nxt[(sym, lead, run + 1)] += wc
        states = nxt
    for (target, lead, run), w in states.items():
        outcome[_resolve(cfg, target, lead, run)] += w

    cycle = cfg.cycle
    assert sum(outcome.values()) == cycle, "line DP lost probability mass"

    line_total = sum(pay * n for (pay, _, _), n in outcome.items())
    hits = sum(n for (pay, _, _), n in outcome.items() if pay > 0)
    contrib: dict[tuple[str, int], tuple[int, int]] = {}
    for (pay, sym, cnt), n in outcome.items():
        if pay > 0:
            contrib[(sym, cnt)] = (n, pay)  # type: ignore[index]

    sc_dist = scatter_distribution(cfg)
    sc_total = sum(cfg.scatter_pays.get(k, 0) * n for k, n in sc_dist.items())

    return AnalyticResult(
        cycle=cycle,
        rtp_lines=Fraction(line_total, cycle),       # E[line pay]/line bet == lines RTP
        rtp_scatter=Fraction(sc_total, cycle),       # scatter pays are x total bet already
        line_hit_probability=Fraction(hits, cycle),
        scatter_distribution=dict(sc_dist),
        contributions=contrib,
    )


def scatter_distribution(cfg: GameConfig) -> dict[int, int]:
    """Exact number of full-cycle combos showing k scatters in the window."""
    dist = {0: 1}
    if cfg.scatter is None:
        return {0: cfg.cycle}
    for strip in cfg.reels:
        n = len(strip)
        per_reel = Counter(
            sum(strip[(s + r) % n] == cfg.scatter for r in range(cfg.rows)) for s in range(n)
        )
        new: dict[int, int] = defaultdict(int)
        for a, wa in dist.items():
            for b, wb in per_reel.items():
                new[a + b] += wa * wb
        dist = dict(new)
    return dist


# ========================================================== full-cycle method
@dataclass
class FullCycleResult:
    """Exact outcome distribution of ONE spin (no feature continuation)."""

    cycle: int
    n_lines: int
    joint: dict[tuple[int, int], int]  # (scatter count, win in credits) -> # combos

    @property
    def distribution(self) -> dict[int, int]:
        """Total win in credits (line-bet units) -> # combos."""
        d: dict[int, int] = defaultdict(int)
        for (_, w), n in self.joint.items():
            d[w] += n
        return dict(d)

    # ---- exact moments, in units of TOTAL bet ----
    @property
    def rtp(self) -> Fraction:
        s = sum(w * n for (_, w), n in self.joint.items())
        return Fraction(s, self.cycle * self.n_lines)

    @property
    def second_moment(self) -> Fraction:
        s = sum(w * w * n for (_, w), n in self.joint.items())
        return Fraction(s, self.cycle * self.n_lines * self.n_lines)

    @property
    def variance(self) -> Fraction:
        return self.second_moment - self.rtp ** 2

    @property
    def std(self) -> float:
        return math.sqrt(self.variance)

    @property
    def hit_frequency(self) -> Fraction:
        return Fraction(self.cycle - self.distribution.get(0, 0), self.cycle)

    @property
    def max_win(self) -> Fraction:
        return Fraction(max(w for _, w in self.joint), self.n_lines)

    @property
    def max_win_combos(self) -> int:
        top = max(w for _, w in self.joint)
        return sum(n for (_, w), n in self.joint.items() if w == top)

    def volatility_index(self, z: float = 1.96) -> float:
        return z * self.std

    def spins_for_precision(self, half_width: float = 0.001, z: float = 2.576) -> int:
        """Spins needed so a simulated RTP lands within ±half_width of the true RTP
        with the given confidence (default 99%)."""
        return math.ceil((z * self.std / half_width) ** 2)

    def bands(self, edges=(0, 1, 2, 5, 10, 20, 50, 100, 500, 1000)) -> list[tuple[str, Fraction, Fraction]]:
        """(label, probability, RTP contribution) per win band in x total bet."""
        out = []
        lim = [Fraction(e) for e in edges] + [None]
        groups: dict[int, list[int]] = defaultdict(lambda: [0, 0])  # type: ignore[assignment]
        for w, n in self.distribution.items():
            x = Fraction(w, self.n_lines)
            if w == 0:
                idx = -1
            else:
                idx = 0
                while lim[idx + 1] is not None and x >= lim[idx + 1]:
                    idx += 1
            g = groups[idx]
            g[0] += n
            g[1] += w * n
        if -1 in groups:
            out.append(("no win", Fraction(groups[-1][0], self.cycle), Fraction(0)))
        for idx in range(len(edges)):
            if idx not in groups:
                continue
            lo, hi = edges[idx], (edges[idx + 1] if idx + 1 < len(edges) else None)
            label = f"(0, {hi})x" if lo == 0 else (f"[{lo}, {hi})x" if hi else f">= {lo}x")
            n, s = groups[idx]
            out.append((label, Fraction(n, self.cycle), Fraction(s, self.cycle * self.n_lines)))
        return out


def _line_lut(cfg: GameConfig, sym_ids: dict[str, int]) -> np.ndarray:
    """Pay for every possible symbol tuple, computed with the live evaluator."""
    k, r = len(sym_ids), cfg.n_reels
    size = k ** r
    if size > 20_000_000:
        raise ValueError(f"symbol lookup table too large ({k}^{r}); full cycle not supported")
    symbols = list(sym_ids)
    lut = np.zeros(size, dtype=np.int64)
    # key = sum(id_i * k**i)
    for idx, combo in enumerate(itertools.product(range(k), repeat=r)):
        tup = [symbols[c] for c in reversed(combo)]  # product() varies last fastest -> reel 0 is lowest digit
        pay, _, _ = evaluate_line(cfg, tup)
        lut[idx] = pay
    return lut


def full_cycle(cfg: GameConfig, chunk: int = 1 << 18, progress=None) -> FullCycleResult:
    sym_ids = {s: i for i, s in enumerate(cfg.symbols)}
    k = len(sym_ids)
    lut = _line_lut(cfg, sym_ids)
    R, rows = cfg.n_reels, cfg.rows
    # windows[i][stop, row] -> symbol id
    windows = [
        np.array([[sym_ids[strip[(s + r) % len(strip)]] for r in range(rows)] for s in range(len(strip))], dtype=np.int64)
        for strip in cfg.reels
    ]
    sc_id = sym_ids.get(cfg.scatter, -1) if cfg.scatter else -1
    sc_counts = [(w == sc_id).sum(axis=1) for w in windows]
    max_sc = R * rows
    sc_pay = np.array([cfg.scatter_pays.get(c, 0) * cfg.n_lines for c in range(max_sc + 1)], dtype=np.int64)
    weights = [k ** i for i in range(R)]

    # split reels into an outer (python loop) prefix and a vectorised suffix
    lengths = cfg.reel_lengths
    split = R
    inner = 1
    while split > 0 and inner * lengths[split - 1] <= chunk:
        split -= 1
        inner *= lengths[split]
    split = max(split, 0)
    inner_shape = lengths[split:]
    inner_idx = np.indices(inner_shape).reshape(len(inner_shape), -1) if inner_shape else np.zeros((0, 1), dtype=np.int64)

    inner_keys = []
    for line in cfg.paylines:
        key = np.zeros(inner_idx.shape[1], dtype=np.int64)
        for j, i in enumerate(range(split, R)):
            key += windows[i][inner_idx[j], line[i]] * weights[i]
        inner_keys.append(key)
    inner_sc = np.zeros(inner_idx.shape[1], dtype=np.int64)
    for j, i in enumerate(range(split, R)):
        inner_sc += sc_counts[i][inner_idx[j]]

    base = max_sc + 1
    hist = np.zeros(1, dtype=np.int64)
    outer_ranges = [range(n) for n in lengths[:split]]
    total_outer = math.prod(lengths[:split]) if split else 1
    for done, outer in enumerate(itertools.product(*outer_ranges)):
        sc = inner_sc + sum(int(sc_counts[i][s]) for i, s in enumerate(outer))
        win = sc_pay[sc]
        for line, ik in zip(cfg.paylines, inner_keys):
            okey = sum(int(windows[i][s, line[i]]) * weights[i] for i, s in enumerate(outer))
            win = win + lut[ik + okey]
        b = np.bincount(win * base + sc)
        if len(b) > len(hist):
            hist = np.concatenate([hist, np.zeros(len(b) - len(hist), dtype=np.int64)])
        hist[: len(b)] += b
        if progress:
            progress(done + 1, total_outer)

    joint = {(int(k % base), int(k // base)): int(n) for k, n in enumerate(hist) if n}
    assert sum(joint.values()) == cfg.cycle
    return FullCycleResult(cfg.cycle, cfg.n_lines, joint)
