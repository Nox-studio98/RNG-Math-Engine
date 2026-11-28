# Choosing a provider (publisher / RGS)

```bash
python -m slotmath providers
```

```bash
python -m slotmath provider-check games/cluster_7x7.json            # every provider
```

```bash
python -m slotmath provider-check games/cluster_7x7.json --provider stake_engine
```

| Provider | Model | What this repo gives you |
|---|---|---|
| `own_rgs` | **live**: outcomes drawn at play time | the game server in `slotmath/gameserver` (wallet, recovery, recall, provably fair), market rules from `jurisdictions/` |
| `aggregator` | live, through the operator's seamless wallet | the same server; implement `Wallet` against the operator API. A max win and bounded features are expected |
| `stake_engine` | **precomputed**: books + weighted lookup table | `stake-export` → `stake-validate` → `stake-rgs` (local emulator) |

A product picks its provider with `"provider"` in `products/*.json` (default `own_rgs`). The compliance check (`slotmath compliance`, server start-up, `import-package`) then adds that provider's rules to the jurisdiction's rules.

> The provider profiles (`providers/*.json`) summarise public documentation (Stake Engine docs, Nov 2026) and are marked `verified: false`. Re-check the live approval checklist before submitting.

## Stake Engine flow

### 1. Provider checks

`stake-export` runs these first, and they decide whether the game can ship:
- a win cap (`max_win_x`) is required;
- free-spin retriggers must be bounded (`free_spins.max_spins`);
- no jackpot, gamble, continuation, early cash-out or state across paid spins;
- no trademarked names ("Megaways");
- every payout must be a whole ×100 integer (`bet_credits` must divide 100 × credits).

### 2. Export the books

```bash
python -m slotmath stake-export games/cluster_7x7.json out/stake \
  --mode base:sims=100000 --mode bonus:buy,cost=auto,sims=100000 \
  --boost games/cluster_7x7_boost.json --target-rtp 0.96
```

This writes `index.json`, `books_<mode>.jsonl.zst` and `lookUpTable_<mode>_0.csv`, then validates them.
- Every book is a full round played by the live engine: base spin, cascades, multiplier symbols, free spins and the cap.
- A **bonus-buy** mode plays rounds conditioned on the feature triggering, which is the exact distribution of a bought bonus. `cost=auto` prices it as E[bonus] / base RTP.
- **`--target-rtp`** re-weights each mode's LUT to the target. It uses an exponential tilt, the reweighting that changes the distribution least (minimum KL), and reports the *effective sample share*: 100% means the distribution is untouched, under 50% means you should fix the math instead. This is how all modes land within Stake's 0.5% spread without changing the price on the button.
- **`--boost`**: Stake requires the stated max win to be reachable, about 1 in 20M or more often. A max win that rare never shows up in 100k plain simulations. The boost file is a copy of the game that differs only in fill weights and multiplier value weights. Rounds are played under the boosted game and every capped round gets its **exact likelihood ratio** against the real game, so the cap stratum is weighted at its true probability (self-normalised importance sampling). The export prints the estimated real probability and its relative standard error.
  - *Good boost:* raise the weights of the big multiplier **values**.
  - *Bad boost:* raising the frequency of a symbol on every cell. The likelihood ratio then multiplies over 49–64 cells and the estimate falls apart; the printed relative error will say so.
- `--no-compress` writes readable `.jsonl` books for debugging.

### 3. Validate (already run by the export)

```bash
python -m slotmath stake-validate out/stake
```

| Check | Rule |
|---|---|
| file format | ids 1..N, LUT payout = book `payoutMultiplier`, integers |
| RTP per mode | 90%–98% |
| mode spread | all modes within 0.5% |
| simulations | 100k–1M per mode |
| hit rate | 1 in 20 or more often (base mode) |
| max win | the stated cap must appear, at 1 in 20M or more often |
| diversity | many distinct payouts, no single dominant outcome |

Stake's own `scripts/validate_math.py` remains the reference. Run it as well before uploading.

### 4. Test your Stake frontend locally

```bash
python -m slotmath stake-rgs out/stake --frontend path/to/your/build
```

This opens a local emulator of `/wallet/authenticate`, `/wallet/play`, `/wallet/end-round`, `/bet/event` and `/bet/replay/...`.
- Money is in 6-decimal integers.
- Books are drawn by LUT weight with the OS CSPRNG.
- A round stays active until `end-round` when its payout is > 0.
- The launch URL is printed on start.
- Frontends that call `https://{rgs_url}` need `--https`, which uses a self-signed certificate; accept it once in the browser.

Use it for development only, and confirm on Stake's staging environment.

### Event payloads

Event names follow Stake's standard set. The payloads are defined in `slotmath/stake.py`, and your frontend must read them:

| Event | Fields |
|---|---|
| `reveal` | `board[reel][row]`, `gameType` (`basegame`/`freegame`), `paddingPositions`, `multipliers[{reel,row,value}]` |
| `winInfo` | `totalWin`, `wins[{symbol, kind (size/count), win, positions[{reel,row}], meta{multiplier, ways, lineIndex, scatter}}]` |
| `updateGlobalMult` | `globalMult` (cascade ladder) |
| `setTumbleWin` | `amount` (running total of the spin) |
| `tumbleBoard` | `board`, `explodingSymbols[{reel,row}]`, `multipliers` |
| `applyMultiplier` (custom) | `multiplier`, `combine`, `before`, `amount`, `positions[{reel,row,value}]` |
| `setWin` | `amount` (spin win) |
| `freeSpinTrigger` / `freeSpinRetrigger` | `totalFs`, `positions` |
| `updateFreeSpin` | `amount` (spin number), `total` |
| `freeSpinEnd` | `amount` |
| `wincap`, `setTotalWin`, `finalWin` | `amount` |

All amounts are integers ×100 of the bet (10 = 0.1×), like `payoutMultiplier`.

**Book size:** every tumble carries the full board. On a 7x7 bonus mode that is about 1.6 KB per book after compression, roughly 160 MB per 100k books. If size matters, send only the new symbols in `tumbleBoard`.
