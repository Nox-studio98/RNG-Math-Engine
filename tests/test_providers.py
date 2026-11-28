import json
import math
import threading
import urllib.request

import pytest

from slotmath.grid import GridConfig, play_grid_round, play_grid_spin
from slotmath.gridmath import FastRNG
from slotmath.jurisdiction import Product, check_compliance
from slotmath.providers import check_provider, detect_mechanics, list_providers, load_provider
from slotmath.stake import (ExportError, ModeSpec, export_stake, find_wincap_books, read_books, retarget_export,
                            tilt_weights, validate_export)
from slotmath.stake_rgs import serve_rgs

from conftest import ROOT


def grid_dict(**over):
    d = {"type": "grid", "name": "Tiny Gems", "cols": 4, "rows": 4, "bet_credits": 100, "fill": "weights",
         "weights": {"A": 4, "B": 4, "C": 5, "W": 1, "S": 1, "M": 1},
         "pay": {"type": "cluster", "min_size": 4, "adjacency": 4,
                 "paytable": {"A": {"4": 4, "6": 12}, "B": {"4": 3, "6": 8}, "C": {"4": 2, "6": 5}}},
         "wild": "W", "scatter": "S", "scatter_pays": {"3": 20}, "cascade": True, "cascade_multipliers": [1, 2],
         "multiplier_symbol": {"symbol": "M", "combine": "add", "values": {"2": 50, "5": 20, "20": 3, "100": 1}},
         "free_spins": {"awards": {"3": 3}, "multiplier": 1, "retrigger": True, "max_spins": 10},
         "max_win_x": 50}
    d.update(over)
    return d


@pytest.fixture
def gems():
    return GridConfig.from_dict(grid_dict())


# ------------------------------------------------------------ profiles
def test_profiles_and_mechanics(gems):
    assert {p.code for p in list_providers()} >= {"stake_engine", "own_rgs", "aggregator"}
    nums = {m.number for m in detect_mechanics(gems)}
    assert {2, 3, 7, 9, 21, 64, 75} <= nums


def test_stake_rules(gems, classic):
    stake = load_provider("stake_engine")
    st = {f.rule: f.status for f in check_provider(classic, stake)}
    assert st["win cap (#64)"] == "FAIL"                      # line demo has no max win
    st = {f.rule: f.status for f in check_provider(gems, stake)}
    assert st["win cap (#64)"] == "PASS" and st["bounded retrigger (#75)"] == "PASS"
    bad = GridConfig.from_dict(grid_dict(name="Mega Megaways Gems"))
    assert {f.rule: f.status for f in check_provider(bad, stake)}["trademarks"] == "FAIL"


def test_product_provider_in_compliance(tmp_path):
    (tmp_path / "g.json").write_text(json.dumps(grid_dict(max_win_x=None)))
    (tmp_path / "p.json").write_text(json.dumps({"id": "x", "game": "g.json", "jurisdiction": "MGA",
                                                 "provider": "stake_engine", "line_bets": [1]}))
    from slotmath.gridmath import simulate_grid

    p = Product.load(tmp_path / "p.json")
    f = {x.rule: x.status for x in check_compliance(p, simulate_grid(p.game, 2000, workers=1))}
    assert f["stake_engine: win cap (#64)"] == "FAIL"


# ------------------------------------------------------- multiplier symbols
def test_multiplier_symbols_apply_only_on_wins(gems):
    rng = FastRNG(3)
    seen = 0
    for _ in range(3000):
        s = play_grid_spin(gems, rng)
        vals = [v for _, _, v in s.mult_cells]
        if s.steps and vals:
            assert s.symbol_multiplier == sum(vals)
            assert s.line_credits == s.cascade_credits * sum(vals)
            seen += 1
        else:
            assert s.symbol_multiplier == 1
        assert all(s.final[r][c] == "M" for r, c, _ in s.mult_cells)
        assert len(s.draws) == len(s.ranges) and all(0 <= x < n for x, n in zip(s.draws, s.ranges))
    assert seen > 20


def test_multiply_combine():
    cfg = GridConfig.from_dict(grid_dict(multiplier_symbol={"symbol": "M", "combine": "multiply", "values": {"2": 1, "3": 1}}))
    rng = FastRNG(4)
    for _ in range(3000):
        s = play_grid_spin(cfg, rng)
        if s.steps and s.mult_cells:
            assert s.symbol_multiplier == math.prod(v for _, _, v in s.mult_cells)


# ------------------------------------------------------ importance sampling
def test_importance_sampling_is_unbiased(gems):
    boost_d = grid_dict(multiplier_symbol={"symbol": "M", "combine": "add", "values": {"2": 10, "5": 20, "20": 15, "100": 10}})
    boost = GridConfig.from_dict(boost_d)
    n = 40_000
    r = FastRNG(1)
    xs = [play_grid_round(gems, r).total_credits for _ in range(n)]
    plain = sum(xs) / n
    se_plain = math.sqrt(sum((x - plain) ** 2 for x in xs) / (n - 1) / n)
    r = FastRNG(2)
    ws, vs = [], []
    for _ in range(n):
        o = play_grid_round(boost, r, ref=gems)
        ws.append(math.exp(o.log_lr))
        vs.append(o.total_credits)
    sw = sum(ws)
    est = sum(w * v for w, v in zip(ws, vs)) / sw
    se_is = math.sqrt(sum((w * (v - est)) ** 2 for w, v in zip(ws, vs))) / sw   # self-normalised IS
    assert abs(est - plain) < 4 * math.sqrt(se_plain ** 2 + se_is ** 2), (est, plain, se_plain, se_is)


def test_wincap_search_rejects_structural_change(gems):
    other = GridConfig.from_dict(grid_dict(cascade_multipliers=[1, 3]))
    with pytest.raises(ExportError, match="except fill weights"):
        find_wincap_books(gems, other, 10, False)


# ------------------------------------------------------------ export
def test_tilt_hits_target():
    payouts = [0] * 60 + [50] * 20 + [200] * 15 + [1000] * 5
    ws, d = tilt_weights(payouts, 1.0, 1.0)
    rtp = sum(w * p for w, p in zip(ws, payouts)) / (100 * sum(ws))
    assert rtp == pytest.approx(1.0, abs=1e-6) and sum(ws) < 2**63


@pytest.fixture(scope="module")
def export_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("stake")
    cfg = GridConfig.from_dict(grid_dict())
    boost = GridConfig.from_dict(grid_dict(name="b", multiplier_symbol={
        "symbol": "M", "combine": "add", "values": {"2": 10, "5": 20, "20": 30, "100": 40}}))
    export_stake(cfg, out, [ModeSpec("base", sims=3000), ModeSpec("bonus", cost=-1, sims=1500, buy_bonus=True)],
                 seed=5, workers=2, boost=boost, boost_sims=6000, wincap_books=20)
    return out


def test_export_files_and_validation(export_dir):
    idx = json.loads((export_dir / "index.json").read_text())
    assert [m["name"] for m in idx["modes"]] == ["base", "bonus"]
    books = list(read_books(export_dir / idx["modes"][0]["events"]))
    assert books[0]["id"] == 1 and books[0]["events"][0]["type"] == "reveal"
    assert all(isinstance(b["payoutMultiplier"], int) for b in books)
    assert all(e["type"] in {"reveal", "winInfo", "setTumbleWin", "tumbleBoard", "updateGlobalMult", "applyMultiplier",
                             "setWin", "freeSpinTrigger", "updateFreeSpin", "freeSpinRetrigger", "freeSpinEnd",
                             "wincap", "setTotalWin", "finalWin"} for b in books for e in b["events"])
    retarget_export(export_dir, 0.95)
    findings, stats = validate_export(export_dir)
    st = {f.rule: f.status for f in findings}
    assert st["[base] books match LUT"] == "PASS" and st["[bonus] books match LUT"] == "PASS"
    assert st["mode RTP spread"] == "PASS"
    assert stats["base"].rtp == pytest.approx(0.95, abs=1e-4)
    assert st["[base] max win reachable"] == "PASS"   # wincap books were added by importance sampling


def test_rgs_emulator(export_dir):
    httpd = serve_rgs(export_dir, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def post(path, body):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read())

    try:
        a = post("/wallet/authenticate", {"sessionID": "t", "language": "en"})
        start = a["balance"]["amount"]
        assert set(a["config"]["betModes"]) == {"base", "bonus"}
        cost = a["config"]["betModes"]["bonus"]["cost"]
        p = post("/wallet/play", {"sessionID": "t", "amount": 1_000_000, "mode": "bonus"})
        assert p["balance"]["amount"] == start - int(1_000_000 * cost)
        assert p["round"]["state"][-1]["type"] == "finalWin"
        e = post("/wallet/end-round", {"sessionID": "t"})
        assert e["balance"]["amount"] == p["balance"]["amount"] + p["round"]["payout"]
        assert post("/wallet/play", {"sessionID": "t", "amount": 7, "mode": "base"})["error"] == "ERR_VAL"
        assert post("/wallet/balance", {})["error"] == "ERR_IS"
        with urllib.request.urlopen(base + "/bet/replay/g/1/base/1") as r:
            assert "state" in json.loads(r.read())
    finally:
        httpd.shutdown()
