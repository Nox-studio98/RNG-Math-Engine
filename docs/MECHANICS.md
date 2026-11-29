# Mechanics coverage: 81 / 81

Every entry in the studio catalogue (`references/game-mechanics.md` §14.0) is built in `slotengine`.
Commands: `python -m slotengine catalogue`, `python -m slotengine mechanics -v` (config of each plugin),
`python -m slotmath provider-check <game>` (what a game uses, checked per provider).

Stake column = Stake Engine status from the catalogue. Mechanics marked ❌ / decision / player-state run on
live providers (own RGS, aggregators): the server handles decisions (`/api/decide`), player state and pools.

| # | Mechanic | How to build it in slotengine | Stake Engine |
|---|---|---|---|
| 1 | Variable reel heights ("Megaways" is a trademark) | `board.heights + pays:ways` | ✅ |
| 2 | Cluster Pays | `pays:cluster` | ✅ |
| 3 | Cascading / Tumbling Reels | `cascade` | ✅ |
| 4 | Paylines | `pays:lines` | ✅ |
| 5 | 243 Ways / All Ways | `pays:ways` | ✅ |
| 6 | Hold & Win | `hold_and_win` | ✅ |
| 7 | Free Spins | `free_spins` | ✅ |
| 8 | Pick & Win | `pick (mode reveal | choose)` | ⚠️ reveal / bet mode |
| 9 | Wild / Expanding Wild / Sticky Wild | `symbols.role=wild, expanding_wild, sticky` | ✅ |
| 10 | Progressive Jackpot | `jackpot (pool) / hold_and_win.jackpots` | ❌ |
| 11 | Mystery Symbols | `mystery` | ✅ |
| 12 | Symbol Transformation | `transform` | ✅ |
| 13 | Expanding Wild | `expanding_wild` | ✅ |
| 14 | Sticky Symbols | `sticky` | ⚠️ in round |
| 15 | Walking Wild | `walking` | ⚠️ in round |
| 16 | Shifting Symbols | `walking (direction) / migrate` | ✅ |
| 17 | Cascading / Avalanche | `cascade` | ✅ |
| 18 | Expanding Reels | `reel_expansion` | ⚠️ in round |
| 19 | Nudge Mechanic | `nudge` | 💡 |
| 20 | Symbol Collection | `collect` | ⚠️ in round |
| 21 | Progressive Multiplier | `cascade.multipliers / global_multiplier / free_spins.carry_ladder` | ✅ |
| 22 | Multiplier Symbols | `symbols.role=multiplier (values, combine)` | ✅ |
| 23 | Feature Upgrade | `free_spins.upgrades` | ✅ |
| 24 | Multi-stage Bonus | `multi_stage` | ✅ |
| 25 | Gamble Feature | `gamble` | ❌ |
| 26 | Feature Meter / Charge Meter | `collect (scope feature | player)` | ⚠️ in round |
| 27 | Split Symbols | `split` | ✅ |
| 28 | Persistent Progression | `collect (scope player)` | ❌ |
| 29 | Reel Modifier (umbrella) | `random_modifier` | ✅ |
| 30 | Reel Lock | `reel_lock / respins (lock reels)` | ⚠️ in round |
| 31 | Reel Respins | `respins (free) / paid_respin (live)` | ⚠️ in round |
| 32 | Reel Swap | `reel_swap` | ✅ |
| 33 | Reel Reorder | `reel_reorder` | ✅ |
| 34 | Sticky Reels | `reel_lock` | ⚠️ in round |
| 35 | Reel Expansion | `reel_expansion / hold_and_win.extra_rows` | ⚠️ in round |
| 36 | Hidden Reels | `hidden_reels + board.hidden` | ⚠️ in round |
| 37 | Split Reels | `fill.zones` | ✅ |
| 38 | Bonus Reel | `bonus_reel` | ✅ |
| 39 | Symbol Upgrade | `upgrade (+ hold_and_win upgrader)` | ✅ |
| 40 | Symbol Downgrade | `downgrade` | ✅ |
| 41 | Symbol Merge | `merge` | ✅ |
| 42 | Symbol Split | `split` | ✅ |
| 43 | Symbol Multiplication | `clone` | ✅ |
| 44 | Symbol Migration | `migrate` | ✅ |
| 45 | Symbol Evolution | `evolve` | ⚠️ in round |
| 46 | Symbol Removal | `remove` | ✅ |
| 47 | Symbol Substitution | `substitute` | ✅ |
| 48 | Random Wild | `random_wild` | ✅ |
| 49 | Mega Wild | `mega_wild` | ✅ |
| 50 | Multi-Wild | `multi_wild` | ✅ |
| 51 | Left-to-Right Pays | `pays direction ltr` | ✅ |
| 52 | Right-to-Left Pays | `pays direction rtl` | ✅ |
| 53 | Both-Way Pays | `pays direction both` | ✅ |
| 54 | All-Ways Pays | `pays:ways` | ✅ |
| 55 | Adjacent Pays | `pays:adjacent` | ✅ |
| 56 | Cluster Pays | `pays:cluster` | ✅ |
| 57 | Scatter Pays | `pays:anywhere / pays:scatter` | ✅ |
| 58 | Ways-to-Win | `pays:ways` | ✅ |
| 59 | Payline Pays | `pays:lines` | ✅ |
| 60 | Multi-line Wins | `pays (all wins summed)` | ✅ |
| 61 | Overlapping Wins | `rule: lines overlap; cluster share_wilds` | ✅ |
| 62 | Highest Win Only | `pays:lines (per line and direction)` | ✅ |
| 63 | Win Combination Multiplication | `win_combination_multiplier` | ✅ |
| 64 | Win Cap | `max_win_x` | ✅ |
| 65 | Win Streak | `win_streak (+ cascade ladder)` | ⚠️ in round |
| 66 | Bonus Wheel | `wheel` | ✅ |
| 67 | Bonus Ladder | `ladder (mode progress | risk)` | ⚠️ in round |
| 68 | Bonus Pick | `pick` | ⚠️ reveal / bet mode |
| 69 | Bonus Upgrade | `free_spins.upgrades` | ✅ |
| 70 | Bonus Respins | `free_spins.respin_on_no_win / respins` | ✅ |
| 71 | Bonus Buy | `modes.<name>.start (+ cost, award)` | ✅ |
| 72 | Bonus Choice | `free_spins.choices (live) / modes (Stake)` | ⚠️ reveal / bet mode |
| 73 | Bonus Branching | `free_spins.branches / wheel feature segments` | ✅ |
| 74 | Bonus Fusion | `several features in one round / multi_stage` | ✅ |
| 75 | Bonus Retrigger | `free_spins.retrigger + max_spins` | ✅ |
| 76 | Bonus Extension | `free_spins.extension` | ✅ |
| 77 | Bonus Multiplication | `free_spins.multiplier / end_multiplier` | ✅ |
| 78 | Bonus Jackpot | `wheel / hold_and_win jackpots, jackpot` | ❌ |
| 79 | Bonus Survival | `survival` | ⚠️ in round |
| 80 | Bonus Countdown | `free_spins.countdown (counts spins, never a clock)` | 💡 |
| 81 | Bonus Collection | `collect / pick` | ✅ |

The older `slotmath` line and grid engines remain for exact math (full-cycle enumeration);
new games should use `slotengine` (see `slotengine/README.md`).
