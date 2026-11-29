"""PAR sheet (Markdown) for slotengine games, from Monte Carlo stats of every bet mode."""

from __future__ import annotations

from .catalogue import CATALOGUE
from .sim import BANDS, EngineStats

STAKE = {"ok": "ok", "in_round": "inside round", "decision": "live only (decision)", "player_state": "live only",
         "forbidden": "forbidden", "rule": "forbidden", "skill": "recommendation"}


def par_sheet(game, stats: dict[str, EngineStats]) -> str:
    base = stats.get("base") or next(iter(stats.values()))
    L: list[str] = []
    w = L.append
    w(f"# PAR sheet — {game.name}\n")
    w(f"- Engine definition fingerprint (SHA-256): `{game.fingerprint()}`")
    hs = " (variable heights)" if game.base.heights else ""
    w(f"- Board {game.n_cols} reels x {game.rows} rows{hs}; total bet = {game.bet_credits} credits; max win "
      f"{game.max_win_x:,}x" if game.max_win_x else f"- Board {game.n_cols} x {game.rows}; no max win cap")
    w(f"- Method: Monte Carlo through the live engine; simulation RNG Mersenne Twister (`randrange`), "
      f"seed {base.seed}; 99% confidence intervals")
    w(f"- Player decisions in the simulation follow the policy `{base.policy}`\n")

    w("## 1. Return to player by bet mode\n")
    w("| Mode | Cost | Rounds | RTP | 99% CI | Hit rate | Std dev | Max seen |")
    w("|---|---|---|---|---|---|---|---|")
    for m, st in stats.items():
        lo, hi = st.ci()
        w(f"| {m} | {st.cost:g}x | {st.rounds:,} | **{st.rtp:.4%}** | {lo:.3%} – {hi:.3%} | {st.hit_frequency:.3%} | "
          f"{st.std:.3f} | {st.max_credits / (game.bet_credits * st.cost):,.1f}x |")
    w("")
    w(f"Base mode split: base game {base.rtp_base:.3%}, features {base.rtp_feature:.3%}. "
      f"Rounds for ±0.1% RTP at 99%: {base.spins_for_precision(0.001):,}.\n")

    w("## 2. Features (base mode)\n")
    w("| Feature | Frequency |")
    w("|---|---|")
    for f, n in sorted(base.features.items()):
        w(f"| {f} | 1 in {base.rounds / n:,.1f} |")
    for t, n in sorted(base.jackpots.items()):
        w(f"| jackpot {t} | 1 in {base.rounds / n:,.0f} |")
    if base.cap_hits:
        w(f"| max win reached | 1 in {base.rounds / base.cap_hits:,.0f} |")
    w("")

    w("## 3. Round win distribution (base mode)\n")
    w("| Win (x bet) | Probability | RTP contribution |")
    w("|---|---|---|")
    labels = {"-1": "no win"}
    for i, e in enumerate(BANDS):
        hi_ = BANDS[i + 1] if i + 1 < len(BANDS) else None
        labels[str(i)] = f"(0, {hi_})" if e == 0 else (f"[{e}, {hi_})" if hi_ else f">= {e}")
    for k in ["-1"] + [str(i) for i in range(len(BANDS))]:
        n = base.band_n.get(k, 0)
        if n:
            w(f"| {labels[k]} | {n / base.rounds:.5%} | {base.band_sum.get(k, 0) / base.wager:.4%} |")
    w("")

    w("## 4. Mechanics\n")
    names = {n: name for n, name, _, _ in CATALOGUE}
    w("| Plugin | Catalogue | Stake Engine |")
    w("|---|---|---|")
    for p in game.plugins():
        st = getattr(p, "stake_status", p.stake)
        w(f"| `{p.uid}` | " + ", ".join(f"#{n} {names.get(n, '')}" for n in p.numbers) + f" | {STAKE.get(st, st)} |")
    for ev in game.base.evaluators:
        w(f"| pays `{ev.spec['type']}`" + (f" ({ev.spec['direction']})" if ev.spec.get("direction") else "") + " | | ok |")
    w("")
    w("## 5. Definition\n")
    w("The full game definition (reels or weights, pays, modifiers, features, modes) is the JSON file with the "
      "fingerprint above; every value used in this sheet comes from it.\n")
    return "\n".join(L)
