"""Grid games: any board size (e.g. 7x7, 8x8) with cascades and pluggable win mechanics.

Mechanics (``pay.type``)
------------------------
* ``cluster``  - groups of >= ``min_size`` identical symbols connected horizontally /
                 vertically (``adjacency`` 4) or also diagonally (8). Wilds join any cluster.
* ``anywhere`` - ``min_count`` or more of a symbol anywhere on the board ("scatter pays").
* ``ways``     - left-to-right on adjacent columns, any row; pay x number of ways.
* ``lines``    - classic paylines over the grid, left to right.

Paytables give the pay for a size/count tier; a larger size uses the highest tier
<= it. All pays are integer **credits**; the total bet is ``bet_credits`` credits
(the stake is ``coin x bet_credits``, so money stays integral).

Fill (how symbols enter the board)
----------------------------------
* ``reels``   - each column has a circular strip; the RNG draws one stop per column.
                In a cascade the column keeps falling and new symbols come from the
                strip **above** the window: the whole spin is fixed by the stops.
* ``weights`` - every cell (initial and refilled) is an independent weighted draw
                (rejection-sampled integer -> cumulative weight table).

Cascade (tumble / avalanche)
----------------------------
When ``cascade`` is on, every winning cell is removed, the rest fall, new symbols
fill from the top and the board is evaluated again, until no win. Cascade step k
pays x ``cascade_multipliers[min(k, len-1)]``. With ``persistent_multiplier`` the
free-spin multiplier position carries over from spin to spin during the feature.

Scatters never form part of wins and are never removed; they are counted on the
final board of each spin (after all cascades).

Multiplier symbols (``multiplier_symbol``, catalogue #22)
--------------------------------------------------------
A dedicated symbol (e.g. ``M``) gets a value from a weighted table each time it
lands (initial board and refills; every value is an RNG draw). It never forms
wins and is never removed. At the end of the spin, if the cascade wins are > 0,
they are multiplied by the sum (``combine: add``) or product (``multiply``) of the
values on the final board. Scatter pays are not multiplied. Free spins may use
their own value table (``free_values``).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from typing import Any

from .config import ConfigError, FreeSpins, _parse_free_spins
from .rng import RNG

MAX_CASCADES = 1_000


@dataclass(frozen=True)
class Fill:
    kind: str                                         # "reels" | "weights"
    reels: tuple[tuple[str, ...], ...] = ()
    weights: tuple[tuple[tuple[str, int], ...], ...] = ()   # per column: ((symbol, weight), ...)

    def to_dict(self) -> dict[str, Any]:
        if self.kind == "reels":
            return {"fill": "reels", "reels": [list(r) for r in self.reels]}
        return {"fill": "weights", "weights": [dict(w) for w in self.weights]}

    def symbols(self) -> set[str]:
        if self.kind == "reels":
            return {s for r in self.reels for s in r}
        return {s for col in self.weights for s, w in col if w > 0}


def _parse_fill(d: dict[str, Any], cols: int) -> Fill:
    kind = d.get("fill", "reels")
    if kind == "reels":
        return Fill("reels", reels=tuple(tuple(str(s) for s in r) for r in d["reels"]))
    if kind == "weights":
        w = d["weights"]
        per_col = [w] * cols if isinstance(w, dict) else w
        return Fill("weights", weights=tuple(tuple((str(s), int(v)) for s, v in col.items()) for col in per_col))
    raise ConfigError(f"unknown fill '{kind}' (use 'reels' or 'weights')")


@dataclass(frozen=True)
class GridConfig:
    name: str
    cols: int
    rows: int
    fill: Fill
    pay_type: str                                    # cluster | anywhere | ways | lines
    paytable: dict[str, dict[int, int]]              # symbol -> {size/count: credits}
    bet_credits: int
    min_size: int = 5                                # cluster min size / anywhere min count
    adjacency: int = 4
    paylines: tuple[tuple[int, ...], ...] = ()
    wild: str | None = None
    scatter: str | None = None
    scatter_pays: dict[int, int] = field(default_factory=dict)
    cascade: bool = True
    cascade_multipliers: tuple[int, ...] = (1,)
    free_cascade_multipliers: tuple[int, ...] | None = None
    persistent_multiplier: bool = False
    free_spins: FreeSpins | None = None
    free_fill: Fill | None = None
    max_win_x: int | None = None
    max_free_spins: int | None = None     # cap on total free spins per round (retriggers stop adding)
    mult_symbol: str | None = None
    mult_values: tuple[tuple[int, int], ...] = ()       # (value, weight)
    mult_free_values: tuple[tuple[int, int], ...] | None = None
    mult_combine: str = "add"

    kind = "grid"

    # ------------------------------------------------------------- build
    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "GridConfig":
        try:
            cols, rows = int(d["cols"]), int(d["rows"])
            pay = d["pay"]
            fill = _parse_fill(d, cols)
            ff = d.get("free_spins") or {}
            free_fill = _parse_fill(ff, cols) if ("reels" in ff or "weights" in ff) else None
            fs = _parse_free_spins({k: v for k, v in ff.items() if k not in ("reels", "weights", "fill")}) if ff else None
            cfg = cls(
                name=str(d["name"]),
                cols=cols,
                rows=rows,
                fill=fill,
                pay_type=str(pay["type"]),
                paytable={str(s): {int(k): int(v) for k, v in p.items()} for s, p in pay["paytable"].items()},
                bet_credits=int(d["bet_credits"]),
                min_size=int(pay.get("min_size", pay.get("min_count", 5))),
                adjacency=int(pay.get("adjacency", 4)),
                paylines=tuple(tuple(int(r) for r in l) for l in pay.get("paylines", [])),
                wild=d.get("wild"),
                scatter=d.get("scatter"),
                scatter_pays={int(k): int(v) for k, v in d.get("scatter_pays", {}).items()},
                cascade=bool(d.get("cascade", True)),
                cascade_multipliers=tuple(int(x) for x in d.get("cascade_multipliers", [1])),
                free_cascade_multipliers=tuple(int(x) for x in ff["cascade_multipliers"]) if ff.get("cascade_multipliers") else None,
                persistent_multiplier=bool(ff.get("persistent_multiplier", False)),
                free_spins=fs,
                free_fill=free_fill,
                max_win_x=int(d["max_win_x"]) if d.get("max_win_x") is not None else None,
                max_free_spins=int(ff["max_spins"]) if ff.get("max_spins") else None,
                **_parse_mult(d.get("multiplier_symbol")),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ConfigError(f"malformed grid config: {exc!r}") from exc
        cfg.validate()
        return cfg

    def to_dict(self) -> dict[str, Any]:
        pay: dict[str, Any] = {
            "type": self.pay_type,
            "paytable": {s: {str(k): v for k, v in sorted(p.items())} for s, p in sorted(self.paytable.items())},
        }
        if self.pay_type in ("cluster", "anywhere"):
            pay["min_size"] = self.min_size
        if self.pay_type == "cluster":
            pay["adjacency"] = self.adjacency
        if self.pay_type == "lines":
            pay["paylines"] = [list(l) for l in self.paylines]
        d: dict[str, Any] = {
            "type": "grid", "name": self.name, "cols": self.cols, "rows": self.rows,
            "bet_credits": self.bet_credits, **self.fill.to_dict(), "pay": pay,
            "wild": self.wild, "scatter": self.scatter,
            "scatter_pays": {str(k): v for k, v in sorted(self.scatter_pays.items())},
            "cascade": self.cascade, "cascade_multipliers": list(self.cascade_multipliers),
        }
        if self.free_spins:
            f = self.free_spins.to_dict()
            f.pop("reels", None)
            if self.free_fill:
                f.update(self.free_fill.to_dict())
            if self.free_cascade_multipliers:
                f["cascade_multipliers"] = list(self.free_cascade_multipliers)
            if self.persistent_multiplier:
                f["persistent_multiplier"] = True
            if self.max_free_spins:
                f["max_spins"] = self.max_free_spins
            d["free_spins"] = f
        if self.max_win_x is not None:
            d["max_win_x"] = self.max_win_x
        if self.mult_symbol:
            ms: dict[str, Any] = {"symbol": self.mult_symbol, "combine": self.mult_combine,
                                  "values": {str(v): w for v, w in self.mult_values}}
            if self.mult_free_values is not None:
                ms["free_values"] = {str(v): w for v, w in self.mult_free_values}
            d["multiplier_symbol"] = ms
        return d

    def fingerprint(self) -> str:
        canon = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canon.encode()).hexdigest()

    # ---------------------------------------------------------- interface
    # The platform treats bet_credits like the line count: total bet = coin x n_lines.
    @property
    def n_lines(self) -> int:
        return self.bet_credits

    @property
    def cap_credits(self) -> int | None:
        return None if self.max_win_x is None else self.max_win_x * self.bet_credits

    @property
    def n_reels(self) -> int:
        return self.cols

    @property
    def symbols(self) -> tuple[str, ...]:
        out = set(self.fill.symbols()) | set(self.paytable)
        if self.free_fill:
            out |= self.free_fill.symbols()
        return tuple(sorted(out))

    @property
    def cycle(self) -> int | None:
        """Equally likely outcomes of one spin (reels fill only)."""
        if self.fill.kind != "reels":
            return None
        n = 1
        for r in self.fill.reels:
            n *= len(r)
        return n

    def free_game(self) -> "GridConfig":
        if self.free_spins is None:
            raise ValueError("game has no free spins")
        return replace(self, name=self.name + " [free spins]", fill=self.free_fill or self.fill,
                       cascade_multipliers=self.free_cascade_multipliers or self.cascade_multipliers,
                       mult_values=self.mult_free_values if self.mult_free_values is not None else self.mult_values,
                       mult_free_values=None,
                       free_spins=None, free_fill=None, free_cascade_multipliers=None)

    def warnings(self) -> list[str]:
        out = []
        for s, p in self.paytable.items():
            ordered = [p[k] for k in sorted(p)]
            if ordered != sorted(ordered):
                out.append(f"paytable {s}: pays not non-decreasing in size")
        return out

    def validate(self) -> None:
        e: list[str] = []
        if not (1 <= self.cols <= 12 and 1 <= self.rows <= 12):
            e.append("cols and rows must be 1..12")
        if self.pay_type not in ("cluster", "anywhere", "ways", "lines"):
            e.append(f"pay.type must be cluster|anywhere|ways|lines, got {self.pay_type}")
        if self.adjacency not in (4, 8):
            e.append("adjacency must be 4 or 8")
        if self.bet_credits < 1:
            e.append("bet_credits must be >= 1")
        if self.min_size < 1:
            e.append("min_size must be >= 1")
        for fill_name, f in (("fill", self.fill), ("free_spins fill", self.free_fill)):
            if f is None:
                continue
            if f.kind == "reels":
                if len(f.reels) != self.cols:
                    e.append(f"{fill_name}: need one strip per column ({self.cols})")
                if any(len(r) < self.rows for r in f.reels):
                    e.append(f"{fill_name}: strip shorter than rows")
            else:
                if len(f.weights) != self.cols:
                    e.append(f"{fill_name}: need weights for each column")
                for col in f.weights:
                    if any(w < 0 for _, w in col) or sum(w for _, w in col) <= 0:
                        e.append(f"{fill_name}: weights must be >= 0 with a positive total")
                        break
        syms = self.symbols
        for s, p in self.paytable.items():
            if s == self.scatter:
                e.append("scatter must not be in the paytable (use scatter_pays)")
            if s not in syms or (s not in self.fill.symbols() and not (self.free_fill and s in self.free_fill.symbols())):
                e.append(f"paytable symbol '{s}' can never appear")
            if any(v < 0 for v in p.values()) or any(k < 1 for k in p):
                e.append(f"paytable {s}: sizes must be >= 1 and pays >= 0")
        if self.pay_type == "lines":
            if not self.paylines:
                e.append("lines pay needs paylines")
            for l in self.paylines:
                if len(l) != self.cols or any(not 0 <= r < self.rows for r in l):
                    e.append(f"bad payline {list(l)}")
        if self.wild and self.wild == self.scatter:
            e.append("wild and scatter must differ")
        if not self.cascade_multipliers or any(m < 1 for m in self.cascade_multipliers):
            e.append("cascade_multipliers must be >= 1")
        if self.free_spins is not None:
            if self.scatter is None:
                e.append("free_spins require a scatter symbol")
            if self.free_spins.multiplier < 1 or not self.free_spins.awards:
                e.append("free_spins: awards required, multiplier >= 1")
        if self.max_win_x is not None and self.max_win_x < 1:
            e.append("max_win_x must be >= 1")
        if self.mult_symbol is not None:
            if self.mult_symbol in self.paytable or self.mult_symbol in (self.wild, self.scatter):
                e.append("multiplier symbol must not be a paying, wild or scatter symbol")
            if self.mult_combine not in ("add", "multiply"):
                e.append("multiplier_symbol.combine must be add or multiply")
            for table in (self.mult_values, self.mult_free_values or ()):
                if any(v < 1 or w < 0 for v, w in table) or (table and sum(w for _, w in table) <= 0):
                    e.append("multiplier values must be >= 1 with weights >= 0 and a positive total")
            if not self.mult_values:
                e.append("multiplier_symbol.values required")
        if e:
            raise ConfigError("invalid grid config:\n  - " + "\n  - ".join(e))


# ===================================================================== play
@dataclass(frozen=True)
class GridWin:
    symbol: str
    size: int                    # cluster size / count / ways length
    positions: tuple[tuple[int, int], ...]   # (row, col)
    base_credits: int            # before cascade multiplier
    ways: int = 1


@dataclass(frozen=True)
class CascadeStep:
    grid: tuple[tuple[str, ...], ...]   # board evaluated in this step, grid[row][col]
    wins: tuple[GridWin, ...]
    multiplier: int
    credits: int                         # sum(base) x multiplier
    mults: tuple[tuple[int, int, int], ...] = ()   # multiplier-symbol values on this board (row, col, value)


@dataclass(frozen=True)
class GridSpin:
    stops: tuple[int, ...]               # reels fill: stop per column; weights fill: ()
    draws: tuple[int, ...]               # every RNG value consumed, in order (verification)
    initial: tuple[tuple[str, ...], ...]
    steps: tuple[CascadeStep, ...]       # only steps that paid
    final: tuple[tuple[str, ...], ...]
    scatter_count: int
    scatter_credits: int
    multiplier_index_end: int            # for persistent multipliers
    mult_cells: tuple[tuple[int, int, int], ...] = ()   # (row, col, value) on the final board
    symbol_multiplier: int = 1           # applied to the cascade wins (1 if none / no win)
    initial_mults: tuple[tuple[int, int, int], ...] = ()
    log_lr: float = 0.0
    ranges: tuple[int, ...] = ()         # n of each draw (draws[i] < ranges[i]) for verification

    @property
    def cascade_credits(self) -> int:
        return sum(s.credits for s in self.steps)

    @property
    def line_credits(self) -> int:
        return self.cascade_credits * self.symbol_multiplier

    @property
    def total_credits(self) -> int:
        return self.line_credits + self.scatter_credits

    @property
    def window(self):
        return [list(r) for r in self.initial]


class _Board:
    """Column-major board with gravity and refill."""

    def __init__(self, cfg: GridConfig, fill: Fill, rng: RNG, ref: GridConfig | None = None):
        self.cfg, self.fill, self.rng = cfg, fill, rng
        self.log_lr = 0.0
        self.ref = None
        if ref is not None:  # importance sampling: track log(P_ref / P_cfg) of every draw
            def probs(table):
                t = sum(w for _, w in table)
                return {k: w / t for k, w in table}
            self.ref = {
                "cols": [(probs(rc), probs(cc)) for rc, cc in zip(ref.fill.weights, fill.weights)],
                "vals": (probs(ref.mult_values), probs(cfg.mult_values)) if cfg.mult_symbol else None,
            }
        self.draws: list[int] = []
        self.ranges: list[int] = []
        self.stops: list[int] = []
        self.cols: list[list[str]] = []
        self.vals: list[list[int | None]] = []
        if cfg.mult_symbol:
            vs = [(v, w) for v, w in cfg.mult_values if w > 0]
            self.mtab = ([v for v, _ in vs], _cumulative([w for _, w in vs]))
        if fill.kind == "reels":
            self.tops: list[int] = []
            for strip in fill.reels:
                s = rng.randbelow(len(strip))
                self.draws.append(s)
                self.ranges.append(len(strip))
                self.stops.append(s)
                self.tops.append(s)
                self.cols.append([strip[(s + r) % len(strip)] for r in range(cfg.rows)])
        else:
            self.tables = []
            for col in fill.weights:
                syms = [s for s, w in col if w > 0]
                cum, t = [], 0
                for s, w in col:
                    if w > 0:
                        t += w
                        cum.append(t)
                self.tables.append((syms, cum, t))
            for c in range(cfg.cols):
                self.cols.append([self._draw(c) for _ in range(cfg.rows)])
        for col in self.cols:
            self.vals.append([self._value(s) for s in col])

    def _value(self, sym: str) -> int | None:
        if sym != self.cfg.mult_symbol:
            return None
        values, cum = self.mtab
        x = self.rng.randbelow(cum[-1])
        self.draws.append(x)
        self.ranges.append(cum[-1])
        v = values[_first_above(cum, x)]
        if self.ref is not None:
            self._lr(*self.ref["vals"], v)
        return v

    def _lr(self, p_ref: dict, p_cur: dict, key) -> None:
        import math

        pr = p_ref.get(key, 0.0)
        self.log_lr = -math.inf if pr == 0 else self.log_lr + math.log(pr) - math.log(p_cur[key])

    def mult_cells(self) -> tuple[tuple[int, int, int], ...]:
        return tuple((r, c, v) for c, col in enumerate(self.vals) for r, v in enumerate(col) if v is not None)

    def _draw(self, c: int) -> str:
        syms, cum, total = self.tables[c]
        x = self.rng.randbelow(total)
        self.draws.append(x)
        self.ranges.append(total)
        lo, hi = 0, len(cum) - 1
        while lo < hi:  # first cum > x
            mid = (lo + hi) // 2
            if cum[mid] > x:
                hi = mid
            else:
                lo = mid + 1
        if self.ref is not None:
            self._lr(*self.ref["cols"][c], syms[lo])
        return syms[lo]

    def grid(self) -> tuple[tuple[str, ...], ...]:
        return tuple(tuple(self.cols[c][r] for c in range(self.cfg.cols)) for r in range(self.cfg.rows))

    def remove(self, cells: set[tuple[int, int]]) -> None:
        """Remove (row, col) cells; survivors fall; new symbols enter from the top."""
        for c in range(self.cfg.cols):
            gone = [r for r in range(self.cfg.rows) if (r, c) in cells]
            if not gone:
                continue
            keep = [s for r, s in enumerate(self.cols[c]) if (r, c) not in cells]
            k = len(gone)
            if self.fill.kind == "reels":
                strip = self.fill.reels[c]
                n = len(strip)
                self.tops[c] -= k
                new = [strip[(self.tops[c] + j) % n] for j in range(k)]
            else:
                new = [self._draw(c) for _ in range(k)]
            keep_vals = [v for r, v in enumerate(self.vals[c]) if (r, c) not in cells]
            self.cols[c] = new + keep
            self.vals[c] = [self._value(s) for s in new] + keep_vals


def _cumulative(ws: list[int]) -> list[int]:
    out, t = [], 0
    for w in ws:
        t += w
        out.append(t)
    return out


def _first_above(cum: list[int], x: int) -> int:
    """Index of the first cumulative weight > x (x drawn uniformly in [0, total))."""
    lo, hi = 0, len(cum) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if cum[mid] > x:
            hi = mid
        else:
            lo = mid + 1
    return lo


def _parse_mult(ms: dict[str, Any] | None) -> dict[str, Any]:
    if not ms:
        return {}
    fv = ms.get("free_values")
    return {
        "mult_symbol": str(ms["symbol"]),
        "mult_values": tuple(sorted((int(v), int(w)) for v, w in ms["values"].items())),
        "mult_free_values": tuple(sorted((int(v), int(w)) for v, w in fv.items())) if fv else None,
        "mult_combine": str(ms.get("combine", "add")),
    }


def _tier(p: dict[int, int], size: int) -> int:
    """Pay of the highest tier whose key is <= size (e.g. {5: 1, 8: 3, 12: 10}, size 9 -> 3)."""
    keys = [k for k in p if k <= size]
    return p[max(keys)] if keys else 0


def _neighbors(cfg: GridConfig) -> list[list[int]]:
    R, C = cfg.rows, cfg.cols
    out = []
    for i in range(R * C):
        r, c = divmod(i, C)
        nb = []
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)) + (((1, 1), (1, -1), (-1, 1), (-1, -1)) if cfg.adjacency == 8 else ()):
            rr, cc = r + dr, c + dc
            if 0 <= rr < R and 0 <= cc < C:
                nb.append(rr * C + cc)
        out.append(nb)
    return out


_NB_CACHE: dict[tuple[int, int, int], list[list[int]]] = {}


def evaluate_board(cfg: GridConfig, grid: tuple[tuple[str, ...], ...]) -> list[GridWin]:
    """All wins on one board (before cascade multiplier)."""
    R, C = cfg.rows, cfg.cols
    wild, scatter, pt = cfg.wild, cfg.scatter, cfg.paytable
    flat = [grid[r][c] for r in range(R) for c in range(C)]
    wins: list[GridWin] = []

    if cfg.pay_type == "cluster":
        key = (R, C, cfg.adjacency)
        nbs = _NB_CACHE.get(key) or _NB_CACHE.setdefault(key, _neighbors(cfg))
        for sym in pt:
            if sym == wild or sym not in flat:
                continue
            seen: set[int] = set()
            for start, s in enumerate(flat):
                if s != sym or start in seen:
                    continue
                comp, stack = [], [start]
                seen.add(start)
                while stack:
                    i = stack.pop()
                    comp.append(i)
                    for j in nbs[i]:
                        if j not in seen and (flat[j] == sym or flat[j] == wild):
                            seen.add(j)
                            stack.append(j)
                # wilds may be shared with other symbols' clusters: forget them for the next start
                for i in comp:
                    if flat[i] == wild:
                        seen.discard(i)
                if len(comp) >= cfg.min_size:
                    pay = _tier(pt[sym], len(comp))
                    if pay:
                        wins.append(GridWin(sym, len(comp), tuple(sorted(divmod(i, C) for i in comp)), pay))

    elif cfg.pay_type == "anywhere":
        for sym in pt:
            if sym == wild:
                continue
            cells = [i for i, s in enumerate(flat) if s == sym or (wild is not None and s == wild)]
            if sum(1 for i in cells if flat[i] == sym) and len(cells) >= cfg.min_size:
                pay = _tier(pt[sym], len(cells))
                if pay:
                    wins.append(GridWin(sym, len(cells), tuple(divmod(i, C) for i in cells), pay))

    elif cfg.pay_type == "ways":
        for sym in pt:
            if sym == wild:
                continue
            positions, ways, n, has_sym = [], 1, 0, False
            for c in range(C):
                hit = [r for r in range(R) if grid[r][c] == sym or (wild is not None and grid[r][c] == wild)]
                if not hit:
                    break
                has_sym = has_sym or any(grid[r][c] == sym for r in hit)
                positions += [(r, c) for r in hit]
                ways *= len(hit)
                n += 1
            if has_sym and n:
                pay = pt[sym].get(n, 0)
                if pay:
                    wins.append(GridWin(sym, n, tuple(positions), pay * ways, ways))

    else:  # lines
        for line in cfg.paylines:
            syms = [grid[r][c] for c, r in enumerate(line)]
            target, lead, run = None, 0, 0
            for s in syms:
                if wild is not None and s == wild:
                    run += 1
                    lead += target is None
                    continue
                if s == scatter or (target is not None and s != target):
                    break
                target = target or s
                run += 1
            sub = pt.get(target, {}).get(run, 0) if target else 0
            wpay = pt.get(wild, {}).get(lead, 0) if wild and lead else 0
            if sub >= wpay and sub:
                wins.append(GridWin(target, run, tuple((line[c], c) for c in range(run)), sub))
            elif wpay:
                wins.append(GridWin(wild, lead, tuple((line[c], c) for c in range(lead)), wpay))
    return wins


def play_grid_spin(cfg: GridConfig, rng: RNG, mult_start: int = 0, ref: GridConfig | None = None) -> GridSpin:
    board = _Board(cfg, cfg.fill, rng, ref)
    initial = board.grid()
    initial_mults = board.mult_cells() if cfg.mult_symbol else ()
    mults = cfg.cascade_multipliers
    steps: list[CascadeStep] = []
    k = mult_start
    for _ in range(MAX_CASCADES):
        g = board.grid()
        wins = evaluate_board(cfg, g)
        if not wins:
            break
        m = mults[min(k, len(mults) - 1)]
        steps.append(CascadeStep(g, tuple(wins), m, sum(w.base_credits for w in wins) * m,
                                 board.mult_cells() if cfg.mult_symbol else ()))
        k += 1
        if not cfg.cascade:
            break
        board.remove({p for w in wins for p in w.positions})
    final = board.grid()
    sc = sum(row.count(cfg.scatter) for row in final) if cfg.scatter else 0
    tiers = [c for c in cfg.scatter_pays if c <= sc]
    sc_credits = cfg.scatter_pays[max(tiers)] if tiers else 0
    mcells = board.mult_cells() if cfg.mult_symbol else ()
    smult = 1
    if mcells and steps:
        vals = [v for _, _, v in mcells]
        if cfg.mult_combine == "add":
            smult = sum(vals)
        else:
            smult = 1
            for v in vals:
                smult *= v
    return GridSpin(tuple(board.stops), tuple(board.draws), initial, tuple(steps), final, sc, sc_credits, k,
                    mcells, smult, initial_mults, board.log_lr, tuple(board.ranges))


def play_grid_round(cfg: GridConfig, rng: RNG, free_cfg: GridConfig | None = None, ref: GridConfig | None = None):
    """Base spin + free spins, with persistent multipliers and the max win cap."""
    from .engine import MAX_FREE_SPINS_PER_ROUND, RoundOutcome

    cap = cfg.cap_credits
    ref_free = ref.free_game() if ref is not None and ref.free_spins else None
    base = play_grid_spin(cfg, rng, ref=ref)
    fs = cfg.free_spins
    if fs is None or (cap is not None and base.total_credits >= cap):
        return RoundOutcome(base, (), fs.multiplier if fs else 1, cap_credits=cap, log_lr=base.log_lr)
    free_cfg = free_cfg or cfg.free_game()
    remaining = fs.award(base.scatter_count)
    if cfg.max_free_spins is not None:
        remaining = min(remaining, cfg.max_free_spins)
    spins: list[GridSpin] = []
    won = base.total_credits
    mult_pos = 0
    capped = False
    while remaining > 0:
        if len(spins) >= MAX_FREE_SPINS_PER_ROUND:
            capped = True
            break
        remaining -= 1
        s = play_grid_spin(free_cfg, rng, mult_pos if cfg.persistent_multiplier else 0, ref=ref_free)
        if cfg.persistent_multiplier:
            mult_pos = s.multiplier_index_end
        spins.append(s)
        won += fs.multiplier * s.total_credits
        if cap is not None and won >= cap:
            break
        if fs.retrigger:
            remaining += fs.award(s.scatter_count)
        if cfg.max_free_spins is not None:
            remaining = min(remaining, cfg.max_free_spins - len(spins))
    return RoundOutcome(base, tuple(spins), fs.multiplier, capped, cap,
                        base.log_lr + sum(s.log_lr for s in spins))
