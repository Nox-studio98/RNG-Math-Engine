# slotengine: a slot mechanics engine you can build on

`slotengine` is a standalone, plugin-based engine for slot game rules.
- It covers all **81 mechanics** in the studio catalogue (`python -m slotengine catalogue`).
- It depends only on the Python standard library: no server, wallet, provider or frontend.
- The `slotmath` platform (live RGS, Stake Engine export, jurisdictions, PAR export) is an adapter on top of it.

```python
import json
from slotengine import Game, play_round
from slotengine.sim import FastRNG, simulate

game = Game(json.load(open("slotengine/examples/coin_rush.json")))
r = play_round(game, FastRNG(1))       # any object with randbelow(n): CSPRNG, provably-fair stream, ...
r.events, r.total_credits, r.features   # Stake-style event list, win in credits, features played
simulate(game, 1_000_000)               # parallel Monte Carlo: RTP + 99% CI, hit rate, features, bands
```

## Developer CLI

```bash
python -m slotengine catalogue                          # the 81 mechanics and how each one is built
```

```bash
python -m slotengine mechanics -v                       # plugins, hooks, Stake status, config docs
```

```bash
python -m slotengine new-game "Gem Storm" --template cluster
```

```bash
python -m slotengine new-mechanic "Golden Touch"        # plugin skeleton + test
```

```bash
python -m slotengine trace gem_storm.json --seed 7      # every event of one round, with boards
```

```bash
python -m slotengine simulate gem_storm.json --rounds 1000000
```

```bash
python -m slotengine tune gem_storm.json --target 0.96  # scale money values to hit an RTP
```

```bash
python -m slotengine price gem_storm.json               # price bonus-buy modes at the base RTP
```

```bash
python -m slotengine check gem_storm.json               # plugins and their Stake status
```

From the platform side:

```bash
python -m slotmath par-export gem_storm.json PAR.xlsx PAR.html
```

```bash
python -m slotmath provider-check gem_storm.json
```

```bash
python -m slotmath stake-export gem_storm.json out/ --mode base --mode bonus
```

## How a round runs

```
mode start ── base spin ─┬─ pre_spin hooks (heights, hidden reels, expansion)
  (or a bought feature)  ├─ fill: reel strips (uniform stops) or weights (per cell), cell values
                         ├─ reveal ── post_fill hooks: board modifiers (wilds, mystery, swaps, ...)
                         ├─ evaluate pays ── post_eval hooks ── step multiplier (cascade ladder)
                         ├─ cascade: remove, gravity, refill, on_cascade hooks ... until no win
                         ├─ scatter pays ── spin multipliers (multiplier symbols, bonus reel, ...)
                         └─ spin_end hooks (collections, sticky, streaks, triggers)
                       features triggered by the spin run in order (free spins, hold & win, ...)
                       round_end plugins (jackpot, gamble) ── setTotalWin / finalWin
```

- Money is in integer **credits**; the total bet is `bet_credits`.
- The **max win cap** ends the round when it is reached.
- Every random choice is a `Draws.pick(table)` or `Draws.below(n)` and is recorded with its range. Because of that, a round can be replayed and verified from the RNG stream, and an importance-sampling run can compute the exact likelihood ratio (`play_round(boost, rng, ref=real.tables)`).

## Game definition (JSON)

```jsonc
{
  "type": "engine", "name": "Gem Storm", "bet_credits": 100, "max_win_x": 5000,
  "board": {"reels": 6, "rows": 7, "heights": {"2": 1, "3": 2, "7": 1}, "hidden": [false, ..., true]},
  "symbols": {"W": {"role": "wild"}, "S": {"role": "scatter"},
              "M": {"role": "multiplier", "values": {"2": 50, "10": 5}, "combine": "add"},
              "C": {"role": "coin", "values": {"50": 10, "500": 1}}, "X": {"role": "mystery"}},
  "fill": {"type": "weights", "weights": {"A": 3, "B": 5, "W": 1, "S": 1}},
  "pays": [{"type": "ways", "direction": "ltr", "paytable": {"A": {"3": 50, "4": 150}}},
           {"type": "scatter", "symbol": "S", "pays": {"4": 300}}],
  "cascade": {"enabled": true, "multipliers": [1, 2, 3, 5]},
  "modifiers": [{"type": "random_wild", "chance": [1, 10], "count": {"2": 3, "4": 1}}],
  "features": [{"type": "free_spins", "trigger": {"symbol": "S", "awards": {"4": 10}},
                "retrigger": true, "max_spins": 50,
                "phase": {"modifiers": [{"type": "sticky", "symbols": ["W"]}]}}],
  "round": [{"type": "gamble"}],
  "modes": {"bonus": {"start": "free_spins", "cost": 100, "award": {"10": 3, "15": 1}}},
  "policy": {"*": "first"}
}
```

- **Pay types:** `lines` (`direction` ltr/rtl/both), `ways`, `cluster` (`min_size`, `adjacency`, `share_wilds`), `anywhere` (`min_count`), `adjacent`, `scatter`. A game may combine several.
- **Phases:** a feature's `phase` overrides the base game's `fill`, `pays`, `cascade`, `modifiers` and `symbol_values` for its spins. When a phase does not override `modifiers`, it shares the base game's instances.
- **Plugin options:** run `python -m slotengine mechanics -v`. Each plugin's docstring is its reference.

## Writing a mechanic

```python
from slotengine import mechanic
from slotengine.mechanics.board import BoardMod

@mechanic("golden_touch", (39,), "Golden Touch", stake="ok")
class GoldenTouch(BoardMod):
    """Turns `count` random low symbols into H1."""
    def __init__(self, game, spec, uid):
        super().__init__(game, spec, uid)
        self.count = self.t("count", spec.get("count", 2), int)   # tables via self.t(...) only
    def post_fill(self, S):
        if not self.fires(S.R):
            return
        cells = S.R.draws.sample(S.board.find(["L1", "L2"]), S.R.draws.pick(self.count))
        for p in cells:
            self.set(S, p, "H1")
        if cells:
            S.changed("goldenTouch", positions=self.pos_ev(cells))   # event + new board
```

Rules a plugin must follow:
1. **Randomness:** draw only through `S.R.draws`, and create tables with `self.t(...)` or `game.table(...)`. That keeps rounds replayable, provably fair and importance-sampling-exact.
2. **Events:** emit an event whenever the board changes (`S.changed`), so the frontend can show exactly what happened.
3. **Wins:** use `R.add(credits, source)`, which handles the cap. Spin-level multipliers go in `S.spin_factors`.
4. **State:** use `self.state(R, S)`. The `scope` is `spin`, `feature`, `round` or `player`; `player` is only allowed on live providers.
5. **Player choices:** call `R.decide(key, options, cost=...)`, and set `stake="decision"` on the plugin.
6. **Hooks** (implement the ones you need): `pre_spin`, `post_fill`, `post_eval`, `on_cascade`, `spin_end` for modifiers; `check` and `run` for features (`kind="feature"`); `round_end` for `kind="round"` plugins.

Load your plugin with `python -m slotengine --plugins my_plugin.py ...`. Only load code you trust.

## Decisions, state and pools (live providers)

- **Decisions.** `play_round(..., decisions=[...])` replays a round with the answers given so far. When an answer is missing, the round stops with `result.pending` (key, options, cost). The `slotmath` server stores the round seed, asks the player through `POST /api/decide`, and replays the round. Simulations use `policy`.
- **Player state.** `persist=` is the player-scope state between paid rounds. The server keeps it per player, product and bet level.
- **Jackpot pools.** `pool=` is a snapshot of the progressive pools. The server adds contributions and resets a pool when it is won.

## Provider status

Each plugin carries its Stake Engine status: `ok`, `in_round`, `decision`, `player_state` or `forbidden`. `slotmath provider-check` uses it: on Stake Engine a decision, player state or forbidden mechanic is a FAIL, and on a live RGS the same game passes.
