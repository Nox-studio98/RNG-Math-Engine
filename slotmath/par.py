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


def dump_config(cfg) -> str:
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


# ====================================================================== grid
def grid_par_sheet(cfg, m) -> str:
    """PAR sheet for a grid game. ``m`` is GameMath (exact) or SimMath (Monte Carlo)."""
    exact = not hasattr(m, "half_width")
    L: list[str] = []
    w = L.append
    mech = {"cluster": f"cluster pays (min {cfg.min_size}, {cfg.adjacency}-way adjacency)",
            "anywhere": f"pay anywhere (min {cfg.min_size} of a symbol)",
            "ways": "ways (left to right, adjacent columns)", "lines": f"{len(cfg.paylines)} paylines"}[cfg.pay_type]
    w(f"# PAR sheet — {cfg.name}\n")
    w(f"- Config fingerprint (SHA-256): `{cfg.fingerprint()}`")
    w(f"- Board: {cfg.cols} columns x {cfg.rows} rows; mechanic: {mech}")
    w(f"- Fill: {'reel strips ' + str([len(r) for r in cfg.fill.reels]) if cfg.fill.kind == 'reels' else 'independent weighted draw per cell'}")
    w(f"- Cascade: {'on, multipliers ' + str(list(cfg.cascade_multipliers)) if cfg.cascade else 'off'}")
    w(f"- Total bet = {cfg.bet_credits} credits; all pays below are credits\n")

    w("## 1. Method\n")
    if exact:
        w(f"**Exact.** All {cfg.cycle:,} stop combinations were played through the live engine, "
          "including every cascade. The free-spin feature uses the exact branching formulas. RTP is an exact fraction.\n")
    else:
        lo, hi = m.ci()
        w(f"**Monte Carlo.** {m.rounds:,} complete rounds were played through the live engine "
          f"(simulation RNG: Mersenne Twister, unbiased `randrange`, base seed {m.seed}, "
          f"{m.seconds:,.0f} s). The exact cycle is too large to enumerate. The 99% confidence interval "
          f"of RTP is [{lo:.4%}, {hi:.4%}] (±{m.half_width():.4%}).\n")
        w("Reproduce: `python -m slotmath analyze <game.json> --rounds "
          f"{m.rounds} --seed {m.seed}`\n")

    w("## 2. Return to player\n")
    w("| Component | RTP |")
    w("|---|---|")
    if exact:
        w(f"| Base game | {_pct(m.rtp_base)} |")
        if cfg.free_spins:
            w(f"| Free-spin feature | {_pct(m.rtp_feature)} |")
        w(f"| **Total** | **{_pct(m.rtp)}** (`{m.rtp}`) |")
        if m.capped:
            w(f"| **Total paid after {cfg.max_win_x:,}x cap** | **{_pct(m.rtp_paid)}** |")
    else:
        w(f"| Base game (incl. cascades, scatter) | {_pct(m.rtp_base)} |")
        if cfg.free_spins:
            w(f"| Free-spin feature | {_pct(m.rtp_feature)} |")
        w(f"| **Total (after cap)** | **{_pct(m.rtp)} ± {m.half_width():.4%}** (99%) |")
    w("")

    w("## 3. Volatility and frequencies (per paid round, x total bet)\n")
    w("| Metric | Value |")
    w("|---|---|")
    hf = float(m.hit_frequency)
    w(f"| Hit frequency (win or feature) | {hf:.3%} (1 in {1 / hf:,.2f}) |")
    w(f"| Standard deviation | {m.std_paid:.4f} |")
    w(f"| Volatility index (95%) | {m.volatility_index():.3f} |")
    if cfg.free_spins:
        tp = float(m.trigger_probability)
        w(f"| Feature trigger | {'1 in ' + format(1 / tp, ',.1f') if tp else 'not observed'} |")
        if not exact and m.triggers:
            w(f"| Avg free spins per trigger | {m.free_spins_played / m.triggers:.2f} |")
    if not exact:
        w(f"| Avg paying cascades per base spin | {m.cascades / m.rounds:.3f} |")
        w(f"| Highest round win observed | {m.max_credits / cfg.bet_credits:,.2f}x |")
        if cfg.max_win_x:
            w(f"| Max win cap {cfg.max_win_x:,}x reached | {m.cap_hits:,} times "
              f"({'1 in ' + format(m.rounds / m.cap_hits, ',.0f') if m.cap_hits else 'not observed'}) |")
    w(f"| Rounds for ±0.1% RTP at 99% | {m.spins_for_precision(0.001):,} |\n")

    if not exact:
        w("## 4. Round win distribution\n")
        w("| Win band (x bet) | Probability | RTP contribution |")
        w("|---|---|---|")
        labels = {"-1": "no win"}
        edges = BAND_EDGES_X
        for i, e in enumerate(edges):
            hi_ = edges[i + 1] if i + 1 < len(edges) else None
            labels[str(i)] = f"(0, {hi_})" if e == 0 else (f"[{e}, {hi_})" if hi_ else f">= {e}")
        for k in ["-1"] + [str(i) for i in range(len(edges))]:
            n = m.band_n.get(k, 0)
            if n:
                w(f"| {labels[k]} | {n / m.rounds:.5%} | {m.band_sum.get(k, 0) / (m.rounds * cfg.bet_credits):.4%} |")
        w("")
        w("## 5. Base-game RTP by symbol (incl. cascade multipliers)\n")
        w("| Symbol | RTP contribution |")
        w("|---|---|")
        for s, v in sorted(m.sym_base.items(), key=lambda kv: -kv[1]):
            w(f"| {s} | {v / (m.rounds * cfg.bet_credits):.4%} |")
        if m.scatter_base:
            w(f"| scatter pays | {m.scatter_base / (m.rounds * cfg.bet_credits):.4%} |")
        w("")
        w("Paying cascades per base spin: " + ", ".join(
            f"{k}{'+' if k == '10' else ''}: {v / m.rounds:.3%}" for k, v in sorted(m.base_casc_hist.items(), key=lambda kv: int(kv[0]))) + "\n")

    w("## 6. Paytable (credits; total bet = %d)\n" % cfg.bet_credits)
    tiers = sorted({k for p in cfg.paytable.values() for k in p})
    unit = {"cluster": "cluster size >=", "anywhere": "count >=", "ways": "columns", "lines": "in a row"}[cfg.pay_type]
    w("| Symbol | " + " | ".join(f"{unit} {k}" for k in tiers) + " |")
    w("|---|" + "---|" * len(tiers))
    for s, p in cfg.paytable.items():
        w(f"| {s} | " + " | ".join(str(p.get(k, "-")) for k in tiers) + " |")
    w("")
    if cfg.wild:
        w(f"- `{cfg.wild}` is wild: it joins/substitutes for every paying symbol.")
    if cfg.scatter:
        w(f"- `{cfg.scatter}` scatter, counted on the final board after cascades; pays (credits, highest tier <= count): "
          f"{dict(sorted(cfg.scatter_pays.items()))}.")
    if cfg.free_spins:
        fs = cfg.free_spins
        w(f"- Free spins: awards {dict(sorted(fs.awards.items()))}, wins x{fs.multiplier}, "
          f"retrigger {'on' if fs.retrigger else 'off'}, cascade multipliers "
          f"{list(cfg.free_cascade_multipliers or cfg.cascade_multipliers)}"
          f"{' (persist across free spins)' if cfg.persistent_multiplier else ''}.")
    if cfg.max_win_x:
        w(f"- Max win {cfg.max_win_x:,}x total bet per round; the round ends when reached.")
    w("")
    w("## 7. Fill\n")
    if cfg.fill.kind == "reels":
        for i, r in enumerate(cfg.fill.reels):
            w(f"- Column {i + 1} ({len(r)}): `{' '.join(r)}`")
    else:
        syms = sorted({s for col in cfg.fill.weights for s, _ in col})
        w("| Symbol | " + " | ".join(f"Col {i + 1}" for i in range(cfg.cols)) + " |")
        w("|---|" + "---|" * cfg.cols)
        for s in syms:
            w(f"| {s} | " + " | ".join(str(dict(c).get(s, 0)) for c in cfg.fill.weights) + " |")
    if cfg.free_fill:
        w("\nFree spins use their own fill (see config).")
    w("")
    return "\n".join(L)


BAND_EDGES_X = (0, 1, 2, 5, 10, 20, 50, 100, 500, 1000, 5000)
