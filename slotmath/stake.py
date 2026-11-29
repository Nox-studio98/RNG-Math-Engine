"""Stake Engine export: books + lookup tables + index.json, and their validation.

Stake Engine is a *precomputed* platform. Rounds are simulated in advance and
uploaded:

    index.json                      {"modes": [{"name", "cost", "events", "weights"}]}
    books_<mode>.jsonl.zst          one JSON per line: {"id", "payoutMultiplier", "events": [...]}
    lookUpTable_<mode>_0.csv        sim_id,weight,payoutMultiplier   (no header, integers)

At play time the RGS picks a book by weight and returns its events. RTP is set
entirely by the LUT: RTP = sum(w*p) / (100 * cost * sum(w)).

Each book is one full round played through the live engine (base spin,
cascades, free spins, max win cap). Amounts in events and ``payoutMultiplier``
are integers x100 of the bet (10 = 0.1x). Weights are uniform (1), so the mode
RTP equals the simulated mean. Stake's optimiser can re-weight later.

Event names follow the Stake standard set (reveal, winInfo, tumbleBoard,
setTumbleWin, updateGlobalMult, setWin, freeSpinTrigger, updateFreeSpin,
freeSpinRetrigger, freeSpinEnd, wincap, setTotalWin, finalWin). Their payload
fields are defined here (board is ``board[reel][row]``), and the game's frontend
must read the same fields. See docs/PROVIDERS.md.

Bonus-buy modes play the round conditioned on the feature triggering (base
spins are drawn until one triggers). That is the exact conditional distribution
of a triggered round, which is what a bought bonus is.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .engine import RoundOutcome, play_round
from .games import game_from_dict, is_engine, is_grid
from .gridmath import FastRNG
from .providers import Provider, load_provider

MAX_BUY_ATTEMPTS = 1_000_000


class ExportError(ValueError):
    pass


@dataclass(frozen=True)
class ModeSpec:
    name: str
    cost: float = 1.0
    sims: int = 100_000
    buy_bonus: bool = False

    @classmethod
    def parse(cls, text: str) -> "ModeSpec":
        """'base' | 'base:sims=100000' | 'bonus:buy,cost=100,sims=50000' | 'bonus:buy,cost=auto'"""
        name, _, opts = text.partition(":")
        kw: dict[str, Any] = {"name": name}
        for part in filter(None, opts.split(",")):
            k, _, v = part.partition("=")
            if k == "buy":
                kw["buy_bonus"] = True
            elif k == "cost":
                kw["cost"] = -1.0 if v == "auto" else float(v)
            elif k == "sims":
                kw["sims"] = int(float(v))
            else:
                raise ExportError(f"unknown mode option '{k}'")
        return cls(**kw)


# ------------------------------------------------------------------ events
def _x100(credits: int, n: int, scale: int) -> int:
    v, r = divmod(credits * scale, n)
    if r:
        raise ExportError(f"win of {credits} credits is not a whole x{scale} payout for bet {n} credits")
    return v


def _board(window) -> list[list[str]]:
    rows = len(window)
    cols = len(window[0])
    return [[window[r][c] for r in range(rows)] for c in range(cols)]


def _pos(r: int, c: int) -> dict[str, int]:
    return {"reel": c, "row": r}


def _spin_events(cfg, spin, game_type: str, fs_mult: int, n: int, scale: int) -> tuple[list[dict], int]:
    """Events for one spin; returns (events, spin win x100)."""
    ev: list[dict[str, Any]] = []
    m = fs_mult if game_type == "freegame" else 1
    if is_grid(cfg):
        reveal = {"type": "reveal", "board": _board(spin.initial), "gameType": game_type,
                  "paddingPositions": list(spin.stops)}
        if spin.initial_mults:
            reveal["multipliers"] = [{**_pos(r, c), "value": v} for r, c, v in spin.initial_mults]
        ev.append(reveal)
        tumble = 0
        last_mult = 1
        for k, st in enumerate(spin.steps):
            if st.multiplier != last_mult:
                ev.append({"type": "updateGlobalMult", "globalMult": st.multiplier})
                last_mult = st.multiplier
            wins = [{"symbol": w.symbol, "kind": w.size, "win": _x100(w.base_credits * st.multiplier * m, n, scale),
                     "positions": [_pos(r, c) for r, c in w.positions],
                     "meta": {"multiplier": st.multiplier, "ways": w.ways, "baseWin": _x100(w.base_credits * m, n, scale)}}
                    for w in st.wins]
            step_win = _x100(st.credits * m, n, scale)
            ev.append({"type": "winInfo", "totalWin": step_win, "wins": wins})
            tumble += step_win
            ev.append({"type": "setTumbleWin", "amount": tumble})
            nxt = spin.steps[k + 1].grid if k + 1 < len(spin.steps) else spin.final
            if getattr(cfg, "cascade", False):
                tb = {"type": "tumbleBoard", "board": _board(nxt),
                      "explodingSymbols": [_pos(r, c) for r, c in sorted({p for w in st.wins for p in w.positions})]}
                nm = spin.steps[k + 1].mults if k + 1 < len(spin.steps) else spin.mult_cells
                if nm:
                    tb["multipliers"] = [{**_pos(r, c), "value": v} for r, c, v in nm]
                ev.append(tb)
        line_win = tumble
        if spin.symbol_multiplier > 1:
            line_win = _x100(spin.line_credits * m, n, scale)
            # custom event (catalogue #22): values fly into the win
            ev.append({"type": "applyMultiplier", "multiplier": spin.symbol_multiplier,
                       "combine": cfg.mult_combine, "before": tumble, "amount": line_win,
                       "positions": [{**_pos(r, c), "value": v} for r, c, v in spin.mult_cells]})
    else:
        ev.append({"type": "reveal", "board": _board(spin.window), "gameType": game_type,
                   "paddingPositions": list(spin.stops)})
        wins = []
        for w in spin.line_wins:
            line = cfg.paylines[w.line]
            wins.append({"symbol": w.symbol, "kind": w.count, "win": _x100(w.credits * m, n, scale),
                         "positions": [_pos(line[c], c) for c in range(w.count)], "meta": {"lineIndex": w.line}})
        line_win = _x100(spin.line_credits * m, n, scale)
        if wins:
            ev.append({"type": "winInfo", "totalWin": line_win, "wins": wins})
    if spin.scatter_credits:
        sc_pos = [_pos(r, c) for r, row in enumerate(spin.final if is_grid(cfg) else spin.window)
                  for c, s in enumerate(row) if s == cfg.scatter]
        sw = _x100(spin.scatter_credits * m, n, scale)
        ev.append({"type": "winInfo", "totalWin": sw,
                   "wins": [{"symbol": cfg.scatter, "kind": spin.scatter_count, "win": sw, "positions": sc_pos, "meta": {"scatter": True}}]})
    total = _x100(spin.total_credits * m, n, scale)
    if total:
        ev.append({"type": "setWin", "amount": total})
    return ev, total


def round_events(cfg, o: RoundOutcome, scale: int = 100) -> tuple[list[dict], int]:
    """Stake-style event list for a whole round, and the round payout x100 (after the cap)."""
    n = cfg.n_lines
    fs = cfg.free_spins
    events, base_win = _spin_events(cfg, o.base, "basegame", 1, n, scale)
    running = base_win
    if o.free_spins:
        awarded = fs.award(o.base.scatter_count)
        cap = getattr(cfg, "max_free_spins", None)
        total_fs = min(awarded, cap) if cap else awarded
        events.append({"type": "freeSpinTrigger", "totalFs": total_fs,
                       "positions": [_pos(r, c) for r, row in enumerate(o.base.final if is_grid(cfg) else o.base.window)
                                     for c, s in enumerate(row) if s == cfg.scatter]})
        free_cfg = cfg.free_game()
        fs_total = 0
        for j, s in enumerate(o.free_spins):
            events.append({"type": "updateFreeSpin", "amount": j + 1, "total": total_fs})
            ev, w = _spin_events(free_cfg, s, "freegame", o.multiplier, n, scale)
            events += ev
            fs_total += w
            add = fs.award(s.scatter_count) if fs.retrigger else 0
            if add and j + 1 < len(o.free_spins):
                new_total = min(total_fs + add, cap) if cap else total_fs + add
                if new_total > total_fs:
                    events.append({"type": "freeSpinRetrigger", "totalFs": new_total})
                    total_fs = new_total
        running += fs_total
        events.append({"type": "freeSpinEnd", "amount": fs_total})
    payout = _x100(o.total_credits, n, scale)
    if o.max_win_reached:
        events.append({"type": "wincap", "amount": payout})
    events.append({"type": "setTotalWin", "amount": payout})
    events.append({"type": "finalWin", "amount": payout})
    for i, e in enumerate(events):
        e["index"] = i
    return events, payout


# ------------------------------------------------------------------ simulate
def _play(cfg, rng, ref=None) -> RoundOutcome:
    if ref is None:
        return play_round(cfg, rng)
    from .grid import play_grid_round

    return play_grid_round(cfg, rng, ref=ref)


def _play_buy(cfg, rng, ref=None) -> RoundOutcome:
    fs = cfg.free_spins
    for _ in range(MAX_BUY_ATTEMPTS):
        o = _play(cfg, rng, ref)
        if o.free_spins or (fs and fs.award(o.base.scatter_count)):
            return o
    raise ExportError("feature trigger too rare for a bonus-buy mode")


MONEY_KEYS = ("amount", "totalWin", "win", "before", "cost")


def engine_events(cfg, res, scale: int = 100) -> tuple[list[dict], int]:
    """slotengine events with every money field converted from credits to x``scale`` of the bet."""
    n = cfg.n_lines

    def conv(o, coin_values=False):
        if isinstance(o, list):
            return [conv(x, coin_values) for x in o]
        if isinstance(o, dict):
            out = {}
            for k, v in o.items():
                if (k in MONEY_KEYS or (coin_values and k == "value")) and isinstance(v, int) and not isinstance(v, bool):
                    out[k] = _x100(v, n, scale)
                else:
                    out[k] = conv(v, coin_values or k == "coins")
            return out
        return o

    return [conv(e) for e in res.events], _x100(res.total_credits, n, scale)


def _book_worker(args) -> list[tuple[int, str]]:
    cfg_dict, seed, n, buy, scale = args
    cfg = game_from_dict(cfg_dict)
    rng = FastRNG(seed)
    out = []
    for _ in range(n):
        if is_engine(cfg):
            from slotengine import play_round as engine_round

            r = engine_round(cfg, rng, mode=buy if isinstance(buy, str) else "base", policy=cfg.policy or {"*": "first"})
            ev, payout = engine_events(cfg, r, scale)
        else:
            o = _play_buy(cfg, rng) if buy else play_round(cfg, rng)
            ev, payout = round_events(cfg, o, scale)
        out.append((payout, json.dumps(ev, separators=(",", ":"))))
    return out


def _wincap_worker(args) -> dict[str, Any]:
    """Importance-sampling search: play rounds under the boosted game, weight by the exact
    likelihood ratio against the real game, keep rounds that reach the max win."""
    cfg_dict, boost_dict, seed, n, buy, scale, keep = args
    real = game_from_dict(cfg_dict)
    boost = game_from_dict(boost_dict)
    rng = FastRNG(seed)
    s_all = s_cap = s2_all = s2_cap = 0.0
    found: list[tuple[float, int, str]] = []
    for _ in range(n):
        if is_engine(real):
            from slotengine import play_round as engine_round

            o = engine_round(boost, rng, mode=buy if isinstance(buy, str) else "base", ref=real.tables,
                             policy=real.policy or {"*": "first"})
        else:
            o = _play_buy(boost, rng, real) if buy else _play(boost, rng, real)
        lr = math.exp(o.log_lr)
        s_all += lr
        s2_all += lr * lr
        if o.max_win_reached:
            s_cap += lr
            s2_cap += lr * lr
            if len(found) < keep:
                ev, payout = engine_events(real, o, scale) if is_engine(real) else round_events(real, o, scale)
                found.append((lr, payout, json.dumps(ev, separators=(",", ":"))))
    return {"n": n, "s_all": s_all, "s_cap": s_cap, "s2_all": s2_all, "s2_cap": s2_cap, "found": found}


def _check_boost(cfg, boost) -> None:
    if is_engine(cfg):
        if set(cfg.tables) != set(boost.tables) or cfg.cap_credits is None:
            raise ExportError("boost game must have the same tables (same structure) as the real game, and a max_win_x")
        return
    if not is_grid(cfg) or cfg.fill.kind != "weights":
        raise ExportError("wincap boosting needs a grid game with weighted fill")

    def strip(d):
        d = json.loads(json.dumps(d))
        d.pop("name", None)
        d.pop("weights", None)
        (d.get("free_spins") or {}).pop("weights", None)
        ms = d.get("multiplier_symbol") or {}
        ms.pop("values", None)
        ms.pop("free_values", None)
        return d

    if strip(cfg.to_dict()) != strip(boost.to_dict()):
        raise ExportError("boost game must equal the real game except fill weights and multiplier value weights")
    if cfg.cap_credits is None:
        raise ExportError("wincap boosting needs max_win_x")


def find_wincap_books(cfg, boost, sims: int, buy: bool, keep: int = 200, seed: int = 1,
                      workers: int | None = None, scale: int = 100, stats: dict | None = None
                      ) -> tuple[float, list[tuple[float, int, str]]]:
    """Returns (estimated real probability of hitting the cap, [(lr, payout, events_json)]).

    ``stats`` (if given) receives ``rel_se``: the relative standard error of the estimate
    (self-normalised importance sampling, delta method). A large value means the boost is
    a poor proposal: change it so capped rounds look more like the real game's."""
    _check_boost(cfg, boost)
    workers = workers or os.cpu_count() or 1
    chunk = max(1, math.ceil(sims / (workers * 4)))
    jobs, left, k = [], sims, 0
    while left > 0:
        n = min(chunk, left)
        jobs.append((cfg.to_dict(), boost.to_dict(), seed * 104_729 + k, n, buy, scale, max(1, keep // len(range(0, sims, chunk)) + 1)))
        left -= n
        k += 1
    s_all = s_cap = s2_all = s2_cap = 0.0
    n_total = 0
    found: list[tuple[float, int, str]] = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for part in ex.map(_wincap_worker, jobs):
            s_all += part["s_all"]
            s_cap += part["s_cap"]
            s2_all += part["s2_all"]
            s2_cap += part["s2_cap"]
            n_total += part["n"]
            found += part["found"]
    p = s_cap / s_all if s_all else 0.0
    if stats is not None and p > 0:
        # var(p) ~ sum w^2 (1{cap} - p)^2 / (sum w)^2
        num = s2_cap * (1 - p) ** 2 + (s2_all - s2_cap) * p * p
        stats["rel_se"] = math.sqrt(num) / s_all / p
        stats["n"] = n_total
    return p, found[:keep]


def _zstd_writer(path: Path, compress: bool):
    if not compress:
        return open(path.with_suffix(""), "w", encoding="utf-8"), path.with_suffix("")
    try:
        import zstandard
    except ImportError as exc:
        raise ExportError("zstandard is required for .zst books: pip install zstandard (or use --no-compress)") from exc
    fh = open(path, "wb")
    w = zstandard.ZstdCompressor(level=10).stream_writer(fh)
    return io.TextIOWrapper(w, encoding="utf-8"), path


def export_stake(cfg, out_dir: str | Path, modes: list[ModeSpec], seed: int = 1, workers: int | None = None,
                 compress: bool = True, provider: Provider | None = None, progress=None,
                 boost=None, boost_sims: int = 0, wincap_books: int = 200) -> dict[str, Any]:
    provider = provider or load_provider("stake_engine")
    if is_engine(cfg):
        bad = [m.name for m in modes if m.name not in cfg.modes]
        if bad:
            raise ExportError(f"unknown engine mode(s) {bad}; the game defines {list(cfg.modes)}")
        modes = [ModeSpec(m.name, float(cfg.modes[m.name].get("cost", 1)), m.sims, m.name) for m in modes]
    elif cfg.free_spins is None and any(m.buy_bonus for m in modes):
        raise ExportError("bonus-buy mode needs a game with free spins")
    scale = provider.payout_scale
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    workers = workers or os.cpu_count() or 1
    index = {"modes": []}
    summary: dict[str, Any] = {"modes": {}}
    d = cfg.to_dict()
    for mi, mode in enumerate(modes):
        chunk = max(1, min(20_000, math.ceil(mode.sims / (workers * 4))))
        jobs, left, k = [], mode.sims, 0
        while left > 0:
            n = min(chunk, left)
            jobs.append((d, (seed * 7_919 + mi) * 1_000_003 + k, n, mode.buy_bonus, scale))
            left -= n
            k += 1
        book_path = out / f"books_{mode.name}.jsonl.zst"
        lut_path = out / f"lookUpTable_{mode.name}_0.csv"
        writer, real_book = _zstd_writer(book_path, compress)
        payouts: list[int] = []
        weights: list[int] = []
        cap_x100 = cfg.cap_credits * scale // cfg.n_lines if cfg.cap_credits else None
        with ProcessPoolExecutor(max_workers=workers) as ex, writer:
            sid = 0
            for part in ex.map(_book_worker, jobs):
                for payout, ev in part:
                    sid += 1
                    writer.write(f'{{"id":{sid},"payoutMultiplier":{payout},"events":{ev}}}\n')
                    payouts.append(payout)
                    weights.append(1)
                if progress:
                    progress(sid, mode.sims)
            wc_info = None
            if boost is not None and boost_sims > 0 and cap_x100:
                st_: dict = {}
                p_cap, found = find_wincap_books(cfg, boost, boost_sims, mode.buy_bonus, wincap_books,
                                                 seed * 31 + mi, workers, scale, st_)
                wc_info = {"p_cap": p_cap, "books": len(found), "boost_sims": boost_sims,
                           "rel_se": st_.get("rel_se")}
                if found and p_cap > 0:
                    # stratified weights: non-cap stratum from the plain sims, cap stratum from the
                    # importance-sampled books, each stratum scaled to its probability
                    T = 10 ** 15
                    n_plain = sum(1 for p in payouts if p != cap_x100)
                    w_plain = max(1, round(T * (1 - p_cap) / n_plain))
                    weights = [0 if p == cap_x100 else w_plain for p in payouts]
                    lr_sum = sum(lr for lr, _, _ in found)
                    for lr, payout, ev in found:
                        sid += 1
                        writer.write(f'{{"id":{sid},"payoutMultiplier":{payout},"events":{ev}}}\n')
                        payouts.append(payout)
                        weights.append(max(1, round(T * p_cap * lr / lr_sum)))
        with open(lut_path, "w", newline="") as lf:
            lw = csv.writer(lf)
            for i, (p, w) in enumerate(zip(payouts, weights), 1):
                lw.writerow([i, w, p])
        cost = mode.cost
        if cost < 0:  # auto price: E[bonus payout] / target RTP (the base mode's RTP)
            base_rtp = summary["modes"].get(modes[0].name, {}).get("rtp")
            if base_rtp is None:
                raise ExportError("cost=auto needs a non-buy first mode to take the target RTP from")
            mean_x = sum(p * w for p, w in zip(payouts, weights)) / sum(weights) / scale
            cost = round(mean_x / base_rtp)
        index["modes"].append({"name": mode.name, "cost": cost, "events": real_book.name, "weights": lut_path.name})
        summary["modes"][mode.name] = {"sims": len(payouts), "cost": cost, "buy_bonus": mode.buy_bonus,
                                       "rtp": sum(p * w for p, w in zip(payouts, weights)) / (scale * cost * sum(weights)),
                                       "wincap": wc_info}
    (out / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")
    meta = {"game": cfg.name, "fingerprint": cfg.fingerprint(), "seed": seed, "provider": provider.code,
            "payout_scale": scale, "max_win_x": cfg.max_win_x, "bet_credits": cfg.n_lines,
            "board": {"reels": cfg.n_reels, "rows": cfg.rows}, "kind": getattr(cfg, "kind", "lines")}
    (out / "slotmath_export.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return summary


# ------------------------------------------------------------------ validate
@dataclass
class ModeStats:
    name: str
    cost: float
    sims: int
    rtp: float
    hit_one_in: float
    paying_share: float
    max_payout: int
    max_win_prob: float
    std: float
    top_outcome_share: float
    distinct_payouts: int


def read_books(path: Path):
    """Yield book dicts from .jsonl.zst or .jsonl."""
    if path.suffix == ".zst":
        import zstandard

        with open(path, "rb") as fh, zstandard.ZstdDecompressor().stream_reader(fh) as r:
            for line in io.TextIOWrapper(r, encoding="utf-8"):
                if line.strip():
                    yield json.loads(line)
    else:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    yield json.loads(line)


def _mode_stats(name: str, cost: float, lut: list[tuple[int, int, int]], scale: int) -> ModeStats:
    W = sum(w for _, w, _ in lut)
    rtp = sum(w * p for _, w, p in lut) / (scale * cost * W)
    paying = sum(w for _, w, p in lut if p > 0)
    pmax = max(p for _, _, p in lut)
    wmax = sum(w for _, w, p in lut if p == pmax)
    mean = sum(w * p / scale / cost for _, w, p in lut) / W
    var = sum(w * (p / scale / cost - mean) ** 2 for _, w, p in lut) / W
    from collections import Counter

    by_payout: Counter = Counter()
    for _, w, p in lut:
        by_payout[p] += w
    return ModeStats(name, cost, len(lut), rtp, W / paying if paying else math.inf, paying / W, pmax, wmax / W,
                     math.sqrt(var), max(by_payout.values()) / W, len(by_payout))


def validate_export(out_dir: str | Path, provider: Provider | None = None, check_books: bool = True):
    """Check the files and the math thresholds. Returns (findings, {mode: ModeStats})."""
    from .jurisdiction import Finding

    provider = provider or load_provider("stake_engine")
    out = Path(out_dir)
    F: list[Finding] = []
    add = lambda r, s, d: F.append(Finding(r, s, d))  # noqa: E731
    meta = json.loads((out / "slotmath_export.json").read_text()) if (out / "slotmath_export.json").exists() else {}
    scale = provider.payout_scale
    index = json.loads((out / "index.json").read_text())
    stats: dict[str, ModeStats] = {}
    for m in index["modes"]:
        lut = []
        with open(out / m["weights"], newline="") as fh:
            for row in csv.reader(fh):
                if row:
                    lut.append((int(row[0]), int(row[1]), int(row[2])))
        ids_ok = [r[0] for r in lut] == list(range(1, len(lut) + 1))
        add(f"[{m['name']}] LUT format", "PASS" if ids_ok and all(w >= 0 for _, w, _ in lut) else "FAIL",
            f"{len(lut):,} rows, integer ids 1..N, weights >= 0")
        if check_books:
            mismatch = n_books = 0
            for i, b in enumerate(read_books(out / m["events"]), 1):
                n_books += 1
                if b["id"] != i or i > len(lut) or b["payoutMultiplier"] != lut[i - 1][2]:
                    mismatch += 1
            add(f"[{m['name']}] books match LUT", "PASS" if mismatch == 0 and n_books == len(lut) else "FAIL",
                f"{n_books:,} books, {mismatch} id/payout mismatches")
        st = _mode_stats(m["name"], float(m["cost"]), lut, scale)
        stats[m["name"]] = st
        if provider.rtp_min is not None:
            add(f"[{m['name']}] RTP", "PASS" if provider.rtp_min <= st.rtp <= provider.rtp_max else "FAIL",
                f"{st.rtp:.4%} (allowed {provider.rtp_min:.0%}-{provider.rtp_max:.0%})")
        if provider.sims_min:
            ok = provider.sims_min <= st.sims <= (provider.sims_max or st.sims)
            add(f"[{m['name']}] simulations", "PASS" if ok else "WARN",
                f"{st.sims:,} (expected {provider.sims_min:,}-{provider.sims_max:,} per mode)")
        if provider.hit_rate_max_one_in and m["name"] == index["modes"][0]["name"]:
            add(f"[{m['name']}] hit rate", "PASS" if st.hit_one_in <= provider.hit_rate_max_one_in else "FAIL",
                f"1 in {st.hit_one_in:.2f} (must be 1 in {provider.hit_rate_max_one_in:g} or more often)")
        cap = meta.get("max_win_x")
        if cap:
            want = cap * scale
            if st.max_payout < want:
                add(f"[{m['name']}] max win reachable", "FAIL",
                    f"wincap {cap:,}x never occurs in the books (highest {st.max_payout / scale:,.2f}x). "
                    "Stake requires the stated max win to be obtainable (about 1 in 20M or more often): lower the cap, "
                    "add features that can reach it, or add weighted wincap books")
            else:
                ok = provider.max_win_min_probability is None or st.max_win_prob >= provider.max_win_min_probability
                add(f"[{m['name']}] max win reachable", "PASS" if ok else "FAIL",
                    f"wincap hit 1 in {1 / st.max_win_prob:,.0f}")
        add(f"[{m['name']}] win-range diversity", "PASS" if st.distinct_payouts >= 20 else "WARN",
            f"{st.distinct_payouts} distinct payouts; most common outcome {st.top_outcome_share:.1%} of weight")
    if provider.mode_rtp_spread is not None and len(stats) > 1:
        rtps = [s.rtp for s in stats.values()]
        spread = max(rtps) - min(rtps)
        add("mode RTP spread", "PASS" if spread <= provider.mode_rtp_spread else "FAIL",
            f"{spread:.4%} (max {provider.mode_rtp_spread:.2%}); " + ", ".join(f"{k} {v.rtp:.3%}" for k, v in stats.items()))
    return F, stats


# ------------------------------------------------------------------ weights
def tilt_weights(payouts: list[int], cost: float, target_rtp: float, scale: int = 100,
                 base_weight: int = 1_000_000, base: list[int] | None = None) -> tuple[list[int], dict[str, float]]:
    """Integer LUT weights hitting ``target_rtp`` with the smallest change to the distribution.

    Exponential tilting w_i ~ exp(theta * x_i) (x = payout in bet units) is the
    minimum-KL reweighting with a given mean. theta is found by bisection. Returns
    weights and diagnostics: effective sample size share (1 = untouched) and the
    weight ratio between the most and least favoured books.
    """
    xs = [p / scale / cost for p in payouts]
    b = [float(w) for w in base] if base else [1.0] * len(xs)
    bmax = max(b)
    b = [w / bmax for w in b]
    lo_x = min(x for x, w in zip(xs, b) if w > 0)
    hi_x = max(x for x, w in zip(xs, b) if w > 0)
    if not (lo_x < target_rtp < hi_x):
        raise ExportError(f"target RTP {target_rtp:.4%} is outside what these books can reach")

    def mean_at(theta: float) -> float:
        m = max(theta * x for x in xs)
        ws = [bw * math.exp(theta * x - m) for x, bw in zip(xs, b)]
        return sum(w * x for w, x in zip(ws, xs)) / sum(ws)

    lo_t, hi_t = -50.0, 50.0
    for _ in range(200):
        mid = (lo_t + hi_t) / 2
        if mean_at(mid) < target_rtp:
            lo_t = mid
        else:
            hi_t = mid
    theta = (lo_t + hi_t) / 2
    ref = max(theta * x for x in xs)
    raw = [bw * math.exp(theta * x - ref) for x, bw in zip(xs, b)]
    total = sum(raw)
    scale_to = (2**60) / total if total > 0 else 1.0   # keep the SUM of weights inside uint64
    ws = [0 if bw == 0 else max(1, round(r * scale_to)) for r, bw in zip(raw, b)]
    if sum(ws) >= 2**63:
        raise ExportError("weights overflow uint64")
    W = sum(ws)
    ess = W * W / sum(w * w for w in ws) / sum(1 for w in ws if w)
    rtp = sum(w * x for w, x in zip(ws, xs)) / W
    return ws, {"theta": theta, "rtp": rtp, "ess_share": ess, "weight_ratio": max(ws) / min(w for w in ws if w)}


def retarget_export(out_dir: str | Path, target_rtp: float, modes: list[str] | None = None) -> dict[str, dict]:
    """Rewrite LUT weights of each mode so its RTP equals ``target_rtp`` (books are untouched)."""
    out = Path(out_dir)
    index = json.loads((out / "index.json").read_text())
    report = {}
    for m in index["modes"]:
        if modes and m["name"] not in modes:
            continue
        path = out / m["weights"]
        rows = [r for r in csv.reader(open(path, newline="")) if r]
        ws, diag = tilt_weights([int(r[2]) for r in rows], float(m["cost"]), target_rtp,
                                base=[int(r[1]) for r in rows])
        with open(path, "w", newline="") as fh:
            w = csv.writer(fh)
            for r, wt in zip(rows, ws):
                w.writerow([r[0], wt, r[2]])
        report[m["name"]] = diag
    return report
