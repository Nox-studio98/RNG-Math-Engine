"""Command line: python -m slotmath <command> ..."""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid

from .audit import AuditLog, round_record, verify_chain
from .config import ConfigError, GameConfig
from .engine import SlotGame, verify_round
from .gamemath import GameMath
from .par import dump_config, par_sheet
from .rng import DeterministicRNG, ProvablyFairSession, SystemRNG
from .simulate import simulate
from .stats import export_raw, export_scaled, run_battery


def _rng(kind: str, seed: str | None):
    if kind == "system":
        return SystemRNG()
    if kind == "deterministic":
        return DeterministicRNG(seed or "slotmath")
    raise SystemExit(f"unknown rng {kind}")


def _progress(label: str):
    t0 = time.time()

    def cb(done: int, total: int) -> None:
        if sys.stderr.isatty():
            print(f"\r{label}: {done * 100 // total}% ({time.time() - t0:.0f}s)", end="", file=sys.stderr)
            if done == total:
                print(file=sys.stderr)

    return cb


def cmd_analyze(a) -> int:
    from .package import load_math

    cfg = load_math(a.config)
    for warn in cfg.warnings():
        print("WARNING:", warn)
    gm = GameMath.compute(cfg, progress=_progress("full cycle"))
    print(f"{cfg.name}  [{cfg.fingerprint()[:16]}]")
    print(f"  RTP total     {float(gm.rtp) * 100:.4f}%   exact {gm.rtp}")
    print(f"  RTP base      {float(gm.rtp_base) * 100:.4f}%")
    if cfg.free_spins:
        print(f"  RTP feature   {float(gm.rtp_feature) * 100:.4f}%")
        print(f"  trigger       1 in {float(1 / gm.trigger_probability):,.2f}")
    if gm.capped:
        print(f"  RTP paid      {gm.rtp_paid * 100:.4f}%   (after {cfg.max_win_x:,}x cap, "
              f"P(cap)={'%.3e' % gm.capped.p_max_win if gm.capped.p_max_win >= 1e-14 else '< 1e-14'})")
    print(f"  hit frequency {float(gm.hit_frequency) * 100:.3f}%")
    print(f"  std dev       {gm.std:.4f}   VI(95%) {gm.volatility_index():.3f}")
    print(f"  max base win  {float(gm.base.max_win):,.2f}x")
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(par_sheet(cfg, gm))
        print(f"PAR sheet written to {a.out}")
    if a.target is not None:
        ok = abs(gm.rtp_paid - a.target) <= a.tolerance
        print(f"target RTP {a.target:.4%} ± {a.tolerance:.4%}: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
    return 0


def cmd_simulate(a) -> int:
    cfg = GameConfig.load(a.config)
    gm = GameMath.compute(cfg)
    rng = _rng(a.rng, a.seed)
    t = time.time()
    sim = simulate(cfg, rng, a.rounds, progress=_progress("simulating"))
    dt = time.time() - t
    lo, hi = sim.confidence_interval()
    z = sim.z_score(gm.rtp_paid, gm.std_paid)
    print(f"rounds {sim.spins:,} in {dt:.1f}s ({sim.spins / dt:,.0f}/s), rng={a.rng}")
    print(f"  simulated RTP {sim.rtp * 100:.4f}%   99% CI [{lo * 100:.4f}%, {hi * 100:.4f}%]")
    print(f"  exact RTP     {gm.rtp_paid * 100:.4f}%   z = {z:+.3f}")
    print(f"  hit freq      {sim.hit_frequency * 100:.3f}% (exact {float(gm.hit_frequency) * 100:.3f}%)")
    if cfg.free_spins:
        print(f"  feature RTP   {sim.rtp_feature * 100:.4f}% (exact {float(gm.rtp_feature) * 100:.4f}%)")
        if sim.triggers:
            print(f"  trigger       1 in {sim.spins / sim.triggers:,.2f} (exact 1 in {float(1 / gm.trigger_probability):,.2f})")
    ok = abs(z) < 3.29  # two-sided 99.9%
    for t_ in sim.stop_uniformity(cfg):
        ok &= t_.passed(0.001)
        print(f"  {t_.name:28s} chi2={t_.statistic:9.2f}  p={t_.p_value:.4f}")
    print("RESULT:", "PASS — simulation consistent with exact math" if ok else "FAIL")
    return 0 if ok else 1


def cmd_rngtest(a) -> int:
    rng = _rng(a.rng, a.seed)
    results = run_battery(rng, samples=a.samples)
    fails = 0
    for r in results:
        flag = "ok " if r.passed(a.alpha) else "LOW"
        fails += not r.passed(a.alpha)
        print(f"  [{flag}] {r.name:40s} stat={r.statistic:12.4f}  p={r.p_value:.4f}  {r.detail}")
    expected = a.alpha * len(results)
    print(f"{fails}/{len(results)} below alpha={a.alpha} (about {expected:.2f} expected by chance for a good RNG)")
    return 0 if fails <= max(1, round(3 * expected)) else 1


def cmd_export(a) -> int:
    rng = _rng(a.rng, a.seed)
    if a.scaled:
        export_scaled(rng, a.out, a.scaled, a.count)
        print(f"wrote {a.count:,} values in [0,{a.scaled}) to {a.out}")
    else:
        export_raw(rng, a.out, a.bytes)
        print(f"wrote {a.bytes:,} bytes to {a.out}  (e.g. dieharder -a -g 201 -f {a.out})")
    return 0


def cmd_play(a) -> int:
    cfg = GameConfig.load(a.config)
    game = SlotGame(cfg, SystemRNG())
    log = AuditLog(a.log) if a.log else None
    session = ProvablyFairSession(a.client_seed) if a.client_seed else None
    if session:
        print(f"server seed commitment: {session.commitment}")
    for _ in range(a.rounds):
        res = game.play_provably_fair(session, a.line_bet) if session else game.play(a.line_bet)
        o = res.outcome
        extra = f", {len(o.free_spins)} free spins" if o.free_spins else ""
        nonce = f" nonce={res.nonce}" if res.nonce is not None else ""
        print(f"stops={list(o.base.stops)} bet={res.total_bet} win={res.win}{extra}{nonce}")
        if a.show:
            for row in o.base.window:
                print("   " + " ".join(f"{s:>3}" for s in row))
        if log:
            log.append(round_record(res, cfg.fingerprint(), "provably_fair" if session else "system",
                                    str(uuid.uuid4()), session.commitment if session else None,
                                    session.client_seed if session else None))
    if session:
        print(f"revealed server seed: {session.reveal()}  (rotate: never use this seed again)")
    return 0


def cmd_verify(a) -> int:
    cfg = GameConfig.load(a.config)
    try:
        o = verify_round(cfg, a.server_seed, a.commitment, a.client_seed, a.nonce)
    except ValueError as exc:
        print("FAIL:", exc)
        return 1
    print(f"commitment OK. nonce {a.nonce}: stops={list(o.base.stops)} win={o.total_credits} x line bet, "
          f"{len(o.free_spins)} free spins")
    return 0


def cmd_audit(a) -> int:
    ok, n, msg = verify_chain(a.log)
    print(f"{'OK' if ok else 'FAIL'}: {msg} ({n} records)")
    return 0 if ok else 1


def cmd_format(a) -> int:
    cfg = GameConfig.load(a.config)
    with open(a.config, "w", encoding="utf-8") as fh:
        fh.write(dump_config(cfg) + "\n")
    print(f"formatted {a.config}  fingerprint {cfg.fingerprint()}")
    return 0


def cmd_manifest(a) -> int:
    """SHA-256 of every source file + game fingerprints: identifies the exact build under test."""
    import hashlib
    from pathlib import Path

    root = Path(__file__).resolve().parent
    files = sorted(root.glob("*.py"))
    lines = []
    for f in files:
        lines.append(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  slotmath/{f.name}")
    for cfg_path in a.configs:
        cfg = GameConfig.load(cfg_path)
        lines.append(f"{cfg.fingerprint()}  game-config:{cfg_path} ({cfg.name})")
    combined = hashlib.sha256("\n".join(lines).encode()).hexdigest()
    print("\n".join(lines))
    print(f"{combined}  BUILD")
    return 0


def cmd_jurisdictions(a) -> int:
    from .jurisdiction import list_jurisdictions

    for j in list_jurisdictions():
        lim = []
        if j.min_rtp is not None:
            lim.append(f"min RTP {j.min_rtp:.0%}")
        if j.max_stake is not None:
            lim.append(f"max stake {j.max_stake} {j.currency} minor")
        if j.min_round_ms:
            lim.append(f"min round {j.min_round_ms} ms")
        if j.max_win_x:
            lim.append(f"max win {j.max_win_x}x")
        if not j.autoplay:
            lim.append("no autoplay")
        if not j.turbo:
            lim.append("no turbo")
        flag = "" if j.verified else "  [unverified]"
        print(f"{j.code:8s} {j.name}{flag}\n         {', '.join(lim) or 'no numeric limits set'}")
    return 0


def _print_findings(findings) -> bool:
    from .jurisdiction import compliance_ok

    for f in findings:
        print(f"  [{f.status:4s}] {f.rule:24s} {f.detail}")
    ok = compliance_ok(findings)
    print("COMPLIANCE:", "PASS" if ok else "FAIL")
    return ok


def cmd_compliance(a) -> int:
    from .jurisdiction import Product, check_compliance

    ok = True
    for path in a.products:
        p = Product.load(path)
        print(f"== {p.id}: {p.game.name} in {p.jurisdiction.name}")
        ok &= _print_findings(check_compliance(p))
    return 0 if ok else 1


def cmd_import(a) -> int:
    """Import a math model: validate, canonicalise, exact math, PAR sheet, product file, compliance."""
    from pathlib import Path

    from .jurisdiction import Product, check_compliance, load_jurisdiction

    root = Path(a.root) if a.root else Path(__file__).resolve().parent.parent
    for sub_dir in ("games", "docs", "products"):
        (root / sub_dir).mkdir(parents=True, exist_ok=True)
    cfg = GameConfig.load(a.file)
    game_id = a.id or Path(a.file).stem
    if not game_id.replace("_", "").replace("-", "").isalnum():
        raise ValueError("game id may only contain letters, digits, '-' and '_'")
    juris = load_jurisdiction(a.jurisdiction)
    game_path = root / "games" / f"{game_id}.json"
    if game_path.exists() and not a.force and GameConfig.load(game_path).fingerprint() != cfg.fingerprint():
        raise ValueError(f"{game_path} exists with different math; use --force or another --id")
    game_path.write_text(dump_config(cfg) + "\n", encoding="utf-8")
    print(f"game     {game_path.relative_to(root)}  fingerprint {cfg.fingerprint()[:16]}")

    gm = GameMath.compute(cfg, progress=_progress("full cycle"))
    par_path = root / "docs" / f"PAR_{game_id}.md"
    par_path.write_text(par_sheet(cfg, gm), encoding="utf-8")
    print(f"PAR      {par_path.relative_to(root)}  RTP {gm.rtp_paid:.4%}")

    line_bets = [int(x) for x in a.line_bets.split(",")]
    limit = juris.max_stake
    if limit is not None:
        line_bets = [b for b in line_bets if b * cfg.n_lines <= limit] or line_bets[:1]
    prod = {
        "id": f"{game_id}_{juris.code.lower()}",
        "game": f"../games/{game_id}.json",
        "jurisdiction": juris.code,
        "currency": juris.currency,
        "line_bets": line_bets,
        "default_line_bet": line_bets[0],
        "rng": a.rng,
        "autoplay": juris.autoplay,
        "turbo": juris.turbo,
        "min_round_ms": juris.min_round_ms or 0,
    }
    prod_path = root / "products" / f"{prod['id']}.json"
    prod_path.write_text(json.dumps(prod, indent=2) + "\n", encoding="utf-8")
    print(f"product  {prod_path.relative_to(root)}")
    return 0 if _print_findings(check_compliance(Product.load(prod_path), gm)) else 1


def _print_report(rep) -> bool:
    from .jurisdiction import compliance_ok

    print(f"game      {rep.game_path}")
    print(f"PAR sheet {rep.par_path}")
    print(f"frontend  {rep.frontend_path or 'built-in UI'}")
    exp = f" (stated {rep.expected_rtp:.4%}: MATCH)" if rep.expected_rtp is not None else " (no expected_rtp in manifest)"
    print(f"RTP       {rep.rtp:.6%}{exp}")
    ok = True
    for path, findings in rep.products:
        print(f"== product {path.stem}")
        ok &= _print_findings(findings)
    return ok and all(compliance_ok(f) for _, f in rep.products)


def cmd_import_package(a) -> int:
    from pathlib import Path

    from .package import import_package

    root = Path(a.root) if a.root else Path(__file__).resolve().parent.parent
    rep = import_package(a.package, root, progress=_progress("full cycle"))
    return 0 if _print_report(rep) else 1


def cmd_export_math(a) -> int:
    from pathlib import Path

    from .package import export_math_csv, load_math

    cfg = load_math(a.config)
    out = Path(a.out)
    if a.format == "csv":
        export_math_csv(cfg, out)
    else:
        export_math_xlsx(cfg, out)
    print(f"wrote {a.format} math to {out}  (fingerprint {cfg.fingerprint()[:16]})")
    return 0


def export_math_xlsx(cfg, out) -> None:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Reels"
    ws.append([f"Reel{i + 1}" for i in range(cfg.n_reels)])
    for r in range(max(cfg.reel_lengths)):
        ws.append([s[r] if r < len(s) else None for s in cfg.reels])
    counts = sorted({k for p in cfg.paytable.values() for k in p})
    ws = wb.create_sheet("Paytable")
    ws.append(["symbol", *counts])
    for sym, p in cfg.paytable.items():
        ws.append([sym, *[p.get(k) for k in counts]])
    ws = wb.create_sheet("Paylines")
    ws.append([f"Reel{i + 1}" for i in range(cfg.n_reels)])
    for line in cfg.paylines:
        ws.append(list(line))
    ws = wb.create_sheet("Rules")
    fmt = lambda m: ", ".join(f"{k}:{v}" for k, v in sorted(m.items()))  # noqa: E731
    rows = [("name", cfg.name), ("rows", cfg.rows), ("wild", cfg.wild), ("scatter", cfg.scatter),
            ("scatter_pays", fmt(cfg.scatter_pays))]
    if cfg.free_spins:
        rows += [("free_spins_awards", fmt(cfg.free_spins.awards)), ("free_spins_multiplier", cfg.free_spins.multiplier),
                 ("free_spins_retrigger", cfg.free_spins.retrigger)]
        if cfg.free_spins.reels:
            fr = wb.create_sheet("FreeReels")
            fr.append([f"Reel{i + 1}" for i in range(cfg.n_reels)])
            for r in range(max(len(x) for x in cfg.free_spins.reels)):
                fr.append([x[r] if r < len(x) else None for x in cfg.free_spins.reels])
    if cfg.max_win_x:
        rows.append(("max_win_x", cfg.max_win_x))
    ws.append(["key", "value"])
    for row in rows:
        ws.append(list(row))
    wb.save(out)


def cmd_run(a) -> int:
    """Import a package (or take a product file) and serve it locally."""
    from pathlib import Path

    from .gameserver.api import serve
    from .gameserver.service import GameService
    from .gameserver.store import Store
    from .gameserver.wallet import LocalWallet
    from .jurisdiction import Product
    from .package import MANIFEST, import_package

    root = Path(a.root) if a.root else Path(__file__).resolve().parent.parent
    src = Path(a.target)
    if src.suffix.lower() == ".zip" or (src / MANIFEST).exists():
        rep = import_package(src, root, progress=_progress("full cycle"))
        if not _print_report(rep):
            print("refusing to run: fix the FAIL items above")
            return 1
        paths = [p for p, _ in rep.products]
    else:
        paths = [src]
    products = [Product.load(p) for p in paths]
    root_pid = a.product or products[0].id
    store = Store(a.db)
    svc = GameService(products, store, LocalWallet(store), audit_path=a.audit, demo=not a.no_demo)
    if root_pid not in svc.products:
        raise ValueError(f"--product {root_pid} not in {list(svc.products)}")
    httpd = serve(svc, a.host, a.port, a.verbose, root_product=root_pid)
    print(f"\nrunning locally: http://{a.host}:{a.port}/   ({root_pid})")
    for pid in svc.products:
        print(f"  other products: http://{a.host}:{a.port}/play/{pid}/") if pid != root_pid else None
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_serve(a) -> int:
    import glob

    from .gameserver.api import serve
    from .gameserver.service import GameService
    from .gameserver.store import Store
    from .gameserver.wallet import LocalWallet
    from .jurisdiction import Product

    paths = a.products or sorted(glob.glob(str(__import__("pathlib").Path(__file__).resolve().parent.parent / "products" / "*.json")))
    products = [Product.load(p) for p in paths]
    store = Store(a.db)
    print(f"loading {len(products)} product(s), computing math + compliance...")
    svc = GameService(products, store, LocalWallet(store), audit_path=a.audit, demo=a.demo)
    for p in svc.list_products():
        print(f"  {p['id']:28s} {p['jurisdiction']:8s} {p['rng']}")
    httpd = serve(svc, a.host, a.port, a.verbose)
    print(f"serving on http://{a.host}:{a.port}  (demo={'on' if a.demo else 'off'})")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="slotmath", description="Fair RNG + exact slot math")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("analyze", help="exact math (full cycle) + PAR sheet")
    s.add_argument("config")
    s.add_argument("--out", help="write PAR sheet markdown here")
    s.add_argument("--target", type=float, help="required RTP, e.g. 0.96")
    s.add_argument("--tolerance", type=float, default=0.0005)
    s.set_defaults(fn=cmd_analyze)

    s = sub.add_parser("simulate", help="Monte Carlo through the live engine, checked against exact math")
    s.add_argument("config")
    s.add_argument("--rounds", type=int, default=200_000)
    s.add_argument("--rng", choices=["system", "deterministic"], default="system")
    s.add_argument("--seed")
    s.set_defaults(fn=cmd_simulate)

    s = sub.add_parser("rngtest", help="statistical test battery on the RNG + scaling")
    s.add_argument("--rng", choices=["system", "deterministic"], default="system")
    s.add_argument("--seed")
    s.add_argument("--samples", type=int, default=200_000)
    s.add_argument("--alpha", type=float, default=0.01)
    s.set_defaults(fn=cmd_rngtest)

    s = sub.add_parser("export-rng", help="dump RNG output for Dieharder / NIST STS / TestU01")
    s.add_argument("out")
    s.add_argument("--rng", choices=["system", "deterministic"], default="system")
    s.add_argument("--seed")
    s.add_argument("--bytes", type=int, default=10_000_000)
    s.add_argument("--scaled", type=int, help="write values in [0, N) as text instead of raw bytes")
    s.add_argument("--count", type=int, default=1_000_000)
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("play", help="play rounds (optionally provably fair, with audit log)")
    s.add_argument("config")
    s.add_argument("--rounds", type=int, default=5)
    s.add_argument("--line-bet", type=int, default=1)
    s.add_argument("--client-seed", help="enable provably-fair mode with this client seed")
    s.add_argument("--log", help="append rounds to this hash-chained audit log")
    s.add_argument("--show", action="store_true", help="print the window")
    s.set_defaults(fn=cmd_play)

    s = sub.add_parser("verify", help="replay a provably-fair round from the revealed seed")
    s.add_argument("config")
    s.add_argument("--server-seed", required=True)
    s.add_argument("--commitment", required=True)
    s.add_argument("--client-seed", required=True)
    s.add_argument("--nonce", type=int, required=True)
    s.set_defaults(fn=cmd_verify)

    s = sub.add_parser("audit-verify", help="check an audit log's hash chain")
    s.add_argument("log")
    s.set_defaults(fn=cmd_audit)

    s = sub.add_parser("format", help="rewrite a config file in canonical compact form")
    s.add_argument("config")
    s.set_defaults(fn=cmd_format)

    s = sub.add_parser("manifest", help="SHA-256 of source files and game configs (build identification)")
    s.add_argument("configs", nargs="*")
    s.set_defaults(fn=cmd_manifest)

    s = sub.add_parser("jurisdictions", help="list jurisdiction profiles")
    s.set_defaults(fn=cmd_jurisdictions)

    s = sub.add_parser("compliance", help="check product(s) against their jurisdiction")
    s.add_argument("products", nargs="+")
    s.set_defaults(fn=cmd_compliance)

    s = sub.add_parser("import-game", help="import a math model and create a product for a jurisdiction")
    s.add_argument("file")
    s.add_argument("--jurisdiction", required=True, help="profile code (see `jurisdictions`) or path")
    s.add_argument("--id", help="game id (default: file name)")
    s.add_argument("--line-bets", default="1,2,5,10,25", help="comma-separated line bets, minor units")
    s.add_argument("--rng", choices=["system", "provably_fair"], default="system")
    s.add_argument("--force", action="store_true")
    s.add_argument("--root", help="project root to write games/, docs/, products/ (default: this repo)")
    s.set_defaults(fn=cmd_import)

    s = sub.add_parser("serve", help="run the game server + web frontend")
    s.add_argument("products", nargs="*", help="product files (default: products/*.json)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--db", default="slotmath.db")
    s.add_argument("--audit", default="audit.jsonl")
    s.add_argument("--demo", action="store_true", help="enable demo deposits (no real wallet)")
    s.add_argument("--verbose", action="store_true")
    s.set_defaults(fn=cmd_serve)

    s = sub.add_parser("import-package", help="import a game package (math + frontend), check RTP and compliance")
    s.add_argument("package", help="directory with slotgame.json, or a .zip of it")
    s.add_argument("--root", help="project root (default: this repo)")
    s.set_defaults(fn=cmd_import_package)

    s = sub.add_parser("run", help="import a package (or use a product file) and run it locally")
    s.add_argument("target", help="package dir / .zip, or products/<id>.json")
    s.add_argument("--product", help="product id to serve at / (default: the first)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--db", default="slotmath-local.db")
    s.add_argument("--audit", default="audit-local.jsonl")
    s.add_argument("--root", help="project root (default: this repo)")
    s.add_argument("--no-demo", action="store_true", help="disable demo deposits")
    s.add_argument("--verbose", action="store_true")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("export-math", help="convert a math model to CSV directory or Excel workbook")
    s.add_argument("config", help="game JSON, CSV directory or .xlsx")
    s.add_argument("out")
    s.add_argument("--format", choices=["csv", "xlsx"], default="csv")
    s.set_defaults(fn=cmd_export_math)

    a = p.parse_args(argv)
    try:
        return a.fn(a)
    except (ConfigError, ValueError, FileNotFoundError, KeyError, json.JSONDecodeError) as exc:
        print("error:", exc, file=sys.stderr)
        return 2
