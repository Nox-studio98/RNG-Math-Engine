"""Modifiers that keep state across spins.

``scope`` decides how long the state lives:
* ``feature`` (default here): one feature run (free spins, respins)    - Stake: inside the round
* ``round``: the whole round
* ``player``: between paid rounds (per player and bet level, stored by the platform)
  - live providers only; Stake Engine forbids state across paid spins.
"""

from __future__ import annotations

from ..core import Cell, Table
from ..pays import tier
from ..runtime import Plugin, mechanic


def _pos(ps):
    return [{"reel": c, "row": r} for r, c in ps]


class StateMod(Plugin):
    scope = "feature"


@mechanic("sticky", (14, 9), "Sticky Symbols / Sticky Wild", stake="in_round")
class Sticky(StateMod):
    """``symbols`` that land stay in place for the rest of the feature (``life`` spins, default
    forever). Typical: sticky wilds in free spins."""

    def post_fill(self, S):
        st = self.state(S.R, S)
        cells = st.get("cells", {})
        b = S.board
        for key, (sym, value, life) in list(cells.items()):
            r, c = map(int, key.split(","))
            if b.inside(r, c):
                b.cols[c][r] = Cell(sym, value, sticky=True)
        if cells:
            S.changed("stickySymbols", positions=[{"reel": int(k.split(",")[1]), "row": int(k.split(",")[0])} for k in cells])

    def spin_end(self, S):
        st = self.state(S.R, S)
        cells = st.setdefault("cells", {})
        life = int(self.spec.get("life", 10**9))
        for key in list(cells):
            sym, v, left = cells[key]
            if left - 1 <= 0:
                del cells[key]
            else:
                cells[key] = (sym, v, left - 1)
        for r, c in S.board.find(self.spec["symbols"]):
            key = f"{r},{c}"
            if key not in cells:
                x = S.board.cell(r, c)
                cells[key] = (x.sym, x.value, life)


@mechanic("walking", (15, 16), "Walking / Shifting Wild", stake="in_round")
class Walking(StateMod):
    """``symbols`` move one step in ``direction`` (left, right, up, down) each spin of the feature
    and leave the board at the edge."""

    def post_fill(self, S):
        st = self.state(S.R, S)
        b = S.board
        dr, dc = {"left": (0, -1), "right": (0, 1), "up": (-1, 0), "down": (1, 0)}[self.spec.get("direction", "left")]
        moved = []
        for r, c, sym, v in st.get("cells", []):
            r2, c2 = r + dr, c + dc
            if b.inside(r2, c2):
                b.cols[c2][r2] = Cell(sym, v, sticky=True)
                moved.append((r2, c2))
        if moved:
            S.changed("walkSymbols", positions=_pos(moved))

    def spin_end(self, S):
        st = self.state(S.R, S)
        st["cells"] = [(r, c, S.board.sym(r, c), S.board.cell(r, c).value) for r, c in S.board.find(self.spec["symbols"])]

    def active(self, R) -> bool:
        return bool(self.state(R).get("cells"))


@mechanic("reel_lock", (30, 34), "Reel Lock / Sticky Reels", stake="in_round")
class ReelLock(StateMod):
    """A reel that shows ``min`` or more of ``symbols`` (default: the whole reel) locks for
    ``life`` spins of the feature; locked reels keep their symbols."""

    def post_fill(self, S):
        st = self.state(S.R, S)
        locked = st.get("locked", {})
        for c, (col, life) in locked.items():
            S.board.cols[int(c)] = [Cell(s, v, sticky=True) for s, v in col]
        if locked:
            S.changed("lockReels", reels=sorted(int(c) for c in locked))

    def spin_end(self, S):
        st = self.state(S.R, S)
        locked = st.setdefault("locked", {})
        for c in list(locked):
            col, life = locked[c]
            if life - 1 <= 0:
                del locked[c]
            else:
                locked[c] = (col, life - 1)
        syms = set(self.spec["symbols"])
        for c in range(S.board.n_cols):
            n = sum(1 for x in S.board.cols[c] if x.sym in syms)
            need = int(self.spec.get("min", S.board.height(c)))
            if n >= need and str(c) not in locked:
                locked[str(c)] = ([(x.sym, x.value) for x in S.board.cols[c]], int(self.spec.get("life", 3)))


@mechanic("reel_expansion", (35, 18), "Reel Expansion / Expanding Reels", stake="in_round")
class ReelExpansion(StateMod):
    """Each ``symbol`` landing on a reel adds ``step`` rows to that reel (up to ``max_rows``)
    for the rest of the feature. More rows = more ways / cluster room."""

    def pre_spin(self, S):
        st = self.state(S.R, S)
        if "heights" in st:
            S.heights = list(st["heights"])

    def spin_end(self, S):
        st = self.state(S.R, S)
        h = st.get("heights") or [S.board.height(c) for c in range(S.board.n_cols)]
        grew = []
        for r, c in S.board.find([self.spec["symbol"]]):
            if h[c] < int(self.spec.get("max_rows", 8)):
                h[c] = min(h[c] + int(self.spec.get("step", 1)), int(self.spec.get("max_rows", 8)))
                grew.append(c)
        st["heights"] = h
        if grew:
            S.R.emit("expandReel", reels=grew, heights=h)


@mechanic("hidden_reels", (36,), "Hidden Reels", stake="in_round")
class HiddenReels(StateMod):
    """Reels marked hidden in ``board.hidden`` open one by one when ``symbol`` count on a spin
    reaches ``unlock_at``; they stay open for the feature."""

    def pre_spin(self, S):
        st = self.state(S.R, S)
        hidden = S.phase.hidden
        opened = set(st.get("open", []))
        S.active = [(not h) or (c in opened) for c, h in enumerate(hidden)]

    def spin_end(self, S):
        st = self.state(S.R, S)
        opened = st.setdefault("open", [])
        if S.board.count([self.spec["symbol"]]) >= int(self.spec.get("unlock_at", 1)):
            for c, h in enumerate(S.phase.hidden):
                if h and c not in opened:
                    opened.append(c)
                    S.R.emit("unlockReel", reel=c)
                    break


@mechanic("evolve", (45,), "Symbol Evolution", stake="in_round")
class Evolve(Plugin):
    """Cells on the ``path`` advance one stage after each cascade step (``on`` cascade) with
    ``stage_chance``; stages reset at the end of the spin."""

    scope = "spin"

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.path = list(spec["path"])
        self.step = g.table(f"{uid}.step", Table.chance(f"{uid}.step", spec.get("stage_chance", [1, 2])))

    def on_cascade(self, S):
        changes = []
        for r, c in S.board.find(self.path[:-1]):
            if S.R.draws.chance(self.step):
                s = S.board.sym(r, c)
                S.board.cols[c][r] = S.new_cell(self.path[self.path.index(s) + 1])
                changes.append({"reel": c, "row": r, "to": S.board.sym(r, c)})
        if changes:
            S.changed("evolveSymbols", changes=changes)


@mechanic("win_streak", (65,), "Win Streak", stake="in_round")
class WinStreak(StateMod):
    """Consecutive winning spins of the feature raise a multiplier: ``ladder`` (e.g. [1, 2, 3, 5]);
    a spin without a win resets it."""

    def post_fill(self, S):
        st = self.state(S.R, S)
        ladder = self.spec.get("ladder", [1, 2, 3, 5])
        f = int(ladder[min(st.get("streak", 0), len(ladder) - 1)])
        if f > 1:
            S.spin_factors.append(("streak", f))

    def spin_end(self, S):
        st = self.state(S.R, S)
        st["streak"] = st.get("streak", 0) + 1 if S.steps else 0
        S.R.emit("updateStreak", count=st["streak"])


@mechanic("global_multiplier", (21,), "Progressive Multiplier", stake="in_round")
class GlobalMultiplier(StateMod):
    """A multiplier that climbs ``step`` on every winning cascade step (``on`` win) or every spin
    (``on`` spin) during the feature, up to ``max``; applied to each spin's cascade win."""

    def post_fill(self, S):
        st = self.state(S.R, S)
        m = st.get("m", int(self.spec.get("start", 1)))
        st["m"] = m
        if m > 1:
            S.spin_factors.append(("global", m))

    def spin_end(self, S):
        st = self.state(S.R, S)
        inc = len(S.steps) if self.spec.get("on", "win") == "win" else 1
        if inc:
            st["m"] = min(st.get("m", 1) + inc * int(self.spec.get("step", 1)), int(self.spec.get("max", 10**6)))
            S.R.emit("updateGlobalMult", globalMult=st["m"], scope="feature")


@mechanic("collect", (20, 81, 26, 28), "Symbol Collection / Feature Meter / Persistent Progression")
class Collect(Plugin):
    """Counts ``symbols`` that land. At each threshold in ``levels``
    (``[{"at": 10, "reward": {...}}]``) a reward is given:
    ``credits`` (x bet credits), ``multiplier`` (on the spin), ``trigger`` (feature name).
    ``reset`` after the last level. ``scope``: feature (meter in a bonus), round, or player
    (persistent progression across paid spins: live providers only)."""

    scope = "feature"

    @property
    def stake_status(self):
        return "player_state" if (self.scope or "feature") == "player" else "in_round"

    def spin_end(self, S):
        R = S.R
        st = self.state(R, S)
        n = S.board.count(self.spec["symbols"])
        if not n:
            return
        st["count"] = st.get("count", 0) + n
        levels = sorted(self.spec["levels"], key=lambda x: x["at"])
        done = st.setdefault("done", [])
        R.emit("collectionUpdate", count=st["count"], target=levels[-1]["at"], scope=self.scope)
        for lv in levels:
            if st["count"] >= lv["at"] and lv["at"] not in done:
                done.append(lv["at"])
                self.reward(S, lv["reward"])
        if self.spec.get("reset", True) and st["count"] >= levels[-1]["at"]:
            st["count"], st["done"] = 0, []

    def reward(self, S, rw):
        R = S.R
        R.emit("collectionReward", reward=rw)
        if "multiplier" in rw:
            S.spin_factors.append(("collection", int(rw["multiplier"])))
        if "credits" in rw:
            R.add(int(rw["credits"]), "collection")
        if "trigger" in rw:
            S.local.setdefault("_triggers", []).append(rw["trigger"])
        if "spins" in rw and S.feature is not None:
            S.feature_extra = getattr(S, "feature_extra", 0) + int(rw["spins"])
