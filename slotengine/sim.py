"""Monte Carlo math for engine games (parallel, reproducible).

* RTP = total paid / total wagered, where wagered = rounds x bet x mode cost + paid extras
  (paid respins). Decisions follow ``policy`` (default: the game's ``policy``, else the first
  option, e.g. "collect" for gamble), so state the policy next to the RTP.
* ``player`` scope state (persistent progression) is carried from round to round inside
  each worker, like one long player session per worker; the long-run RTP includes it.
* Progressive pools start at their seed, grow by each round's contribution and reset to the
  seed when won: the RTP includes jackpot payouts.
"""

from __future__ import annotations

import math
import os
import random
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any

from .runtime import Game, play_round

BANDS = (0, 1, 2, 5, 10, 20, 50, 100, 500, 1000, 5000, 10000)


class FastRNG:
    """Simulation-only RNG: unbiased ``randrange`` on Mersenne Twister. Never for live play."""

    def __init__(self, seed: int):
        self._r = random.Random(seed)

    def randbelow(self, n: int) -> int:
        return self._r.randrange(n)


def _band(x: float) -> int:
    for i in range(len(BANDS) - 1, -1, -1):
        if x >= BANDS[i]:
            return i
    return 0


def _pools(game: Game) -> tuple[dict[str, int], list]:
    seeds, contrib = {}, []
    for p in game.plugins():
        amounts = (p.spec.get("amounts") or {}) if p.key == "jackpot" else (p.spec.get("jackpots") or {})
        for t, a in amounts.items():
            if isinstance(a, dict):
                seeds[t] = int(a.get("pool", 0))
                contrib.append((t, int(a.get("contribution_ppm", 0))))
    return seeds, contrib


def _worker(args) -> dict[str, Any]:
    spec, seed, n, mode, policy = args
    game = Game(spec)
    rng = FastRNG(seed)
    cost = float(game.modes[mode].get("cost", 1))
    bet = game.bet_credits
    pool_seed, contrib = _pools(game)
    pool = dict(pool_seed)
    pool_frac = {t: 0.0 for t in pool}
    persist: dict = {}
    st: dict[str, Any] = {"n": n, "sum": 0, "sumsq": 0, "wager": 0, "hits": 0, "base": 0, "max": 0, "cap": 0,
                          "spins": 0, "features": Counter(), "band_n": Counter(), "band_sum": Counter(),
                          "jackpots": Counter(), "extra": 0}
    for _ in range(n):
        r = play_round(game, rng, mode=mode, policy=policy, persist=persist, pool=pool)
        persist = r.persist
        w = r.total_credits
        wager = bet * cost + r.extra_cost
        st["sum"] += w
        st["sumsq"] += w * w
        st["wager"] += wager
        st["extra"] += r.extra_cost
        st["base"] += r.base_credits
        st["spins"] += r.spins
        if w:
            st["hits"] += 1
        st["max"] = max(st["max"], w)
        st["cap"] += r.max_win_reached
        for f in set(r.features):
            st["features"][f] += 1
        k = _band(w / (bet * cost)) if w else -1
        st["band_n"][k] += 1
        st["band_sum"][k] += w
        for t, ppm in contrib:                       # pool grows by the bet's contribution
            pool_frac[t] += bet * cost * ppm / 1e6
            whole = int(pool_frac[t])
            pool[t] += whole
            pool_frac[t] -= whole
        for j in r.jackpots:
            st["jackpots"][j["tier"]] += 1
            if j.get("pool"):
                pool[j["tier"]] = pool_seed.get(j["tier"], 0)
    for k in ("features", "band_n", "band_sum", "jackpots"):
        st[k] = {str(a): b for a, b in st[k].items()}
    return st


@dataclass
class EngineStats:
    game: str
    fingerprint: str
    mode: str
    cost: float
    rounds: int
    seed: int
    bet_credits: int
    sum: int
    sumsq: int
    wager: float
    hits: int
    base: int
    max_credits: int
    cap_hits: int
    spins: int
    extra: int = 0
    features: dict[str, int] = field(default_factory=dict)
    band_n: dict[str, int] = field(default_factory=dict)
    band_sum: dict[str, int] = field(default_factory=dict)
    jackpots: dict[str, int] = field(default_factory=dict)
    policy: dict = field(default_factory=dict)
    seconds: float = 0.0

    @property
    def rtp(self) -> float:
        return self.sum / self.wager

    rtp_paid = rtp

    @property
    def std(self) -> float:
        unit = self.bet_credits * self.cost
        m = self.sum / self.rounds / unit
        m2 = self.sumsq / self.rounds / unit ** 2
        return math.sqrt(max(0.0, m2 - m * m))

    std_paid = std
    capped = None

    @property
    def hit_frequency(self) -> float:
        return self.hits / self.rounds

    @property
    def rtp_base(self) -> float:
        return self.base / self.wager

    @property
    def rtp_feature(self) -> float:
        return (self.sum - self.base) / self.wager

    @property
    def trigger_probability(self) -> float:
        return max(self.features.values(), default=0) / self.rounds

    def ci(self, z: float = 2.576) -> tuple[float, float]:
        h = self.half_width(z)
        return self.rtp - h, self.rtp + h

    def half_width(self, z: float = 2.576) -> float:
        return z * self.std / math.sqrt(self.rounds)

    def volatility_index(self, z: float = 1.96) -> float:
        return z * self.std

    def spins_for_precision(self, half_width: float = 0.001, z: float = 2.576) -> int:
        return math.ceil((z * self.std / half_width) ** 2)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def simulate(game: Game | dict, rounds: int, seed: int = 1, workers: int | None = None, mode: str = "base",
             policy: dict | None = None, progress=None) -> EngineStats:
    game = game if isinstance(game, Game) else Game(game)
    spec = game.spec
    pol = policy if policy is not None else (game.policy or {"*": "first"})
    workers = workers or os.cpu_count() or 1
    chunk = max(1, min(100_000, math.ceil(rounds / (workers * 4))))
    jobs, left, k = [], rounds, 0
    while left > 0:
        n = min(chunk, left)
        jobs.append((spec, seed * 1_000_003 + k, n, mode, pol))
        left -= n
        k += 1
    agg: dict[str, Any] = {}
    t0 = time.time()
    done = 0
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for part in ex.map(_worker, jobs):
            for key, v in part.items():
                if isinstance(v, dict):
                    tgt = agg.setdefault(key, Counter())
                    for a, b in v.items():
                        tgt[a] += b
                elif key == "max":
                    agg[key] = max(agg.get(key, 0), v)
                else:
                    agg[key] = agg.get(key, 0) + v
            done += part["n"]
            if progress:
                progress(done, rounds)
    return EngineStats(game.name, game.fingerprint(), mode, float(game.modes[mode].get("cost", 1)), agg["n"], seed,
                       game.bet_credits, agg["sum"], agg["sumsq"], agg["wager"], agg["hits"], agg["base"], agg["max"],
                       agg["cap"], agg["spins"], agg["extra"], dict(agg.get("features", {})), dict(agg.get("band_n", {})),
                       dict(agg.get("band_sum", {})), dict(agg.get("jackpots", {})), pol, round(time.time() - t0, 1))
