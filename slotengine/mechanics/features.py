"""Round-level features (catalogue §14.2, §14.4, §14.7) and end-of-round plugins.

A feature is triggered by a spin (``trigger``), by a bet mode (bonus buy, #71), by a
reward of another mechanic (collection, wheel, stages), and runs inside the same round.
"""

from __future__ import annotations

from ..core import Cell, EngineError, Table
from ..pays import tier
from ..runtime import Plugin, Spin, mechanic, run_triggers


# ----------------------------------------------------------------- base
class Feature(Plugin):
    kind = "feature"

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.name = spec.get("name", self.key)
        self.nested_only = bool(spec.get("nested_only", False))
        t = spec.get("trigger") or {}
        self.t_symbol = t.get("symbol")
        self.t_awards = {int(k): int(v) for k, v in t.get("awards", {}).items()} or None
        self.t_min = int(t["min"]) if "min" in t else None
        self.t_chance = g.table(f"{uid}.trigger", Table.chance(f"{uid}.trigger", t["chance"])) if "chance" in t else None
        self.t_award = int(t.get("award", 1))
        self.buy_table = None

    def check(self, R, S: Spin):
        if self.t_symbol:
            n = S.board.count([self.t_symbol])
            if self.t_awards:
                a = tier(self.t_awards, n)
                return a or None
            if self.t_min is not None:
                return n if n >= self.t_min else None
        if self.t_chance is not None and R.draws.chance(self.t_chance):
            return self.t_award
        return None

    def default_award(self) -> int:
        if self.t_awards:
            return self.t_awards[min(self.t_awards)]
        if self.t_min is not None:
            return self.t_min
        return self.t_award

    def award_for_buy(self, R, mode_spec):
        if "award" in mode_spec:
            if self.buy_table is None:
                self.buy_table = self.game.table(f"{self.uid}.buy", Table.parse(f"{self.uid}.buy", mode_spec["award"], int))
            return R.draws.pick(self.buy_table)
        return self.default_award()

    def enter(self, R):
        R.features_played.append(self.name)
        saved = R.feature_state
        R.feature_state = {}
        return saved

    @staticmethod
    def prize(R, text: str, base_credits: int) -> tuple[str, int]:
        """Parse 'credits:N' / 'multiplier:K' / 'feature:name' / 'jackpot:TIER' / 'collect'."""
        kind, _, arg = text.partition(":")
        return kind, (int(arg) if arg.lstrip("-").isdigit() else arg)


# ------------------------------------------------------------ free spins
@mechanic("free_spins", (7, 75, 76, 77, 70, 23, 69, 80, 72, 73, 74), "Free Spins (+ retrigger, extension, "
          "multiplication, respins, upgrades, countdown, choice, branching)", kind="feature")
class FreeSpins(Feature):
    """``trigger: {symbol, awards: {count: spins}}``; ``phase``: overrides for the free game
    (fill, pays, cascade, modifiers, symbol_values); ``variants``: named alternative phases.

    Options: ``retrigger`` (#75) with ``max_spins``; ``multiplier`` (#77, on every win) and
    ``end_multiplier`` (#77, table drawn at the end); ``extension`` {symbol, spins} (#76);
    ``respin_on_no_win`` (#70, max count); ``upgrades`` {symbol, levels:[{at, spins,
    multiplier, variant}]} (#23/#69); ``countdown`` {symbol, goal, within, reward} (#80);
    ``carry_ladder`` (#21: the cascade ladder carries over between free spins);
    ``choices`` [{label, spins, multiplier, variant}] (#72: player decision on live
    providers, separate bet modes on Stake); ``branches`` {count: {spins, multiplier, variant}}
    (#73: the trigger count picks the path)."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.phase_ = g.phase(f"fs.{self.name}", spec.get("phase"))
        self.variants = {k: g.phase(f"fs.{self.name}.{k}", v) for k, v in spec.get("variants", {}).items()}
        self.end_mult = self.t("end_mult", spec["end_multiplier"], int) if "end_multiplier" in spec else None

    @property
    def stake_status(self):
        return "decision" if self.spec.get("choices") else "ok"

    def run(self, R, award, S):
        sp = self.spec
        saved = self.enter(R)
        spins = int(award)
        mult = int(sp.get("multiplier", 1))
        phase = self.phase_
        if sp.get("branches") and S is not None and self.t_symbol:   # #73
            n = S.board.count([self.t_symbol])
            keys = [int(k) for k in sp["branches"] if int(k) <= n]
            if keys:
                br = sp["branches"][str(max(keys))]
                spins, mult = int(br.get("spins", spins)), int(br.get("multiplier", mult))
                phase = self.variants.get(br.get("variant"), phase)
                R.emit("bonusBranch", path=str(max(keys)), spins=spins, multiplier=mult)
        if sp.get("choices"):   # #72
            labels = [c["label"] for c in sp["choices"]]
            pick = R.decide(f"{self.name}.choice", labels, prompt="Choose your bonus")
            ch = sp["choices"][labels.index(pick)]
            spins, mult = int(ch.get("spins", spins)), int(ch.get("multiplier", mult))
            phase = self.variants.get(ch.get("variant"), phase)
        cap = int(sp.get("max_spins", 10**6))
        total = min(spins, cap)
        R.emit("freeSpinTrigger", feature=self.name, totalFs=total,
               positions=[{"reel": c, "row": r} for r, c in S.board.find([self.t_symbol])] if (S and self.t_symbol) else [])
        played = feat_win = mult_index = collected = level = cd = no_win_used = 0
        cd_done = False
        before = R.total
        try:
            while played < total:
                played += 1
                R.emit("updateFreeSpin", feature=self.name, amount=played, total=total)
                S2 = R.spin(phase, "freegame", self, mult_index if sp.get("carry_ladder") else 0, mult)
                if sp.get("carry_ladder"):
                    mult_index = S2.mult_index
                if not S2.total and no_win_used < int(sp.get("respin_on_no_win", 0)):   # #70
                    no_win_used += 1
                    played -= 1
                    R.emit("bonusRespin", feature=self.name)
                add = 0
                if sp.get("retrigger"):                                                    # #75
                    a = self.check(R, S2) if self.t_symbol else None
                    if a:
                        add += a
                        R.emit("freeSpinRetrigger", feature=self.name, added=a)
                ext = sp.get("extension")
                if ext:                                                                    # #76
                    n = S2.board.count([ext["symbol"]])
                    if n:
                        add += n * int(ext.get("spins", 1))
                        R.emit("bonusExtend", feature=self.name, added=n * int(ext.get("spins", 1)))
                up = sp.get("upgrades")
                if up:                                                                     # #23 / #69
                    collected += S2.board.count([up["symbol"]])
                    levels = up["levels"]
                    while level < len(levels) and collected >= levels[level]["at"]:
                        lv = levels[level]
                        level += 1
                        add += int(lv.get("spins", 0))
                        mult = int(lv.get("multiplier", mult))
                        phase = self.variants.get(lv.get("variant"), phase)
                        R.emit("bonusUpgrade", feature=self.name, level=level, multiplier=mult, spins=lv.get("spins", 0))
                cdn = sp.get("countdown")
                if cdn and not cd_done and played <= int(cdn["within"]):                   # #80
                    cd += S2.board.count([cdn["symbol"]])
                    R.emit("updateCountdown", feature=self.name, progress=cd, goal=cdn["goal"],
                           left=int(cdn["within"]) - played)
                    if cd >= int(cdn["goal"]):
                        cd_done = True
                        rw = cdn.get("reward", {})
                        add += int(rw.get("spins", 0))
                        if "multiplier" in rw:
                            mult = int(rw["multiplier"])
                        if "credits" in rw:
                            R.add(int(rw["credits"]), "countdown")
                        R.emit("countdownReward", feature=self.name, reward=rw)
                add += getattr(S2, "feature_extra", 0)
                if add:
                    total = min(total + add, cap)
                run_triggers(R, S2, exclude=self)                                          # #74 fusion
            if self.end_mult is not None:                                                  # #77
                m = R.draws.pick(self.end_mult)
                feat_win = R.total - before
                R.emit("bonusMultiplier", feature=self.name, multiplier=m, before=feat_win, amount=feat_win * m)
                if m > 1:
                    R.add(feat_win * (m - 1), "end_multiplier")
        finally:
            R.emit("freeSpinEnd", feature=self.name, amount=R.total - before, spins=played)
            R.feature_state = saved


# ------------------------------------------------------------ hold & win
@mechanic("hold_and_win", (6, 10, 78, 39, 35), "Hold & Win (coins, collector, upgrader, fixed / pooled "
          "jackpot tiers, extra rows)", kind="feature")
class HoldAndWin(Feature):
    """``trigger: {symbol: C, min: 6}``. The coins stay; ``respins`` (default 3) reset whenever a
    new coin lands; every empty cell lands something with ``land`` chance; what lands is drawn
    from ``kinds`` (coin, collector, upgrader, jackpot:<TIER>); coin values from ``values``
    (credits). Collector adds the sum of all coins to itself; upgrader adds ``upgrade`` to
    every coin. ``jackpots``: {TIER: credits} fixed, or {TIER: {"pool": seed}} pooled
    (live providers only). ``full_board``: {"multiplier": k} or {"credits": n}.
    ``extra_rows``: {"every": n, "max_rows": r} opens a row each n coins (#35)."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.symbol = spec["trigger"]["symbol"]
        self.land = g.table(f"{uid}.land", Table.chance(f"{uid}.land", spec.get("land", [1, 15])))
        self.kinds = self.t("kinds", spec.get("kinds", {"coin": 1}))
        self.values = self.t("values", spec["values"], int)
        self.upgrade = self.t("upgrade", spec.get("upgrade", 1), int)
        self.jackpots = spec.get("jackpots", {})

    @property
    def stake_status(self):
        return "forbidden" if any(isinstance(v, dict) for v in self.jackpots.values()) else "ok"

    def jackpot_amount(self, R, tier_name: str) -> tuple[int, bool]:
        j = self.jackpots.get(tier_name)
        if j is None:
            raise EngineError(f"{self.uid}: unknown jackpot tier {tier_name}")
        if isinstance(j, dict):
            return int(R.pool.get(tier_name, j.get("pool", 0))), True
        return int(j), False

    def run(self, R, award, S):
        saved = self.enter(R)
        sp = self.spec
        cols = S.board.n_cols if S else self.game.n_cols
        rows = S.board.max_rows if S else self.game.rows
        grid: dict[tuple[int, int], dict] = {}
        if S is not None:
            for r, c in S.board.find([self.symbol]):
                grid[(r, c)] = {"kind": "coin", "value": S.board.cell(r, c).value or R.draws.pick(self.values)}
        else:   # bought: place `award` coins
            for p in R.draws.sample([(r, c) for c in range(cols) for r in range(rows)], int(award)):
                grid[p] = {"kind": "coin", "value": R.draws.pick(self.values)}
        respins = int(sp.get("respins", 3))
        left = respins
        er = sp.get("extra_rows")
        R.emit("holdTrigger", coins=[{"reel": c, "row": r, "value": v["value"]} for (r, c), v in grid.items()], respins=left)
        before = R.total
        try:
            while left > 0 and len(grid) < cols * rows:
                left -= 1
                new = []
                for c in range(cols):
                    for r in range(rows):
                        if (r, c) in grid or not R.draws.chance(self.land):
                            continue
                        kind = R.draws.pick(self.kinds)
                        cell = {"kind": kind, "value": 0}
                        if kind == "coin":
                            cell["value"] = R.draws.pick(self.values)
                        elif kind.startswith("jackpot:"):
                            amt, pooled = self.jackpot_amount(R, kind.split(":", 1)[1])
                            cell["value"] = amt
                            R.jackpots.append({"tier": kind.split(":", 1)[1], "amount": amt, "pool": pooled})
                        grid[(r, c)] = cell
                        new.append((r, c, cell))
                for r, c, cell in new:
                    if cell["kind"] == "collector":
                        cell["value"] = sum(v["value"] for p, v in grid.items() if p != (r, c))
                    elif cell["kind"] == "upgrader":
                        inc = R.draws.pick(self.upgrade)
                        for v in grid.values():
                            if v["kind"] == "coin":
                                v["value"] += inc
                if new:
                    left = respins
                    R.emit("addCoins", coins=[{"reel": c, "row": r, **cell} for r, c, cell in new])
                if er and rows < int(er.get("max_rows", rows)) and len(grid) >= int(er["every"]) * (rows - (S.board.max_rows if S else self.game.rows) + 1):
                    rows += 1
                    R.emit("expandReel", rows=rows)
                R.emit("updateRespins", left=left)
            total = sum(v["value"] for v in grid.values())
            if len(grid) == cols * rows and sp.get("full_board"):
                fb = sp["full_board"]
                total = total * int(fb.get("multiplier", 1)) + int(fb.get("credits", 0))
                R.emit("fullBoard", bonus=fb)
            R.emit("collect", amount=total, coins=len(grid))
            R.add(total, self.name)
        finally:
            R.emit("holdEnd", amount=R.total - before)
            R.feature_state = saved


# -------------------------------------------------------------- respins
class _LockOverlay(Plugin):
    kind = "internal"

    def __init__(self, cells):
        self.cells = cells
        self.uid = "lock"
        self.chance = None
        self.scope = "spin"

    def post_fill(self, S):
        for (r, c), (sym, v) in self.cells.items():
            if S.board.inside(r, c):
                S.board.cols[c][r] = Cell(sym, v, sticky=True)


@mechanic("respins", (31, 30, 70), "Reel Respins / Reel Lock (free respins inside the round)", kind="feature")
class Respins(Feature):
    """``trigger: {symbol, min}``: cells (``lock: symbols``) or whole reels (``lock: reels``)
    holding ``symbols`` lock while the rest respins ``respins`` times; ``reset`` restarts the
    count when a new lock lands. Each respin pays its own wins."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.phase_ = g.phase(f"rs.{self.name}", spec.get("phase"))
        self.symbols = set(spec.get("symbols", [spec["trigger"]["symbol"]]))

    def _locks(self, board, locks):
        for r, c in board.find(self.symbols):
            if self.spec.get("lock", "symbols") == "reels":
                for rr in range(board.height(c)):
                    x = board.cell(rr, c)
                    locks.setdefault((rr, c), (x.sym, x.value))
            else:
                x = board.cell(r, c)
                locks.setdefault((r, c), (x.sym, x.value))

    def run(self, R, award, S):
        saved = self.enter(R)
        locks: dict = {}
        if S is not None:
            self._locks(S.board, locks)
        n = int(self.spec.get("respins", 1))
        left = n
        R.emit("respinTrigger", feature=self.name, respins=left,
               locked=[{"reel": c, "row": r} for r, c in locks])
        try:
            while left > 0:
                left -= 1
                before = len(locks)
                S2 = R.spin(self.phase_, "respin", self, extra_modifiers=[_LockOverlay(dict(locks))])
                self._locks(S2.board, locks)
                if self.spec.get("reset") and len(locks) > before:
                    left = n
                R.emit("updateRespins", feature=self.name, left=left)
        finally:
            R.feature_state = saved


@mechanic("paid_respin", (31,), "Paid Reel Respin (live providers)", kind="feature", stake="decision")
class PaidRespin(Feature):
    """After a base spin without a feature, the player may buy a respin of one reel at
    ``cost`` credits (others stay). A continuation: forbidden on Stake Engine; live providers
    show the price before buying (check market rules)."""

    nested_only = False

    def check(self, R, S):
        return 1 if S.label == "basegame" and not R.features_played else None

    def run(self, R, award, S):
        cost = int(self.spec["cost"])
        opts = ["no"] + [f"reel:{c}" for c in range(S.board.n_cols)]
        choice = R.decide(f"{self.name}.offer", opts, cost=cost, prompt=f"Respin one reel for {cost} credits?")
        if choice == "no":
            return
        c = int(choice.split(":")[1])
        locks = {(r, cc): (S.board.sym(r, cc), S.board.cell(r, cc).value)
                 for r, cc in S.board.positions() if cc != c}
        R.features_played.append(self.name)
        R.spin(S.phase, "respin", self, extra_modifiers=[_LockOverlay(locks)])


# -------------------------------------------------------------- pick & win
@mechanic("pick", (8, 68, 81), "Pick & Win / Bonus Pick", kind="feature")
class Pick(Feature):
    """``tiles`` hidden prizes drawn from ``prizes`` (table of ``credits:N``, ``multiplier:K``,
    ``feature:<name>``, ``collect`` = end). ``mode`` reveal (prizes revealed in order: the
    stateless form) or choose (the player picks tiles: live providers; the prizes are fixed
    when the bonus starts, so the choice does not change the expected value)."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.prizes = self.t("prizes", spec["prizes"])

    @property
    def stake_status(self):
        return "decision" if self.spec.get("mode") == "choose" else "ok"

    def run(self, R, award, S):
        saved = self.enter(R)
        n = int(self.spec.get("tiles", 12))
        tiles = [R.draws.pick(self.prizes) for _ in range(n)]
        R.emit("pickStart", feature=self.name, tiles=n)
        credits, mult, follow = 0, 1, []
        remaining = list(range(n))
        try:
            while remaining:
                if self.spec.get("mode") == "choose":
                    idx = int(R.decide(f"{self.name}.pick", [str(i) for i in remaining], prompt="Pick a tile"))
                else:
                    idx = remaining[0]
                remaining.remove(idx)
                prize = tiles[idx]
                R.emit("pickReveal", feature=self.name, index=idx, prize=prize)
                kind, arg = self.prize(R, prize, self.game.bet_credits)
                if kind == "collect":
                    break
                if kind == "credits":
                    credits += arg
                elif kind == "multiplier":
                    mult *= arg
                elif kind == "feature":
                    follow.append(arg)
            total = credits * mult
            R.emit("pickEnd", feature=self.name, amount=total)
            R.add(total, self.name)
        finally:
            R.feature_state = saved
        for name in follow:
            f = self.game.feature(name)
            f.run(R, f.default_award(), None)


# ---------------------------------------------------------------- wheel
@mechanic("wheel", (66, 73, 78), "Bonus Wheel", kind="feature")
class Wheel(Feature):
    """One spin of a wheel with ``segments`` (table): ``credits:N``, ``multiplier:K`` (multiplies
    the round win so far), ``feature:<name>`` (branching #73), ``jackpot:<TIER>`` (fixed
    ``jackpots`` amounts), ``respin`` (spin the wheel again, up to ``max_respins``)."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.segments = self.t("segments", spec["segments"])

    def run(self, R, award, S):
        self.enter(R)
        for _ in range(int(self.spec.get("max_respins", 3)) + 1):
            seg = R.draws.pick(self.segments)
            R.emit("wheelSpin", feature=self.name, segment=seg, index=self.segments.items.index(seg))
            kind, arg = self.prize(R, seg, self.game.bet_credits)
            if kind == "credits":
                R.add(arg, self.name)
            elif kind == "multiplier" and arg > 1:
                R.add(R.total * (arg - 1), self.name)
            elif kind == "feature":
                f = self.game.feature(arg)
                f.run(R, f.default_award(), None)
            elif kind == "jackpot":
                amt = int(self.spec.get("jackpots", {})[arg])
                R.jackpots.append({"tier": arg, "amount": amt, "pool": False})
                R.add(amt, self.name)
            if kind != "respin":
                break


# --------------------------------------------------------------- ladder
@mechanic("ladder", (67,), "Bonus Ladder (progress) / Risk Ladder (live)", kind="feature")
class Ladder(Feature):
    """``levels`` prizes (credits). ``mode`` progress: climb while ``climb`` chance succeeds
    (the math decides). ``mode`` risk: at each level the player chooses collect or climb; a
    failed climb loses the ladder prize (a gamble: live providers only)."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.climb = g.table(f"{uid}.climb", Table.chance(f"{uid}.climb", spec.get("climb", [1, 2])))

    @property
    def stake_status(self):
        return "forbidden" if self.spec.get("mode") == "risk" else "ok"

    def run(self, R, award, S):
        self.enter(R)
        levels = [int(x) for x in self.spec["levels"]]
        lv = 0
        while lv < len(levels) - 1:
            if self.spec.get("mode") == "risk":
                if R.decide(f"{self.name}.step", ["collect", "climb"], prompt=f"Collect {levels[lv]} or climb?") == "collect":
                    break
                if not R.draws.chance(self.climb):
                    R.emit("ladderStep", feature=self.name, level=lv, result="fall")
                    return
            elif not R.draws.chance(self.climb):
                break
            lv += 1
            R.emit("ladderStep", feature=self.name, level=lv, prize=levels[lv])
        R.add(levels[lv], self.name)


# -------------------------------------------------------------- survival
@mechanic("survival", (79,), "Bonus Survival", kind="feature")
class Survival(Feature):
    """``lives``; each of up to ``rounds`` rounds pays ``prize`` (table, credits) and costs a
    life with ``hit`` chance. The outcome comes from the math, never from player skill."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.hit = g.table(f"{uid}.hit", Table.chance(f"{uid}.hit", spec.get("hit", [1, 3])))
        self.prizes = self.t("prize", spec["prize"], int)

    def run(self, R, award, S):
        self.enter(R)
        lives = int(self.spec.get("lives", 3))
        total = 0
        for i in range(int(self.spec.get("rounds", 10))):
            if R.draws.chance(self.hit):
                lives -= 1
            if lives <= 0:
                R.emit("survivalRound", feature=self.name, round=i + 1, lives=0, prize=0)
                break
            p = R.draws.pick(self.prizes)
            total += p
            R.emit("survivalRound", feature=self.name, round=i + 1, lives=lives, prize=p)
        R.add(total, self.name)


# ------------------------------------------------------------ multi-stage
@mechanic("multi_stage", (24, 74), "Multi-stage Bonus", kind="feature")
class MultiStage(Feature):
    """``stages``: feature configs played in order; after stage i the bonus continues with
    ``advance[i]`` chance ([num, den])."""

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        from ..runtime import PLUGINS

        self.children = []
        for i, st in enumerate(spec["stages"]):
            st = {**st, "nested_only": True, "name": st.get("name", f"{self.name}.stage{i + 1}")}
            self.children.append(PLUGINS[st["type"]](g, st, f"{uid}.stage{i}"))
        self.advance = [g.table(f"{uid}.adv{i}", Table.chance(f"{uid}.adv{i}", a))
                        for i, a in enumerate(spec.get("advance", [[1, 1]] * (len(self.children) - 1)))]

    def run(self, R, award, S):
        self.enter(R)
        for i, child in enumerate(self.children):
            R.emit("stageStart", feature=self.name, stage=i + 1)
            child.run(R, child.default_award(), S if i == 0 else None)
            if i < len(self.advance) and not R.draws.chance(self.advance[i]):
                break


# ------------------------------------------------------- end of round
@mechanic("gamble", (25, 67), "Gamble Feature (live providers)", kind="round", stake="forbidden")
class Gamble(Plugin):
    """After a winning round the player may gamble the win: ``win_chance`` ([num, den]) to
    multiply it by ``payout`` (default 2) or lose it; up to ``max_rounds``, only while the
    win is at most ``max_amount`` credits. Forbidden on Stake Engine; restricted in some markets."""

    kind = "round"

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.win = g.table(f"{uid}.win", Table.chance(f"{uid}.win", spec.get("win_chance", [1, 2])))

    def round_end(self, R):
        for i in range(int(self.spec.get("max_rounds", 5))):
            if R.total <= 0 or R.total > int(self.spec.get("max_amount", 10**12)):
                return
            if R.decide("gamble", ["collect", "gamble"], prompt=f"Gamble {R.total}?") == "collect":
                return
            ok = R.draws.chance(self.win)
            new = R.total * int(self.spec.get("payout", 2)) if ok else 0
            if R.cap is not None:
                new = min(new, R.cap)
            R.emit("gambleResult", win=ok, amount=new)
            R.total = new


@mechanic("jackpot", (10, 78), "Jackpot (fixed tiers or progressive pool)", kind="round", stake="forbidden")
class Jackpot(Plugin):
    """Each round wins a jackpot with ``chance``; the tier comes from ``tiers`` (table).
    ``amounts``: {TIER: credits} fixed, or {TIER: {"pool": seed, "contribution_ppm": n}} for a
    progressive pool kept by the platform (live providers; forbidden on Stake Engine, where
    a fixed top prize must be labelled by its multiplier, not "jackpot")."""

    kind = "round"

    def __init__(self, g, spec, uid):
        super().__init__(g, spec, uid)
        self.tiers = self.t("tiers", spec["tiers"])

    @property
    def stake_status(self):
        return "forbidden"

    def contributions(self, total_bet_credits: int) -> dict[str, float]:
        out = {}
        for tier_name, a in self.spec["amounts"].items():
            if isinstance(a, dict):
                out[tier_name] = total_bet_credits * int(a.get("contribution_ppm", 0)) / 1e6
        return out

    def round_end(self, R):
        if not self.fires(R):
            return
        tier_name = R.draws.pick(self.tiers)
        a = self.spec["amounts"][tier_name]
        pooled = isinstance(a, dict)
        amt = int(R.pool.get(tier_name, a["pool"])) if pooled else int(a)
        R.jackpots.append({"tier": tier_name, "amount": amt, "pool": pooled})
        R.emit("jackpotWin", tier=tier_name, amount=amt)
        R.add(amt, "jackpot")
