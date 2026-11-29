"""slotengine developer CLI:  python -m slotengine <command>

  mechanics                       registered plugins (hook, catalogue numbers, Stake status)
  catalogue                       the 81 catalogue mechanics and how each is built
  new-game NAME --template T      write a starter game (lines | ways | cluster | hold | megaways)
  new-mechanic NAME               write a plugin skeleton + its test
  trace GAME [--seed S]           play one round and print every event with the board
  simulate GAME --rounds N        Monte Carlo RTP / hit rate / volatility / features
  tune GAME --target 0.96         scale money values until the RTP hits the target
  check GAME                      validate the definition and list its mechanics
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

from .catalogue import CATALOGUE
from .core import EngineError
from .runtime import PLUGINS, Game, NeedDecision, play_round
from .sim import FastRNG, simulate

STAKE_LABEL = {"ok": "ok", "in_round": "inside round", "decision": "live only (decision)",
               "player_state": "live only (player state)", "forbidden": "forbidden", "rule": "forbidden",
               "skill": "recommendation"}


def load_plugins(paths: list[str]) -> None:
    """Import user plugin files (registers their @mechanic classes). Only code you trust."""
    for p in paths:
        spec = importlib.util.spec_from_file_location(Path(p).stem, p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)


def _load(path: str) -> Game:
    return Game(json.loads(Path(path).read_text(encoding="utf-8")))


def cmd_mechanics(a) -> int:
    for key, cls in sorted(PLUGINS.items(), key=lambda kv: (kv[1].kind, kv[0])):
        hooks = [h for h in ("pre_spin", "post_fill", "post_eval", "on_cascade", "spin_end", "round_end")
                 if getattr(cls, h) is not getattr(__import__("slotengine.runtime", fromlist=["Plugin"]).Plugin, h)]
        nums = ",".join(f"#{n}" for n in cls.numbers)
        print(f"{key:26s} {cls.kind:9s} {nums:28s} {STAKE_LABEL.get(cls.stake, cls.stake):24s} "
              f"{'/'.join(hooks) or 'run'}")
        if a.verbose and cls.__doc__:
            print("    " + " ".join(cls.__doc__.split()))
    return 0


def cmd_catalogue(a) -> int:
    for n, name, how, stake in CATALOGUE:
        print(f"#{n:<3d} {name:52s} {how:55s} {STAKE_LABEL[stake]}")
    print(f"\n{len(CATALOGUE)}/81 catalogue entries mapped to engine plugins, pay types or options")
    return 0


TEMPLATES = {
    "lines": {"board": {"reels": 5, "rows": 3}, "pays": [{"type": "lines", "lines": [[1, 1, 1, 1, 1], [0, 0, 0, 0, 0], [2, 2, 2, 2, 2], [0, 1, 2, 1, 0], [2, 1, 0, 1, 2]],
              "paytable": {"A": {"3": 50, "4": 150, "5": 500}, "B": {"3": 20, "4": 60, "5": 200}, "C": {"3": 10, "4": 30, "5": 100}}}]},
    "ways": {"board": {"reels": 5, "rows": 3}, "pays": [{"type": "ways", "paytable": {"A": {"3": 50, "4": 150, "5": 500}, "B": {"3": 20, "4": 60, "5": 200}, "C": {"3": 10, "4": 30, "5": 100}}}]},
    "megaways": {"board": {"reels": 6, "rows": 7, "heights": {"2": 1, "3": 2, "4": 3, "5": 3, "6": 2, "7": 1}}, "bet_credits": 10000,
                 "pays": [{"type": "ways", "paytable": {"A": {"3": 50, "4": 150, "5": 500, "6": 1000}, "B": {"3": 20, "4": 60, "5": 200, "6": 400}, "C": {"3": 10, "4": 30, "5": 100, "6": 200}}}],
                 "cascade": {"enabled": True, "multipliers": [1]}},
    "cluster": {"board": {"reels": 7, "rows": 7}, "pays": [{"type": "cluster", "min_size": 5, "paytable": {"A": {"5": 50, "8": 150, "12": 500}, "B": {"5": 20, "8": 60, "12": 200}, "C": {"5": 10, "8": 30, "12": 100}}}],
                "cascade": {"enabled": True, "multipliers": [1, 2, 3]}},
    "hold": {"board": {"reels": 5, "rows": 3}, "pays": [{"type": "lines", "lines": [[1, 1, 1, 1, 1], [0, 0, 0, 0, 0], [2, 2, 2, 2, 2]], "paytable": {"A": {"3": 50, "4": 150, "5": 500}}}],
             "features": [{"type": "hold_and_win", "trigger": {"symbol": "C", "min": 6}, "values": {"50": 5, "100": 3, "500": 1}}]},
}


def cmd_new_game(a) -> int:
    t = TEMPLATES[a.template]
    spec = {"type": "engine", "name": a.name, "bet_credits": t.get("bet_credits", 100), "board": t["board"],
            "symbols": {"W": {"role": "wild"}, "S": {"role": "scatter"}, **({"C": {"role": "coin", "values": {"50": 5, "100": 3, "500": 1}}} if a.template == "hold" else {})},
            "fill": {"type": "weights", "weights": {"A": 3, "B": 5, "C": 8, "W": 1, "S": 1}},
            "pays": t["pays"] + [{"type": "scatter", "symbol": "S", "pays": {"3": 200}}],
            "features": t.get("features", [{"type": "free_spins", "trigger": {"symbol": "S", "awards": {"3": 10}}, "retrigger": True, "max_spins": 50}]),
            "modifiers": [], "max_win_x": 5000}
    if "cascade" in t:
        spec["cascade"] = t["cascade"]
    if a.template == "hold":
        spec["fill"]["weights"]["C"] = 2
        spec["fill"]["weights"]["D"] = 8
        spec["pays"][0]["paytable"]["D"] = {"3": 10, "4": 30, "5": 100}
    Game(spec)
    out = Path(a.out or f"{a.name.lower().replace(' ', '_')}.json")
    out.write_text(json.dumps(spec, indent=1), encoding="utf-8")
    print(f"wrote {out}. Next: python -m slotengine trace {out}  |  python -m slotengine tune {out} --target 0.96")
    return 0


PLUGIN_TEMPLATE = '''"""{title}: describe what the player sees."""

from slotengine import mechanic
from slotengine.mechanics.board import BoardMod


@mechanic("{key}", (), "{title}", stake="ok")
class {cls}(BoardMod):
    """Config: chance [num, den], ... (this docstring is shown by `slotengine mechanics -v`)."""

    def __init__(self, game, spec, uid):
        super().__init__(game, spec, uid)
        # tables MUST be created through self.t(...) so importance sampling and replay work:
        self.count = self.t("count", spec.get("count", 1), int)

    def post_fill(self, S):
        if not self.fires(S.R):
            return
        cells = S.R.draws.sample(self.eligible(S), S.R.draws.pick(self.count))
        for p in cells:
            self.set(S, p, self.wild())
        if cells:
            S.changed("{event}", positions=self.pos_ev(cells))
'''

TEST_TEMPLATE = '''import json
from slotengine import Game, play_round
from slotengine.cli import load_plugins
from slotengine.sim import FastRNG

load_plugins(["{path}"])


def test_{key}_runs():
    game = Game({{"name": "t", "bet_credits": 100, "board": {{"reels": 5, "rows": 3}},
                 "symbols": {{"W": {{"role": "wild"}}}},
                 "fill": {{"type": "weights", "weights": {{"A": 3, "B": 4, "W": 1}}}},
                 "pays": [{{"type": "ways", "paytable": {{"A": {{"3": 10}}, "B": {{"3": 5}}}}}}],
                 "modifiers": [{{"type": "{key}", "chance": [1, 2]}}]}})
    rng = FastRNG(1)
    for _ in range(500):
        r = play_round(game, rng)
        assert r.total_credits >= 0 and r.events[-1]["type"] == "finalWin"
'''


def cmd_new_mechanic(a) -> int:
    key = a.name.lower().replace("-", "_").replace(" ", "_")
    cls = "".join(p.title() for p in key.split("_"))
    d = Path(a.dir)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{key}.py"
    path.write_text(PLUGIN_TEMPLATE.format(key=key, cls=cls, title=a.name, event=f"{key}Applied"), encoding="utf-8")
    test = d / f"test_{key}.py"
    test.write_text(TEST_TEMPLATE.format(key=key, path=str(path)), encoding="utf-8")
    print(f"wrote {path} and {test}\nuse it in a game: \"modifiers\": [{{\"type\": \"{key}\"}}] and run with --plugins {path}")
    return 0


def _board_text(ev) -> str:
    b = ev.get("board")
    if not b:
        return ""
    rows = max(len(c) for c in b)
    vals = {(v["reel"], v["row"]): v["value"] for v in ev.get("values", [])}
    lines = []
    for r in range(rows):
        cells = []
        for c, col in enumerate(b):
            if r < len(col):
                s = col[r] + (f"x{vals[(c, r)]}" if (c, r) in vals else "")
                cells.append(f"{s:>6s}")
            else:
                cells.append("      ")
        lines.append("   " + " ".join(cells))
    return "\n".join(lines)


def cmd_trace(a) -> int:
    game = _load(a.game)
    from slotmath.rng import HmacStream  # deterministic per seed

    rng = HmacStream(str(a.seed).encode(), "trace", 0)
    decisions = a.decide or []
    try:
        res = play_round(game, rng, mode=a.mode, decisions=decisions, policy=None if a.interactive else (game.policy or {"*": "first"}))
    except NeedDecision as nd:
        print(nd)
        return 1
    for ev in res.events:
        extra = {k: v for k, v in ev.items() if k not in ("index", "type", "board", "values", "counts", "sticky", "heights", "active")}
        print(f"[{ev['index']:3d}] {ev['type']:18s} {json.dumps(extra)[:160] if extra else ''}")
        if "board" in ev and not a.quiet:
            print(_board_text(ev))
    if res.pending:
        p = res.pending
        print(f"\nWAITING FOR DECISION {p.key}: options {p.options} (cost {p.cost}). Re-run with --decide ... {p.options[0]}")
    print(f"\ntotal {res.total_credits} credits = {res.total_credits / game.bet_credits:.2f}x bet; features {res.features}; "
          f"spins {res.spins}; draws {len(res.draws)}")
    return 0


def cmd_simulate(a) -> int:
    game = _load(a.game)
    st = simulate(game, a.rounds, seed=a.seed, workers=a.workers, mode=a.mode)
    lo, hi = st.ci()
    print(f"{game.name} [{a.mode}, cost {st.cost}]  {st.rounds:,} rounds in {st.seconds}s")
    print(f"  RTP          {st.rtp:.4%}   99% CI [{lo:.4%}, {hi:.4%}]")
    print(f"  base/feature {st.rtp_base:.3%} / {st.rtp_feature:.3%}")
    print(f"  hit rate     {st.hit_frequency:.3%}   std {st.std:.3f}   max {st.max_credits / (game.bet_credits * st.cost):,.1f}x   cap hits {st.cap_hits}")
    for f, n in sorted(st.features.items()):
        print(f"  feature {f:22s} 1 in {st.rounds / n:,.1f}")
    for t, n in sorted(st.jackpots.items()):
        print(f"  jackpot {t:22s} 1 in {st.rounds / n:,.0f}")
    print(f"  decisions policy: {st.policy}")
    return 0


def cmd_tune(a) -> int:
    from .tune import tune

    spec = json.loads(Path(a.game).read_text(encoding="utf-8"))
    new, st = tune(spec, a.target, rounds=a.rounds, mode=a.mode, workers=a.workers)
    out = Path(a.out or a.game)
    out.write_text(json.dumps(new, indent=1), encoding="utf-8")
    print(f"wrote {out}: RTP {st.rtp:.4%} ± {st.half_width():.3%} (confirm with a longer simulate)")
    return 0


def cmd_price(a) -> int:
    from .tune import price_modes

    spec = json.loads(Path(a.game).read_text(encoding="utf-8"))
    new = price_modes(spec, rounds=a.rounds, workers=a.workers)
    Path(a.out or a.game).write_text(json.dumps(new, indent=1), encoding="utf-8")
    return 0


def cmd_check(a) -> int:
    game = _load(a.game)
    print(f"{game.name}: {game.n_cols} reels x {game.rows} rows, bet {game.bet_credits} credits, max win {game.max_win_x}x")
    modes = ", ".join(f"{m} (cost {ms.get('cost', 1)})" for m, ms in game.modes.items())
    print(f"phases: {', '.join(game.phases)}   modes: {modes}")
    for p in game.plugins():
        st = getattr(p, "stake_status", p.stake)
        print(f"  {p.uid:40s} #{','.join(map(str, p.numbers)):18s} {STAKE_LABEL.get(st, st)}")
    print(f"tables: {len(game.tables)} (all draws are recorded and replayable)")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slotengine", description="plugin-based slot mechanics engine")
    p.add_argument("--plugins", action="append", default=[], help="user plugin file(s) to load (trusted code only)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("mechanics")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(fn=cmd_mechanics)
    sub.add_parser("catalogue").set_defaults(fn=cmd_catalogue)
    s = sub.add_parser("new-game")
    s.add_argument("name")
    s.add_argument("--template", choices=sorted(TEMPLATES), default="lines")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_new_game)
    s = sub.add_parser("new-mechanic")
    s.add_argument("name")
    s.add_argument("--dir", default="plugins")
    s.set_defaults(fn=cmd_new_mechanic)
    s = sub.add_parser("trace")
    s.add_argument("game")
    s.add_argument("--seed", default="1")
    s.add_argument("--mode", default="base")
    s.add_argument("--decide", action="append", help="decision answers in order (repeatable)")
    s.add_argument("--interactive", action="store_true", help="stop at decisions instead of using the policy")
    s.add_argument("--quiet", action="store_true", help="hide boards")
    s.set_defaults(fn=cmd_trace)
    for name, fn in (("simulate", cmd_simulate), ("tune", cmd_tune)):
        s = sub.add_parser(name)
        s.add_argument("game")
        s.add_argument("--rounds", type=int, default=200_000)
        s.add_argument("--mode", default="base")
        s.add_argument("--seed", type=int, default=1)
        s.add_argument("--workers", type=int)
        if name == "tune":
            s.add_argument("--target", type=float, required=True)
            s.add_argument("--out")
        s.set_defaults(fn=fn)
    s = sub.add_parser("price", help="price bought modes so their RTP matches the base mode")
    s.add_argument("game")
    s.add_argument("--rounds", type=int, default=100_000)
    s.add_argument("--workers", type=int)
    s.add_argument("--out")
    s.set_defaults(fn=cmd_price)
    s = sub.add_parser("check")
    s.add_argument("game")
    s.set_defaults(fn=cmd_check)
    a = p.parse_args(argv)
    load_plugins(a.plugins)
    try:
        return a.fn(a)
    except (EngineError, FileNotFoundError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc!r}" if isinstance(exc, KeyError) else f"error: {exc}", file=sys.stderr)
        return 2
