"""Exact math for a whole game round: base spin + free-spin feature (with retriggers).

Model (all values in units of total bet)
---------------------------------------
A free spin pays ``X = multiplier * win`` and awards ``N = award(scatters)``
further spins (0 if retrigger is off). Let ``G`` be the total paid by one free
spin plus everything it retriggers. Then ``G = X + G_1 + ... + G_N`` with the
``G_j`` i.i.d. copies of ``G`` independent of ``(X, N)``. Taking expectations:

    E[G]   = E[X] / (1 - E[N])
    E[G^2] = (E[X^2] + 2 E[XN] E[G] + E[N(N-1)] E[G]^2) / (1 - E[N])

The round total is ``Y = X0 + G_1 + ... + G_N0``, with (X0, N0) from the base spin:

    E[Y]   = E[X0] + E[N0] E[G]
    E[Y^2] = E[X0^2] + 2 E[X0 N0] E[G] + E[N0] E[G^2] + E[N0(N0-1)] E[G]^2

(X, N) and (X0, N0) are taken from the exact joint full-cycle distributions, so
every quantity is an exact rational number. The process terminates with
probability 1 iff E[N] < 1, which is checked.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction
from functools import cached_property

from .analysis import FullCycleResult, analytic, full_cycle, scatter_distribution
from .capped import CappedResult, capped_distribution
from .config import GameConfig


@dataclass(frozen=True)
class _Moments:
    ex: Fraction
    ex2: Fraction
    exn: Fraction
    en: Fraction
    enn1: Fraction
    p_trigger: Fraction


def _moments(fc: FullCycleResult, award, multiplier: int, n_lines: int) -> _Moments:
    ex = ex2 = exn = en = enn1 = Fraction(0)
    trig = 0
    for (sc, w), cnt in fc.joint.items():
        x = Fraction(w * multiplier, n_lines)
        n = award(sc)
        ex += x * cnt
        ex2 += x * x * cnt
        exn += x * n * cnt
        en += n * cnt
        enn1 += n * (n - 1) * cnt
        if n:
            trig += cnt
    c = fc.cycle
    return _Moments(ex / c, ex2 / c, exn / c, en / c, enn1 / c, Fraction(trig, c))


@dataclass
class GameMath:
    cfg: GameConfig
    base: FullCycleResult
    free: FullCycleResult | None

    @classmethod
    def compute(cls, cfg: GameConfig, progress=None) -> "GameMath":
        base = full_cycle(cfg, progress=progress)
        free = None
        if cfg.free_spins is not None:
            free_cfg = cfg.free_game()
            free = base if free_cfg.reels == cfg.reels else full_cycle(free_cfg, progress=progress)
        return cls(cfg, base, free)

    # ------------------------------------------------------------ internals
    def _base_m(self) -> _Moments:
        fs = self.cfg.free_spins
        award = fs.award if fs else (lambda _: 0)
        return _moments(self.base, award, 1, self.cfg.n_lines)

    def _free_m(self) -> _Moments | None:
        fs = self.cfg.free_spins
        if fs is None or self.free is None:
            return None
        award = fs.award if fs.retrigger else (lambda _: 0)
        return _moments(self.free, award, fs.multiplier, self.cfg.n_lines)

    def _g(self) -> tuple[Fraction, Fraction]:
        f = self._free_m()
        if f is None:
            return Fraction(0), Fraction(0)
        if f.en >= 1:
            raise ValueError(f"expected retriggers per free spin = {float(f.en):.4f} >= 1: feature never ends")
        eg = f.ex / (1 - f.en)
        eg2 = (f.ex2 + 2 * f.exn * eg + f.enn1 * eg * eg) / (1 - f.en)
        return eg, eg2

    # ---------------------------------------------------------------- public
    @property
    def rtp_base(self) -> Fraction:
        return self._base_m().ex

    @property
    def rtp_feature(self) -> Fraction:
        return self._base_m().en * self._g()[0]

    @property
    def rtp(self) -> Fraction:
        return self.rtp_base + self.rtp_feature

    @property
    def second_moment(self) -> Fraction:
        b = self._base_m()
        eg, eg2 = self._g()
        return b.ex2 + 2 * b.exn * eg + b.en * eg2 + b.enn1 * eg * eg

    @property
    def variance(self) -> Fraction:
        return self.second_moment - self.rtp ** 2

    @property
    def std(self) -> float:
        return math.sqrt(self.variance)

    @property
    def trigger_probability(self) -> Fraction:
        return self._base_m().p_trigger

    @property
    def hit_frequency(self) -> Fraction:
        """P(round pays anything or triggers the feature)."""
        fs = self.cfg.free_spins
        hit = sum(n for (sc, w), n in self.base.joint.items() if w > 0 or (fs and fs.award(sc)))
        return Fraction(hit, self.base.cycle)

    @property
    def expected_free_spins_per_trigger(self) -> Fraction:
        b, f = self._base_m(), self._free_m()
        if f is None or b.p_trigger == 0:
            return Fraction(0)
        return (b.en / b.p_trigger) / (1 - f.en)

    @property
    def expected_feature_win(self) -> Fraction:
        """Average total feature win per trigger, x total bet."""
        b = self._base_m()
        if b.p_trigger == 0:
            return Fraction(0)
        return self.rtp_feature / b.p_trigger

    # ------------------------------------------------- max win cap (if any)
    @cached_property
    def capped(self) -> CappedResult | None:
        """Distribution of the paid round win under the max win cap (None if uncapped)."""
        if self.cfg.cap_credits is None:
            return None
        return capped_distribution(self.cfg, self.base, self.free, self.cfg.cap_credits)

    @property
    def rtp_paid(self) -> float:
        """RTP actually paid: after the max win cap if there is one, else the exact RTP."""
        return self.capped.rtp if self.capped else float(self.rtp)

    @property
    def std_paid(self) -> float:
        return self.capped.std if self.capped else self.std

    def volatility_index(self, z: float = 1.96) -> float:
        return z * self.std_paid

    def spins_for_precision(self, half_width: float = 0.001, z: float = 2.576) -> int:
        return math.ceil((z * self.std_paid / half_width) ** 2)


def analytic_rtp(cfg: GameConfig) -> Fraction:
    """Independent RTP using only symbol counts (no full-cycle enumeration)."""
    base = analytic(cfg)
    fs = cfg.free_spins
    if fs is None:
        return base.rtp
    c = cfg.cycle
    en0 = Fraction(sum(fs.award(k) * n for k, n in scatter_distribution(cfg).items()), c)
    free_cfg = cfg.free_game()
    free = analytic(free_cfg)
    enf = (
        Fraction(sum(fs.award(k) * n for k, n in scatter_distribution(free_cfg).items()), free_cfg.cycle)
        if fs.retrigger
        else Fraction(0)
    )
    return base.rtp + en0 * fs.multiplier * free.rtp / (1 - enf)
