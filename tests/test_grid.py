import json
from collections import Counter

import pytest

from slotmath.config import ConfigError
from slotmath.engine import play_round, verify_round
from slotmath.grid import GridConfig, _Board, evaluate_board, play_grid_round, play_grid_spin
from slotmath.gridmath import exact_possible, grid_exact, simulate_grid
from slotmath.rng import DeterministicRNG, HmacStream, ProvablyFairSession, draw_stops
from slotmath.stats import chi_square_counts

from conftest import ROOT


def g(**over):
    d = {"type": "grid", "name": "t", "cols": 4, "rows": 4, "bet_credits": 10, "fill": "weights",
         "weights": {"A": 3, "B": 3, "C": 3, "W": 1, "S": 1},
         "pay": {"type": "cluster", "min_size": 4, "adjacency": 4,
                 "paytable": {"A": {"4": 5, "6": 20}, "B": {"4": 3}, "C": {"4": 2}}},
         "wild": "W", "scatter": "S", "scatter_pays": {"3": 10}, "cascade": True}
    for k, v in over.items():
        if k == "pay":
            d["pay"] = {**d["pay"], **v}
        else:
            d[k] = v
    return GridConfig.from_dict(d)


def board(rows: str):
    return tuple(tuple(r.split()) for r in rows.strip().splitlines())


# --------------------------------------------------------------- evaluation
def test_cluster_size_and_tiers():
    cfg = g()
    wins = evaluate_board(cfg, board("""
        A A B C
        A B C B
        A A C B
        C B C B"""))
    a = [w for w in wins if w.symbol == "A"]
    assert len(a) == 1 and a[0].size == 5 and a[0].base_credits == 5      # tier 4 (5 < 6)
    assert {w.symbol for w in wins} == {"A"}                              # B cells are not connected (4 needed)


def test_wild_joins_and_is_shared():
    cfg = g()
    wins = evaluate_board(cfg, board("""
        A A W B
        C C W B
        A C B B
        S C C S"""))
    by = {w.symbol: w for w in wins}
    assert by["A"].size == 4 and (0, 2) in by["A"].positions             # A A + 2 wilds
    assert by["B"].size == 6 and (0, 2) in by["B"].positions             # same wilds reused by B
    assert by["C"].size == 7                                              # C cells + wilds touching them


def test_diagonal_only_with_adjacency_8():
    b = board("""
        A B C B
        B A B C
        C B A B
        B C B A""")
    assert not [w for w in evaluate_board(g(), b) if w.symbol == "A"]
    assert [w.size for w in evaluate_board(g(pay={"adjacency": 8}), b) if w.symbol == "A"] == [4]


def test_anywhere_ways_lines():
    b = board("""
        A B A C
        B A C A
        C C B B
        A B C C""")
    any_ = evaluate_board(g(pay={"type": "anywhere", "min_size": 5, "paytable": {"A": {"5": 7}, "B": {"5": 4}, "C": {"5": 2}}}), b)
    assert {w.symbol: w.size for w in any_} == {"A": 5, "B": 5, "C": 6}
    ways = evaluate_board(g(pay={"type": "ways", "paytable": {"A": {"3": 1, "4": 2}, "B": {"3": 1}, "C": {"3": 1}}}), b)
    wa = {w.symbol: (w.size, w.ways, w.base_credits) for w in ways}
    assert wa["A"] == (4, 2 * 1 * 1 * 1, 2 * 2)   # col0: rows 0,3; col1: row 1; col2: row 0; col3: row 1
    lines = evaluate_board(g(pay={"type": "lines", "paylines": [[0, 1, 0, 1]], "paytable": {"A": {"4": 9}}}), b)
    assert [(w.symbol, w.size) for w in lines] == [("A", 4)]


def test_scatter_counts_on_final_board_and_tiers():
    cfg = g(scatter_pays={"3": 10, "5": 50})
    s = play_grid_spin(cfg, DeterministicRNG("sc"))
    assert s.scatter_count == sum(r.count("S") for r in s.final)


# ------------------------------------------------------------------ cascade
def test_reels_cascade_refills_from_strip_above():
    cfg = GridConfig.from_dict({"type": "grid", "name": "c", "cols": 2, "rows": 2, "bet_credits": 1, "fill": "reels",
                                "reels": [["X", "Y", "A", "A"], ["Z", "Q", "A", "A"]],
                                "pay": {"type": "cluster", "min_size": 4, "paytable": {"A": {"4": 1}}}, "cascade": True})

    class Stops:
        def randbelow(self, n):
            return 2
    s = play_grid_spin(cfg, Stops())
    assert s.initial == (("A", "A"), ("A", "A"))
    assert s.final == (("X", "Z"), ("Y", "Q"))      # strip[0..1] fell in from above
    assert len(s.steps) == 1 and s.draws == (2, 2)  # reels fill: no extra draws in cascades


def test_cascade_multipliers_and_persistent():
    cfg = g(cascade_multipliers=[1, 2, 5])
    rng = DeterministicRNG("mult")
    for _ in range(300):
        s = play_grid_spin(cfg, rng)
        for k, st in enumerate(s.steps):
            assert st.multiplier == [1, 2, 5][min(k, 2)]
            assert st.credits == sum(w.base_credits for w in st.wins) * st.multiplier


def test_weighted_fill_is_unbiased():
    cfg = g(weights={"A": 1, "B": 2, "C": 3, "W": 0, "S": 4})
    c: Counter = Counter()
    rng = DeterministicRNG("w")
    for _ in range(3000):
        b = _Board(cfg, cfg.fill, rng)
        for col in b.cols:
            c.update(col)
    n = sum(c.values())
    # expected 1:2:3:4 -> transform to counts over 10 equally likely units
    exp = {"A": 1, "B": 2, "C": 3, "S": 4}
    stat = sum((c[s] - n * w / 10) ** 2 / (n * w / 10) for s, w in exp.items())
    assert stat < 16.3  # chi2 df=3, p=0.001
    assert "W" not in c


def test_cap_and_free_spin_cap():
    cfg = g(free_spins={"awards": {"3": 5}, "multiplier": 3, "retrigger": True, "max_spins": 7}, max_win_x=4)
    rng = DeterministicRNG("cap")
    for _ in range(2000):
        r = play_grid_round(cfg, rng)
        assert r.total_credits <= cfg.cap_credits
        assert len(r.free_spins) <= 7


def test_validation():
    with pytest.raises(ConfigError, match="pay.type"):
        g(pay={"type": "triangle"})
    with pytest.raises(ConfigError, match="adjacency"):
        g(pay={"adjacency": 6})
    with pytest.raises(ConfigError, match="never appear"):
        g(pay={"paytable": {"Z": {"4": 1}}})


# --------------------------------------------------------------------- math
def tiny_reels_game(**fs):
    d = {"type": "grid", "name": "tiny-exact", "cols": 3, "rows": 3, "bet_credits": 10, "fill": "reels",
         "reels": [["A", "B", "A", "C", "W", "B", "S"], ["B", "A", "C", "A", "S", "B"], ["A", "C", "B", "W", "A", "B", "C", "S"]],
         "pay": {"type": "cluster", "min_size": 3, "adjacency": 4, "paytable": {"A": {"3": 4, "5": 15}, "B": {"3": 3, "5": 10}, "C": {"3": 2}}},
         "wild": "W", "scatter": "S", "scatter_pays": {"2": 5},
         "cascade": True, "cascade_multipliers": [1, 2, 3]}
    if fs:
        d["free_spins"] = fs
    return GridConfig.from_dict(d)


def test_exact_matches_monte_carlo():
    cfg = tiny_reels_game(awards={"3": 3}, multiplier=2, retrigger=False)
    assert exact_possible(cfg)
    ex = grid_exact(cfg, workers=2)
    sim = simulate_grid(cfg, 120_000, seed=3, workers=2)
    z = (sim.rtp - float(ex.rtp)) / (ex.std / sim.rounds ** 0.5)
    assert abs(z) < 4, (float(ex.rtp), sim.rtp)
    assert abs(sim.hit_frequency - float(ex.hit_frequency)) < 0.01


def test_exact_enumeration_is_exhaustive():
    cfg = tiny_reels_game()
    ex = grid_exact(cfg, workers=2)
    assert sum(ex.base.joint.values()) == 7 * 6 * 8


# --------------------------------------------------------- provably fair
def test_grid_round_replays_from_seed():
    cfg = GridConfig.from_dict(json.loads((ROOT / "games" / "cluster_7x7.json").read_text()))
    sess = ProvablyFairSession("c")
    for _ in range(20):
        nonce, stream = sess.spin_rng()
        r = play_round(cfg, stream)
        again = verify_round(cfg, sess.reveal(), sess.commitment, "c", nonce)
        assert again == r


def test_demo_grid_games_load():
    for name in ("cluster_7x7", "cluster_8x8"):
        cfg = GridConfig.from_dict(json.loads((ROOT / "games" / f"{name}.json").read_text()))
        assert cfg.cols == cfg.rows and cfg.cols in (7, 8)
        r = play_round(cfg, DeterministicRNG(name))
        assert r.total_credits >= 0
