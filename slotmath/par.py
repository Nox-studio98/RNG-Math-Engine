"""PAR sheet (Probability Accounting Report) generator — Markdown, for lab submission."""

from __future__ import annotations

import json
import re
from collections import Counter
from fractions import Fraction

from .analysis import analytic, scatter_distribution
from .config import GameConfig
from .gamemath import GameMath, analytic_rtp


def _pct(x: Fraction | float, digits: int = 4) -> str:
    return f"{float(x) * 100:.{digits}f}%"


def _one_in(p: Fraction) -> str:
    return "never" if p == 0 else f"1 in {float(1 / p):,.2f}"


def dump_config(cfg: GameConfig) -> str:
    """Pretty JSON with each strip / payline / pay map on one line."""
    text = json.dumps(cfg.to_dict(), indent=2)
    return re.sub(r"\[\s+([^\[\]{}]*?)\s+\]", lambda m: "[" + re.sub(r"\s+", " ", m.group(1)) + "]", text)


def par_sheet(cfg: GameConfig, gm: GameMath | None = None) -> str:
    gm = gm or GameMath.compute(cfg)
    an = analytic(cfg)
    rtp_check = analytic_rtp(cfg)
    L: list[str] = []
    w = L.append

    w(f"# PAR sheet — {cfg.name}\n")
    w(f"- Config fingerprint (SHA-256): `{cfg.fingerprint()}`")
    w(f"- Layout: {cfg.n_reels} reels x {cfg.rows} rows, {cfg.n_lines} paylines, reel lengths {list(cfg.reel_lengths)}")
    w(f"- Base-game cycle: {cfg.cycle:,} equally likely stop combinations\n")

    w("## 1. Return to player\n")
    w("| Component | RTP | Exact value |")
    w("|---|---|---|")
    w(f"| Base game (lines + scatter) | {_pct(gm.rtp_base)} | `{gm.rtp_base}` |")
    if cfg.free_spins:
        w(f"| Free-spin feature | {_pct(gm.rtp_feature)} | `{gm.rtp_feature}` |")
    w(f"| **Total** | **{_pct(gm.rtp)}** | `{gm.rtp}` |")
    if gm.capped:
        w(f"| Max win cap {cfg.max_win_x:,}x: reduction | -{_pct(float(gm.rtp) - gm.rtp_paid, 6)} | numerical |")
        w(f"| **Total paid (after cap)** | **{_pct(gm.rtp_paid)}** | `{gm.rtp_paid:.12f}` |")
    w("")
    verdict = "MATCH" if rtp_check == gm.rtp else "MISMATCH — DO NOT SUBMIT"
    w(f"Independent verification: analytic (symbol-count) RTP = `{rtp_check}` → **{verdict}** "
      "with the full-cycle enumeration.\n")

    w("## 2. Volatility and frequencies (per paid round, x total bet)\n")
    w("| Metric | Value |")
    w("|---|---|")
    w(f"| Hit frequency (any win or feature) | {_pct(gm.hit_frequency, 3)} ({_one_in(gm.hit_frequency)}) |")
    w(f"| Standard deviation | {gm.std_paid:.4f} |")
    if gm.capped:
        p = gm.capped.p_max_win
        odds = f"P = {p:.3e}, 1 in {1 / p:,.0f}" if p >= 1e-14 else "P < 1e-14, below numerical precision"
        w(f"| Max win cap | {cfg.max_win_x:,}x total bet ({odds}) |")
    w(f"| Volatility index (95%, 1.96σ) | {gm.volatility_index():.4f} |")
    if cfg.free_spins:
        w(f"| Feature trigger | {_one_in(gm.trigger_probability)} |")
        w(f"| Avg free spins per trigger (incl. retriggers) | {float(gm.expected_free_spins_per_trigger):.4f} |")
        w(f"| Avg feature win per trigger | {float(gm.expected_feature_win):.4f}x |")
    w(f"| Max single base spin win | {float(gm.base.max_win):,.2f}x ({_one_in(Fraction(gm.base.max_win_combos, gm.base.cycle))}) |")
    w(f"| Rounds for ±0.1% RTP at 99% confidence | {gm.spins_for_precision(0.001):,} |")
    w(f"| Rounds for ±0.5% RTP at 99% confidence | {gm.spins_for_precision(0.005):,} |\n")

    w("## 3. Base spin win distribution (single spin, excluding feature continuation)\n")
    w("| Win band | Probability | Odds | RTP contribution |")
    w("|---|---|---|---|")
    for label, p, r in gm.base.bands():
        w(f"| {label} | {_pct(p, 5)} | {_one_in(p)} | {_pct(r)} |")
    w("")

    w("## 4. Line wins by symbol (per payline, base reels)\n")
    w("| Symbol | Count | Pay (x line bet) | Combos per line | Probability per line | RTP contribution |")
    w("|---|---|---|---|---|---|")
    for (sym, cnt), (n, pay) in sorted(an.contributions.items(), key=lambda kv: (-kv[1][1], kv[0])):
        p = Fraction(n, an.cycle)
        w(f"| {sym} | {cnt} | {pay} | {n:,} | {_one_in(p)} | {_pct(p * pay)} |")
    w(f"\nLine hit probability per payline: {_pct(an.line_hit_probability, 3)}. "
      f"Lines RTP {_pct(an.rtp_lines)}, scatter RTP {_pct(an.rtp_scatter)} (base game, before feature).\n")

    if cfg.scatter:
        w("## 5. Scatter distribution (base reels)\n")
        w("| Scatters | Combos | Probability | Pay (x total bet) | Free spins |")
        w("|---|---|---|---|---|")
        for k, n in sorted(scatter_distribution(cfg).items()):
            fs = cfg.free_spins.award(k) if cfg.free_spins else 0
            w(f"| {k} | {n:,} | {_one_in(Fraction(n, cfg.cycle))} | {cfg.scatter_pays.get(k, 0)} | {fs} |")
        w("")

    w("## 6. Reel strips and symbol counts\n")
    syms = list(cfg.symbols)
    w("| Symbol | " + " | ".join(f"Reel {i + 1}" for i in range(cfg.n_reels)) + " |")
    w("|---|" + "---|" * cfg.n_reels)
    counts = [Counter(s) for s in cfg.reels]
    for s in syms:
        w(f"| {s} | " + " | ".join(str(c.get(s, 0)) for c in counts) + " |")
    w("| **Total** | " + " | ".join(str(n) for n in cfg.reel_lengths) + " |\n")
    for i, strip in enumerate(cfg.reels):
        w(f"- Reel {i + 1} (stop 0 → {len(strip) - 1}): `{' '.join(strip)}`")
    if cfg.free_spins and cfg.free_spins.reels:
        for i, strip in enumerate(cfg.free_spins.reels):
            w(f"- Free-spin reel {i + 1}: `{' '.join(strip)}`")
    w("")

    w("## 7. Paytable and rules\n")
    w("| Symbol | " + " | ".join(f"{k} of a kind" for k in range(1, cfg.n_reels + 1)) + " |")
    w("|---|" + "---|" * cfg.n_reels)
    for s, pays in cfg.paytable.items():
        w(f"| {s} | " + " | ".join(str(pays.get(k, "-")) for k in range(1, cfg.n_reels + 1)) + " |")
    w("")
    w("- Line pays are x line bet, left to right from reel 1, consecutive reels, highest win per line only.")
    if cfg.wild:
        w(f"- `{cfg.wild}` is wild and substitutes for all symbols except `{cfg.scatter}`; a line pays "
          "the higher of the pure-wild win and the substituted win.")
    if cfg.scatter:
        w(f"- `{cfg.scatter}` pays anywhere x total bet: {dict(sorted(cfg.scatter_pays.items()))}.")
    if cfg.free_spins:
        fs = cfg.free_spins
        w(f"- Free spins: awards {dict(sorted(fs.awards.items()))} by scatter count, all wins x{fs.multiplier}, "
          f"retrigger {'on' if fs.retrigger else 'off'}, played at the triggering bet.")
    if cfg.max_win_x:
        w(f"- Max win: a round pays at most {cfg.max_win_x:,}x total bet; when reached the round ends "
          "and remaining free spins are forfeited.")
    w("- Reel stop i shows strip[(i + row) mod length] on rows 0 (top) to rows-1.\n")

    w("## 8. Paylines (row index per reel, 0 = top)\n")
    for j, line in enumerate(cfg.paylines):
        w(f"- Line {j + 1}: {list(line)}")
    w("")
    return "\n".join(L)
