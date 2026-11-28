"""Monte Carlo simulation through the full live-play path (RNG -> stops -> evaluator)."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction

from .config import GameConfig
from .engine import play_round
from .rng import RNG
from .stats import TestResult, chi_square_counts


@dataclass
class SimulationResult:
    spins: int
    n_lines: int
    total_win_credits: int
    sum_sq_credits: int
    hits: int
    max_win_credits: int
    stop_counts: list[Counter]   # base-game reel stops only
    triggers: int = 0
    free_spins: int = 0
    feature_credits: int = 0

    @property
    def rtp(self) -> float:
        return self.total_win_credits / (self.spins * self.n_lines)

    @property
    def std(self) -> float:
        m2 = self.sum_sq_credits / (self.spins * self.n_lines ** 2)
        return math.sqrt(max(0.0, m2 - self.rtp ** 2))

    @property
    def hit_frequency(self) -> float:
        return self.hits / self.spins

    @property
    def rtp_feature(self) -> float:
        return self.feature_credits / (self.spins * self.n_lines)

    def confidence_interval(self, z: float = 2.576) -> tuple[float, float]:
        half = z * self.std / math.sqrt(self.spins)
        return self.rtp - half, self.rtp + half

    def z_score(self, theoretical_rtp: Fraction | float, theoretical_std: float) -> float:
        return (self.rtp - float(theoretical_rtp)) / (theoretical_std / math.sqrt(self.spins))

    def stop_uniformity(self, cfg: GameConfig) -> list[TestResult]:
        out = []
        if not any(self.stop_counts):  # weighted-fill grids draw symbols, not stops
            return out
        lengths = cfg.reel_lengths if hasattr(cfg, "reel_lengths") else [len(r) for r in cfg.fill.reels]
        for i, (c, n) in enumerate(zip(self.stop_counts, lengths)):
            out.append(chi_square_counts(c, n, f"reel {i + 1} stop uniformity"))
        return out


def simulate(cfg: GameConfig, rng: RNG, spins: int, progress=None) -> SimulationResult:
    """Play `spins` paid rounds through the live engine and collect statistics."""
    total = sq = hits = mx = triggers = fspins = fcredits = 0
    stop_counts = [Counter() for _ in range(cfg.n_reels)]
    free_cfg = cfg.free_game() if cfg.free_spins else None
    step = max(1, spins // 100)
    for k in range(spins):
        r = play_round(cfg, rng, free_cfg)
        for c, s in zip(stop_counts, r.base.stops):
            c[s] += 1
        w = r.total_credits
        total += w
        sq += w * w
        if r.free_spins:
            triggers += 1
            fspins += len(r.free_spins)
            fcredits += r.free_credits
        if w or r.free_spins:
            hits += 1
            mx = max(mx, w)
        if progress and (k + 1) % step == 0:
            progress(k + 1, spins)
    return SimulationResult(spins, cfg.n_lines, total, sq, hits, mx, stop_counts, triggers, fspins, fcredits)
