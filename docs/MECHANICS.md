# Mechanics coverage

Numbers follow the studio catalogue (`casino-game-skills`, `references/game-mechanics.md` §14.0).

**Status:** ✅ done in this engine (math + live play + Stake export) · ⏳ not built yet · ⛔ not allowed on that provider.

`slotmath provider-check <game>` lists the mechanics a game actually uses and checks them against each provider.

## Core and win calculation

| # | Mechanic | Engine | How | Stake | Own RGS / aggregator |
|---|---|---|---|---|---|
| 1 | Variable reel heights ("Megaways" is a trademark) | ⏳ | | ✅ (avoid the name) | ✅ |
| 2 / 56 | Cluster Pays | ✅ | grid `pay.type: cluster`, `min_size`, `adjacency` 4 or 8 | ✅ | ✅ |
| 3 / 17 | Cascading / Tumbling / Avalanche | ✅ | grid `cascade: true`; refill from the strip above (reels) or weighted draws | ✅ | ✅ |
| 4 / 59 | Paylines | ✅ | line games (exact math) or grid `pay.type: lines` | ✅ | ✅ |
| 5 / 54 / 58 | All Ways / Ways-to-Win | ✅ | grid `pay.type: ways` (pay × ways) | ✅ | ✅ |
| 51 | Left-to-Right Pays | ✅ | default for lines and ways | ✅ | ✅ |
| 52 / 53 | Right-to-Left / Both-Way Pays | ⏳ | | ✅ | ✅ |
| 55 | Adjacent Pays | ✅ | cluster adjacency (orthogonal, or diagonal too) | ✅ | ✅ |
| 57 | Scatter Pays / pay anywhere | ✅ | grid `pay.type: anywhere`; `scatter_pays` (x bet, highest tier ≤ count) | ✅ | ✅ |
| 60 | Multi-line Wins | ✅ | all wins summed | ✅ | ✅ |
| 61 | Overlapping Wins | ✅ | rule: each line pays; a wild can belong to several clusters | ✅ | ✅ |
| 62 | Highest Win Only | ✅ | per line (pure-wild vs substituted) | ✅ | ✅ |
| 63 | Win Combination Multiplication | ⏳ | | ✅ | ✅ |
| 64 | Win Cap | ✅ | `max_win_x`; the engine ends the round; exact (FFT) or simulated RTP after the cap | ✅ required | ✅ |
| 65 | Win Streak | ⏳ | (the cascade ladder covers streaks inside a spin) | ⚠️ in round | ✅ |

## Bonus, multipliers, wilds

| # | Mechanic | Engine | How | Stake | Own RGS / aggregator |
|---|---|---|---|---|---|
| 7 | Free Spins | ✅ | `free_spins.awards`, own reels / weights, `max_spins` | ✅ | ✅ |
| 75 | Bonus Retrigger | ✅ | `retrigger`, capped by `max_spins` | ✅ capped | ✅ |
| 77 | Bonus Multiplication | ✅ | `free_spins.multiplier` | ✅ | ✅ |
| 21 | Progressive Multiplier | ✅ | `cascade_multipliers` ladder; `persistent_multiplier` keeps it through the bonus | ✅ resets at round end | ✅ |
| 22 | Multiplier Symbols | ✅ | `multiplier_symbol`: weighted values, `add` or `multiply`, own `free_values` | ✅ | ✅ |
| 71 | Bonus Buy | ✅ Stake export | `--mode bonus:buy,cost=auto` (exact conditional distribution) | ✅ bet mode | ⏳ live |
| 9 | Wild | ✅ | substitutes / joins clusters | ✅ | ✅ |
| 9 / 13 / 14 | Expanding / Sticky Wild | ⏳ | | ✅ / ⚠️ in round | ✅ |
| 6 | Hold & Win | ⏳ | | ✅ no jackpot names | ✅ |
| 8 / 68 | Pick & Win | ⏳ | | ⚠️ reveal only | ✅ (real picks need multi-request rounds) |
| 10 / 78 | Progressive Jackpot | ⏳ | needs a jackpot server | ⛔ | ✅ 🔧 |
| 25 / 67 risk | Gamble / risk ladder | ⏳ | | ⛔ | ✅ ⚖️ |
| 11, 12, 16, 19 | Mystery, Transformation, Shifting, Nudge | ⏳ | | ✅ | ✅ |
| 15, 18, 20 | Walking Wild, Expanding Reels, Symbol Collection | ⏳ | | ⚠️ in round | ✅ |
| 23, 24, 26, 27, 28 | Feature Upgrade, Multi-stage, Meter, Split, Persistent Progression | ⏳ | | ✅ / ⚠️ / ⛔ (28) | ✅ |
| 29–38 | Reel modifiers (lock, respin, swap, reorder, sticky, expansion, hidden, split, bonus reel) | ⏳ | | ✅ / ⚠️ | ✅ |
| 39–47 | Symbol modifiers (upgrade, downgrade, merge, split, multiplication, migration, evolution, removal, substitution) | ⏳ | | ✅ / ⚠️ | ✅ |
| 48–50 | Random Wild, Mega Wild, Multi-Wild | ⏳ | | ✅ | ✅ |
| 66, 69, 70, 72–74, 76, 79–81 | Wheel, Upgrade, Respins, Choice, Branching, Fusion, Extension, Survival, Countdown, Collection | ⏳ | | ✅ / ⚠️ | ✅ |

**Done: 23 of 81 catalogue entries**, covering every core pay type except variable heights, plus cascades, multipliers, free spins, bonus buy and the win cap.

## Where to add the rest

The grid engine (`slotmath/grid.py`) runs one spin as: draw the board → (modifiers) → evaluate → cascade → apply multipliers. Most ⏳ items slot in at one of these points:

| Hook | Mechanics |
|---|---|
| after the draw, before evaluation | random / mega / multi wild, mystery reveal, symbol upgrade / transform / substitution, reel swap / reorder, expanding wild |
| evaluation | both-way and right-to-left, win combination multiplication, split symbols |
| cascade loop | symbol evolution, win streak, collection |
| round loop (`play_grid_round`) | Hold & Win respins, sticky wilds and reel locks in free spins, feature upgrade, multi-stage bonus, wheel |
| board shape | variable reel heights, expanding / hidden reels |

Each modifier must be an RNG draw recorded in `draws`/`ranges` (so provably-fair replay and books stay exact) and must be decided by the engine, never by the client.
