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
    cfg = GameConfig.load(a.config)
    for warn in cfg.warnings():
        print("WARNING:", warn)
    gm = GameMath.compute(cfg, progress=_progress("full cycle"))
    print(f"{cfg.name}  [{cfg.fingerprint()[:16]}]")
    print(f"  RTP total     {float(gm.rtp) * 100:.4f}%   exact {gm.rtp}")
    print(f"  RTP base      {float(gm.rtp_base) * 100:.4f}%")
    if cfg.free_spins:
        print(f"  RTP feature   {float(gm.rtp_feature) * 100:.4f}%")
        print(f"  trigger       1 in {float(1 / gm.trigger_probability):,.2f}")
    print(f"  hit frequency {float(gm.hit_frequency) * 100:.3f}%")
    print(f"  std dev       {gm.std:.4f}   VI(95%) {gm.volatility_index():.3f}")
    print(f"  max base win  {float(gm.base.max_win):,.2f}x")
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(par_sheet(cfg, gm))
        print(f"PAR sheet written to {a.out}")
    if a.target is not None:
        ok = abs(float(gm.rtp) - a.target) <= a.tolerance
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
    z = sim.z_score(gm.rtp, gm.std)
    print(f"rounds {sim.spins:,} in {dt:.1f}s ({sim.spins / dt:,.0f}/s), rng={a.rng}")
    print(f"  simulated RTP {sim.rtp * 100:.4f}%   99% CI [{lo * 100:.4f}%, {hi * 100:.4f}%]")
    print(f"  exact RTP     {float(gm.rtp) * 100:.4f}%   z = {z:+.3f}")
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

    a = p.parse_args(argv)
    try:
        return a.fn(a)
    except (ConfigError, ValueError, FileNotFoundError, json.JSONDecodeError) as exc:
        print("error:", exc, file=sys.stderr)
        return 2
