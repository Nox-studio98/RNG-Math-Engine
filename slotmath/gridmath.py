"""Math for grid games (cluster / anywhere / ways / lines, with cascades).

Two methods:

* **Exact** (reels fill, small cycle, no persistent multiplier): every stop
  combination is played through the live engine, including its whole cascade
  (a reels-fill spin draws only the stops, so the spin is a pure function of
  them). That gives the exact joint distribution of (scatters, win) per spin.
  The free-spin feature is then exact via the branching formulas in
  ``gamemath``, and a max win cap via ``capped``. RTP is an exact fraction.

* **Monte Carlo** (everything else: big boards such as 7x7 / 8x8, weighted
  fill, persistent multipliers): whole rounds are played through the live
  engine in parallel worker processes. Each worker has its own seed, so a run is
  reproducible. The report gives RTP with a confidence interval, std dev, hit
  frequency, feature stats, cascade stats, win bands and per-symbol
  contributions. This is the standard method labs accept for games whose exact
  cycle cannot be enumerated. State the number of rounds and the CI in the
  submission.

Simulation RNG: ``random.Random`` (Mersenne Twister) with ``randrange``, which is
unbiased. It is fast, and fine for estimating math. Live play always uses the
CSPRNG or provably-fair stream.
"""

from __future__ import annotations

import itertools
import json
import math
import os
import random
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .analysis import FullCycleResult
from .gamemath import GameMath
from .grid import GridConfig, play_grid_round, play_grid_spin

EXACT_LIMIT = 3_000_000
BAND_EDGES = (0, 1, 2, 5, 10, 20, 50, 100, 500, 1000, 5000)
CACHE_DIR = Path(__file__).resolve().parent.parent / "math_cache"


class FastRNG:
    """Simulation-only RNG (unbiased randrange on Mersenne Twister)."""

    def __init__(self, seed: int):
        self._r = random.Random(seed)

    def randbelow(self, n: int) -> int:
        return self._r.randrange(n)


class _FixedStops:
    def __init__(self, stops):
        self._it = iter(stops)

    def randbelow(self, n: int) -> int:
        return next(self._it)


# ------------------------------------------------------------- exact method
def _enum_chunk(args) -> dict[tuple[int, int], int]:
    cfg_dict, first = args
    cfg = GridConfig.from_dict(cfg_dict)
    joint: dict[tuple[int, int], int] = defaultdict(int)
    ranges = [range(len(r)) for r in cfg.fill.reels[1:]]
    for rest in itertools.product(*ranges):
        s = play_grid_spin(cfg, _FixedStops((first, *rest)))
        joint[(s.scatter_count, s.total_credits)] += 1
    return dict(joint)


def grid_full_cycle(cfg: GridConfig, workers: int | None = None) -> FullCycleResult:
    if cfg.fill.kind != "reels":
        raise ValueError("exact enumeration needs reels fill")
    d = cfg.to_dict()
    jobs = [(d, s) for s in range(len(cfg.fill.reels[0]))]
    joint: dict[tuple[int, int], int] = defaultdict(int)
    with ProcessPoolExecutor(max_workers=workers or os.cpu_count()) as ex:
        for part in ex.map(_enum_chunk, jobs):
            for k, v in part.items():
                joint[k] += v
    assert sum(joint.values()) == cfg.cycle
    return FullCycleResult(cfg.cycle, cfg.n_lines, dict(joint))


def exact_possible(cfg: GridConfig, limit: int = EXACT_LIMIT) -> bool:
    if (cfg.fill.kind != "reels" or cfg.cycle is None or cfg.cycle > limit or cfg.persistent_multiplier
            or cfg.max_free_spins is not None    # a spin cap breaks the closed-form branching math
            or cfg.mult_symbol is not None):     # multiplier values are extra RNG draws, not stops
        return False
    if cfg.free_spins:
        f = cfg.free_game()
        if f.fill.kind != "reels" or f.cycle > limit:
            return False
    return True


def grid_exact(cfg: GridConfig, workers: int | None = None) -> GameMath:
    base = grid_full_cycle(cfg, workers)
    free = None
    if cfg.free_spins:
        f = cfg.free_game()
        free = base if (f.fill == cfg.fill and f.cascade_multipliers == cfg.cascade_multipliers) else grid_full_cycle(f, workers)
    return GameMath(cfg, base, free)  # type: ignore[arg-type]


# ------------------------------------------------------------- Monte Carlo
def _band(x: float) -> int:
    for i in range(len(BAND_EDGES) - 1, -1, -1):
        if x >= BAND_EDGES[i]:
            return i
    return 0


def _sim_worker(args) -> dict[str, Any]:
    cfg_dict, seed, n = args
    cfg = GridConfig.from_dict(cfg_dict)
    free_cfg = cfg.free_game() if cfg.free_spins else None
    rng = FastRNG(seed)
    bet = cfg.bet_credits
    st: dict[str, Any] = {"n": n, "sum": 0, "sumsq": 0, "hits": 0, "base_sum": 0, "feat_sum": 0, "triggers": 0,
                          "free_spins": 0, "max": 0, "cap_hits": 0, "cascades": 0, "base_casc_hist": Counter(),
                          "band_n": Counter(), "band_sum": Counter(), "sym_base": Counter(), "scatter_base": 0}
    for _ in range(n):
        r = play_grid_round(cfg, rng, free_cfg)
        w = r.total_credits
        st["sum"] += w
        st["sumsq"] += w * w
        b = r.base
        st["base_sum"] += min(b.total_credits, w)
        st["scatter_base"] += b.scatter_credits
        for step in b.steps:
            for win in step.wins:
                st["sym_base"][win.symbol] += win.base_credits * step.multiplier
        st["cascades"] += len(b.steps)
        st["base_casc_hist"][min(len(b.steps), 10)] += 1
        if r.free_spins:
            st["triggers"] += 1
            st["free_spins"] += len(r.free_spins)
            st["feat_sum"] += w - min(b.total_credits, w)
        if w or r.free_spins:
            st["hits"] += 1
        if w > st["max"]:
            st["max"] = w
        if r.max_win_reached:
            st["cap_hits"] += 1
        k = _band(w / bet) if w else -1
        st["band_n"][k] += 1
        st["band_sum"][k] += w
    for key in ("base_casc_hist", "band_n", "band_sum", "sym_base"):
        st[key] = dict(st[key])
    return st


@dataclass
class SimMath:
    """Monte Carlo math report (all ratios are x total bet)."""

    fingerprint: str
    rounds: int
    seed: int
    bet_credits: int
    sum: int
    sumsq: int
    hits: int
    base_sum: int
    feat_sum: int
    triggers: int
    free_spins_played: int
    max_credits: int
    cap_hits: int
    cascades: int
    base_casc_hist: dict[str, int] = field(default_factory=dict)
    band_n: dict[str, int] = field(default_factory=dict)
    band_sum: dict[str, int] = field(default_factory=dict)
    sym_base: dict[str, int] = field(default_factory=dict)
    scatter_base: int = 0
    seconds: float = 0.0
    exact = False

    # ---- interface shared with GameMath where the platform needs it
    @property
    def rtp(self) -> float:
        return self.sum / (self.rounds * self.bet_credits)

    @property
    def rtp_paid(self) -> float:
        return self.rtp  # the engine already applied the cap

    @property
    def std(self) -> float:
        m2 = self.sumsq / (self.rounds * self.bet_credits ** 2)
        return math.sqrt(max(0.0, m2 - self.rtp ** 2))

    std_paid = std
    capped = None

    @property
    def hit_frequency(self) -> float:
        return self.hits / self.rounds

    @property
    def rtp_base(self) -> float:
        return self.base_sum / (self.rounds * self.bet_credits)

    @property
    def rtp_feature(self) -> float:
        return self.feat_sum / (self.rounds * self.bet_credits)

    @property
    def trigger_probability(self) -> float:
        return self.triggers / self.rounds

    def ci(self, z: float = 2.576) -> tuple[float, float]:
        h = z * self.std / math.sqrt(self.rounds)
        return self.rtp - h, self.rtp + h

    def half_width(self, z: float = 2.576) -> float:
        return z * self.std / math.sqrt(self.rounds)

    def volatility_index(self, z: float = 1.96) -> float:
        return z * self.std

    def spins_for_precision(self, half_width: float = 0.001, z: float = 2.576) -> int:
        return math.ceil((z * self.std / half_width) ** 2)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=1)

    @classmethod
    def from_json(cls, text: str) -> "SimMath":
        return cls(**json.loads(text))


def simulate_grid(cfg: GridConfig, rounds: int, seed: int = 1, workers: int | None = None,
                  progress=None) -> SimMath:
    workers = workers or os.cpu_count() or 1
    chunk = max(1, min(250_000, math.ceil(rounds / (workers * 4))))
    jobs, left, k = [], rounds, 0
    d = cfg.to_dict()
    while left > 0:
        n = min(chunk, left)
        jobs.append((d, seed * 1_000_003 + k, n))
        left -= n
        k += 1
    agg: dict[str, Any] = {}
    t0 = time.time()
    done = 0
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for part in ex.map(_sim_worker, jobs):
            for key, v in part.items():
                if isinstance(v, dict):
                    tgt = agg.setdefault(key, Counter())
                    for kk, vv in v.items():
                        tgt[str(kk)] += vv
                elif key == "max":
                    agg[key] = max(agg.get(key, 0), v)
                else:
                    agg[key] = agg.get(key, 0) + v
            done += part["n"]
            if progress:
                progress(done, rounds)
    return SimMath(
        fingerprint=cfg.fingerprint(), rounds=agg["n"], seed=seed, bet_credits=cfg.bet_credits,
        sum=agg["sum"], sumsq=agg["sumsq"], hits=agg["hits"], base_sum=agg["base_sum"], feat_sum=agg["feat_sum"],
        triggers=agg["triggers"], free_spins_played=agg["free_spins"], max_credits=agg["max"],
        cap_hits=agg["cap_hits"], cascades=agg["cascades"],
        base_casc_hist=dict(agg.get("base_casc_hist", {})), band_n=dict(agg.get("band_n", {})),
        band_sum=dict(agg.get("band_sum", {})), sym_base=dict(agg.get("sym_base", {})),
        scatter_base=agg["scatter_base"], seconds=round(time.time() - t0, 1),
    )


# ------------------------------------------------------------- dispatcher
def cache_path(cfg: GridConfig) -> Path:
    return CACHE_DIR / f"{cfg.fingerprint()}.json"


def load_cached(cfg: GridConfig) -> SimMath | None:
    p = cache_path(cfg)
    if p.exists():
        m = SimMath.from_json(p.read_text())
        if m.fingerprint == cfg.fingerprint():
            return m
    return None


def save_cached(m: SimMath) -> Path:
    CACHE_DIR.mkdir(exist_ok=True)
    p = CACHE_DIR / f"{m.fingerprint}.json"
    p.write_text(m.to_json())
    return p


def grid_math(cfg: GridConfig, rounds: int = 1_000_000, seed: int = 1, workers: int | None = None,
              use_cache: bool = True, progress=None):
    """Exact GameMath when enumerable, else a (cached) Monte Carlo SimMath."""
    if exact_possible(cfg):
        return grid_exact(cfg, workers)
    if use_cache:
        m = load_cached(cfg)
        if m is not None and m.rounds >= rounds:
            return m
    m = simulate_grid(cfg, rounds, seed, workers, progress)
    if use_cache:
        save_cached(m)
    return m
