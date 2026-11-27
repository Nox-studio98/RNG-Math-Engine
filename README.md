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

## Install

```bash
pip install -e ".[test]"
```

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
docs/
  RNG_DESIGN.md       RNG design: seeding, reseeding, period, prediction resistance
  OUTCOME_MAPPING.md  scaling spec, mapping from RNG value to stop to prize
  CERTIFICATION.md    submission checklist + open items
  PAR_classic_5x3.md  PAR sheet of the demo game
```

## Before submitting to the lab

See [`docs/CERTIFICATION.md`](docs/CERTIFICATION.md). The main open item is
**choosing the target jurisdiction(s)**. That decides the min RTP, the max-win
cap, the RNG requirements and the applicable standard (GLI-19, GLI-11, UKGC,
MGA…).
