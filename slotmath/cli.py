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
    if getattr(cfg, "kind", "lines") == "grid":
        return _analyze_grid(cfg, a)
    if getattr(cfg, "kind", "lines") == "engine":
        return _analyze_engine(cfg, a)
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


def _analyze_engine(cfg, a) -> int:
    from slotengine.par import par_sheet as engine_par

    from .games import engine_math

    stats = {}
    for mode in cfg.modes:
        print(f"{cfg.name} [{mode}]: Monte Carlo, {a.rounds:,} rounds ...")
        st = engine_math(cfg, a.rounds, mode=mode, progress=_progress(mode))
        lo, hi = st.ci()
        print(f"  RTP {st.rtp:.4%}  99% CI [{lo:.4%}, {hi:.4%}]  hit {st.hit_frequency:.3%}  std {st.std:.3f}")
        stats[mode] = st
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(engine_par(cfg, stats))
        print(f"PAR sheet written to {a.out}")
    if a.target is not None:
        st = stats["base"]
        tol = max(a.tolerance, st.half_width())
        ok = abs(st.rtp - a.target) <= tol
        print(f"target RTP {a.target:.4%} ± {tol:.4%}: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
    return 0


def _analyze_grid(cfg, a) -> int:
    from .gridmath import exact_possible, grid_exact, save_cached, simulate_grid
    from .par import grid_par_sheet

    if exact_possible(cfg) and not a.force_sim:
        print(f"{cfg.name}: exact enumeration of {cfg.cycle:,} outcomes ...")
        m = grid_exact(cfg, a.workers)
        print(f"  RTP total     {float(m.rtp) * 100:.4f}%   exact {m.rtp}")
        if m.capped:
            print(f"  RTP paid      {m.rtp_paid * 100:.4f}% (after cap)")
    else:
        print(f"{cfg.name}: Monte Carlo, {a.rounds:,} rounds on {a.workers or __import__('os').cpu_count()} processes ...")
        m = simulate_grid(cfg, a.rounds, a.seed, a.workers, progress=_progress("simulating"))
        save_cached(m)
        lo, hi = m.ci()
        print(f"  RTP           {m.rtp * 100:.4f}%  99% CI [{lo * 100:.4f}%, {hi * 100:.4f}%]  ({m.seconds:.0f}s)")
        print(f"  base/feature  {m.rtp_base * 100:.3f}% / {m.rtp_feature * 100:.3f}%")
        if m.triggers:
            print(f"  trigger       1 in {m.rounds / m.triggers:,.1f}")
        print(f"  max observed  {m.max_credits / cfg.bet_credits:,.1f}x   cap hits {m.cap_hits}")
    print(f"  hit frequency {float(m.hit_frequency) * 100:.3f}%   std {m.std_paid:.3f}")
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(grid_par_sheet(cfg, m))
        print(f"PAR sheet written to {a.out}")
    if a.target is not None:
        tol = max(a.tolerance, m.half_width()) if hasattr(m, "half_width") else a.tolerance
        ok = abs(m.rtp_paid - a.target) <= tol
        print(f"target RTP {a.target:.4%} ± {tol:.4%}: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
    return 0


def cmd_par_export(a) -> int:
    from .games import compute_math, engine_math, is_engine
    from .package import load_math
    from .parexport import build_par, write_par

    cfg = load_math(a.game)
    if is_engine(cfg):
        stats = {m: engine_math(cfg, a.rounds, mode=m, progress=_progress(m)) for m in cfg.modes}
        data = build_par(cfg, mode_stats=stats)
    else:
        data = build_par(cfg, compute_math(cfg, rounds=a.rounds, progress=_progress("math")))
    outs = a.out
    for out in outs:
        path = write_par(data, out, a.format if len(outs) == 1 else None)
        print(f"wrote {path}  ({len(data.tables)} tables)")
    return 0


def cmd_simulate(a) -> int:
    from .games import compute_math, load_game

    cfg = load_game(a.config)
    gm = compute_math(cfg)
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
    from .games import load_game

    cfg = load_game(a.config)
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

    from .games import compute_math, is_grid, load_game
    from .jurisdiction import Product, check_compliance, load_jurisdiction
    from .package import load_math
    from .par import grid_par_sheet

    root = Path(a.root) if a.root else Path(__file__).resolve().parent.parent
    for sub_dir in ("games", "docs", "products"):
        (root / sub_dir).mkdir(parents=True, exist_ok=True)
    cfg = load_math(a.file)
    game_id = a.id or Path(a.file).stem
    if not game_id.replace("_", "").replace("-", "").isalnum():
        raise ValueError("game id may only contain letters, digits, '-' and '_'")
    juris = load_jurisdiction(a.jurisdiction)
    game_path = root / "games" / f"{game_id}.json"
    if game_path.exists() and not a.force and load_game(game_path).fingerprint() != cfg.fingerprint():
        raise ValueError(f"{game_path} exists with different math; use --force or another --id")
    game_path.write_text(dump_config(cfg) + "\n", encoding="utf-8")
    print(f"game     {game_path.relative_to(root)}  fingerprint {cfg.fingerprint()[:16]}")

    gm = compute_math(cfg, progress=_progress("math"))
    par_path = root / "docs" / f"PAR_{game_id}.md"
    par_path.write_text(grid_par_sheet(cfg, gm) if is_grid(cfg) else par_sheet(cfg, gm), encoding="utf-8")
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


def cmd_providers(a) -> int:
    from .providers import list_providers

    for p in list_providers():
        rules = []
        if p.rtp_min is not None:
            rules.append(f"RTP {p.rtp_min:.0%}-{p.rtp_max:.0%}")
        if p.require_wincap:
            rules.append("wincap required")
        if p.stateless:
            rules.append("stateless")
        if p.forbidden_features:
            rules.append("no " + "/".join(p.forbidden_features))
        flag = "" if p.verified else "  [unverified]"
        print(f"{p.code:13s} {p.model:12s} {p.name}{flag}\n              {'; '.join(rules) or 'rules come from the jurisdiction profile'}")
    return 0


def cmd_provider_check(a) -> int:
    from .games import load_game
    from .providers import check_provider, load_provider

    cfg = load_game(a.game)
    ok = True
    for code in a.provider:
        prov = load_provider(code)
        print(f"== {cfg.name} on {prov.name} ({prov.model})")
        ok &= _print_findings(check_provider(cfg, prov))
    return 0 if ok else 1


def cmd_stake_export(a) -> int:
    from .games import load_game
    from .providers import check_provider, load_provider
    from .stake import ModeSpec, export_stake, validate_export

    cfg = load_game(a.game)
    prov = load_provider("stake_engine")
    print(f"== provider checks: {cfg.name}")
    if not _print_findings(check_provider(cfg, prov)) and not a.force:
        print("fix the FAIL items above (or pass --force to export anyway)")
        return 1
    modes = [ModeSpec.parse(m) for m in (a.mode or ["base"])]
    if a.sims:
        modes = [ModeSpec(m.name, m.cost, a.sims, m.buy_bonus) for m in modes]
    boost = load_game(a.boost) if a.boost else None
    summary = export_stake(cfg, a.out, modes, seed=a.seed, workers=a.workers, compress=not a.no_compress,
                           progress=_progress("books"), boost=boost, boost_sims=a.boost_sims,
                           wincap_books=a.wincap_books)
    for name, m in summary["modes"].items():
        print(f"mode {name:8s} books {m['sims']:,}  cost {m['cost']}  RTP {m['rtp']:.4%}")
        wc = m.get("wincap")
        if wc:
            odds = f"1 in {1 / wc['p_cap']:,.0f}" if wc["p_cap"] else "not found"
            se = f" (±{wc['rel_se']:.0%} rel. std. error)" if wc.get("rel_se") else ""
            print(f"     wincap search: {wc['boost_sims']:,} boosted rounds -> {wc['books']} wincap books, "
                  f"estimated real probability {odds}{se}")
            if wc.get("rel_se") and wc["rel_se"] > 0.3:
                print("     WARNING: estimate is noisy; more --boost-sims or a boost closer to the real game")
    print(f"\nwrote {a.out}/index.json, books_*.jsonl{'' if a.no_compress else '.zst'}, lookUpTable_*_0.csv")
    if a.target_rtp:
        from .stake import retarget_export

        for name, d in retarget_export(a.out, a.target_rtp).items():
            warn = "  <- distribution strongly reshaped: improve the math instead" if d["ess_share"] < 0.5 else ""
            print(f"weights {name:8s} RTP -> {d['rtp']:.4%}  effective sample share {d['ess_share']:.1%}  "
                  f"max/min weight {d['weight_ratio']:,.1f}{warn}")
    print("== Stake math validation")
    findings, _ = validate_export(a.out)
    ok = _print_findings(findings)
    return 0 if ok else 1


def cmd_stake_validate(a) -> int:
    from .stake import validate_export

    if a.target_rtp:
        from .stake import retarget_export

        for name, d in retarget_export(a.dir, a.target_rtp).items():
            print(f"weights {name}: RTP -> {d['rtp']:.4%}, effective sample share {d['ess_share']:.1%}")
    findings, stats = validate_export(a.dir)
    for st in stats.values():
        print(f"mode {st.name}: RTP {st.rtp:.4%}, hit 1 in {st.hit_one_in:.2f}, std {st.std:.3f}, "
              f"max {st.max_payout / 100:,.2f}x (1 in {1 / st.max_win_prob:,.0f})")
    return 0 if _print_findings(findings) else 1


def cmd_stake_rgs(a) -> int:
    import subprocess
    import tempfile

    from .stake_rgs import serve_rgs

    tls = None
    scheme = "http"
    if a.https:
        d = tempfile.mkdtemp(prefix="slotmath-tls-")
        cert, key = f"{d}/cert.pem", f"{d}/key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert,
                        "-days", "7", "-subj", f"/CN={a.host}"], check=True, capture_output=True)
        tls, scheme = (cert, key), "https"
    httpd = serve_rgs(a.dir, a.host, a.port, a.frontend, tls)
    modes = ", ".join(f"{n} (cost {m.cost}, {len(m.ids):,} books)" for n, m in httpd.rgs.modes.items())
    print(f"Stake RGS emulator on {scheme}://{a.host}:{a.port}  modes: {modes}")
    if a.frontend:
        print(f"launch: {scheme}://{a.host}:{a.port}/?sessionID=local-dev&rgs_url={a.host}:{a.port}"
              "&lang=en&currency=USD&device=desktop&social=false&demo=false")
    if scheme == "https":
        print("self-signed certificate: open the URL once and accept the browser warning")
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
    s.add_argument("--rounds", type=int, default=1_000_000, help="grid games: Monte Carlo rounds")
    s.add_argument("--seed", type=int, default=1, help="grid games: simulation seed")
    s.add_argument("--workers", type=int, help="grid games: processes (default: all cores)")
    s.add_argument("--force-sim", action="store_true", help="grid games: simulate even if exact is possible")
    s.set_defaults(fn=cmd_analyze)

    s = sub.add_parser("par-export", help="export a PAR sheet as xlsx / csv (zip) / json / html / md")
    s.add_argument("game", help="game JSON (line, grid or engine), CSV folder or xlsx")
    s.add_argument("out", nargs="+", help="output file(s); the format comes from the extension")
    s.add_argument("--format", choices=["xlsx", "csv", "json", "html", "md"])
    s.add_argument("--rounds", type=int, default=1_000_000, help="Monte Carlo rounds (grid / engine games)")
    s.set_defaults(fn=cmd_par_export)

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

    s = sub.add_parser("providers", help="list publisher / provider profiles")
    s.set_defaults(fn=cmd_providers)

    s = sub.add_parser("provider-check", help="check a game's mechanics against provider rules")
    s.add_argument("game")
    s.add_argument("--provider", action="append", default=None, help="provider code (repeatable; default: all)")
    s.set_defaults(fn=lambda a: cmd_provider_check(
        __import__("argparse").Namespace(**{**vars(a), "provider": a.provider or
                                             [p.code for p in __import__("slotmath.providers", fromlist=["x"]).list_providers()]})))

    s = sub.add_parser("stake-export", help="simulate books + lookup tables for Stake Engine and validate them")
    s.add_argument("game")
    s.add_argument("out")
    s.add_argument("--mode", action="append",
                   help="bet mode, e.g. base  |  bonus:buy,cost=100  |  bonus:buy,cost=auto  (repeatable)")
    s.add_argument("--sims", type=int, help="simulations per mode (Stake expects 100k-1M)")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--workers", type=int)
    s.add_argument("--no-compress", action="store_true", help="write readable .jsonl books (debug)")
    s.add_argument("--target-rtp", type=float, help="re-weight every mode's LUT to this RTP (min-KL tilt)")
    s.add_argument("--boost", help="boosted copy of the game (only weights / multiplier value weights differ) used "
                                   "to find max-win books by importance sampling")
    s.add_argument("--boost-sims", type=int, default=400_000)
    s.add_argument("--wincap-books", type=int, default=200)
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_stake_export)

    s = sub.add_parser("stake-validate", help="validate an exported Stake math folder")
    s.add_argument("dir")
    s.add_argument("--target-rtp", type=float, help="re-weight LUTs to this RTP before validating")
    s.set_defaults(fn=cmd_stake_validate)

    s = sub.add_parser("stake-rgs", help="local Stake RGS emulator over exported books (test your Stake frontend)")
    s.add_argument("dir")
    s.add_argument("--frontend", help="static frontend build to serve at /")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8100)
    s.add_argument("--https", action="store_true", help="self-signed TLS (frontends that call https://{rgs_url})")
    s.set_defaults(fn=cmd_stake_rgs)

    a = p.parse_args(argv)
    try:
        return a.fn(a)
    except (ConfigError, ValueError, FileNotFoundError, KeyError, json.JSONDecodeError) as exc:
        print("error:", exc, file=sys.stderr)
        return 2
