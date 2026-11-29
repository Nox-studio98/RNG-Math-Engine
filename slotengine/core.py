"""Engine primitives: weighted tables, the draw recorder, cells, the board and fill sources.

Every random decision in a round goes through ``Draws``:

* ``draws.pick(table)`` - weighted choice from a ``Table`` (exact integer weights,
  rejection-sampled integer -> cumulative weights, no float scaling).
* ``draws.below(n)``    - uniform integer in [0, n).

Each draw is recorded with its range, so a round can be replayed and verified from
the RNG stream alone (provably fair), and every table has a stable ``id`` so that
importance sampling can compute the exact likelihood ratio of a round played under a
"boosted" copy of the game (``Draws(ref=...)``).
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Protocol


class RNG(Protocol):
    def randbelow(self, n: int) -> int: ...


class EngineError(ValueError):
    """Invalid game definition or illegal use of the engine."""


# ------------------------------------------------------------------- tables
class Table:
    """Weighted table with exact integer weights. Items with weight 0 can never be drawn."""

    __slots__ = ("id", "items", "weights", "cum", "total")

    def __init__(self, id: str, mapping: dict[Any, int] | list[tuple[Any, int]]):
        pairs = list(mapping.items()) if isinstance(mapping, dict) else list(mapping)
        self.id = id
        self.items = []
        self.weights = []
        for item, w in pairs:
            w = int(w)
            if w < 0:
                raise EngineError(f"table {id}: negative weight for {item!r}")
            if w > 0:
                self.items.append(item)
                self.weights.append(w)
        if not self.items:
            raise EngineError(f"table {id}: needs at least one positive weight")
        self.cum = []
        t = 0
        for w in self.weights:
            t += w
            self.cum.append(t)
        self.total = t

    def prob(self, item) -> float:
        try:
            return self.weights[self.items.index(item)] / self.total
        except ValueError:
            return 0.0

    def mean(self) -> float:
        return sum(float(i) * w for i, w in zip(self.items, self.weights)) / self.total

    @classmethod
    def parse(cls, id: str, spec, key_type=str) -> "Table":
        """``{"a": 3, "b": 1}`` or a scalar (always that value)."""
        if isinstance(spec, dict):
            return cls(id, {key_type(k): v for k, v in spec.items()})
        return cls(id, {key_type(spec): 1})

    @classmethod
    def chance(cls, id: str, spec) -> "Table":
        """``[num, den]`` -> Bernoulli table {True: num, False: den - num}; 1 / 0 / True also accepted."""
        if isinstance(spec, (list, tuple)):
            num, den = int(spec[0]), int(spec[1])
        elif spec is True or spec == 1:
            num, den = 1, 1
        else:
            raise EngineError(f"{id}: chance must be [num, den], e.g. [1, 10]")
        if not 0 <= num <= den or den <= 0:
            raise EngineError(f"{id}: chance must satisfy 0 <= num <= den")
        return cls(id, {True: num, False: den - num})


# -------------------------------------------------------------------- draws
class Draws:
    """Records every draw; optional importance-sampling likelihood ratio against ``ref`` tables."""

    def __init__(self, rng: RNG, ref: dict[str, Table] | None = None):
        self.rng = rng
        self.values: list[int] = []
        self.ranges: list[int] = []
        self.ref = ref
        self.log_lr = 0.0

    def below(self, n: int) -> int:
        x = self.rng.randbelow(n)
        self.values.append(x)
        self.ranges.append(n)
        return x

    def pick(self, table: Table):
        if len(table.items) == 1 and self.ref is None:
            return table.items[0]
        x = self.below(table.total)
        item = table.items[bisect.bisect_right(table.cum, x)]
        if self.ref is not None:
            ref = self.ref.get(table.id)
            if ref is not None:
                pr = ref.prob(item)
                self.log_lr = -math.inf if pr == 0 else self.log_lr + math.log(pr) - math.log(table.prob(item))
        return item

    def chance(self, table: Table) -> bool:
        return bool(self.pick(table))

    def sample(self, seq: list, k: int) -> list:
        """k distinct elements, uniformly (partial Fisher-Yates)."""
        seq = list(seq)
        k = min(k, len(seq))
        for i in range(k):
            j = i + self.below(len(seq) - i)
            seq[i], seq[j] = seq[j], seq[i]
        return seq[:k]

    def shuffle(self, seq: list) -> list:
        return self.sample(seq, len(seq))


# ------------------------------------------------------------------- board
@dataclass(slots=True)
class Cell:
    sym: str
    value: int | None = None      # multiplier / coin value / wild multiplier
    count: int = 1                # split symbols: counts as 2, 3 ... in ways / anywhere / cluster
    sticky: bool = False
    tag: str | None = None        # free-form marker (e.g. "mega:0", "evolved:2")

    def copy(self) -> "Cell":
        return Cell(self.sym, self.value, self.count, self.sticky, self.tag)


Pos = tuple[int, int]  # (row, col)


class Board:
    """Columns of cells, top to bottom. Columns may differ in height (variable reels).
    ``active`` marks columns in play (hidden reels are inactive)."""

    def __init__(self, columns: list[list[Cell]], active: list[bool] | None = None):
        self.cols = columns
        self.active = active or [True] * len(columns)

    @property
    def n_cols(self) -> int:
        return len(self.cols)

    def height(self, c: int) -> int:
        return len(self.cols[c])

    @property
    def max_rows(self) -> int:
        return max((len(c) for c in self.cols), default=0)

    def cell(self, r: int, c: int) -> Cell:
        return self.cols[c][r]

    def sym(self, r: int, c: int) -> str:
        return self.cols[c][r].sym

    def inside(self, r: int, c: int) -> bool:
        return 0 <= c < len(self.cols) and self.active[c] and 0 <= r < len(self.cols[c])

    def positions(self) -> Iterator[Pos]:
        for c, col in enumerate(self.cols):
            if not self.active[c]:
                continue
            for r in range(len(col)):
                yield (r, c)

    def find(self, syms: Iterable[str]) -> list[Pos]:
        s = set(syms)
        return [(r, c) for r, c in self.positions() if self.cols[c][r].sym in s]

    def count(self, syms: Iterable[str]) -> int:
        s = set(syms)
        return sum(self.cols[c][r].count for r, c in self.positions() if self.cols[c][r].sym in s)

    def copy(self) -> "Board":
        return Board([[x.copy() for x in col] for col in self.cols], list(self.active))

    def neighbors(self, r: int, c: int, diagonal: bool = False) -> Iterator[Pos]:
        steps = ((1, 0), (-1, 0), (0, 1), (0, -1)) + (((1, 1), (1, -1), (-1, 1), (-1, -1)) if diagonal else ())
        for dr, dc in steps:
            if self.inside(r + dr, c + dc):
                yield (r + dr, c + dc)

    def snapshot(self) -> dict[str, Any]:
        """Event payload: board[reel][row] (Stake orientation) plus cell extras."""
        snap: dict[str, Any] = {"board": [[x.sym for x in col] for col in self.cols]}
        vals = [{"reel": c, "row": r, "value": x.value} for c, col in enumerate(self.cols)
                for r, x in enumerate(col) if x.value is not None]
        if vals:
            snap["values"] = vals
        cnt = [{"reel": c, "row": r, "count": x.count} for c, col in enumerate(self.cols)
               for r, x in enumerate(col) if x.count != 1]
        if cnt:
            snap["counts"] = cnt
        sticky = [{"reel": c, "row": r} for c, col in enumerate(self.cols) for r, x in enumerate(col) if x.sticky]
        if sticky:
            snap["sticky"] = sticky
        if not all(self.active):
            snap["active"] = list(self.active)
        if len({len(c) for c in self.cols}) > 1:
            snap["heights"] = [len(c) for c in self.cols]
        return snap

    def rows_view(self) -> list[list[str | None]]:
        """board[row][col] with None where a column is shorter (debug / text output)."""
        return [[(col[r].sym if r < len(col) else None) for col in self.cols] for r in range(self.max_rows)]


# -------------------------------------------------------------------- fills
@dataclass
class ReelFill:
    """Circular strips; one uniform stop per column. Cascades take symbols from the strip
    above the window, so a whole spin depends only on the stops (and value draws)."""

    name: str
    strips: list[list[str]]
    zones: dict[int, tuple[int, list[str]]] = field(default_factory=dict)  # split reels: col -> (split_row, strip_b)

    def draw(self, draws: Draws, heights: list[int]) -> tuple[list[list[str]], dict[str, Any]]:
        cols, stops, tops = [], [], []
        for c, strip in enumerate(self.strips):
            h = heights[c]
            s = draws.below(len(strip))
            stops.append(s)
            tops.append(s)
            col = [strip[(s + r) % len(strip)] for r in range(h)]
            if c in self.zones:   # split reel: lower zone from its own strip (#37)
                split, sb = self.zones[c]
                s2 = draws.below(len(sb))
                stops.append(s2)
                col = col[:split] + [sb[(s2 + r) % len(sb)] for r in range(h - split)]
            cols.append(col)
        return cols, {"stops": stops, "tops": tops}

    def refill(self, c: int, k: int, draws: Draws, state: dict[str, Any]) -> list[str]:
        strip = self.strips[c]
        state["tops"][c] -= k
        t = state["tops"][c]
        return [strip[(t + j) % len(strip)] for j in range(k)]


@dataclass
class WeightFill:
    """Every cell is an independent weighted draw (also refills)."""

    name: str
    tables: list[Table]

    def draw(self, draws: Draws, heights: list[int]) -> tuple[list[list[str]], dict[str, Any]]:
        return [[draws.pick(self.tables[c]) for _ in range(heights[c])] for c in range(len(self.tables))], {}

    def refill(self, c: int, k: int, draws: Draws, state: dict[str, Any]) -> list[str]:
        return [draws.pick(self.tables[c]) for _ in range(k)]


def parse_fill(name: str, spec: dict[str, Any], n_cols: int):
    kind = spec.get("type", "reels")
    if kind == "reels":
        strips = [[str(s) for s in strip] for strip in spec["reels"]]
        if len(strips) != n_cols:
            raise EngineError(f"fill {name}: need {n_cols} strips, got {len(strips)}")
        zones = {int(c): (int(z["split_at"]), [str(s) for s in z["strip"]]) for c, z in spec.get("zones", {}).items()}
        return ReelFill(name, strips, zones)
    if kind == "weights":
        w = spec["weights"]
        per_col = [w] * n_cols if isinstance(w, dict) else w
        if len(per_col) != n_cols:
            raise EngineError(f"fill {name}: need weights for {n_cols} columns")
        return WeightFill(name, [Table(f"fill.{name}.{c}", {str(k): v for k, v in col.items()}) for c, col in enumerate(per_col)])
    raise EngineError(f"fill {name}: type must be 'reels' or 'weights'")


def fill_symbols(fill) -> set[str]:
    if isinstance(fill, ReelFill):
        out = {s for strip in fill.strips for s in strip}
        for _, sb in fill.zones.values():
            out |= set(sb)
        return out
    return {s for t in fill.tables for s in t.items}
