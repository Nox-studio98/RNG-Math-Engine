from fractions import Fraction

import pytest

from slotmath.analysis import analytic, full_cycle
from slotmath.config import ConfigError, GameConfig
from slotmath.engine import play_round
from slotmath.evaluator import evaluate_line, evaluate_spin
from slotmath.gamemath import GameMath, analytic_rtp
from slotmath.rng import DeterministicRNG
from slotmath.simulate import simulate

from conftest import all_stops, tiny_dict


# ------------------------------------------------------------- line rules
@pytest.mark.parametrize(
    "line, expected",
    [
        (["A", "A", "A"], (10, "A", 3)),
        (["A", "A", "B"], (2, "A", 2)),
        (["W", "A", "A"], (10, "A", 3)),          # wild substitutes
        (["A", "W", "A"], (10, "A", 3)),
        (["W", "W", "A"], (10, "A", 3)),          # A3=10 beats W2=10? tie -> substituted symbol
        (["W", "W", "B"], (10, "W", 2)),          # W2=10 beats B3=8
        (["W", "W", "W"], (50, "W", 3)),
        (["W", "S", "A"], (0, None, 0)),          # W1 pays nothing; scatter breaks the line
        (["S", "A", "A"], (0, None, 0)),
        (["B", "A", "A"], (0, None, 0)),          # must start on reel 1
        (["C", "C", "W"], (5, "C", 3)),
        (["C", "C", "A"], (0, None, 0)),          # C pays only 3
    ],
)
def test_evaluate_line(tiny, line, expected):
    assert evaluate_line(tiny, line) == expected


def test_window_wraps(tiny):
    w = tiny.window((5, 6, 7))
    assert [row for row in w] == [["A", "A", "C"], ["A", "B", "C"]]


# ---------------------------------------------- exactness of the two methods
def _brute_force(cfg):
    total = hits = 0
    dist = {}
    for stops in all_stops(cfg):
        w = evaluate_spin(cfg, stops).total_credits
        total += w
        hits += w > 0
        dist[w] = dist.get(w, 0) + 1
    return Fraction(total, cfg.cycle * cfg.n_lines), Fraction(hits, cfg.cycle), dist


def test_tiny_analytic_fullcycle_bruteforce_agree(tiny):
    rtp, hit, dist = _brute_force(tiny)
    fc = full_cycle(tiny)
    assert fc.distribution == dist
    assert fc.rtp == rtp
    assert fc.hit_frequency == hit
    assert analytic(tiny).rtp == rtp


def test_fullcycle_chunking_does_not_matter(tiny):
    assert full_cycle(tiny, chunk=1).joint == full_cycle(tiny, chunk=1 << 20).joint


def test_classic_analytic_equals_full_cycle(classic):
    assert analytic(classic).rtp == full_cycle(classic).rtp


def test_classic_rtp_locked(classic):
    """Regression lock: any change to strips/pays must be deliberate (update PAR sheet)."""
    assert analytic_rtp(classic) == Fraction(167599133639, 173822443520)


# ---------------------------------------------------------------- features
def _with_fs(**fs):
    return GameConfig.from_dict(tiny_dict(free_spins=fs))


def test_feature_exact_vs_bruteforce_no_retrigger():
    """2 free spins x3, no retrigger: enumerate base x free x free exactly."""
    cfg = _with_fs(awards={"2": 2, "3": 2}, multiplier=3, retrigger=False)
    nl = cfg.n_lines
    free_wins = [evaluate_spin(cfg, s).total_credits for s in all_stops(cfg)]
    c = cfg.cycle
    ey = ey2 = Fraction(0)
    sum_f = sum(free_wins)
    sum_f2 = sum(w * w for w in free_wins)
    for stops in all_stops(cfg):
        b = evaluate_spin(cfg, stops)
        x0 = b.total_credits
        if cfg.free_spins.award(b.scatter_count):
            # Y = x0 + 3*(f1+f2), f1,f2 iid over the cycle
            ey += Fraction(x0 * c * c + 3 * 2 * sum_f * c, c * c)
            e_sum2 = 2 * sum_f2 * c + 2 * sum_f * sum_f  # E[(f1+f2)^2] * c^2
            ey2 += Fraction(x0 * x0 * c * c + 2 * x0 * 3 * 2 * sum_f * c + 9 * e_sum2, c * c)
        else:
            ey += x0
            ey2 += x0 * x0
    ey /= c * nl
    ey2 /= c * nl * nl
    gm = GameMath.compute(cfg)
    assert gm.rtp == ey
    assert gm.second_moment == ey2
    assert analytic_rtp(cfg) == ey


def test_feature_with_retrigger_matches_simulation():
    cfg = _with_fs(awards={"2": 3, "3": 5}, multiplier=2, retrigger=True)
    gm = GameMath.compute(cfg)
    assert analytic_rtp(cfg) == gm.rtp
    sim = simulate(cfg, DeterministicRNG("retrigger-test"), 60_000)
    assert abs(sim.z_score(gm.rtp, gm.std)) < 4


def test_feature_that_never_ends_is_rejected():
    cfg = _with_fs(awards={"2": 20, "3": 50}, multiplier=1, retrigger=True)
    with pytest.raises(ValueError, match="never ends"):
        GameMath.compute(cfg).rtp


def test_classic_simulation_consistent(classic):
    gm = GameMath.compute(classic)
    sim = simulate(classic, DeterministicRNG(12345), 40_000)
    assert abs(sim.z_score(gm.rtp, gm.std)) < 4
    assert all(t.passed(0.0001) for t in sim.stop_uniformity(classic))


def test_round_capped_flag_false_normally(classic):
    r = play_round(classic, DeterministicRNG(1))
    assert not r.capped


# -------------------------------------------------------------- validation
@pytest.mark.parametrize(
    "patch, msg",
    [
        ({"rows": 7}, "strip length"),
        ({"paylines": [[0, 0]]}, "positions"),
        ({"paylines": [[0, 0, 3]]}, "row index"),
        ({"paylines": [[0, 0, 0], [0, 0, 0]]}, "duplicate"),
        ({"paytable": {"A": {"3": -1}}}, "negative"),
        ({"paytable": {"Z": {"3": 1}}}, "never appears"),
        ({"paytable": {"S": {"3": 1}}}, "scatter"),
        ({"wild": "Q"}, "wild"),
        ({"free_spins": {"awards": {"3": 0}}}, "free_spins"),
    ],
)
def test_invalid_configs(patch, msg):
    with pytest.raises(ConfigError, match=msg):
        GameConfig.from_dict(tiny_dict(**patch))


def test_fingerprint_changes_with_any_edit(tiny):
    d = tiny_dict()
    d["paytable"]["A"]["3"] = 11
    assert GameConfig.from_dict(d).fingerprint() != tiny.fingerprint()
