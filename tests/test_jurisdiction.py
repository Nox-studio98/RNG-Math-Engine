import json

import pytest

from slotmath.cli import main
from slotmath.jurisdiction import Jurisdiction, Product, check_compliance, compliance_ok, list_jurisdictions

from conftest import ROOT, tiny_dict


def _product(tmp_path, juris: dict, **prod):
    (tmp_path / "games").mkdir(exist_ok=True)
    (tmp_path / "games" / "tiny.json").write_text(json.dumps(tiny_dict(**prod.pop("game", {}))))
    jp = tmp_path / "j.json"
    jp.write_text(json.dumps({"code": "TEST", "name": "Test", "currency": "EUR", **juris}))
    d = {"id": "tiny_test", "game": "games/tiny.json", "jurisdiction": str(jp),
         "line_bets": [1, 2, 5, 10], "default_line_bet": 1, "currency": "EUR", **prod}
    pp = tmp_path / "p.json"
    pp.write_text(json.dumps(d))
    return Product.load(pp)


def _status(findings, rule):
    return next(f.status for f in findings if f.rule == rule)


def test_bundled_profiles_load():
    codes = {j.code for j in list_jurisdictions()}
    assert {"UKGC", "DE_GGL", "MGA", "CW_CGA", "GENERIC"} <= codes


def test_bundled_products_pass():
    for p in sorted((ROOT / "products").glob("*.json")):
        assert compliance_ok(check_compliance(Product.load(p))), p.name


def test_min_rtp(tmp_path):
    from slotmath.gamemath import GameMath

    rtp = GameMath.compute(_product(tmp_path, {}).game).rtp_paid
    assert _status(check_compliance(_product(tmp_path, {"min_rtp": rtp + 0.001})), "min RTP") == "FAIL"
    assert _status(check_compliance(_product(tmp_path, {"min_rtp": rtp - 0.001})), "min RTP") == "PASS"


def test_stake_and_flags(tmp_path):
    p = _product(tmp_path, {"max_stake": 20, "autoplay": False, "min_round_ms": 2500},
                 autoplay=True, min_round_ms=0)
    f = check_compliance(p)
    assert _status(f, "max stake") == "FAIL"          # 10 x 4 lines = 40 > 20
    assert _status(f, "autoplay") == "FAIL"
    assert _status(f, "min round duration") == "PASS"  # jurisdiction value is enforced anyway
    assert p.effective_min_round_ms == 2500
    assert not p.autoplay_allowed


def test_cap_required(tmp_path):
    p = _product(tmp_path, {"max_win_x": 1000})
    assert _status(check_compliance(p), "max win cap") == "FAIL"
    p2 = _product(tmp_path, {"max_win_x": 1000}, game={"max_win_x": 500})
    assert _status(check_compliance(p2), "max win cap") == "PASS"


def test_age_stake_limit():
    j = Jurisdiction.from_dict({"code": "X", "name": "X", "max_stake": 500,
                                "max_stake_by_age": [{"max_age": 24, "max_stake": 200}]})
    assert j.max_stake_for_age(20) == 200
    assert j.max_stake_for_age(30) == 500
    assert j.max_stake_for_age(None) == 500


def test_import_game_cli(tmp_path):
    src = tmp_path / "newgame.json"
    src.write_text(json.dumps(tiny_dict(name="New game")))
    root = tmp_path / "proj"
    assert main(["import-game", str(src), "--jurisdiction", "UKGC", "--root", str(root), "--line-bets", "1,2,500"]) == 0
    prod = json.loads((root / "products" / "newgame_ukgc.json").read_text())
    assert prod["line_bets"] == [1, 2]       # 500 x 4 lines exceeds the UK stake limit, dropped
    assert prod["autoplay"] is False and prod["min_round_ms"] == 2500
    assert (root / "docs" / "PAR_newgame.md").exists()
