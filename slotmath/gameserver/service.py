"""Game service: sessions, rounds, wallet settlement, recovery, recall, provably fair.

Round lifecycle (each step persisted before the next one starts)::

    NEW ──debit ok──► DEBITED (outcome drawn + stored) ──credit ok──► COMPLETED
     └─no funds / debit error──► VOID (debit rolled back; no outcome was drawn)

* The bet is taken **before** the outcome is drawn, so an outcome is never
  drawn and then thrown away.
* Once a round is DEBITED its outcome is final. If the win credit fails (wallet
  down, crash), ``recover()`` retries it with the same idempotent tx_id until
  it lands. This runs at start-up and before the player's next spin.
* The frontend may disconnect mid-presentation. ``unfinished`` in the session
  state returns the last round not yet acknowledged, so the client can replay
  it from the start ("game recovery").
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..audit import AuditLog
from ..config import GameConfig
from ..engine import RoundOutcome, play_round
from ..evaluator import SpinOutcome
from ..games import compute_math, is_engine, is_grid
from ..jurisdiction import Product, check_compliance, compliance_ok
from ..rng import HmacStream, SystemRNG, commitment
from .store import Store
from .wallet import InsufficientFunds, Wallet


class ServiceError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFound(ServiceError):
    status, code = 404, "not_found"


class Forbidden(ServiceError):
    status, code = 403, "forbidden"


class TooFast(ServiceError):
    status, code = 429, "min_round_duration"


class NoFunds(ServiceError):
    status, code = 402, "insufficient_funds"


class Pending(ServiceError):
    status, code = 409, "round_pending"


# ------------------------------------------------------------------ views
def _spin_view(cfg: GameConfig, s: SpinOutcome, money_per_credit: int) -> dict[str, Any]:
    wins = []
    for w in s.line_wins:
        line = cfg.paylines[w.line]
        wins.append({
            "line": w.line, "symbol": w.symbol, "count": w.count,
            "win": w.credits * money_per_credit,
            "positions": [[line[i], i] for i in range(w.count)],  # [row, reel]
        })
    sc_pos = [[r, i] for r, row in enumerate(s.window) for i, sym in enumerate(row) if sym == cfg.scatter]
    return {
        "stops": list(s.stops),
        "window": s.window,
        "line_wins": wins,
        "scatter": {"count": s.scatter_count, "win": s.scatter_credits * money_per_credit, "positions": sc_pos},
        "win": s.total_credits * money_per_credit,
    }


def _grid_spin_view(cfg, s, money_per_credit: int) -> dict[str, Any]:
    steps = []
    for st in s.steps:
        steps.append({
            "grid": [list(r) for r in st.grid],
            "mults": [list(x) for x in st.mults],
            "multiplier": st.multiplier,
            "win": st.credits * money_per_credit,
            "wins": [{"symbol": w.symbol, "size": w.size, "ways": w.ways, "positions": [list(p) for p in w.positions],
                      "win": w.base_credits * st.multiplier * money_per_credit} for w in st.wins],
        })
    sc_pos = [[r, c] for r, row in enumerate(s.final) for c, sym in enumerate(row) if sym == cfg.scatter]
    return {
        "stops": list(s.stops), "draws": list(s.draws), "ranges": list(s.ranges),
        "window": [list(r) for r in s.initial],
        "final": [list(r) for r in s.final],
        "initial_mults": [list(x) for x in s.initial_mults],
        "final_mults": [list(x) for x in s.mult_cells],
        "symbol_multiplier": s.symbol_multiplier,
        "cascade_win": s.cascade_credits * money_per_credit,
        "steps": steps,
        "line_wins": [],
        "scatter": {"count": s.scatter_count, "win": s.scatter_credits * money_per_credit, "positions": sc_pos},
        "win": s.total_credits * money_per_credit,
    }


def engine_view(cfg, res, line_bet: int, unit: int = 1) -> dict[str, Any]:
    """slotengine round: the frontend plays the event list (amounts in credits x ``coin``).
    ``unit``: credits per minor money unit (wins rounded down to the minor unit)."""
    p = res.pending
    return {
        "kind": "engine", "coin": line_bet / unit, "events": res.events,
        "win": res.total_credits * line_bet // unit, "max_win_reached": res.max_win_reached,
        "features": res.features, "jackpots": res.jackpots, "extra_cost": res.extra_cost * line_bet // unit,
        "pending": None if p is None else {"key": p.key, "options": p.options, "cost": -(-p.cost * line_bet // unit),
                                           "prompt": p.prompt},
        "base": {"stops": [], "draws": res.draws, "ranges": res.ranges}, "free_spins": [],
    }


def round_view(cfg: GameConfig, o: RoundOutcome, line_bet: int) -> dict[str, Any]:
    if is_engine(cfg):
        return engine_view(cfg, o, line_bet)
    if is_grid(cfg):
        fs = cfg.free_spins
        free_cfg = cfg.free_game() if fs else cfg
        free = []
        for s in o.free_spins:
            v = _grid_spin_view(free_cfg, s, line_bet * o.multiplier)
            v["awarded"] = fs.award(s.scatter_count) if fs and fs.retrigger else 0
            free.append(v)
        base = _grid_spin_view(cfg, o.base, line_bet)
        base["awarded"] = fs.award(o.base.scatter_count) if fs else 0
        return {"kind": "grid", "base": base, "free_spins": free, "multiplier": o.multiplier,
                "win": o.total_credits * line_bet, "max_win_reached": o.max_win_reached}
    fs = cfg.free_spins
    free_cfg = cfg.free_game() if fs else cfg
    free = []
    for s in o.free_spins:
        v = _spin_view(free_cfg, s, line_bet * o.multiplier)
        v["awarded"] = fs.award(s.scatter_count) if fs and fs.retrigger else 0
        free.append(v)
    base = _spin_view(cfg, o.base, line_bet)
    base["awarded"] = fs.award(o.base.scatter_count) if fs else 0
    return {
        "base": base,
        "free_spins": free,
        "multiplier": o.multiplier,
        "win": o.total_credits * line_bet,
        "max_win_reached": o.max_win_reached,
    }


@dataclass
class _Loaded:
    product: Product
    math: GameMath


class GameService:
    # Grid games without a cached simulation get a quick estimate at start-up.
    # Run `slotmath analyze <game> --rounds N` beforehand for a proper figure.
    SIM_ROUNDS_IF_NO_CACHE = 200_000

    def __init__(
        self,
        products: list[Product],
        store: Store,
        wallet: Wallet,
        audit_path: str | None = None,
        clock: Callable[[], float] = time.time,
        enforce_compliance: bool = True,
        demo: bool = False,
    ):
        self.store, self.wallet, self.clock, self.demo = store, wallet, clock, demo
        self.audit = AuditLog(audit_path) if audit_path else None
        self.products: dict[str, _Loaded] = {}
        math_cache: dict[str, GameMath] = {}
        for p in products:
            fp = p.game.fingerprint()
            gm = math_cache.get(fp) or compute_math(p.game, rounds=self.SIM_ROUNDS_IF_NO_CACHE)
            math_cache[fp] = gm
            findings = check_compliance(p, gm)
            if enforce_compliance and not compliance_ok(findings):
                bad = "; ".join(f"{f.rule}: {f.detail}" for f in findings if f.status == "FAIL")
                raise ServiceError(f"product {p.id} fails {p.jurisdiction.code} compliance: {bad}")
            self.products[p.id] = _Loaded(p, gm)
        self.recover()

    # ---------------------------------------------------------------- utils
    def frontend_dir(self, pid: str) -> Path | None:
        """Custom frontend directory for a product, or None for the built-in UI."""
        lp = self.products.get(pid)
        fe = lp.product.frontend_path if lp else None
        return fe if fe is not None and fe.is_dir() else None

    def _product(self, pid: str) -> _Loaded:
        if pid not in self.products:
            raise NotFound(f"unknown product {pid}")
        return self.products[pid]

    def _session(self, sid: str):
        row = self.store.one("SELECT * FROM sessions WHERE id = ?", (sid,))
        if row is None or not row["active"]:
            raise NotFound("session not found or closed")
        return row

    def par(self, pid: str, fmt: str) -> tuple[bytes, str, str]:
        """PAR sheet of a product's game, from the math loaded at start-up (cached)."""
        from ..games import engine_math
        from ..parexport import MIME, build_par, render

        lp = self._product(pid)
        cfg = lp.product.game
        if is_engine(cfg):
            data = build_par(cfg, mode_stats={m: (lp.math if m == "base" else
                                                  engine_math(cfg, self.SIM_ROUNDS_IF_NO_CACHE, mode=m)) for m in cfg.modes})
        else:
            data = build_par(cfg, lp.math)
        ext = {"csv": "zip"}.get(fmt, fmt)
        return render(data, fmt), MIME[fmt], f"PAR_{pid}.{ext}"

    def list_products(self) -> list[dict[str, Any]]:
        return [
            {"id": pid, "game": l.product.game.name, "jurisdiction": l.product.jurisdiction.code,
             "jurisdiction_name": l.product.jurisdiction.name, "currency": l.product.currency,
             "rng": l.product.rng,
             "provider": l.product.provider,
             "frontend": "custom" if l.product.frontend_path else "builtin",
             "play_url": f"/play/{pid}/"}
            for pid, l in self.products.items()
        ]

    # ------------------------------------------------------------- sessions
    def open_session(self, player: str, product_id: str, age: int | None = None,
                     client_seed: str | None = None) -> dict[str, Any]:
        if not player or len(player) > 64:
            raise ServiceError("player id required (max 64 chars)")
        self._product(product_id)
        sid = secrets.token_urlsafe(24)
        server_seed = secrets.token_bytes(32)
        with self.store.tx() as c:
            c.execute(
                "INSERT INTO sessions (id, player, product, age, started, client_seed, server_seed, commitment) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (sid, player, product_id, age, self.clock(), client_seed or secrets.token_hex(8),
                 server_seed.hex(), commitment(server_seed)),
            )
        return self.session_state(sid)

    def session_state(self, sid: str) -> dict[str, Any]:
        s = self._session(sid)
        lp = self._product(s["product"])
        p, j, cfg, gm = lp.product, lp.product.jurisdiction, lp.product.game, lp.math
        unfinished = self.store.one(
            "SELECT id FROM rounds WHERE session = ? AND status IN ('DEBITED','COMPLETED','AWAITING') AND presented = 0 "
            "ORDER BY created DESC LIMIT 1", (sid,))
        state = {
            "session_id": sid,
            "player": s["player"],
            "balance": self.wallet.balance(s["player"]),
            "currency": p.currency,
            "product": p.id,
            "jurisdiction": {
                "code": j.code, "name": j.name, "standards": list(j.standards),
                "verified": j.verified, "reality_check_minutes": j.reality_check_minutes,
            },
            "settings": {
                "line_bets": list(p.allowed_line_bets(s["age"])),
                "default_line_bet": p.default_line_bet if p.default_line_bet in p.allowed_line_bets(s["age"])
                else (p.allowed_line_bets(s["age"]) or [None])[0],
                "autoplay": p.autoplay_allowed,
                "max_autoplay_rounds": p.max_autoplay_rounds,
                "turbo": p.turbo_allowed,
                "slam_stop": j.slam_stop and p.turbo_allowed,
                "min_round_ms": p.effective_min_round_ms,
                "display_net_position": j.display_net_position,
                "display_session_time": j.display_session_time,
                "no_ldw_celebration": j.no_ldw_celebration,
                "display_rtp": j.display_rtp,
                "feature_buy": j.feature_buy,
            },
            "game": self.game_info(p.id),
            "stats": {
                "started": s["started"], "now": self.clock(), "rounds": s["rounds"],
                "total_bet": s["total_bet"], "total_win": s["total_win"],
                "net_position": s["total_win"] - s["total_bet"],
            },
            "provably_fair": None,
            "demo": self.demo,
            "unfinished_round": self.get_round(sid, unfinished["id"]) if unfinished else None,
        }
        if p.rng == "provably_fair":
            state["provably_fair"] = {
                "commitment": s["commitment"], "client_seed": s["client_seed"], "next_nonce": s["nonce"],
            }
        return state

    def game_info(self, pid: str) -> dict[str, Any]:
        lp = self._product(pid)
        cfg, gm = lp.product.game, lp.math
        fs = cfg.free_spins
        if is_engine(cfg):
            info = self._engine_info(cfg, gm)
            info["credit_unit"] = lp.product.credit_unit
            info["bet_multiplier"] = cfg.bet_credits / lp.product.credit_unit
            return info
        if is_grid(cfg):
            return self._grid_info(cfg, gm)
        return {
            "kind": "lines",
            "bet_multiplier": cfg.n_lines,
            "rtp_simulated": False,
            "name": cfg.name,
            "fingerprint": cfg.fingerprint(),
            "reels": cfg.n_reels,
            "rows": cfg.rows,
            "reel_lengths": list(cfg.reel_lengths),
            "strips": [list(s) for s in cfg.reels],
            "free_strips": [list(s) for s in cfg.free_game().reels] if fs else None,
            "paylines": [list(l) for l in cfg.paylines],
            "paytable": {s: {str(k): v for k, v in p.items()} for s, p in cfg.paytable.items()},
            "wild": cfg.wild,
            "scatter": cfg.scatter,
            "scatter_pays": {str(k): v for k, v in cfg.scatter_pays.items()},
            "free_spins": None if fs is None else {
                "awards": {str(k): v for k, v in fs.awards.items()},
                "multiplier": fs.multiplier, "retrigger": fs.retrigger,
            },
            "max_win_x": cfg.max_win_x,
            "rtp": round(gm.rtp_paid, 6),
            "hit_frequency": round(float(gm.hit_frequency), 6),
        }

    @staticmethod
    def _engine_info(cfg, gm) -> dict[str, Any]:
        strips = []
        f = cfg.base.fill
        if hasattr(f, "strips"):
            strips = [list(s) for s in f.strips]
        else:
            for t in f.tables:
                tot = sum(t.weights)
                strips.append([s for s, w in zip(t.items, t.weights) for _ in range(max(1, round(30 * w / tot)))])
        return {
            "kind": "engine", "name": cfg.name, "fingerprint": cfg.fingerprint(),
            "reels": cfg.n_cols, "cols": cfg.n_cols, "rows": cfg.rows, "bet_multiplier": cfg.bet_credits,
            "strips": strips, "symbols": cfg.symbol_specs,
            "pays": [ev.spec for ev in cfg.base.evaluators], "cascade": cfg.base.cascade,
            "features": [{"name": x.name, "type": x.key} for x in cfg.features],
            "modes": cfg.modes, "max_win_x": cfg.max_win_x, "paylines": [],
            "rtp": round(gm.rtp_paid, 6), "rtp_simulated": True,
            "rtp_ci": [round(x, 6) for x in gm.ci()], "hit_frequency": round(float(gm.hit_frequency), 6),
        }

    @staticmethod
    def _grid_info(cfg, gm) -> dict[str, Any]:
        fs = cfg.free_spins

        def strips(fill):
            if fill.kind == "reels":
                return [list(r) for r in fill.reels]
            # weights fill: a representative strip per column, only used to animate the spin
            out = []
            for col in fill.weights:
                total = sum(w for _, w in col)
                strip = [s for s, w in col for _ in range(max(1, round(30 * w / total))) if w > 0]
                out.append(strip)
            return out

        simulated = hasattr(gm, "half_width")
        return {
            "kind": "grid",
            "name": cfg.name,
            "fingerprint": cfg.fingerprint(),
            "reels": cfg.cols,
            "cols": cfg.cols,
            "rows": cfg.rows,
            "bet_multiplier": cfg.bet_credits,
            "pay_type": cfg.pay_type,
            "min_size": cfg.min_size,
            "adjacency": cfg.adjacency,
            "fill": cfg.fill.kind,
            "strips": strips(cfg.fill),
            "free_strips": strips(cfg.free_fill) if cfg.free_fill else None,
            "reel_lengths": [len(r) for r in cfg.fill.reels] if cfg.fill.kind == "reels" else None,
            "weights": [dict(c) for c in cfg.fill.weights] if cfg.fill.kind == "weights" else None,
            "free_weights": [dict(c) for c in cfg.free_fill.weights] if cfg.free_fill and cfg.free_fill.kind == "weights" else None,
            "paylines": [list(l) for l in cfg.paylines],
            "paytable": {s: {str(k): v for k, v in p.items()} for s, p in cfg.paytable.items()},
            "wild": cfg.wild,
            "scatter": cfg.scatter,
            "scatter_pays": {str(k): v for k, v in cfg.scatter_pays.items()},
            "cascade": cfg.cascade,
            "cascade_multipliers": list(cfg.cascade_multipliers),
            "free_spins": None if fs is None else {
                "awards": {str(k): v for k, v in fs.awards.items()},
                "multiplier": fs.multiplier, "retrigger": fs.retrigger,
                "cascade_multipliers": list(cfg.free_cascade_multipliers or cfg.cascade_multipliers),
                "persistent_multiplier": cfg.persistent_multiplier,
            },
            "max_win_x": cfg.max_win_x,
            "multiplier_symbol": None if not cfg.mult_symbol else {
                "symbol": cfg.mult_symbol, "combine": cfg.mult_combine,
                "values": [v for v, _ in cfg.mult_values]},
            "rtp": round(gm.rtp_paid, 6),
            "rtp_simulated": simulated,
            "rtp_ci": [round(x, 6) for x in gm.ci()] if simulated else None,
            "hit_frequency": round(float(gm.hit_frequency), 6),
        }

    # ---------------------------------------------------------------- spin
    def spin(self, sid: str, line_bet: int, request_id: str | None = None, mode: str = "base") -> dict[str, Any]:
        s = self._session(sid)
        lp = self._product(s["product"])
        p, cfg = lp.product, lp.product.game

        if request_id:  # client retry of the same request -> same round
            prev = self.store.one("SELECT id FROM rounds WHERE session = ? AND request_id = ?", (sid, request_id))
            if prev:
                return self.get_round(sid, prev["id"])

        self.recover(session=sid)
        if self.store.one("SELECT 1 FROM rounds WHERE session = ? AND status = 'AWAITING'", (sid,)):
            raise Pending("the previous round is waiting for your decision")
        if self.store.one("SELECT 1 FROM rounds WHERE session = ? AND status IN ('NEW','DEBITED')", (sid,)):
            raise Pending("previous round is not settled yet; retry shortly")

        if not isinstance(line_bet, int) or line_bet not in p.allowed_line_bets(s["age"]):
            raise Forbidden(f"line bet {line_bet} not allowed; allowed: {list(p.allowed_line_bets(s['age']))}")
        now = self.clock()
        min_s = p.effective_min_round_ms / 1000
        if s["last_round_at"] is not None and now - s["last_round_at"] < min_s:
            raise TooFast(f"minimum round duration is {p.effective_min_round_ms} ms")

        mode = mode or "base"
        cost = 1.0
        if mode != "base":
            if not is_engine(cfg) or mode not in cfg.modes:
                raise Forbidden(f"unknown bet mode {mode}")
            if cfg.modes[mode].get("start") and not p.jurisdiction.feature_buy:
                raise Forbidden(f"feature buy is not allowed in {p.jurisdiction.code}")
            cost = float(cfg.modes[mode].get("cost", 1))
        total_bet = int(round(p.total_bet(line_bet) * cost))
        rid = str(uuid.uuid4())
        with self.store.tx() as c:
            c.execute(
                "INSERT INTO rounds (id, session, player, product, request_id, status, line_bet, total_bet, config, created) "
                "VALUES (?,?,?,?,?,'NEW',?,?,?,?)",
                (rid, sid, s["player"], p.id, request_id, line_bet, total_bet, cfg.fingerprint(), now),
            )
            c.execute("UPDATE sessions SET last_round_at = ? WHERE id = ?", (now, sid))

        # 1) take the bet
        try:
            self.wallet.debit(s["player"], total_bet, f"bet:{rid}", rid)
        except InsufficientFunds:
            self._void(rid, "insufficient_funds")
            raise NoFunds("insufficient funds")
        except Exception:
            try:
                self.wallet.rollback(s["player"], f"bet:{rid}", rid)
                self._void(rid, "debit_failed")
            except Exception:
                pass  # stays NEW; recover() resolves it
            raise ServiceError("wallet unavailable, bet not placed")

        # 2) draw and store the outcome (final from here on)
        nonce = comm = None
        with self.store.tx() as c:
            if p.rng == "provably_fair":
                row = c.execute("SELECT server_seed, client_seed, nonce, commitment FROM sessions WHERE id = ?",
                                (sid,)).fetchone()
                nonce, comm = row["nonce"], row["commitment"]
                rng = HmacStream(bytes.fromhex(row["server_seed"]), row["client_seed"], nonce)
                c.execute("UPDATE sessions SET nonce = nonce + 1 WHERE id = ?", (sid,))
            else:
                rng = SystemRNG()
            if is_engine(cfg):
                ctx = self._engine_ctx(c, cfg, s, p, line_bet, rng_seed=None if p.rng == "provably_fair" else secrets.token_hex(32))
                ctx["mode"] = mode
                ctx["unit"] = p.credit_unit
                if ctx["seed"]:
                    rng = HmacStream(bytes.fromhex(ctx["seed"]), "round", 0)   # per-round DRBG seeded by the OS CSPRNG
                self._engine_step(c, cfg, rid, rng, ctx, line_bet, nonce, comm)
            else:
                outcome = play_round(cfg, rng)
                view = round_view(cfg, outcome, line_bet)
                c.execute(
                    "UPDATE rounds SET status='DEBITED', outcome=?, win=?, nonce=?, commitment=? WHERE id=?",
                    (json.dumps(view), view["win"], nonce, comm, rid),
                )

        # 3) pay the win (retried by recover() if it fails)
        self._settle(rid)
        return self.get_round(sid, rid)

    # ------------------------------------------------------- engine rounds
    def _engine_ctx(self, c, cfg, s, p, line_bet: int, rng_seed: str | None) -> dict[str, Any]:
        persist = {}
        if any(getattr(x, "scope", None) == "player" for x in cfg.plugins()):
            row = c.execute("SELECT state FROM player_state WHERE player=? AND product=? AND line_bet=?",
                            (s["player"], p.id, line_bet)).fetchone()
            persist = json.loads(row["state"]) if row else {}
        pool = {}
        for tier_name, seed in self._pool_seeds(cfg).items():
            row = c.execute("SELECT value FROM jackpot_pools WHERE product=? AND line_bet=? AND tier=?",
                            (p.id, line_bet, tier_name)).fetchone()
            pool[tier_name] = row["value"] if row else seed
        return {"seed": rng_seed, "persist": persist, "pool": pool, "decisions": []}

    @staticmethod
    def _pool_seeds(cfg) -> dict[str, int]:
        seeds = {}
        for x in cfg.plugins():
            amounts = (x.spec.get("amounts") or {}) if x.key == "jackpot" else (x.spec.get("jackpots") or {})
            for t, a in amounts.items():
                if isinstance(a, dict):
                    seeds[t] = int(a.get("pool", 0))
        return seeds

    def _engine_step(self, c, cfg, rid, rng, ctx, line_bet, nonce, comm) -> None:
        """Play (or replay with the decisions so far) and store the result in the open transaction."""
        from slotengine import play_round as engine_round

        res = engine_round(cfg, rng, mode=ctx.get("mode", "base"), decisions=ctx["decisions"], persist=ctx["persist"], pool=ctx["pool"])
        view = engine_view(cfg, res, line_bet, ctx.get("unit", 1))
        if res.pending is not None:
            c.execute("UPDATE rounds SET status='AWAITING', outcome=?, win=0, nonce=?, commitment=?, engine=? WHERE id=?",
                      (json.dumps(view), nonce, comm, json.dumps(ctx), rid))
            return
        r = c.execute("SELECT player, product FROM rounds WHERE id=?", (rid,)).fetchone()
        if res.persist or ctx["persist"]:
            c.execute("INSERT INTO player_state VALUES (?,?,?,?,?) ON CONFLICT(player, product, line_bet) "
                      "DO UPDATE SET state=excluded.state, updated=excluded.updated",
                      (r["player"], r["product"], line_bet, json.dumps(res.persist), self.clock()))
        self._update_pools(c, cfg, r["product"], line_bet, res)
        c.execute("UPDATE rounds SET status='DEBITED', outcome=?, win=?, nonce=?, commitment=?, engine=? WHERE id=?",
                  (json.dumps(view), view["win"], nonce, comm, json.dumps(ctx), rid))

    def _update_pools(self, c, cfg, product: str, line_bet: int, res) -> None:
        seeds = self._pool_seeds(cfg)
        if not seeds:
            return
        ppm = {}
        for x in cfg.plugins():
            if x.key == "jackpot":
                for t, a in x.spec["amounts"].items():
                    if isinstance(a, dict):
                        ppm[t] = int(a.get("contribution_ppm", 0))
        won = {j["tier"] for j in res.jackpots if j.get("pool")}
        for tier_name, seed in seeds.items():
            row = c.execute("SELECT value, frac FROM jackpot_pools WHERE product=? AND line_bet=? AND tier=?",
                            (product, line_bet, tier_name)).fetchone()
            value, frac = (row["value"], row["frac"]) if row else (seed, 0.0)
            if tier_name in won:
                value, frac = seed, 0.0
            frac += cfg.bet_credits * ppm.get(tier_name, 0) / 1e6
            value += int(frac)
            frac -= int(frac)
            c.execute("INSERT INTO jackpot_pools VALUES (?,?,?,?,?) ON CONFLICT(product, line_bet, tier) "
                      "DO UPDATE SET value=excluded.value, frac=excluded.frac", (product, line_bet, tier_name, value, frac))

    def decide(self, sid: str, rid: str, choice) -> dict[str, Any]:
        """Answer the decision an engine round is waiting for, then continue the round."""
        s = self._session(sid)
        r = self.store.one("SELECT * FROM rounds WHERE id=? AND session=?", (rid, sid))
        if r is None:
            raise NotFound("round not found")
        if r["status"] != "AWAITING":
            raise ServiceError("this round is not waiting for a decision")
        lp = self._product(r["product"])
        cfg, p = lp.product.game, lp.product
        view = json.loads(r["outcome"])
        pend = view["pending"]
        if choice not in pend["options"]:
            raise ServiceError(f"choice must be one of {pend['options']}")
        ctx = json.loads(r["engine"])
        i = len(ctx["decisions"])
        if pend["cost"] and choice not in ("no", "collect"):
            try:   # paid decision (e.g. a paid respin): an extra, idempotent debit
                self.wallet.debit(s["player"], pend["cost"], f"extra:{rid}:{i}", rid)
            except InsufficientFunds:
                raise NoFunds("insufficient funds for this option")
            with self.store.tx() as c:
                c.execute("UPDATE rounds SET total_bet = total_bet + ? WHERE id=?", (pend["cost"], rid))
        ctx["decisions"].append(choice)
        with self.store.tx() as c:
            if r["nonce"] is not None:
                row = c.execute("SELECT server_seed, client_seed FROM sessions WHERE id=?", (sid,)).fetchone()
                rng = HmacStream(bytes.fromhex(row["server_seed"]), row["client_seed"], r["nonce"])
            else:
                rng = HmacStream(bytes.fromhex(ctx["seed"]), "round", 0)
            self._engine_step(c, cfg, rid, rng, ctx, r["line_bet"], r["nonce"], r["commitment"])
        self._settle(rid)
        return self.get_round(sid, rid)

    def _void(self, rid: str, reason: str) -> None:
        with self.store.tx() as c:
            c.execute("UPDATE rounds SET status='VOID', void_reason=?, completed=? WHERE id=?", (reason, self.clock(), rid))

    def _settle(self, rid: str) -> bool:
        r = self.store.one("SELECT * FROM rounds WHERE id = ?", (rid,))
        if r is None or r["status"] != "DEBITED":
            return False
        try:
            if r["win"]:
                self.wallet.credit(r["player"], r["win"], f"win:{rid}", rid)
        except Exception:  # wallet down / timeout: round stays DEBITED, retried by recover()
            return False
        with self.store.tx() as c:
            c.execute("UPDATE rounds SET status='COMPLETED', completed=? WHERE id=? AND status='DEBITED'", (self.clock(), rid))
            c.execute("UPDATE sessions SET rounds = rounds + 1, total_bet = total_bet + ?, total_win = total_win + ? "
                      "WHERE id = ?", (r["total_bet"], r["win"], r["session"]))
        if self.audit:
            s = self.store.one("SELECT client_seed FROM sessions WHERE id = ?", (r["session"],))
            view = json.loads(r["outcome"])
            rec = {
                "round_id": rid, "ts": self.clock(), "config": r["config"], "product": r["product"],
                "player_hash": hashlib.sha256(r["player"].encode()).hexdigest()[:16],
                "rng": "provably_fair" if r["nonce"] is not None else "system",
                "commitment": r["commitment"], "client_seed": s["client_seed"] if r["nonce"] is not None else None,
                "nonce": r["nonce"], "line_bet": r["line_bet"], "total_bet": r["total_bet"], "win": r["win"],
                "base_stops": view["base"]["stops"], "free_stops": [f["stops"] for f in view["free_spins"]],
                "draws": view["base"].get("draws") if view.get("kind") == "engine" else None,
                "max_win_reached": view["max_win_reached"],
            }
            self.audit.append(rec)
        return True

    def recover(self, session: str | None = None) -> dict[str, int]:
        """Settle DEBITED rounds and resolve NEW rounds left by a crash."""
        q = "SELECT id, player, status FROM rounds WHERE status IN ('NEW','DEBITED')"
        args: tuple = ()
        if session:
            q += " AND session = ?"
            args = (session,)
        done = {"settled": 0, "voided": 0, "still_pending": 0}
        for r in self.store.all(q, args):
            if r["status"] == "DEBITED":
                ok = self._settle(r["id"])
                done["settled" if ok else "still_pending"] += 1
            else:  # NEW: crash between insert and outcome -> refund any debit, void
                try:
                    self.wallet.rollback(r["player"], f"bet:{r['id']}", r["id"])
                    self._void(r["id"], "recovered_before_outcome")
                    done["voided"] += 1
                except Exception:
                    done["still_pending"] += 1
        return done

    # ------------------------------------------------------ recall / ack
    def _round_dict(self, r) -> dict[str, Any]:
        s = self.store.one("SELECT player FROM sessions WHERE id = ?", (r["session"],))
        d = {
            "round_id": r["id"], "status": r["status"], "void_reason": r["void_reason"],
            "created": r["created"], "completed": r["completed"],
            "line_bet": r["line_bet"], "total_bet": r["total_bet"], "win": r["win"],
            "nonce": r["nonce"], "commitment": r["commitment"], "config": r["config"],
            "presented": bool(r["presented"]),
            "balance": self.wallet.balance(s["player"]) if s else None,
        }
        if r["outcome"]:
            d.update(json.loads(r["outcome"]))
        return d

    def get_round(self, sid: str, rid: str) -> dict[str, Any]:
        r = self.store.one("SELECT * FROM rounds WHERE id = ? AND session = ?", (rid, sid))
        if r is None:
            raise NotFound("round not found")
        return self._round_dict(r)

    def ack(self, sid: str, rid: str) -> None:
        self._session(sid)
        with self.store.tx() as c:
            c.execute("UPDATE rounds SET presented = 1 WHERE id = ? AND session = ?", (rid, sid))

    def history(self, sid: str, limit: int = 20) -> list[dict[str, Any]]:
        """Last-game recall for the session's player (all their sessions on this product)."""
        s = self._session(sid)
        rows = self.store.all(
            "SELECT * FROM rounds WHERE player = ? AND product = ? AND status != 'NEW' ORDER BY created DESC LIMIT ?",
            (s["player"], s["product"], max(1, min(int(limit), 100))))
        return [self._round_dict(r) for r in rows]

    # ------------------------------------------------------ provably fair
    def rotate_seed(self, sid: str, client_seed: str | None = None) -> dict[str, Any]:
        s = self._session(sid)
        if self._product(s["product"]).product.rng != "provably_fair":
            raise Forbidden("product is not provably fair")
        if client_seed is not None and not (1 <= len(client_seed) <= 64):
            raise ServiceError("client seed must be 1..64 characters")
        self.recover(session=sid)
        if self.store.one("SELECT 1 FROM rounds WHERE session = ? AND status IN ('NEW','DEBITED','AWAITING')", (sid,)):
            raise Pending("cannot rotate while a round is unsettled")
        new_seed = secrets.token_bytes(32)
        with self.store.tx() as c:
            c.execute("INSERT INTO seeds_revealed VALUES (?,?,?,?,?,?)",
                      (sid, s["commitment"], s["server_seed"], s["client_seed"], s["nonce"], self.clock()))
            c.execute("UPDATE sessions SET server_seed=?, commitment=?, client_seed=?, nonce=0 WHERE id=?",
                      (new_seed.hex(), commitment(new_seed), client_seed or s["client_seed"], sid))
        return {
            "revealed": {"server_seed": s["server_seed"], "commitment": s["commitment"],
                         "client_seed": s["client_seed"], "nonces_used": s["nonce"]},
            "next": {"commitment": commitment(new_seed), "client_seed": client_seed or s["client_seed"], "next_nonce": 0},
        }

    def revealed_seeds(self, sid: str) -> list[dict[str, Any]]:
        self._session(sid)
        return [dict(r) for r in self.store.all("SELECT * FROM seeds_revealed WHERE session = ? ORDER BY revealed", (sid,))]

    # --------------------------------------------------------------- demo
    def demo_deposit(self, sid: str, amount: int) -> int:
        if not self.demo:
            raise Forbidden("deposits are handled by the operator wallet")
        if not isinstance(amount, int) or not 0 < amount <= 1_000_000:
            raise ServiceError("amount must be 1..1000000 minor units")
        s = self._session(sid)
        return self.wallet.deposit(s["player"], amount, f"dep:{uuid.uuid4()}")  # type: ignore[attr-defined]
