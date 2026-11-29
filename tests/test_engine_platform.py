import io
import json
import threading
import urllib.request
import zipfile

import pytest

from slotengine import Game
from slotmath.config import GameConfig
from slotmath.gameserver.api import serve
from slotmath.gameserver.service import Forbidden, GameService, Pending
from slotmath.gameserver.store import Store
from slotmath.gameserver.wallet import LocalWallet
from slotmath.grid import GridConfig
from slotmath.jurisdiction import Product
from slotmath.parexport import build_par, render, write_par
from slotengine.sim import simulate

from conftest import ROOT, tiny_dict
from test_slotengine import FS, base_game


# ------------------------------------------------------------- PAR export
def test_par_export_lines_all_formats(tmp_path, tiny):
    d = build_par(tiny)
    titles = [t.title for t in d.tables]
    assert titles[:3] == ["Summary", "RTP", "Win distribution"] and "Paylines" in titles
    for fmt in ("xlsx", "csv", "json", "html", "md"):
        p = write_par(d, tmp_path / f"par.{ 'zip' if fmt == 'csv' else fmt}", fmt)
        assert p.stat().st_size > 200
    import openpyxl

    wb = openpyxl.load_workbook(tmp_path / "par.xlsx")
    assert wb.sheetnames[0] == "Summary"
    assert any(r[0].value == "RTP exact" for r in wb["Summary"].iter_rows(min_row=1))
    z = zipfile.ZipFile(tmp_path / "par.zip")
    assert "meta.json" in z.namelist() and any(n.endswith("Paytable.csv") for n in z.namelist())
    assert json.loads((tmp_path / "par.json").read_text())["kind"] == "lines"


def test_par_export_grid_and_engine():
    from slotmath.gridmath import simulate_grid

    g = GridConfig.from_dict(json.loads((ROOT / "games" / "cluster_8x8.json").read_text()))
    d = build_par(g, simulate_grid(g, 2000, workers=2))
    assert d.kind == "grid" and any(t.title == "Win distribution" for t in d.tables)
    e = Game(base_game(features=[FS], modes={"bonus": {"start": "fs", "cost": 10}}))
    stats = {m: simulate(e, 2000, workers=2, mode=m) for m in e.modes}
    d = build_par(e, mode_stats=stats)
    t = next(t for t in d.tables if t.title == "RTP by bet mode")
    assert [r[0] for r in t.rows] == ["base", "bonus"]
    assert b"<table>" in render(d, "html")


# ---------------------------------------------------------- engine server
def make(tmp_path, game_spec, juris="MGA", **prod):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "g.json").write_text(json.dumps(game_spec))
    pd = {"id": "eng", "game": "g.json", "jurisdiction": juris, "line_bets": [1, 2], "provider": "own_rgs",
          "currency": "GBP" if juris == "UKGC" else "EUR", "min_round_ms": 0, **prod}
    (tmp_path / "p.json").write_text(json.dumps(pd))
    store = Store(tmp_path / "db.sqlite")
    wallet = LocalWallet(store)
    svc = GameService([Product.load(tmp_path / "p.json")], store, wallet, demo=True)
    s = svc.open_session("p1", "eng")
    svc.demo_deposit(s["session_id"], 1_000_000)
    return svc, wallet, s["session_id"]


@pytest.fixture(autouse=True)
def fast_math(monkeypatch):
    from slotmath.gameserver import service as svc_mod

    monkeypatch.setattr(svc_mod.GameService, "SIM_ROUNDS_IF_NO_CACHE", 2000)


def live_spec():
    return json.loads((ROOT / "slotengine/examples/live_extras.json").read_text())


def test_engine_round_with_decisions(tmp_path):
    spec = live_spec()
    spec["round"] = []                                            # keep it to the feature decisions
    spec["features"] = [f for f in spec["features"] if f["type"] != "ladder"]
    svc, wallet, sid = make(tmp_path, spec)
    for i in range(300):
        r = svc.spin(sid, 1)
        if r["status"] == "AWAITING":
            p = r["pending"]
            with pytest.raises(Pending):
                svc.spin(sid, 1)                                  # must answer first
            bal = wallet.balance("p1")
            choice = p["options"][-1]
            r2 = svc.decide(sid, r["round_id"], choice)
            if p["cost"] and choice not in ("no", "collect"):
                assert wallet.balance("p1") <= bal - p["cost"] + r2["win"]
            assert r2["events"][: len(r["events"])] == r["events"]
            while r2["status"] == "AWAITING":
                r2 = svc.decide(sid, r["round_id"], r2["pending"]["options"][0])
            assert r2["status"] == "COMPLETED"
            return
        svc.ack(sid, r["round_id"])
    pytest.fail("no decision round in 300 spins")


def test_engine_player_state_and_pool(tmp_path):
    spec = live_spec()
    spec["features"] = [f for f in spec["features"] if f.get("name") == "vault"]
    spec["policy"] = {"*": "first"}
    spec["round"] = [{"type": "jackpot", "chance": [1, 50], "tiers": {"GRAND": 1},
                      "amounts": {"GRAND": {"pool": 5000, "contribution_ppm": 50000}}}]
    svc, wallet, sid = make(tmp_path, spec)
    for _ in range(120):
        r = svc.spin(sid, 1)
        while r["status"] == "AWAITING":               # the vault pick waits for the player
            r = svc.decide(sid, r["round_id"], r["pending"]["options"][0])
        svc.ack(sid, r["round_id"])
    st = svc.store.one("SELECT state FROM player_state WHERE player='p1'")
    assert st and json.loads(st["state"])
    pool = svc.store.one("SELECT value FROM jackpot_pools WHERE tier='GRAND'")
    assert pool and pool["value"] >= 5000


def test_engine_bonus_buy_and_jurisdiction(tmp_path):
    spec = base_game(features=[FS], modes={"bonus": {"start": "fs", "cost": 10}})
    spec["type"] = "engine"
    svc, wallet, sid = make(tmp_path, spec)
    before = wallet.balance("p1")
    r = svc.spin(sid, 1, mode="bonus")
    assert r["total_bet"] == 10 * 100 and "fs" in r["features"]
    assert wallet.balance("p1") == before - 1000 + r["win"]
    svc2, _, sid2 = make(tmp_path / "uk", spec, juris="UKGC", min_round_ms=2500)
    with pytest.raises(Forbidden, match="feature buy"):
        svc2.spin(sid2, 1, mode="bonus")


def test_par_endpoint(tmp_path):
    spec = base_game(features=[FS])
    spec["type"] = "engine"
    svc, _, _ = make(tmp_path, spec)
    httpd = serve(svc, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}/api/par?product=eng&format=xlsx") as r:
            assert r.headers["Content-Disposition"].endswith('PAR_eng.xlsx"')
            import openpyxl

            assert "Summary" in openpyxl.load_workbook(io.BytesIO(r.read())).sheetnames
    finally:
        httpd.shutdown()
