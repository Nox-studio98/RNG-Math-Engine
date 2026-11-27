"""Round-win distribution with a max win cap (numerical, high precision).

With a cap C (credits) the paid amount is ``min(Y, C)`` where Y is the uncapped
round win. That equals the engine's rule "stop the round when the cap is
reached and pay C", because wins are non-negative. A cap has no closed form like
the branching formulas in ``gamemath``, so we compute the full distribution of
Y on 0..C, with every value >= C folded into bucket C:

    G = sum_n  X_n (*) G^{*n}       (one free spin + everything it retriggers)
    Y = sum_n  B_n (*) G^{*n}       (base spin + its awarded free spins)

``X_n`` / ``B_n`` are the sub-distributions of a free / base spin's credits
together with award n, taken from the exact full-cycle joint distributions. The
fixed point for G is reached by iteration: generation k carries mass
~ E[N]^k. Convolutions use FFT in float64, so results are accurate to about
1e-12 rather than exact rationals. ``tests/test_capped.py`` checks that a very
high cap reproduces the exact uncapped RTP.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .analysis import FullCycleResult


def _sub_dists(fc: FullCycleResult, award, mult: int, C: int) -> dict[int, np.ndarray]:
    out: dict[int, np.ndarray] = {}
    for (sc, w), cnt in fc.joint.items():
        n = award(sc)
        arr = out.setdefault(n, np.zeros(C + 1))
        arr[min(w * mult, C)] += cnt / fc.cycle
    return out


class _Conv:
    def __init__(self, C: int):
        self.C = C
        size = 1
        while size < 2 * (C + 1):
            size <<= 1
        self.size = size

    def __call__(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        C = self.C
        fa = np.fft.rfft(a[:C], self.size)
        fb = np.fft.rfft(b[:C], self.size)
        low = np.fft.irfft(fa * fb, self.size)[:C]
        np.clip(low, 0.0, None, out=low)
        res = np.empty(C + 1)
        res[:C] = low
        res[C] = max(0.0, a.sum() * b.sum() - low.sum())
        return res


def _powers(g: np.ndarray, ns, conv: _Conv) -> dict[int, np.ndarray]:
    C = conv.C
    delta = np.zeros(C + 1)
    delta[0] = 1.0
    out = {0: delta}
    cur, k = delta, 0
    for n in sorted(set(ns)):
        while k < n:
            cur = conv(cur, g)
            k += 1
        out[n] = cur
    return out


@dataclass
class CappedResult:
    cap_credits: int
    n_lines: int
    pmf: np.ndarray  # pmf[v] = P(paid round win = v credits), v = 0..C

    @property
    def rtp(self) -> float:
        v = np.arange(len(self.pmf), dtype=np.float64)
        return float((v * self.pmf).sum() / self.n_lines)

    @property
    def second_moment(self) -> float:
        v = np.arange(len(self.pmf), dtype=np.float64)
        return float((v * v * self.pmf).sum() / self.n_lines ** 2)

    @property
    def std(self) -> float:
        return float(np.sqrt(max(0.0, self.second_moment - self.rtp ** 2)))

    @property
    def p_max_win(self) -> float:
        return float(self.pmf[-1])


def capped_distribution(cfg, base: FullCycleResult, free: FullCycleResult | None,
                        cap_credits: int, tol: float = 1e-15, max_iter: int = 500) -> CappedResult:
    C = cap_credits
    conv = _Conv(C)
    fs = cfg.free_spins
    no_award = lambda _: 0  # noqa: E731
    base_sub = _sub_dists(base, fs.award if fs else no_award, 1, C)
    if fs is None or free is None:
        g = np.zeros(C + 1)
        g[0] = 1.0
    else:
        free_sub = _sub_dists(free, fs.award if fs.retrigger else no_award, fs.multiplier, C)
        g = np.zeros(C + 1)
        g[0] = 1.0  # generation 0: nothing
        for _ in range(max_iter):
            pw = _powers(g, free_sub.keys(), conv)
            new = np.zeros(C + 1)
            for n, xn in free_sub.items():
                new += xn if n == 0 else conv(xn, pw[n])
            diff = np.abs(new - g).max()
            g = new
            if diff < tol:
                break
        else:
            raise ValueError("free-spin distribution did not converge (E[retriggers] too close to 1?)")
    pw = _powers(g, base_sub.keys(), conv)
    y = np.zeros(C + 1)
    for n, bn in base_sub.items():
        y += bn if n == 0 else conv(bn, pw[n])
    return CappedResult(C, cfg.n_lines, y)
