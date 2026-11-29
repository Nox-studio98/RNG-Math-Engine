"""Tune a game's RTP by scaling every money value (dev tool).

Scaled: paytables, scatter pays, coin values, ``credits:N`` prizes, ladder levels, survival
prizes, fixed jackpots and pool seeds, collection / countdown credit rewards.
Not scaled: multipliers, weights, counts. RTP is close to linear in these values (caps,
integer rounding and ``multiplier:K`` prizes make it slightly non-linear), so a few
simulate -> rescale iterations converge.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from .sim import simulate

_CREDITS = re.compile(r"^credits:(\d+)$")


def _s(v: int, k: float) -> int:
    v = int(v)
    return 0 if v == 0 else max(1, round(v * k))


def _scale_keys(d: dict, k: float) -> dict:
    out: dict[str, Any] = {}
    for key, w in d.items():
        nk = str(_s(int(key), k))
        out[nk] = out.get(nk, 0) + w
    return out


def _scale_prize_keys(d: dict, k: float) -> dict:
    out: dict[str, Any] = {}
    for key, w in d.items():
        m = _CREDITS.match(str(key))
        nk = f"credits:{_s(int(m.group(1)), k)}" if m else key
        out[nk] = out.get(nk, 0) + w
    return out


def scale_money(spec: dict[str, Any], k: float) -> dict[str, Any]:
    s = copy.deepcopy(spec)

    def pays(lst):
        for p in lst or []:
            if "paytable" in p:
                p["paytable"] = {sym: {n: _s(v, k) for n, v in t.items()} for sym, t in p["paytable"].items()}
            if "pays" in p:
                p["pays"] = {n: _s(v, k) for n, v in p["pays"].items()}

    def feature(f):
        if "phase" in f and isinstance(f["phase"], dict):
            pays(f["phase"].get("pays"))
        for v in (f.get("variants") or {}).values():
            pays(v.get("pays"))
        if f.get("type") == "hold_and_win":
            f["values"] = _scale_keys(f["values"], k)
            if isinstance(f.get("upgrade"), dict):
                f["upgrade"] = _scale_keys(f["upgrade"], k)
            for t, a in (f.get("jackpots") or {}).items():
                f["jackpots"][t] = {**a, "pool": _s(a.get("pool", 0), k)} if isinstance(a, dict) else _s(a, k)
            fb = f.get("full_board") or {}
            if "credits" in fb:
                fb["credits"] = _s(fb["credits"], k)
        for key in ("segments", "prizes"):
            if isinstance(f.get(key), dict):
                f[key] = _scale_prize_keys(f[key], k)
        if f.get("type") == "wheel":
            f["jackpots"] = {t: _s(a, k) for t, a in (f.get("jackpots") or {}).items()}
        if f.get("type") == "survival":
            f["prize"] = _scale_keys(f["prize"], k)
        if f.get("type") == "ladder":
            f["levels"] = [_s(x, k) for x in f["levels"]]
        cd = (f.get("countdown") or {}).get("reward") or {}
        if "credits" in cd:
            cd["credits"] = _s(cd["credits"], k)
        for st in f.get("stages", []):
            feature(st)

    pays(s.get("pays"))
    for sym, role in (s.get("symbols") or {}).items():
        if role.get("role") == "coin" and "values" in role:
            role["values"] = _scale_keys(role["values"], k)
    for f in s.get("features", []):
        feature(f)
    for p in s.get("round", []):
        if p.get("type") == "jackpot":
            p["amounts"] = {t: ({**a, "pool": _s(a["pool"], k)} if isinstance(a, dict) else _s(a, k))
                            for t, a in p["amounts"].items()}
    for m in s.get("modifiers", []):
        for lv in m.get("levels", []):
            if "credits" in lv.get("reward", {}):
                lv["reward"]["credits"] = _s(lv["reward"]["credits"], k)
    return s


def tune(spec: dict[str, Any], target: float, rounds: int = 200_000, iterations: int = 4, mode: str = "base",
         seed: int = 1, workers: int | None = None, log=print) -> tuple[dict[str, Any], Any]:
    cur = copy.deepcopy(spec)
    k_total = 1.0
    stats = None
    for i in range(iterations):
        stats = simulate(cur, rounds, seed=seed + i, workers=workers, mode=mode)
        log(f"  iter {i + 1}: scale {k_total:.4f} -> RTP {stats.rtp:.4%} ± {stats.half_width():.3%}")
        if abs(stats.rtp - target) <= max(stats.half_width(), 0.002):
            break
        k = target / stats.rtp if stats.rtp > 0 else 2.0
        k_total *= k
        cur = scale_money(spec, k_total)
    return cur, stats


def price_modes(spec: dict[str, Any], rounds: int = 100_000, workers: int | None = None, log=print) -> dict[str, Any]:
    """Set each bought mode's cost so its RTP equals the base mode's RTP:
    cost = E[mode payout] / base RTP (rounded to a whole number, as a price on a button)."""
    s = copy.deepcopy(spec)
    base = simulate(s, rounds, workers=workers).rtp
    for name, ms in (s.get("modes") or {}).items():
        if not ms.get("start"):
            continue
        probe = copy.deepcopy(s)
        probe["modes"][name]["cost"] = 1
        mean_x = simulate(probe, rounds, workers=workers, mode=name).rtp      # payout per round, x bet
        cost = max(1, round(mean_x / base))
        log(f"  mode {name}: E[payout] {mean_x:,.2f}x bet / base RTP {base:.3%} -> cost {cost}")
        ms["cost"] = cost
    return s
