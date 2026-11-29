import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from slotengine import Board, Cell, Game, NeedDecision, PLUGINS, play_round
from slotengine.catalogue import CATALOGUE
from slotengine.pays import Adjacent, Anywhere, Cluster, Lines, Roles, Ways
from slotengine.sim import FastRNG, simulate
from slotmath.rng import HmacStream

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = sorted((ROOT / "slotengine" / "examples").glob("*.json"))

LINES = [[1, 1, 1, 1, 1], [0, 0, 0, 0, 0], [2, 2, 2, 2, 2], [0, 1, 2, 1, 0], [2, 1, 0, 1, 2]]


def base_game(**over):
    g = {"name": "t", "bet_credits": 100, "board": {"reels": 5, "rows": 4},
         "symbols": {"W": {"role": "wild"}, "S": {"role": "scatter"}, "X": {"role": "mystery"},
                     "C": {"role": "coin", "values": {"50": 3, "200": 1}},
                     "M": {"role": "multiplier", "values": {"2": 3, "5": 1}}},
         "fill": {"type": "weights", "weights": {"A": 4, "B": 5, "C1": 6, "D": 7, "W": 1, "S": 1, "X": 1, "C": 1, "M": 1}},
         "pays": [{"type": "ways", "paytable": {"A": {"3": 20, "4": 50, "5": 100}, "B": {"3": 10, "4": 25, "5": 60},
                                                 "C1": {"3": 5, "4": 15, "5": 40}, "D": {"3": 4, "4": 10, "5": 30}}},
                  {"type": "scatter", "symbol": "S", "pays": {"3": 100}}],
         "cascade": {"enabled": True, "multipliers": [1, 2]},
         "max_win_x": 300}
    g.update(over)
    return g


FS = {"type": "free_spins", "name": "fs", "trigger": {"symbol": "S", "awards": {"3": 3}}, "retrigger": True, "max_spins": 10}

MOD_SPECS = {
    "random_wild": {"count": {"1": 1, "3": 1}, "chance": [1, 2]},
    "mega_wild": {"size": {"2": 1}, "chance": [1, 3]},
    "multi_wild": {"mode": "spread"},
    "expanding_wild": {"values": {"2": 1, "3": 1}},
    "mystery": {"symbol": "X", "reveal": {"A": 1, "B": 2, "W": 1}},
    "transform": {"from": ["D"], "to": {"A": 1, "B": 1}, "chance": [1, 2]},
    "upgrade": {"path": ["D", "C1", "B", "A"], "count": {"2": 1}},
    "downgrade": {"path": ["D", "C1", "B", "A"], "count": {"1": 1}},
    "merge": {"into": {"D": "A", "C1": "B"}},
    "split": {"symbols": ["A", "B"], "cell_chance": [1, 3]},
    "clone": {"source": ["A"], "count": {"2": 1}},
    "migrate": {"symbols": ["W"], "mode": "gather"},
    "remove": {"symbols": ["D"], "replace_with": {"A": 1, "B": 1}, "chance": [1, 4]},
    "substitute": {"map": {"D": "C1"}, "chance": [1, 4]},
    "reel_swap": {"mode": "random", "chance": [1, 4]},
    "reel_reorder": {"chance": [1, 4]},
    "bonus_reel": {"outcomes": {"x1": 5, "x2": 2, "wild:2": 1}},
    "win_combination_multiplier": {"table": {"2": 2, "4": 3}},
    "random_modifier": {"chance": [1, 3], "pick": {"w": 1, "u": 1},
                        "modifiers": {"w": {"type": "random_wild", "count": 2}, "u": {"type": "upgrade", "path": ["D", "A"]}}},
    "evolve": {"path": ["D", "C1", "B"]},
    "collect": {"symbols": ["S"], "scope": "round", "levels": [{"at": 2, "reward": {"multiplier": 2}}]},
}
STATE_SPECS = {   # used inside free spins (feature scope)
    "sticky": {"symbols": ["W"]},
    "walking": {"symbols": ["W"], "direction": "left"},
    "reel_lock": {"symbols": ["W"], "min": 2, "life": 2},
    "reel_expansion": {"symbol": "W", "max_rows": 6},
    "hidden_reels": {"symbol": "W", "unlock_at": 1},
    "win_streak": {"ladder": [1, 2, 3]},
    "global_multiplier": {"step": 1, "max": 5},
}
FEATURE_SPECS = {
    "free_spins": {**FS, "extension": {"symbol": "W", "spins": 1}, "end_multiplier": {"1": 3, "2": 1},
                   "upgrades": {"symbol": "S", "levels": [{"at": 1, "spins": 1, "multiplier": 2}]},
                   "countdown": {"symbol": "W", "goal": 2, "within": 3, "reward": {"spins": 2}}, "respin_on_no_win": 1},
    "hold_and_win": {"trigger": {"symbol": "C", "min": 3}, "values": {"50": 3, "200": 1}, "land": [1, 6],
                     "kinds": {"coin": 8, "collector": 1, "upgrader": 1, "jackpot:MINI": 1}, "jackpots": {"MINI": 1000},
                     "full_board": {"multiplier": 2}, "extra_rows": {"every": 6, "max_rows": 5}},
    "respins": {"trigger": {"symbol": "W", "min": 2}, "respins": 2, "reset": True, "lock": "reels"},
    "pick": {"trigger": {"symbol": "S", "min": 3}, "tiles": 6, "prizes": {"credits:50": 3, "multiplier:2": 1, "collect": 2}},
    "wheel": {"trigger": {"symbol": "S", "min": 3}, "segments": {"credits:100": 3, "multiplier:2": 1, "respin": 1, "jackpot:BIG": 1},
              "jackpots": {"BIG": 2000}},
    "ladder": {"trigger": {"symbol": "S", "min": 3}, "levels": [10, 50, 200], "climb": [1, 2]},
    "survival": {"trigger": {"symbol": "S", "min": 3}, "prize": {"20": 1, "50": 1}, "lives": 2, "rounds": 5},
    "multi_stage": {"trigger": {"symbol": "S", "min": 3}, "advance": [[1, 2]],
                    "stages": [{"type": "pick", "tiles": 4, "prizes": {"credits:30": 1, "collect": 1}},
                               {"type": "survival", "prize": {"10": 1}}]},
}


def build_for(key):
    cls = PLUGINS[key]
    if cls.kind == "modifier" and key in MOD_SPECS:
        return base_game(modifiers=[{"type": key, **MOD_SPECS[key]}], features=[FS])
    if cls.kind == "modifier" and key in STATE_SPECS:
        g = base_game(features=[{**FS, "phase": {"modifiers": [{"type": key, **STATE_SPECS[key]}]}}])
        if key == "hidden_reels":
            g["board"] = {"reels": 5, "rows": 4, "hidden": [False, False, False, False, True]}
        return g
    if cls.kind == "feature" and key in FEATURE_SPECS:
        return base_game(features=[{"type": key, "name": key, **FEATURE_SPECS[key]}])
    return None


PLAYABLE = [k for k in PLUGINS if build_for(k) is not None]


def test_every_builtin_plugin_has_a_test_config():
    untested = set(PLUGINS) - set(PLAYABLE) - {"nudge", "paid_respin", "gamble", "jackpot"}   # tested separately
    assert not untested, untested


@pytest.mark.parametrize("key", PLAYABLE)
def test_plugin_rounds_are_valid_and_replayable(key):
    game = Game(build_for(key))
    pol = {"*": "first"}
    events_seen = set()
    for i in range(150):
        r = play_round(game, HmacStream(b"k", key, i), policy=pol)
        again = play_round(game, HmacStream(b"k", key, i), policy=pol)
        assert r.events == again.events and r.total_credits == again.total_credits   # deterministic replay
        assert 0 <= r.total_credits <= game.cap_credits
        assert r.events[-1]["type"] == "finalWin" and r.events[-1]["amount"] == r.total_credits
        assert len(r.draws) == len(r.ranges) and all(0 <= d < n for d, n in zip(r.draws, r.ranges))
        events_seen |= {e["type"] for e in r.events}
    assert "reveal" in events_seen


def test_nudge_needs_reels_and_moves_symbols():
    g = base_game(fill={"type": "reels", "reels": [["A", "B", "W", "D", "C1", "B", "S", "A"]] * 5},
                  modifiers=[{"type": "nudge", "symbols": ["W"]}])
    game = Game(g)
    nudged = 0
    for i in range(200):
        r = play_round(game, FastRNG(i))
        nudged += any(e["type"] == "nudgeReels" for e in r.events)
    assert nudged > 20


# ------------------------------------------------------------------ pays
ROLES = Roles({"W"}, {"S"}, set())


def board(rows):
    grid = [r.split() for r in rows.strip().splitlines()]
    return Board([[Cell(grid[r][c]) for r in range(len(grid))] for c in range(len(grid[0]))])


def test_lines_directions():
    b = board("""
        B B A A A
        C C C C C
        D D D D A""")
    pt = {"A": {"3": 10}, "B": {"2": 1}, "C": {"5": 100}, "D": {"4": 5}}
    ltr = Lines({"lines": [[0] * 5, [1] * 5, [2] * 5], "paytable": pt}, ROLES).evaluate(b)
    assert sorted((w.symbol, w.size) for w in ltr) == [("B", 2), ("C", 5), ("D", 4)]
    both = Lines({"lines": [[0] * 5, [1] * 5, [2] * 5], "paytable": pt, "direction": "both"}, ROLES).evaluate(b)
    assert ("A", 3) in [(w.symbol, w.size) for w in both]
    assert sum(1 for w in both if w.symbol == "C") == 1          # full line pays once


def test_ways_heights_split_and_wild_multiplier():
    b = Board([[Cell("A"), Cell("B")], [Cell("W", value=3)], [Cell("A", count=2), Cell("A"), Cell("C")]])
    w = Ways({"paytable": {"A": {"3": 10}}}, ROLES).evaluate(b)[0]
    assert (w.size, w.meta["ways"], w.credits) == (3, 1 * 3 * 3, 90)


def test_cluster_share_wilds_rule():
    b = board("""
        A A W B B
        X X X X X""")
    shared = Cluster({"min_size": 3, "paytable": {"A": {"3": 1}, "B": {"3": 1}}}, ROLES).evaluate(b)
    once = Cluster({"min_size": 3, "share_wilds": False, "paytable": {"A": {"3": 1}, "B": {"3": 1}}}, ROLES).evaluate(b)
    assert len(shared) == 2 and len(once) == 1


def test_anywhere_and_adjacent():
    b = board("""
        A B A C
        C A B A
        B C A B""")
    assert [(w.symbol, w.size) for w in Anywhere({"min_count": 5, "paytable": {"A": {"5": 3}}}, ROLES).evaluate(b)] == [("A", 5)]
    adj = Adjacent({"paytable": {"A": {"4": 7}}}, ROLES).evaluate(b)
    assert adj and adj[0].size == 4                              # 0,0 -> 1,1 -> 2,2 -> 1,3


# ------------------------------------------------------------- decisions
def live_game():
    return Game(json.loads((ROOT / "slotengine/examples/live_extras.json").read_text()))


def test_decisions_pause_and_replay():
    game = live_game()
    for i in range(400):
        try:
            r = play_round(game, HmacStream(b"d", "x", i))
        except NeedDecision:
            pytest.fail("NeedDecision must not escape play_round")
        if r.pending:
            p = r.pending
            r2 = play_round(game, HmacStream(b"d", "x", i), decisions=[p.options[-1]])
            assert r2.events[: len(r.events)] == r.events                       # same prefix
            assert any(e["type"] == "decision" and e["key"] == p.key for e in r2.events)
            if p.key.endswith(".offer") and p.options[-1] != "no":
                assert r2.extra_cost == p.cost
            return
    pytest.fail("no decision point reached")


def test_player_state_persists_between_rounds():
    game = live_game()
    persist = {}
    triggered = 0
    rng = FastRNG(3)
    for _ in range(3000):
        r = play_round(game, rng, policy=game.policy, persist=persist)
        persist = r.persist
        triggered += "vault" in r.features
    assert triggered > 0 and persist           # the meter carried over and paid out


def test_pool_snapshot_is_paid():
    g = base_game(round=[{"type": "jackpot", "chance": [1, 1], "tiers": {"GRAND": 1},
                          "amounts": {"GRAND": {"pool": 500, "contribution_ppm": 10000}}}], max_win_x=10000)
    r = play_round(Game(g), FastRNG(1), pool={"GRAND": 7777})
    assert r.jackpots == [{"tier": "GRAND", "amount": 7777, "pool": True}]


def test_bonus_buy_mode_starts_feature():
    g = base_game(features=[FS], modes={"bonus": {"start": "fs", "cost": 50, "award": {"3": 1}}})
    r = play_round(Game(g), FastRNG(2), mode="bonus")
    assert r.events[0]["type"] == "bonusBuy" and "fs" in r.features


def test_cap_stops_the_round():
    g = base_game(max_win_x=1, features=[{**FS, "multiplier": 5}])
    game = Game(g)
    rng = FastRNG(4)
    hit = 0
    for _ in range(3000):
        r = play_round(game, rng)
        assert r.total_credits <= 100
        if r.max_win_reached:
            hit += 1
            assert any(e["type"] == "wincap" for e in r.events)
    assert hit


def test_importance_sampling_ratio():
    real = Game(base_game(modifiers=[{"type": "random_wild", "count": {"1": 5, "4": 1}, "chance": [1, 4]}]))
    boost = Game(base_game(modifiers=[{"type": "random_wild", "count": {"1": 1, "4": 3}, "chance": [1, 2]}]))
    n = 20000
    r = FastRNG(1)
    plain = [play_round(real, r).total_credits for _ in range(n)]
    r = FastRNG(2)
    ws, vs = [], []
    for _ in range(n):
        res = play_round(boost, r, ref=real.tables)
        ws.append(math.exp(res.log_lr))
        vs.append(res.total_credits)
    m_plain = sum(plain) / n
    se_plain = math.sqrt(sum((x - m_plain) ** 2 for x in plain) / n / n)
    sw = sum(ws)
    est = sum(w * v for w, v in zip(ws, vs)) / sw
    se_is = math.sqrt(sum((w * (v - est)) ** 2 for w, v in zip(ws, vs))) / sw
    assert abs(sum(ws) / n - 1) < 0.05
    assert abs(est - m_plain) < 4 * math.sqrt(se_plain ** 2 + se_is ** 2)


# -------------------------------------------------------------- catalogue
def test_catalogue_complete():
    assert [n for n, *_ in CATALOGUE] == list(range(1, 82))
    named = {k for _, _, how, _ in CATALOGUE for k in PLUGINS if k in how}
    assert set(PLUGINS) <= named | {"internal"}


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_examples_simulate(path):
    game = Game(json.loads(path.read_text()))
    st = simulate(game, 3000, workers=2)
    assert st.rounds == 3000 and 0 < st.rtp < 10
    for mode in game.modes:
        play_round(game, FastRNG(1), mode=mode, policy=game.policy or {"*": "first"})


def test_scaffolding(tmp_path):
    out = tmp_path / "g.json"
    assert subprocess.run([sys.executable, "-m", "slotengine", "new-game", "My Game", "--template", "cluster",
                           "--out", str(out)], cwd=ROOT, capture_output=True).returncode == 0
    Game(json.loads(out.read_text()))
    assert subprocess.run([sys.executable, "-m", "slotengine", "new-mechanic", "Golden Touch", "--dir", str(tmp_path)],
                          cwd=ROOT, capture_output=True).returncode == 0
    res = subprocess.run([sys.executable, "-m", "pytest", "-q", str(tmp_path / "test_golden_touch.py")], cwd=ROOT,
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr
