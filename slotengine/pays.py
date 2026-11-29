"""Win evaluators (catalogue #2/#56 cluster, #4/#59 lines, #5/#54/#58 ways, #51-#53 direction,
#55 adjacent, #57 scatter / pay anywhere, #60 multi-line, #61 overlap rule, #62 highest win only,
#27/#42 split symbols via ``Cell.count``, #9 wild multipliers via wild ``Cell.value``).

Every evaluator returns ``Win`` objects with integer base credits. Multipliers that act
on a whole cascade step or spin are applied later by the spin pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .core import Board, EngineError, Pos


@dataclass
class Win:
    kind: str                     # line | ways | cluster | anywhere | adjacent | scatter
    symbol: str
    size: int                     # combination length / cluster size / count
    positions: list[Pos]
    credits: int                  # base pay incl. wild multipliers and ways
    meta: dict[str, Any] = field(default_factory=dict)
    removable: bool = True        # scatter pays stay on the board in cascades

    def to_event(self) -> dict[str, Any]:
        return {"symbol": self.symbol, "kind": self.size, "win": self.credits, "type": self.kind,
                "positions": [{"reel": c, "row": r} for r, c in self.positions], "meta": self.meta}


def tier(table: dict[int, int], n: int) -> int:
    """Pay of the highest tier key <= n."""
    keys = [k for k in table if k <= n]
    return table[max(keys)] if keys else 0


class Roles:
    """Symbol roles shared by evaluators."""

    def __init__(self, wilds: set[str], scatters: set[str], no_sub: set[str], wild_mult: str = "multiply"):
        self.wilds = wilds
        self.scatters = scatters
        self.no_sub = no_sub | scatters   # symbols a wild cannot stand in for
        self.wild_mult = wild_mult

    def matches(self, cell_sym: str, target: str) -> bool:
        return cell_sym == target or (cell_sym in self.wilds and target not in self.no_sub)


def _wild_factor(cells, roles: Roles) -> int:
    vals = [c.value for c in cells if c.sym in roles.wilds and c.value]
    if not vals:
        return 1
    if roles.wild_mult == "add":
        return sum(vals)
    f = 1
    for v in vals:
        f *= v
    return f


class Evaluator:
    kind = ""

    def __init__(self, spec: dict[str, Any], roles: Roles):
        self.spec = spec
        self.roles = roles
        self.paytable = {str(s): {int(k): int(v) for k, v in p.items()} for s, p in spec.get("paytable", {}).items()}

    def paying_symbols(self) -> set[str]:
        return set(self.paytable)

    def evaluate(self, board: Board) -> list[Win]:
        raise NotImplementedError


class Lines(Evaluator):
    """Fixed paylines; ``direction`` ltr (default), rtl or both. Highest win per line and
    direction (pure-wild vs substituted). In ``both``, a full-length combination pays once."""

    kind = "line"

    def __init__(self, spec, roles):
        super().__init__(spec, roles)
        self.lines = [list(map(int, l)) for l in spec["lines"]]
        self.direction = spec.get("direction", "ltr")
        if self.direction not in ("ltr", "rtl", "both"):
            raise EngineError("lines.direction must be ltr, rtl or both")

    def _run(self, board: Board, path: list[Pos]):
        roles = self.roles
        target, lead, n = None, 0, 0
        for r, c in path:
            if not board.inside(r, c):
                break
            s = board.sym(r, c)
            if s in roles.wilds:
                n += 1
                lead += target is None
                continue
            if s in roles.scatters or (target is not None and s != target):
                break
            if target is None:
                if s in roles.no_sub and s not in self.paytable:
                    break
                target = s
            n += 1
        sub = self.paytable.get(target, {}).get(n, 0) if target else 0
        wpay = 0
        for w in roles.wilds:
            wpay = max(wpay, self.paytable.get(w, {}).get(lead, 0) if lead else 0)
        if sub >= wpay and sub:
            return target, n, sub
        if wpay:
            return next(iter(roles.wilds)), lead, wpay
        return None

    def evaluate(self, board):
        wins = []
        nreels = board.n_cols
        for li, line in enumerate(self.lines):
            path = [(line[c], c) for c in range(len(line))]
            found = []
            if self.direction in ("ltr", "both"):
                found.append(("ltr", path))
            if self.direction in ("rtl", "both"):
                found.append(("rtl", path[::-1]))
            seen_full = False
            for direction, p in found:
                res = self._run(board, p)
                if not res:
                    continue
                sym, n, pay = res
                if n == nreels:
                    if seen_full:
                        continue
                    seen_full = True
                pos = p[:n]
                pay *= _wild_factor([board.cell(r, c) for r, c in pos], self.roles)
                wins.append(Win("line", sym, n, pos, pay, {"line": li, "direction": direction}))
        return wins


class Ways(Evaluator):
    """All-ways on adjacent columns, any row; variable column heights; split symbols count
    as several ways; wild multiplier values multiply the ways through that cell."""

    kind = "ways"

    def __init__(self, spec, roles):
        super().__init__(spec, roles)
        self.direction = spec.get("direction", "ltr")

    def _eval_dir(self, board: Board, order: list[int], direction: str) -> list[Win]:
        wins = []
        roles = self.roles
        for sym, table in self.paytable.items():
            if sym in roles.wilds:
                continue
            positions, ways, n, has_sym = [], 1, 0, False
            for c in order:
                if not board.active[c]:
                    break
                hit = [r for r in range(board.height(c)) if roles.matches(board.sym(r, c), sym)]
                if not hit:
                    break
                weight = 0
                for r in hit:
                    cell = board.cell(r, c)
                    has_sym = has_sym or cell.sym == sym
                    weight += cell.count * (cell.value if (cell.sym in roles.wilds and cell.value) else 1)
                positions += [(r, c) for r in hit]
                ways *= weight
                n += 1
            pay = table.get(n, 0) if has_sym else 0
            if pay:
                wins.append(Win("ways", sym, n, positions, pay * ways, {"ways": ways, "direction": direction}))
        return wins

    def evaluate(self, board):
        cols = list(range(board.n_cols))
        wins = []
        if self.direction in ("ltr", "both"):
            wins += self._eval_dir(board, cols, "ltr")
        if self.direction in ("rtl", "both"):
            for w in self._eval_dir(board, cols[::-1], "rtl"):
                if self.direction == "both" and w.size == board.n_cols:
                    continue  # full-width already paid left to right
                wins.append(w)
        return wins


class Cluster(Evaluator):
    """Groups of touching symbols (4- or 8-adjacency). Wilds join clusters; with
    ``share_wilds`` (default true) a wild may count in several clusters (#61 rule)."""

    kind = "cluster"

    def __init__(self, spec, roles):
        super().__init__(spec, roles)
        self.min_size = int(spec.get("min_size", 5))
        self.diagonal = int(spec.get("adjacency", 4)) == 8
        self.share_wilds = bool(spec.get("share_wilds", True))

    def evaluate(self, board):
        roles = self.roles
        wins = []
        used_wilds: set[Pos] = set()
        for sym, table in self.paytable.items():
            if sym in roles.wilds:
                continue
            seen: set[Pos] = set()
            for start in board.find([sym]):
                if start in seen:
                    continue
                comp, stack = [], [start]
                seen.add(start)
                while stack:
                    p = stack.pop()
                    comp.append(p)
                    for q in board.neighbors(*p, diagonal=self.diagonal):
                        if q in seen:
                            continue
                        qs = board.sym(*q)
                        if qs == sym or (qs in roles.wilds and (self.share_wilds or q not in used_wilds)):
                            seen.add(q)
                            stack.append(q)
                for p in comp:
                    if board.sym(*p) in roles.wilds:
                        seen.discard(p)
                size = sum(board.cell(r, c).count for r, c in comp)
                if size >= self.min_size:
                    pay = tier(table, size)
                    if pay:
                        wilds = [p for p in comp if board.sym(*p) in roles.wilds]
                        used_wilds.update(wilds)
                        pay *= _wild_factor([board.cell(*p) for p in comp], roles)
                        wins.append(Win("cluster", sym, size, sorted(comp), pay))
        return wins


class Anywhere(Evaluator):
    """``min_count`` or more of a symbol anywhere ("scatter pays"); tiers by count."""

    kind = "anywhere"

    def __init__(self, spec, roles):
        super().__init__(spec, roles)
        self.min_count = int(spec.get("min_count", 8))
        self.wild_counts = bool(spec.get("wild_counts", False))

    def evaluate(self, board):
        wins = []
        for sym, table in self.paytable.items():
            syms = [sym] + (list(self.roles.wilds) if self.wild_counts else [])
            pos = board.find(syms)
            if not any(board.sym(*p) == sym for p in pos):
                continue
            n = sum(board.cell(*p).count for p in pos)
            if n >= self.min_count:
                pay = tier(table, n)
                if pay:
                    wins.append(Win("anywhere", sym, n, pos, pay))
        return wins


class Adjacent(Evaluator):
    """#55: symbols must touch from reel to reel: each step to the next reel may move at most
    one row up or down. Pays the longest such chain from reel 1 per symbol."""

    kind = "adjacent"

    def evaluate(self, board):
        wins = []
        roles = self.roles
        for sym, table in self.paytable.items():
            if sym in roles.wilds:
                continue
            # best[r] = path ending at (r, c)
            best: dict[int, list[Pos]] = {r: [(r, 0)] for r in range(board.height(0)) if roles.matches(board.sym(r, 0), sym)}
            longest = max(best.values(), key=len, default=[])
            for c in range(1, board.n_cols):
                if not best or not board.active[c]:
                    break
                nxt = {}
                for r in range(board.height(c)):
                    if not roles.matches(board.sym(r, c), sym):
                        continue
                    prev = [best[pr] for pr in (r - 1, r, r + 1) if pr in best]
                    if prev:
                        nxt[r] = max(prev, key=len) + [(r, c)]
                best = nxt
                if best:
                    longest = max(best.values(), key=len)
            if longest and any(board.sym(*p) == sym for p in longest):
                pay = table.get(len(longest), 0)
                if pay:
                    pay *= _wild_factor([board.cell(*p) for p in longest], roles)
                    wins.append(Win("adjacent", sym, len(longest), longest, pay))
        return wins


class Scatter(Evaluator):
    """Scatter symbol pays by count anywhere (credits, highest tier <= count). Scatters are not
    removed in cascades; evaluated once on the final board."""

    kind = "scatter"

    def __init__(self, spec, roles):
        super().__init__(spec, roles)
        self.symbol = str(spec["symbol"])
        self.pays = {int(k): int(v) for k, v in spec.get("pays", {}).items()}

    def paying_symbols(self):
        return {self.symbol}

    def evaluate(self, board):
        pos = board.find([self.symbol])
        n = sum(board.cell(*p).count for p in pos)
        pay = tier(self.pays, n)
        return [Win("scatter", self.symbol, n, pos, pay, {"scatter": True}, removable=False)] if pay else []


EVALUATORS = {"lines": Lines, "ways": Ways, "cluster": Cluster, "anywhere": Anywhere,
              "adjacent": Adjacent, "scatter": Scatter}


def build_evaluator(spec: dict[str, Any], roles: Roles) -> Evaluator:
    t = spec.get("type")
    if t not in EVALUATORS:
        raise EngineError(f"unknown pay type {t!r}; use one of {sorted(EVALUATORS)}")
    return EVALUATORS[t](spec, roles)
