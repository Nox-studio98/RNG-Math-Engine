# RNG Math Engine — slot engine with a fair RNG and exact math

An engine that generates random numbers (RNG) for slot games, together with a
math model that can be **checked exactly**. It is built to be submitted to an
ISO/IEC 17025 accredited test lab (eCOGRA, GLI, iTech Labs, Gaming Associates).

## Features

| Part | Description |
|---|---|
| **RNG (CSPRNG)** | `SystemRNG`: the OS kernel CSPRNG, for real-money play. |
| **Provably fair** | Commit `SHA256(server_seed)` → client seed → HMAC-SHA256 per nonce → reveal seed → the player replays and checks every round. |
| **Scaling with no bias** | Rejection sampling, no `% n` on raw bytes and no floats. Exactly uniform. |
| **Exact math** | RTP is a fraction (for example `167599133639/173822443520`), computed two **independent** ways: a full-cycle enumeration of every stop combination, and an analytic method from symbol counts. The two must match exactly. |
| **Free spins** | Retrigger and multiplier. RTP and variance come out exact via a branching-process formula, with no simulation needed. |
| **PAR sheet** | Generated automatically: RTP by component, hit frequency, σ, volatility index, win distribution, odds per symbol, scatter, reel strips. |
| **Simulation** | Plays rounds through the live engine and checks them against the exact math (z-test, confidence interval, per-reel stop uniformity). |
| **Statistical tests** | Chi-square, serial, gap, monobit, runs, permutation, birthday spacings. Can export raw output for Dieharder / NIST STS / TestU01. |
| **Audit log** | Hash-chained JSONL. Editing or deleting any record is detected. |
| **Choosing a jurisdiction** | Profiles for UKGC, Germany GGL, MGA, Curaçao, GENERIC, or your own. A compliance check runs, and the server refuses to start if anything fails. |
| **Max win cap** | Enforced in the engine, and the RTP after the cap is computed by FFT convolution (accurate to ~1e-12). |
| **Platform** | Idempotent wallet, recovery after a crash or wallet outage, game recall, sessions, provably fair seed rotation. |
| **Frontend** | Web UI that renders any game the server sends. It applies the jurisdiction's rules (min round duration, autoplay/turbo, LDW, net position, reality check) and verifies provably fair rounds in the browser. |

## Install

```bash
pip install -e ".[test]"
```

## slotengine: the mechanics engine (81/81 mechanics)

[`slotengine/`](slotengine/README.md) is a standalone engine for game rules:
- **Plugins:** every mechanic is a plugin attached to a pipeline hook and configured in JSON.
- **Events:** every round is a list of Stake-style events, used by the frontend, the books and the audit log.
- **Draws:** every random draw is recorded, so rounds can be replayed and verified.
- **Coverage:** **all 81 mechanics** in the studio catalogue: megaways, cluster, ways, lines in both directions, adjacent, cascade, every kind of wild, mystery/transform/upgrade/merge/split/clone/migrate, reel modifiers, Hold & Win, pick, wheel, ladder, survival, multi-stage, free spins with retrigger/upgrade/extension/countdown/choice/branching, bonus buy, gamble, jackpots and persistent progression.
- **Dev tools:** `new-game`, `new-mechanic`, `trace`, `simulate`, `tune`, `price`.

```bash
python -m slotengine catalogue
```

```bash
python -m slotengine trace slotengine/examples/coin_rush.json --seed 3
```

Examples: `slotengine/examples/` (Shifting Ways, Coin Rush, Cluster Mania 8x8,
Live Extras). The server plays them directly (products `*_mga`, `coin_rush_ukgc`),
including player decisions (`/api/decide`), player state and jackpot pools.

## Exporting a PAR sheet

A PAR sheet can be exported for any game (line, grid, engine) as **Excel, CSV (zip),
JSON, HTML or Markdown**. Line games use the exact math; grid and engine games use
Monte Carlo with a 99% CI, broken down by bet mode.

```bash
python -m slotmath par-export slotengine/examples/coin_rush.json PAR.xlsx PAR.html
```

On the server: `GET /api/par?product=<id>&format=xlsx`, or the links in the "Thông
tin pháp lý" tab. Samples: `docs/engine/PAR_*.xlsx|html|md`.

## Big boards (7x7, 8x8 …) and mechanics

A grid engine for any board size: **cluster pays, pay anywhere, ways, lines**,
with **cascade/tumble**, a cascade multiplier ladder (persistent through the
bonus), **multiplier symbols**, scatter, free spins (retrigger capped), and a win
cap.
- Math is **exact** when the board is enumerable. Otherwise it is **Monte Carlo**
  in parallel, with a 99% confidence interval.
- Demos: `games/cluster_7x7.json` (weighted fill + multipliers),
  `games/cluster_8x8.json` (reel strips + persistent multiplier).
- Mechanic coverage against the 81-entry catalogue:
  [`docs/MECHANICS.md`](docs/MECHANICS.md).

```bash
python -m slotmath analyze games/cluster_7x7.json --rounds 1000000 --out docs/PAR_cluster_7x7.md
```

## Choosing a provider: Stake Engine or another publisher

`providers/`: `stake_engine` (precomputed books), `own_rgs`, `aggregator`
(live RNG). Each product declares a `"provider"`, and the compliance check adds
that provider's rules. For Stake you can export books + LUT + index, validate them
against the approval requirements, and run a local Stake RGS emulator to test your
frontend. Details: [`docs/PROVIDERS.md`](docs/PROVIDERS.md).

```bash
python -m slotmath stake-export games/cluster_7x7.json out/stake --mode base --mode bonus:buy,cost=auto \
  --boost games/cluster_7x7_boost.json --target-rtp 0.96
```

```bash
python -m slotmath stake-rgs out/stake --frontend path/to/stake-frontend-build
```

## Import your own game (frontend + math) and run it locally

```bash
python -m slotmath run examples/lucky_fruits      # a folder or a .zip
```

A package contains `slotgame.json` + `math/` (JSON, CSV or Excel) + `frontend/`
(your static build). The engine recomputes the exact RTP and checks it against
the RTP the package states, runs the compliance check, then serves your
frontend at http://127.0.0.1:8000. Your frontend talks to the server through the
SDK at `/sdk/slotmath.js`. Details: [`docs/IMPORT.md`](docs/IMPORT.md).

## Run the game (frontend + server)

```bash
python -m slotmath serve --demo
```

Open http://127.0.0.1:8000, pick a product (game × jurisdiction) and play.
Details: [`docs/PLATFORM.md`](docs/PLATFORM.md).

## Usage

```bash
# Exact math + PAR sheet (full cycle of 33.5M combinations takes ~3s)
python -m slotmath analyze games/classic_5x3.json --out docs/PAR_classic_5x3.md --target 0.9642
```

```bash
# Monte Carlo through the live engine, compared with the exact math
python -m slotmath simulate games/classic_5x3.json --rounds 1000000
```

```bash
# Statistical test battery for the RNG
python -m slotmath rngtest --samples 1000000
```

```bash
# Export 100MB of raw RNG output for Dieharder
python -m slotmath export-rng rng.bin --bytes 100000000
```

```bash
dieharder -a -g 201 -f rng.bin
```

```bash
# Provably fair play with an audit log, then verify
python -m slotmath play games/classic_5x3.json --rounds 5 --client-seed my-seed --log audit.jsonl --show
```

```bash
python -m slotmath verify games/classic_5x3.json --server-seed <hex> --commitment <hash> --client-seed my-seed --nonce 0
```

```bash
python -m slotmath audit-verify audit.jsonl
```

```bash
# Jurisdictions, compliance checks, importing a new math model
python -m slotmath jurisdictions
```

```bash
python -m slotmath compliance products/*.json
```

```bash
python -m slotmath import-game my_game.json --jurisdiction UKGC --line-bets 1,2,5,10,25
```

```bash
# Hash of the source + config (build identification for the lab)
python -m slotmath manifest games/classic_5x3.json
```

## Demo game: `games/classic_5x3.json`

5x3, 20 lines, wild, scatter, and free spins (8/12/20 spins, x2, retrigger).

| | |
|---|---|
| Total RTP | **96.4197%** (`167599133639/173822443520`) |
| Base / Feature | 63.01% / 33.41% |
| Hit frequency | 44.43% |
| Free spins trigger | 1 in 39.7 |
| σ / VI(95%) | 3.74 / 7.33 |

See the full PAR sheet in [`docs/PAR_classic_5x3.md`](docs/PAR_classic_5x3.md).

## Designing a new game

Write a JSON config (see `games/classic_5x3.json`), then run `analyze`.
Validation rejects invalid configs: wrong line length, rows out of range, a
symbol that never appears on a strip, negative pays, a scatter inside the line
paytable, and so on. To tune the RTP, edit the strips or pays and run `analyze`
again. Each time is exact; there is no sampling error.

Units: `paytable` is a multiple of the **line bet**, and `scatter_pays` is a
multiple of the **total bet**. Money is always integers (minor units).

## Structure

```
slotmath/
  rng.py        SystemRNG, HmacStream, ProvablyFairSession, rejection sampling
  config.py     GameConfig + validation + fingerprint
  evaluator.py  evaluate a spin (the code used in live play)
  engine.py     play a round (base + free spins), settle, verify_round
  analysis.py   analytic RTP + full-cycle enumeration (numpy)
  gamemath.py   exact RTP/variance including the feature (branching process)
  par.py        PAR sheet generator
  simulate.py   Monte Carlo
  stats.py      statistical tests + RNG output export
  audit.py      hash-chained audit log
  capped.py     round-win distribution with a max win cap (FFT)
  jurisdiction.py  jurisdiction profiles, products, compliance check
  gameserver/   store (SQLite), wallet, service (round lifecycle, recovery), api (HTTP)
  package.py    import game packages (math JSON/CSV/Excel + frontend), zip safety
  grid.py       grid engine: cluster/anywhere/ways/lines, cascade, multiplier symbols
  gridmath.py   exact enumeration or parallel Monte Carlo for grid games
  providers.py  provider profiles + mechanic detection/gating
  stake.py      Stake Engine export (books, LUT, index), importance sampling, validation
  stake_rgs.py  local Stake RGS emulator
slotengine/     standalone mechanics engine (core, pays, runtime, mechanics/, sim, tune, par, catalogue, CLI)
frontend/       built-in UI + sdk.js (SDK for custom frontends) + pf-verify.js
examples/       lucky_fruits: example package (math in CSV, its own frontend on the SDK)
jurisdictions/  market profiles (JSON)
products/       game × jurisdiction × provider (JSON)
providers/      provider profiles (stake_engine, own_rgs, aggregator)
docs/
  RNG_DESIGN.md       RNG design: seeding, reseeding, period, prediction resistance
  OUTCOME_MAPPING.md  scaling spec, mapping from RNG value to stop to prize
  CERTIFICATION.md    submission checklist + open items
  PAR_classic_5x3.md  PAR sheet of the demo game
  PLATFORM.md         jurisdiction, wallet, recovery, frontend, API
  IMPORT.md           importing a package, CSV/Excel math formats, JS SDK
  PROVIDERS.md        choosing a provider, the Stake Engine flow, event payloads
  MECHANICS.md        the 81 mechanics, 81/81 built in slotengine
  engine/             PAR sheets of the engine examples (xlsx, html, md)
```

## Before submitting to the lab

See [`docs/CERTIFICATION.md`](docs/CERTIFICATION.md). The bundled
jurisdiction profiles have `verified: false`, so **confirm the values with the
regulator and the testing lab** before going live.
