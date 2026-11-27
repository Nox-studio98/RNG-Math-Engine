import json
from fractions import Fraction

import pytest

from slotmath.config import GameConfig
from slotmath.engine import play_round
from slotmath.evaluator import evaluate_spin
from slotmath.gamemath import GameMath
from slotmath.rng import DeterministicRNG
from slotmath.simulate import simulate

from conftest import ROOT, all_stops, tiny_dict


def test_cap_bruteforce_no_retrigger():
    """E[min(Y, C)] by full enumeration of base x free x free vs the FFT method."""
    cap_x = 3
    cfg = GameConfig.from_dict(tiny_dict(free_spins={"awards": {"2": 2, "3": 2}, "multiplier": 3, "retrigger": False},
                                         max_win_x=cap_x))
    C = cfg.cap_credits
    free = [evaluate_spin(cfg, s).total_credits for s in all_stops(cfg)]
    c = cfg.cycle
    total = Fraction(0)
    for stops in all_stops(cfg):
        b = evaluate_spin(cfg, stops)
        if cfg.free_spins.award(b.scatter_count):
            s = sum(min(b.total_credits + 3 * (f1 + f2), C) for f1 in free for f2 in free)
            total += Fraction(s, c * c)
        else:
            total += min(b.total_credits, C)
    exact = total / (c * cfg.n_lines)
    gm = GameMath.compute(cfg)
    assert gm.rtp_paid == pytest.approx(float(exact), abs=1e-12)
    assert gm.rtp_paid < float(gm.rtp)


def test_very_high_cap_equals_exact_uncapped():
    d = json.loads((ROOT / "games" / "classic_5x3.json").read_text())
    d["max_win_x"] = 5000
    gm = GameMath.compute(GameConfig.from_dict(d))
    assert gm.rtp_paid == pytest.approx(float(gm.rtp), abs=1e-9)


def test_engine_respects_cap_and_matches_math():
    cfg = GameConfig.from_dict(tiny_dict(free_spins={"awards": {"2": 3, "3": 5}, "multiplier": 2, "retrigger": True},
                                         max_win_x=2))
    rng = DeterministicRNG("cap")
    for _ in range(3000):
        r = play_round(cfg, rng)
        assert r.total_credits <= cfg.cap_credits
        if r.max_win_reached:
            assert r.total_credits == cfg.cap_credits
    gm = GameMath.compute(cfg)
    sim = simulate(cfg, DeterministicRNG("cap-sim"), 40_000)
    assert abs(sim.z_score(gm.rtp_paid, gm.std_paid)) < 4
