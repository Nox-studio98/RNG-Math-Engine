"""Game definition, plugin registry and the round / spin pipeline.

A round::

    mode start (base spin, or a bought feature)
      └─ spin pipeline (per spin):
           pre_spin hooks ─ fill (heights, strips / weights, cell values) ─ reveal
           post_fill hooks (board modifiers) ─ evaluate ─ post_eval hooks ─ step multiplier
           ─ cascade (remove, gravity, refill, on_cascade hooks) ─ ... ─ scatter pays
           ─ spin multipliers (multiplier symbols, bonus reel, combination, global) ─ spin_end hooks
      └─ features triggered by the spin (free spins, hold & win, pick, wheel, ...) run in order
      └─ round-end hooks (gamble offer, jackpots)

State scopes for plugins: ``spin`` (one spin), ``feature`` (one feature run), ``round``
(the whole round), ``player`` (kept between paid rounds by the platform: live providers only).

Player decisions (real picks, bonus choice, gamble, paid respin) call ``Round.decide``.
With a decision list the round is replayed deterministically from its RNG seed; when a
decision is missing ``NeedDecision`` stops the round (the platform asks the player and
replays). Simulations use ``policy``.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any, Callable

from .core import Board, Cell, Draws, EngineError, Table, fill_symbols, parse_fill
from .pays import Roles, Win, build_evaluator

MAX_SPINS_PER_ROUND = 5_000
MAX_CASCADES = 500

# ---------------------------------------------------------------- registry
PLUGINS: dict[str, type] = {}


def mechanic(key: str, numbers: tuple[int, ...], title: str, *, kind: str = "modifier",
             stake: str = "ok", scope: str = "spin", note: str = ""):
    """Register a plugin. ``stake``: ok | in_round | decision | player_state | forbidden."""

    def deco(cls):
        cls.key, cls.numbers, cls.title, cls.kind, cls.stake, cls.note = key, numbers, title, kind, stake, note
        if not hasattr(cls, "scope") or cls.scope is None:
            cls.scope = scope
        PLUGINS[key] = cls
        return cls

    return deco


class Plugin:
    key = ""
    numbers: tuple[int, ...] = ()
    title = ""
    kind = "modifier"
    stake = "ok"
    scope: str | None = None
    note = ""

    def __init__(self, game: "Game", spec: dict[str, Any], uid: str):
        self.game = game
        self.spec = spec
        self.uid = uid
        if spec.get("scope"):
            self.scope = spec["scope"]
        self.chance = game.table(f"{uid}.chance", Table.chance(f"{uid}.chance", spec["chance"])) if "chance" in spec else None

    def t(self, name: str, spec, key_type=str) -> Table:
        return self.game.table(f"{self.uid}.{name}", Table.parse(f"{self.uid}.{name}", spec, key_type))

    def fires(self, R: "Round") -> bool:
        return self.chance is None or R.draws.chance(self.chance)

    def state(self, R: "Round", S: "Spin | None" = None) -> dict:
        scope = self.scope or "spin"
        if scope == "spin":
            return S.local.setdefault(self.uid, {}) if S is not None else {}
        if scope == "feature":
            return R.feature_state.setdefault(self.uid, {})
        if scope == "round":
            return R.round_state.setdefault(self.uid, {})
        if scope == "player":
            return R.persist.setdefault(self.uid, {})
        raise EngineError(f"{self.uid}: unknown scope {scope}")

    # hooks (override as needed)
    def pre_spin(self, S: "Spin") -> None: ...
    def post_fill(self, S: "Spin") -> None: ...
    def post_eval(self, S: "Spin", wins: list[Win]) -> None: ...
    def on_cascade(self, S: "Spin") -> None: ...
    def spin_end(self, S: "Spin") -> None: ...
    def round_end(self, R: "Round") -> None: ...


# ------------------------------------------------------------------ phases
class Phase:
    """Everything that defines how one kind of spin plays (base game, free spins of feature X, ...)."""

    def __init__(self, game: "Game", name: str, spec: dict[str, Any]):
        self.name = name
        board = spec.get("board", {})
        self.n_cols = int(board.get("reels", game.n_cols))
        self.rows = int(board.get("rows", game.rows))
        self.fill = parse_fill(f"{name}", spec["fill"], self.n_cols)
        if hasattr(self.fill, "tables"):
            for t in self.fill.tables:
                game.table(t.id, t)
        hs = board.get("heights")
        self.heights: list[Table] | None = None
        if hs:  # #1 variable reel heights
            per = hs if isinstance(hs, list) else [hs] * self.n_cols
            self.heights = [game.table(f"heights.{name}.{c}", Table(f"heights.{name}.{c}", {int(k): v for k, v in t.items()}))
                            for c, t in enumerate(per)]
        self.hidden = [bool(x) for x in board.get("hidden", [False] * self.n_cols)]
        self.evaluators = [build_evaluator(p, game.roles) for p in spec.get("pays", [])]
        cas = spec.get("cascade") or {}
        self.cascade = bool(cas.get("enabled", False))
        self.ladder = [int(x) for x in cas.get("multipliers", [1])]
        self.value_tables: dict[str, Table] = {}
        for sym, role in game.symbol_specs.items():
            vals = (spec.get("symbol_values") or {}).get(sym, role.get("values"))
            if vals is not None:
                self.value_tables[sym] = game.table(f"values.{name}.{sym}",
                                                    Table(f"values.{name}.{sym}", {int(k): v for k, v in vals.items()}))
        self.combine = {sym: role.get("combine", "add") for sym, role in game.symbol_specs.items() if role.get("role") == "multiplier"}
        self.modifiers: list[Plugin] = []
        for i, m in enumerate(spec.get("modifiers", [])):
            cls = PLUGINS.get(m.get("type"))
            if cls is None or cls.kind != "modifier":
                raise EngineError(f"phase {name}: unknown modifier {m.get('type')!r}")
            self.modifiers.append(cls(game, m, f"{name}.mod{i}.{m['type']}"))

    def symbols(self) -> set[str]:
        return fill_symbols(self.fill)


# -------------------------------------------------------------------- game
class Game:
    kind = "engine"

    def __init__(self, spec: dict[str, Any]):
        self.spec = spec
        self.name = str(spec["name"])
        self.bet_credits = int(spec["bet_credits"])
        b = spec.get("board", {})
        self.n_cols = int(b.get("reels", 5))
        self.rows = int(b.get("rows", 3))
        self.max_win_x = int(spec["max_win_x"]) if spec.get("max_win_x") is not None else None
        self.tables: dict[str, Table] = {}
        self.symbol_specs: dict[str, dict] = {str(k): dict(v) for k, v in spec.get("symbols", {}).items()}
        wilds = {s for s, r in self.symbol_specs.items() if r.get("role") == "wild"}
        scatters = {s for s, r in self.symbol_specs.items() if r.get("role") in ("scatter", "coin", "collector", "multiplier", "mystery", "blank")}
        no_sub = {s for s, r in self.symbol_specs.items() if r.get("no_substitute")}
        self.roles = Roles(wilds, scatters, no_sub, spec.get("wild_multiplier", "multiply"))
        self.base = Phase(self, "base", spec)
        self.phases: dict[str, Phase] = {"base": self.base}
        self.features: list[Plugin] = []
        for i, f in enumerate(spec.get("features", [])):
            cls = PLUGINS.get(f.get("type"))
            if cls is None or cls.kind != "feature":
                raise EngineError(f"unknown feature {f.get('type')!r}")
            self.features.append(cls(self, f, f"feat{i}.{f['type']}"))
        self.round_plugins: list[Plugin] = []
        for i, f in enumerate(spec.get("round", [])):
            cls = PLUGINS.get(f.get("type"))
            if cls is None or cls.kind != "round":
                raise EngineError(f"unknown round plugin {f.get('type')!r}")
            self.round_plugins.append(cls(self, f, f"round{i}.{f['type']}"))
        self.modes = {"base": {"cost": 1}, **{str(k): dict(v) for k, v in spec.get("modes", {}).items()}}
        for m, ms in self.modes.items():
            if ms.get("start") and not self.feature(ms["start"]):
                raise EngineError(f"mode {m}: unknown feature {ms['start']!r}")
        self.policy = dict(spec.get("policy", {}))
        self.validate()

    # ------------------------------------------------------------ helpers
    def table(self, id: str, t: Table) -> Table:
        self.tables[id] = t
        return t

    def phase(self, name: str, spec: dict[str, Any] | None) -> Phase:
        """Feature phase: base phase spec with the feature's overrides."""
        if name in self.phases:
            return self.phases[name]
        merged = {k: v for k, v in self.spec.items() if k in ("board", "fill", "pays", "cascade", "modifiers", "symbol_values")}
        for k, v in (spec or {}).items():
            merged[k] = v
        ph = Phase(self, name, merged)
        if "modifiers" not in (spec or {}):
            ph.modifiers = self.base.modifiers   # same instances: shared state (e.g. a player meter)
        self.phases[name] = ph
        return ph

    def feature(self, name: str):
        for f in self.features:
            if f.spec.get("name", f.key) == name or f.key == name:
                return f
        return None

    @property
    def n_lines(self) -> int:   # platform interface: total bet = coin x n_lines
        return self.bet_credits

    @property
    def cap_credits(self) -> int | None:
        return None if self.max_win_x is None else self.max_win_x * self.bet_credits

    @property
    def n_reels(self) -> int:
        return self.n_cols

    @property
    def free_spins(self):   # platform compatibility (line/grid games expose this)
        return None

    def to_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self.spec)

    def fingerprint(self) -> str:
        import hashlib

        return hashlib.sha256(json.dumps(self.spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def plugins(self) -> list[Plugin]:
        out = list(self.features) + list(self.round_plugins)
        seen = set()
        for ph in self.phases.values():
            for m in ph.modifiers:
                if id(m) not in seen:
                    seen.add(id(m))
                    out.append(m)
        for f in self.features:
            out += getattr(f, "children", [])
        return out

    def warnings(self) -> list[str]:
        return []

    def validate(self) -> None:
        errs = []
        if self.bet_credits < 1:
            errs.append("bet_credits must be >= 1")
        syms = set()
        for ph in self.phases.values():
            syms |= ph.symbols()
        for ev in self.base.evaluators:
            for s in ev.paying_symbols():
                if s not in syms and s not in self.roles.wilds:
                    errs.append(f"pay symbol {s!r} never lands in the base game")
        if not self.base.evaluators and not self.features:
            errs.append("a game needs pays or features")
        names = {f.name for f in self.features} | {c.spec.get("name") for f in self.features for c in getattr(f, "children", [])}
        for p in self.plugins():
            refs = [lv.get("reward", {}).get("trigger") for lv in p.spec.get("levels", []) if isinstance(lv, dict)]
            for key in ("segments", "prizes"):
                refs += [k.split(":", 1)[1] for k in (p.spec.get(key) or {}) if str(k).startswith("feature:")]
            for r in filter(None, refs):
                if r not in names:
                    errs.append(f"{p.uid} refers to unknown feature {r!r} (features: {sorted(n for n in names if n)})")
        if errs:
            raise EngineError("invalid engine game:\n  - " + "\n  - ".join(errs))


# -------------------------------------------------------------------- round
class NeedDecision(Exception):
    def __init__(self, key: str, options: list, cost: int, index: int, prompt: str = ""):
        super().__init__(f"decision {key} needed")
        self.key, self.options, self.cost, self.index, self.prompt = key, options, cost, index, prompt


class _CapReached(Exception):
    pass


@dataclass
class StepResult:
    board: dict
    wins: list[Win]
    multiplier: int
    credits: int


class Spin:
    def __init__(self, R: "Round", phase: Phase, label: str, feature: Plugin | None = None, mult_index: int = 0):
        self.R, self.phase, self.label, self.feature = R, phase, label, feature
        self.local: dict[str, dict] = {}
        self.heights: list[int] | None = None
        self.active: list[bool] | None = None
        self.board: Board | None = None
        self.fill_state: dict[str, Any] = {}
        self.steps: list[StepResult] = []
        self.mult_index = mult_index
        self.step_factor = 1          # set by post_eval hooks for the current step
        self.spin_factors: list[tuple[str, int]] = []   # (source, factor) on the spin's cascade win
        self.cascade_credits = 0
        self.scatter_credits = 0
        self.scatter_wins: list[Win] = []
        self.line_credits = 0
        self.total = 0
        self.win_factor = 1           # feature multiplier (e.g. free spins x2)
        self.stops: list[int] = []

    # ---- board helpers for modifiers
    def new_cell(self, sym: str) -> Cell:
        cell = Cell(sym)
        vt = self.phase.value_tables.get(sym)
        if vt is not None:
            cell.value = self.R.draws.pick(vt)
        return cell

    def changed(self, event: str, **payload) -> None:
        """A modifier changed the board: emit its event with the new board."""
        self.R.emit(event, **payload, **self.board.snapshot())

    def symbols_in_play(self) -> list[str]:
        return sorted(self.phase.symbols())


class Round:
    def __init__(self, game: Game, draws: Draws, mode: str, decisions: list, policy: dict | None,
                 persist: dict | None, pool: dict | None):
        self.game, self.draws, self.mode = game, draws, mode
        self.events: list[dict] = []
        self.total = 0
        self.cap = game.cap_credits
        self.capped = False
        self.decisions = list(decisions or [])
        self.decision_i = 0
        self.policy = policy
        self.persist = copy.deepcopy(persist or {})
        self.pool = dict(pool or {})
        self.jackpots: list[dict] = []
        self.extra_cost = 0
        self.spins = 0
        self.feature_state: dict[str, dict] = {}
        self.round_state: dict[str, dict] = {}
        self.features_played: list[str] = []
        self.base_credits = 0

    def emit(self, type_: str, **payload) -> None:
        self.events.append({"index": len(self.events), "type": type_, **payload})

    def add(self, credits: int, source: str) -> int:
        """Credit a win (respecting the max win cap). Returns what was actually added."""
        if credits <= 0:
            return 0
        if self.cap is not None and self.total + credits >= self.cap:
            added = self.cap - self.total
            self.total = self.cap
            self.capped = True
            self.emit("wincap", amount=self.cap, source=source)
            raise _CapReached()
        self.total += credits
        return credits

    def decide(self, key: str, options: list, cost: int = 0, prompt: str = ""):
        if not options:
            raise EngineError(f"decision {key}: no options")
        i = self.decision_i
        self.decision_i += 1
        if i < len(self.decisions):
            choice = self.decisions[i]
            if choice not in options:
                raise EngineError(f"decision {key}: {choice!r} is not one of {options}")
        elif self.policy is not None:
            pol = self.policy.get(key, self.policy.get("*", "first"))
            if pol == "random":
                choice = options[self.draws.below(len(options))]
            elif pol == "first":
                choice = options[0]
            elif pol == "last":
                choice = options[-1]
            elif pol in options:
                choice = pol
            else:
                choice = options[0]
        else:
            raise NeedDecision(key, options, cost, i, prompt)
        self.emit("decision", key=key, choice=choice, options=options, cost=cost)
        if cost and choice is not None and choice not in ("no", "collect", False):
            self.extra_cost += cost
        return choice

    # -------------------------------------------------------------- spin
    def spin(self, phase: Phase, label: str = "basegame", feature: Plugin | None = None,
             mult_index: int = 0, win_factor: int = 1, extra_modifiers: list[Plugin] | None = None) -> Spin:
        self.spins += 1
        if self.spins > MAX_SPINS_PER_ROUND:
            raise EngineError("spin limit reached in one round (feature never ends?)")
        S = Spin(self, phase, label, feature, mult_index)
        S.win_factor = win_factor
        mods = list(phase.modifiers) + list(extra_modifiers or [])
        S.modifiers = mods
        for m in mods:
            m.pre_spin(S)
        heights = S.heights or ([self.draws.pick(t) for t in phase.heights] if phase.heights else [phase.rows] * phase.n_cols)
        S.heights = heights
        cols, S.fill_state = phase.fill.draw(self.draws, heights)
        S.stops = list(S.fill_state.get("stops", []))
        active = S.active or [not h for h in phase.hidden]
        S.board = Board([[S.new_cell(s) for s in col] for col in cols], active)
        reveal = {"gameType": label, **S.board.snapshot()}
        if S.stops:
            reveal["paddingPositions"] = S.stops
        self.emit("reveal", **reveal)
        for m in mods:
            m.post_fill(S)

        evals = [e for e in phase.evaluators if e.kind != "scatter"]
        tumble = 0
        last_mult = 1
        for _ in range(MAX_CASCADES):
            wins = [w for e in evals for w in e.evaluate(S.board)]
            if not wins:
                break
            S.step_factor = 1
            for m in mods:
                m.post_eval(S, wins)
            ladder = phase.ladder[min(S.mult_index, len(phase.ladder) - 1)]
            if ladder != last_mult:
                self.emit("updateGlobalMult", globalMult=ladder)
                last_mult = ladder
            mult = ladder * S.step_factor
            step = sum(w.credits for w in wins) * mult
            S.steps.append(StepResult(S.board.snapshot(), wins, mult, step))
            S.mult_index += 1
            tumble += step
            self.emit("winInfo", totalWin=step * S.win_factor, multiplier=mult,
                      wins=[{**w.to_event(), "win": w.credits * mult * S.win_factor} for w in wins])
            self.emit("setTumbleWin", amount=tumble * S.win_factor)
            if not phase.cascade:
                break
            gone = {p for w in wins if w.removable for p in w.positions}
            self._tumble(S, gone)
            for m in mods:
                m.on_cascade(S)
        S.cascade_credits = tumble

        # scatter pays on the final board
        for e in phase.evaluators:
            if e.kind == "scatter":
                S.scatter_wins += e.evaluate(S.board)
        S.scatter_credits = sum(w.credits for w in S.scatter_wins)
        if S.scatter_wins:
            self.emit("winInfo", totalWin=S.scatter_credits * S.win_factor,
                      wins=[{**w.to_event(), "win": w.credits * S.win_factor} for w in S.scatter_wins])

        # spin multipliers (#22 multiplier symbols, plus factors set by modifiers)
        if tumble:
            for sym, combine in phase.combine.items():
                vals = [S.board.cell(r, c).value for r, c in S.board.find([sym]) if S.board.cell(r, c).value]
                if vals:
                    f = sum(vals) if combine == "add" else _prod(vals)
                    S.spin_factors.insert(0, (f"symbol:{sym}", f))
        for m in mods:
            m.spin_end(S)
        line = tumble
        for src, f in S.spin_factors:
            if tumble and f != 1:
                before = line
                line *= f
                self.emit("applyMultiplier", source=src, multiplier=f, before=before * S.win_factor,
                          amount=line * S.win_factor)
        S.line_credits = line
        S.total = (line + S.scatter_credits) * S.win_factor
        if S.total:
            self.emit("setWin", amount=S.total)
        self.add(S.total, label)
        return S

    def _tumble(self, S: Spin, gone: set) -> None:
        b = S.board
        removed = []
        for c in range(b.n_cols):
            idx = [r for r in range(b.height(c)) if (r, c) in gone]
            if not idx:
                continue
            keep = [cell for r, cell in enumerate(b.cols[c]) if (r, c) not in gone]
            new = S.phase.fill.refill(c, len(idx), self.draws, S.fill_state)
            b.cols[c] = [S.new_cell(s) for s in new] + keep
            removed += [{"reel": c, "row": r} for r in idx]
        self.emit("tumbleBoard", explodingSymbols=removed, **b.snapshot())


def _prod(vals) -> int:
    f = 1
    for v in vals:
        f *= v
    return f


# ------------------------------------------------------------------ result
@dataclass
class RoundResult:
    events: list[dict]
    total_credits: int
    base_credits: int
    max_win_reached: bool
    draws: list[int]
    ranges: list[int]
    log_lr: float = 0.0
    features: list[str] = field(default_factory=list)
    spins: int = 0
    jackpots: list[dict] = field(default_factory=list)
    persist: dict = field(default_factory=dict)
    extra_cost: int = 0
    pending: NeedDecision | None = None
    mode: str = "base"

    # platform-compatibility helpers
    @property
    def free_spins(self):
        return [1] * max(0, self.spins - 1) if self.features else []

    @property
    def free_credits(self) -> int:
        return self.total_credits - self.base_credits


def play_round(game: Game, rng, mode: str = "base", decisions: list | None = None, policy: dict | None = None,
               persist: dict | None = None, pool: dict | None = None, ref: dict | None = None) -> RoundResult:
    """Play one round. ``ref``: tables of the real game when ``game`` is a boosted copy
    (importance sampling). ``policy``: automatic decisions (simulation)."""
    draws = rng if isinstance(rng, Draws) else Draws(rng, ref)
    R = Round(game, draws, mode, decisions or [], policy, persist, pool)
    ms = game.modes.get(mode)
    if ms is None:
        raise EngineError(f"unknown mode {mode!r}")
    pending = None
    try:
        try:
            if ms.get("start"):     # #71 bonus buy: the round starts in the feature
                f = game.feature(ms["start"])
                award = f.award_for_buy(R, ms)
                R.emit("bonusBuy", feature=ms["start"], cost=ms.get("cost", 1))
                f.run(R, award, None)
            else:
                S = R.spin(game.base, "basegame")
                R.base_credits = R.total
                _run_triggers(R, S)
            for p in game.round_plugins:
                p.round_end(R)
        except _CapReached:
            pass
    except NeedDecision as nd:
        pending = nd
    if pending is None:
        R.emit("setTotalWin", amount=R.total)
        R.emit("finalWin", amount=R.total)
    return RoundResult(R.events, R.total, R.base_credits or R.total if not R.features_played else R.base_credits,
                       R.capped, draws.values, draws.ranges, draws.log_lr, R.features_played, R.spins,
                       R.jackpots, R.persist, R.extra_cost, pending, mode)


def _run_triggers(R: Round, S: Spin) -> None:
    run_triggers(R, S)


def run_triggers(R: Round, S: Spin, exclude: Plugin | None = None) -> None:
    """Features triggered by a spin run in config order; several at once = fusion (#74).
    Rewards that trigger a feature by name (collection, wheel, ...) run after them."""
    for f in R.game.features:
        if f is exclude or getattr(f, "nested_only", False):
            continue
        award = f.check(R, S)
        if award is not None:
            f.run(R, award, S)
    for name in S.local.pop("_triggers", []):
        f = R.game.feature(name)
        if f is None:
            raise EngineError(f"reward triggers unknown feature {name!r}")
        f.run(R, f.default_award(), S)
