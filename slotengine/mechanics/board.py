"""Board modifiers: run after the fill, before evaluation (catalogue §14.3, §14.5).

Each one is decided by the engine (an RNG draw recorded in the round), emits its own
event with the new board, and the board is then evaluated as usual.

Common options: ``chance: [num, den]`` (fires on that share of spins; default always),
``columns: [..]`` (eligible reels), ``replace: [..]`` (symbols that may be overwritten;
default every symbol except special roles).
"""

from __future__ import annotations

from ..core import Cell, EngineError, Table
from ..pays import tier
from ..runtime import Plugin, Spin, mechanic


class BoardMod(Plugin):
    def eligible(self, S: Spin, extra_block: set[str] = frozenset()) -> list[tuple[int, int]]:
        cols = set(self.spec.get("columns", range(S.board.n_cols)))
        allowed = set(self.spec["replace"]) if "replace" in self.spec else None
        special = self.game.roles.wilds | self.game.roles.scatters | set(extra_block)
        out = []
        for r, c in S.board.positions():
            if c not in cols:
                continue
            s = S.board.sym(r, c)
            if S.board.cell(r, c).sticky:
                continue
            if (allowed is not None and s in allowed) or (allowed is None and s not in special):
                out.append((r, c))
        return out

    def wild(self) -> str:
        sym = self.spec.get("symbol")
        if sym:
            return sym
        if not self.game.roles.wilds:
            raise EngineError(f"{self.uid}: no wild symbol defined (symbols: role wild)")
        return sorted(self.game.roles.wilds)[0]

    def set(self, S: Spin, pos, sym: str, keep_value: bool = False) -> None:
        r, c = pos
        old = S.board.cell(r, c)
        cell = S.new_cell(sym)
        if keep_value and old.value is not None:
            cell.value = old.value
        S.board.cols[c][r] = cell

    @staticmethod
    def pos_ev(ps):
        return [{"reel": c, "row": r} for r, c in ps]


@mechanic("random_wild", (48,), "Random Wild")
class RandomWild(BoardMod):
    """Adds ``count`` wilds (table) to random eligible cells."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.count = self.t("count", spec.get("count", 1), int)

    def post_fill(self, S):
        if not self.fires(S.R):
            return
        n = S.R.draws.pick(self.count)
        cells = S.R.draws.sample(self.eligible(S), n)
        for p in cells:
            self.set(S, p, self.wild())
        if cells:
            S.changed("addWilds", positions=self.pos_ev(cells))


@mechanic("mega_wild", (49,), "Mega Wild")
class MegaWild(BoardMod):
    """One wild block ``size`` x ``size`` (table) at a random anchor where it fits."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.size = self.t("size", spec.get("size", 2), int)

    def post_fill(self, S):
        if not self.fires(S.R):
            return
        k = S.R.draws.pick(self.size)
        b = S.board
        anchors = [(r, c) for r, c in b.positions()
                   if all(b.inside(r + dr, c + dc) for dr in range(k) for dc in range(k))]
        if not anchors:
            return
        r0, c0 = anchors[S.R.draws.below(len(anchors))]
        block = [(r0 + dr, c0 + dc) for dr in range(k) for dc in range(k)]
        for p in block:
            self.set(S, p, self.wild())
            b.cell(*p).tag = f"mega:{k}"
        S.changed("megaWild", topLeft={"reel": c0, "row": r0}, size=k)


@mechanic("multi_wild", (50,), "Multi-Wild (spreading wild)")
class MultiWild(BoardMod):
    """Each wild on the board spreads: ``mode`` spread (neighbours, each with ``spread_chance``),
    row or column (turns its whole row / column wild)."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.mode = spec.get("mode", "spread")
        self.spread = g.table(f"{uid}.spread", Table.chance(f"{uid}.spread", spec.get("spread_chance", [1, 2])))

    def post_fill(self, S):
        b = S.board
        sources = b.find(self.game.roles.wilds)
        if not sources or not self.fires(S.R):
            return
        targets = []
        allowed = set(self.eligible(S))
        for r, c in sources:
            if self.mode == "row":
                cand = [(r, cc) for cc in range(b.n_cols) if b.inside(r, cc)]
            elif self.mode == "column":
                cand = [(rr, c) for rr in range(b.height(c))]
            else:
                cand = [q for q in b.neighbors(r, c) if S.R.draws.chance(self.spread)]
            for q in cand:
                if q in allowed and q not in targets:
                    targets.append(q)
        for p in targets:
            self.set(S, p, self.wild())
        if targets:
            S.changed("spawnWilds", sources=self.pos_ev(sources), targets=self.pos_ev(targets))


@mechanic("expanding_wild", (13, 9), "Expanding Wild")
class ExpandingWild(BoardMod):
    """A wild that lands expands to cover its reel. Optional ``values`` table gives the expanded
    reel a wild multiplier (applied by the evaluators)."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.values = self.t("values", spec["values"], int) if "values" in spec else None

    def post_fill(self, S):
        b = S.board
        reels = sorted({c for _, c in b.find(self.game.roles.wilds)})
        done = []
        for c in reels:
            if not self.fires(S.R):
                continue
            v = S.R.draws.pick(self.values) if self.values else None
            w = self.wild()
            for r in range(b.height(c)):
                if b.sym(r, c) not in self.game.roles.scatters:
                    b.cols[c][r] = Cell(w, v)
            done.append(c)
        if done:
            S.changed("expandWild", reels=done)


@mechanic("mystery", (11,), "Mystery Symbols")
class Mystery(BoardMod):
    """All ``symbol`` cells reveal the same symbol, drawn from ``reveal`` (table)."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.symbol = spec["symbol"]
        self.reveal = self.t("reveal", spec["reveal"])

    def post_fill(self, S):
        pos = S.board.find([self.symbol])
        if not pos:
            return
        to = S.R.draws.pick(self.reveal)
        for p in pos:
            self.set(S, p, to)
        S.changed("mysteryReveal", symbol=to, positions=self.pos_ev(pos))


@mechanic("transform", (12,), "Symbol Transformation")
class Transform(BoardMod):
    """``from`` symbols transform into a symbol drawn from ``to`` (table); ``each`` draws per cell."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.src = set(spec["from"])
        self.to = self.t("to", spec["to"])
        self.each = bool(spec.get("each", False))

    def post_fill(self, S):
        pos = S.board.find(self.src)
        if not pos or not self.fires(S.R):
            return
        same = None if self.each else S.R.draws.pick(self.to)
        for p in pos:
            self.set(S, p, same or S.R.draws.pick(self.to))
        S.changed("transformSymbols", positions=self.pos_ev(pos))


class _Ladder(BoardMod):
    direction = 1
    event = ""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.path = list(spec["path"])
        self.count = self.t("count", spec.get("count", 1), int)
        self.levels = int(spec.get("levels", 1))

    def post_fill(self, S):
        if not self.fires(S.R):
            return
        movable = self.path[:-1] if self.direction > 0 else self.path[1:]
        cand = S.board.find(movable)
        cells = S.R.draws.sample(cand, S.R.draws.pick(self.count))
        changes = []
        for p in cells:
            s = S.board.sym(*p)
            i = min(max(self.path.index(s) + self.direction * self.levels, 0), len(self.path) - 1)
            self.set(S, p, self.path[i])
            changes.append({"reel": p[1], "row": p[0], "from": s, "to": self.path[i]})
        if changes:
            S.changed(self.event, changes=changes)


@mechanic("upgrade", (39,), "Symbol Upgrade")
class Upgrade(_Ladder):
    """``count`` cells (table) on the ``path`` (low -> high) move up ``levels``."""
    direction, event = 1, "upgradeSymbols"


@mechanic("downgrade", (40,), "Symbol Downgrade")
class Downgrade(_Ladder):
    """``count`` cells on the ``path`` move down ``levels`` (pair it with something positive)."""
    direction, event = -1, "downgradeSymbols"


@mechanic("merge", (41,), "Symbol Merge")
class Merge(BoardMod):
    """2x2 squares of the same symbol (in ``symbols``) merge into ``into[symbol]``."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.into = dict(spec["into"])

    def post_fill(self, S):
        b = S.board
        used = set()
        merges = []
        for r, c in sorted(b.positions(), key=lambda p: (p[1], p[0])):
            s = b.sym(r, c)
            if s not in self.into:
                continue
            sq = [(r, c), (r + 1, c), (r, c + 1), (r + 1, c + 1)]
            if all(b.inside(*p) and b.sym(*p) == s and p not in used for p in sq):
                used.update(sq)
                for p in sq:
                    self.set(S, p, self.into[s])
                    b.cell(*p).tag = "merged"
                merges.append({"from": s, "to": self.into[s], "topLeft": {"reel": c, "row": r}})
        if merges:
            S.changed("mergeSymbols", merges=merges)


@mechanic("split", (42, 27), "Split Symbols")
class Split(BoardMod):
    """Cells of ``symbols`` become double (or more: ``counts`` table) with ``cell_chance``;
    a split symbol counts as several in ways, clusters and pay-anywhere."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.symbols = set(spec["symbols"])
        self.cell_chance = g.table(f"{uid}.cell", Table.chance(f"{uid}.cell", spec.get("cell_chance", [1, 5])))
        self.counts = self.t("counts", spec.get("counts", 2), int)

    def post_fill(self, S):
        hit = []
        for p in S.board.find(self.symbols):
            if S.R.draws.chance(self.cell_chance):
                S.board.cell(*p).count = S.R.draws.pick(self.counts)
                hit.append(p)
        if hit:
            S.changed("splitSymbols", positions=self.pos_ev(hit))


@mechanic("clone", (43,), "Symbol Multiplication")
class Clone(BoardMod):
    """A ``source`` symbol copies itself to ``count`` cells: ``mode`` adjacent or random."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.sources = set(spec["source"] if isinstance(spec["source"], list) else [spec["source"]])
        self.count = self.t("count", spec.get("count", 2), int)
        self.mode = spec.get("mode", "adjacent")

    def post_fill(self, S):
        src = S.board.find(self.sources)
        if not src or not self.fires(S.R):
            return
        s0 = src[S.R.draws.below(len(src))]
        allowed = set(self.eligible(S))
        cand = [q for q in S.board.neighbors(*s0, diagonal=True)] if self.mode == "adjacent" else list(allowed)
        cand = [q for q in cand if q in allowed]
        targets = S.R.draws.sample(cand, S.R.draws.pick(self.count))
        for p in targets:
            self.set(S, p, S.board.sym(*s0))
        if targets:
            S.changed("cloneSymbol", source={"reel": s0[1], "row": s0[0]}, targets=self.pos_ev(targets))


@mechanic("migrate", (44, 16), "Symbol Migration / Shifting")
class Migrate(BoardMod):
    """``symbols`` move: ``mode`` random (swap with random cells) or gather (all move onto
    one drawn column, top down)."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.symbols = set(spec["symbols"])
        self.mode = spec.get("mode", "random")

    def post_fill(self, S):
        b = S.board
        movers = b.find(self.symbols)
        if not movers or not self.fires(S.R):
            return
        moves = []
        if self.mode == "gather":
            c = S.R.draws.below(b.n_cols)
            targets = [(r, c) for r in range(b.height(c))][:len(movers)]
        else:
            targets = S.R.draws.sample(list(b.positions()), len(movers))
        for src, dst in zip(movers, targets):
            if src == dst:
                continue
            a, d = b.cell(*src), b.cell(*dst)
            b.cols[src[1]][src[0]], b.cols[dst[1]][dst[0]] = d, a
            moves.append({"from": {"reel": src[1], "row": src[0]}, "to": {"reel": dst[1], "row": dst[0]}})
        if moves:
            S.changed("migrateSymbols", moves=moves)


@mechanic("remove", (46,), "Symbol Removal")
class Remove(BoardMod):
    """``symbols`` are removed and replaced by draws from ``replace_with`` (table)."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.symbols = set(spec["symbols"])
        self.with_ = self.t("with", spec["replace_with"])

    def post_fill(self, S):
        pos = S.board.find(self.symbols)
        if not pos or not self.fires(S.R):
            return
        for p in pos:
            self.set(S, p, S.R.draws.pick(self.with_))
        S.changed("removeSymbols", symbols=sorted(self.symbols), positions=self.pos_ev(pos))


@mechanic("substitute", (47,), "Symbol Substitution")
class Substitute(BoardMod):
    """Fixed substitution table ``map`` (from -> to) applied to the board."""

    def post_fill(self, S):
        m = self.spec["map"]
        pos = S.board.find(m)
        if not pos or not self.fires(S.R):
            return
        for p in pos:
            self.set(S, p, m[S.board.sym(*p)])
        S.changed("substituteSymbols", map=m, positions=self.pos_ev(pos))


@mechanic("reel_swap", (32,), "Reel Swap")
class ReelSwap(BoardMod):
    """Two reels exchange places: ``mode`` random, or wild_reel (the reel with most wilds swaps
    with a random other reel)."""

    def post_fill(self, S):
        b = S.board
        if b.n_cols < 2 or not self.fires(S.R):
            return
        if self.spec.get("mode") == "wild_reel":
            counts = [sum(1 for x in col if x.sym in self.game.roles.wilds) for col in b.cols]
            a = max(range(b.n_cols), key=lambda i: counts[i])
            if counts[a] == 0:
                return
            others = [i for i in range(b.n_cols) if i != a]
            c = others[S.R.draws.below(len(others))]
        else:
            a, c = S.R.draws.sample(list(range(b.n_cols)), 2)
        b.cols[a], b.cols[c] = b.cols[c], b.cols[a]
        S.changed("swapReels", reels=[a, c])


@mechanic("reel_reorder", (33,), "Reel Reorder")
class ReelReorder(BoardMod):
    """Reels are shuffled into a random order (or ``mode`` sort: by count of ``symbol``, most first)."""

    def post_fill(self, S):
        b = S.board
        if not self.fires(S.R):
            return
        idx = list(range(b.n_cols))
        if self.spec.get("mode") == "sort":
            sym = self.spec["symbol"]
            order = sorted(idx, key=lambda i: -sum(1 for x in b.cols[i] if x.sym == sym))
        else:
            order = S.R.draws.shuffle(idx)
        b.cols = [b.cols[i] for i in order]
        b.active = [b.active[i] for i in order]
        S.changed("reorderReels", order=order)


@mechanic("nudge", (19,), "Nudge")
class Nudge(BoardMod):
    """Reels fill only: when a ``symbols`` symbol sits just above or below the window, the reel
    nudges one step to bring it in, with ``chance`` per reel. Decided by the math, never by a
    near-miss rule (check market rules on near misses)."""

    def post_fill(self, S):
        fill = S.phase.fill
        if not hasattr(fill, "strips") or not S.stops:
            raise EngineError(f"{self.uid}: nudge needs a reels fill")
        targets = set(self.spec["symbols"])
        b = S.board
        nudged = []
        for c, strip in enumerate(fill.strips):
            if c in fill.zones:
                continue
            s, h, n = S.fill_state["tops"][c], b.height(c), len(strip)
            above, below = strip[(s - 1) % n], strip[(s + h) % n]
            step = -1 if above in targets else (1 if below in targets else 0)
            if not step or not self.fires(S.R):
                continue
            s = (s + step) % n
            S.fill_state["tops"][c] = s
            b.cols[c] = [S.new_cell(strip[(s + r) % n]) for r in range(h)]
            nudged.append({"reel": c, "direction": "down" if step < 0 else "up"})
        if nudged:
            S.changed("nudgeReels", reels=nudged)


@mechanic("bonus_reel", (38,), "Bonus Reel")
class BonusReel(BoardMod):
    """An extra reel drawn each spin from ``outcomes`` (table): ``x<k>`` multiplies the spin's
    wins, ``wild:<reel>`` turns that reel wild, ``none`` does nothing."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.outcomes = self.t("outcomes", spec["outcomes"])

    def post_fill(self, S):
        if not self.fires(S.R):
            return
        o = S.R.draws.pick(self.outcomes)
        if o.startswith("x"):
            S.spin_factors.append(("bonus_reel", int(o[1:])))
        elif o.startswith("wild:"):
            c = int(o.split(":")[1])
            for r in range(S.board.height(c)):
                self.set(S, (r, c), self.wild())
        S.changed("bonusReel", result=o)


@mechanic("win_combination_multiplier", (63,), "Win Combination Multiplication")
class WinCombination(Plugin):
    """The spin's cascade win is multiplied by ``table`` tier of the number of winning
    combinations in the spin (e.g. {"2": 2, "4": 3}); ``max`` caps the factor."""

    def spin_end(self, S):
        n = sum(len(st.wins) for st in S.steps)
        f = tier({int(k): int(v) for k, v in self.spec["table"].items()}, n)
        if f > 1:
            f = min(f, int(self.spec.get("max", f)))
            S.spin_factors.append(("combinations", f))


@mechanic("random_modifier", (29,), "Reel Modifier (random modifier feature)")
class RandomModifier(Plugin):
    """Umbrella: with ``chance`` one modifier is drawn from ``pick`` (table of names) and applied.
    ``modifiers`` holds each named modifier's config (any board modifier)."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        from ..runtime import PLUGINS

        self.pick = self.t("pick", spec["pick"])
        self.children = {}
        for name, m in spec["modifiers"].items():
            cls = PLUGINS[m["type"]]
            self.children[name] = cls(g, m, f"{uid}.{name}")

    def post_fill(self, S):
        if not self.fires(S.R):
            return
        name = S.R.draws.pick(self.pick)
        S.R.emit("reelModifier", modifier=name)
        self.children[name].post_fill(S)
