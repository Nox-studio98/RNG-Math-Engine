import json
import shutil
import threading
import urllib.request
import zipfile

import pytest

from slotmath.cli import export_math_xlsx, main
from slotmath.config import GameConfig
from slotmath.gameserver.api import serve
from slotmath.gameserver.service import GameService
from slotmath.gameserver.store import Store
from slotmath.gameserver.wallet import LocalWallet
from slotmath.jurisdiction import Product
from slotmath.package import PackageError, export_math_csv, import_package, load_math

from conftest import ROOT

EXAMPLE = ROOT / "examples" / "lucky_fruits"


def test_csv_round_trip(tmp_path, classic):
    export_math_csv(classic, tmp_path / "m")
    assert load_math(tmp_path / "m").fingerprint() == classic.fingerprint()


def test_xlsx_round_trip(tmp_path, classic):
    pytest.importorskip("openpyxl")
    export_math_xlsx(classic, tmp_path / "par.xlsx")
    assert load_math(tmp_path / "par.xlsx").fingerprint() == classic.fingerprint()


def test_csv_semicolon_and_ragged_strips(tmp_path):
    d = tmp_path / "m"
    d.mkdir()
    (d / "reels.csv").write_text("Reel1;Reel2;Reel3\nA;B;A\nB;A;B\nA;B;W\nW;;A\n")
    (d / "paytable.csv").write_text("symbol;3\nA;5\nB;3\nW;10\n")
    (d / "paylines.csv").write_text("0;0;0\n1;1;1\n")
    (d / "rules.json").write_text(json.dumps({"rows": 2, "wild": "W"}))
    cfg = load_math(d)
    assert cfg.reel_lengths == (4, 3, 4) and cfg.n_lines == 2


def test_import_example_package(tmp_path):
    rep = import_package(EXAMPLE, tmp_path)
    assert rep.ok and rep.rtp == pytest.approx(0.964875, abs=1e-12)
    assert (tmp_path / "packages" / "lucky_fruits" / "frontend" / "index.html").exists()
    ids = sorted(p.stem for p, _ in rep.products)
    assert ids == ["lucky_fruits_cw_cga", "lucky_fruits_mga", "lucky_fruits_ukgc"]
    uk = json.loads((tmp_path / "products" / "lucky_fruits_ukgc.json").read_text())
    assert uk["autoplay"] is False and uk["min_round_ms"] == 2500


def _copy_example(tmp_path, **manifest_changes):
    pkg = tmp_path / "pkg"
    shutil.copytree(EXAMPLE, pkg)
    man = json.loads((pkg / "slotgame.json").read_text())
    man.update(manifest_changes)
    (pkg / "slotgame.json").write_text(json.dumps(man))
    return pkg


def test_rtp_claim_mismatch_rejected(tmp_path):
    pkg = _copy_example(tmp_path, expected_rtp=0.97)
    with pytest.raises(PackageError, match="RTP mismatch"):
        import_package(pkg, tmp_path / "root")
    assert not (tmp_path / "root" / "games" / "lucky_fruits.json").exists()


def test_path_escape_rejected(tmp_path):
    pkg = _copy_example(tmp_path, math="../../etc")
    with pytest.raises(PackageError, match="escapes"):
        import_package(pkg, tmp_path / "root")


def test_zip_import_and_zip_slip(tmp_path):
    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as z:
        for f in EXAMPLE.rglob("*"):
            if f.is_file():
                z.write(f, "lucky_fruits/" + str(f.relative_to(EXAMPLE)))
    assert import_package(good, tmp_path / "root").ok
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("slotgame.json", "{}")
        z.writestr("../../evil.txt", "x")
    with pytest.raises(PackageError, match="unsafe"):
        import_package(evil, tmp_path / "root2")


def test_cli_run_refuses_bad_package(tmp_path):
    pkg = _copy_example(tmp_path, expected_rtp=0.5)
    assert main(["run", str(pkg), "--root", str(tmp_path / "r"), "--db", str(tmp_path / "db")]) == 2


def test_server_serves_custom_frontend_and_sdk(tmp_path):
    rep = import_package(EXAMPLE, tmp_path)
    products = [Product.load(p) for p, _ in rep.products]
    store = Store(tmp_path / "db.sqlite")
    svc = GameService(products, store, LocalWallet(store), demo=True)
    httpd = serve(svc, "127.0.0.1", 0, root_product="lucky_fruits_ukgc")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    get = lambda path: urllib.request.urlopen(base + path).read()  # noqa: E731
    try:
        assert b"Lucky" in get("/")                                  # custom build owns "/"
        assert b"Lucky" in get("/play/lucky_fruits_mga/")
        assert b"Lucky" in get("/play/lucky_fruits_mga/some/spa/route")  # SPA fallback
        assert b"SlotMath" in get("/sdk/slotmath.js") and b"verifyRound" in get("/sdk/slotmath.js")
        assert b"--accent" in get("/style.css")                     # built-in files the build lacks still resolve
        assert json.loads(get("/api/default-product"))["product"] == "lucky_fruits_ukgc"
        prods = json.loads(get("/api/products"))
        assert {p["frontend"] for p in prods} == {"custom"}
    finally:
        httpd.shutdown()
