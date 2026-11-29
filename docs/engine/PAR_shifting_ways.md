# PAR sheet — Shifting Ways

- Fingerprint: `eb56a5e698ecc2f7a4b8c000d910f422a1ed1600ea93aa41555ae1e084395f38`
- Method: Monte Carlo through slotengine (Mersenne Twister randrange), 99% confidence intervals; decision policy {'*': 'first'}

## Summary

| Item | Value |
|---|---|
| Game | Shifting Ways |
| Fingerprint (SHA-256) | eb56a5e698ecc2f7a4b8c000d910f422a1ed1600ea93aa41555ae1e084395f38 |
| Board | 6 reels x 7 rows (variable heights) |
| Total bet (credits) | 10000 |
| Max win cap (x bet) | 10000 |
| RTP | 0.953357 |
| RTP 99% CI low | 0.89213 |
| RTP 99% CI high | 1.01458 |
| Rounds simulated | 300000 |
| Hit frequency | 0.70865 |
| Standard deviation | 13.0183 |
| Volatility index (95%) | 25.5159 |
| Rounds for ±0.1% RTP at 99% | 1124608914 |
| Base game RTP | 0.104143 |
| Feature RTP | 0.849214 |

## RTP by bet mode

| Mode | Cost (x bet) | Rounds | RTP | CI low | CI high | Hit rate | Std dev | Max seen (x cost) |
|---|---|---|---|---|---|---|---|---|
| base | 1 | 300000 | 95.335708% | 89.213048% | 101.458368% | 70.865000% | 13.0183 | 980.54 |
| bonus | 103 | 300000 | 105.090178% | 104.629597% | 105.550758% | 99.999667% | 0.979311 | 14.7951 |

## Features

| Feature | Rounds with feature | Frequency |
|---|---|---|
| free_spins | 2709 | 1 in 110.74 |

## Win distribution

| Win band (x bet) | Probability | Odds | RTP contribution |
|---|---|---|---|
| no win | 29.135000% | 1 in 3.43 | 0.000000% |
| (0, 1) | 69.599667% | 1 in 1.44 | 7.095337% |
| [1, 2) | 0.323000% | 1 in 309.60 | 0.417563% |
| [2, 5) | 0.056000% | 1 in 1,785.71 | 0.158098% |
| [5, 10) | 0.015333% | 1 in 6,521.74 | 0.114796% |
| [10, 20) | 0.042000% | 1 in 2,380.95 | 0.646506% |
| [20, 50) | 0.255667% | 1 in 391.13 | 9.147325% |
| [50, 100) | 0.287667% | 1 in 347.62 | 20.571492% |
| [100, 500) | 0.277333% | 1 in 360.58 | 52.008512% |
| [500, 1000) | 0.008333% | 1 in 12,000.00 | 5.176078% |

## Paytable 1: ways

_credits_

| Symbol | 3 | 4 | 5 | 6 |
|---|---|---|---|---|
| H1 | 57 | 57 | 114 | 286 |
| H2 | 57 | 57 | 114 | 172 |
| H3 | 57 | 57 | 57 | 114 |
| L1 | 57 | 57 | 57 | 57 |
| L2 | 57 | 57 | 57 | 57 |
| L3 | 57 | 57 | 57 | 57 |
| L4 | 57 | 57 | 57 | 57 |

## Scatter pays (S)

| Count | Pay (credits) |
|---|---|
| 4 | 11441 |
| 5 | 57204 |
| 6 | 286019 |

## Base weights

| Symbol | Reel 1 | Reel 2 | Reel 3 | Reel 4 | Reel 5 | Reel 6 |
|---|---|---|---|---|---|---|
| H1 | 3 | 3 | 3 | 3 | 3 | 3 |
| H2 | 4 | 4 | 4 | 4 | 4 | 4 |
| H3 | 5 | 5 | 5 | 5 | 5 | 5 |
| L1 | 8 | 8 | 8 | 8 | 8 | 8 |
| L2 | 9 | 9 | 9 | 9 | 9 | 9 |
| L3 | 10 | 10 | 10 | 10 | 10 | 10 |
| L4 | 11 | 11 | 11 | 11 | 11 | 11 |
| S | 1 | 1 | 1 | 1 | 1 | 1 |
| W | 1 | 1 | 1 | 1 | 1 | 1 |
| X | 2 | 2 | 2 | 2 | 2 | 2 |

## Reel heights (weights)

| Rows | Reel 1 | Reel 2 | Reel 3 | Reel 4 | Reel 5 | Reel 6 |
|---|---|---|---|---|---|---|
| 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| 3 | 4 | 4 | 4 | 4 | 4 | 4 |
| 4 | 5 | 5 | 5 | 5 | 5 | 5 |
| 5 | 4 | 4 | 4 | 4 | 4 | 4 |
| 6 | 3 | 3 | 3 | 3 | 3 | 3 |
| 7 | 2 | 2 | 2 | 2 | 2 | 2 |

## Mechanics

| Plugin | Catalogue | Stake Engine status |
|---|---|---|
| feat0.free_spins | #7 Free Spins, #75 Bonus Retrigger, #76 Bonus Extension, #77 Bonus Multiplication, #70 Bonus Respins, #23 Feature Upgrade, #69 Bonus Upgrade, #80 Bonus Countdown, #72 Bonus Choice, #73 Bonus Branching, #74 Bonus Fusion | ok |
| base.mod0.mystery | #11 Mystery Symbols | ok |
| base.mod1.random_modifier | #29 Reel Modifier (umbrella) | ok |
| fs.free_spins.mod0.global_multiplier | #21 Progressive Multiplier | in_round |
| fs.free_spins.mod1.mystery | #11 Mystery Symbols | ok |

## Bet modes

| Mode | Cost | Starts | Award |
|---|---|---|---|
| base | 1 |  | "" |
| bonus | 103 | free_spins | {"10": 6, "15": 3, "20": 1} |
