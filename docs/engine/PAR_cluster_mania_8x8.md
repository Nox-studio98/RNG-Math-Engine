# PAR sheet — Cluster Mania 8x8

- Fingerprint: `d5e0eb844a4168a339cb93a2aa144520cf0c9b1832e662495f7f7d4161d5a26c`
- Method: Monte Carlo through slotengine (Mersenne Twister randrange), 99% confidence intervals; decision policy {'*': 'first'}

## Summary

| Item | Value |
|---|---|
| Game | Cluster Mania 8x8 |
| Fingerprint (SHA-256) | d5e0eb844a4168a339cb93a2aa144520cf0c9b1832e662495f7f7d4161d5a26c |
| Board | 8 reels x 8 rows |
| Total bet (credits) | 100 |
| Max win cap (x bet) | 5000 |
| RTP | 94.673787% |
| RTP 99% CI low | 90.338071% |
| RTP 99% CI high | 99.009503% |
| Rounds simulated | 300000 |
| Hit frequency | 66.230000% |
| Standard deviation | 9.21883 |
| Volatility index (95%) | 18.0689 |
| Rounds for ±0.1% RTP at 99% | 563952959 |
| Base game RTP | 21.268697% |
| Feature RTP | 73.405090% |

## RTP by bet mode

| Mode | Cost (x bet) | Rounds | RTP | CI low | CI high | Hit rate | Std dev | Max seen (x cost) |
|---|---|---|---|---|---|---|---|---|
| base | 1 | 300000 | 94.673787% | 90.338071% | 99.009503% | 66.230000% | 9.21883 | 1,326.73 |
| bonus | 19 | 300000 | 99.075432% | 97.920773% | 100.230092% | 99.993667% | 2.4551 | 218.868 |

## Features

| Feature | Rounds with feature | Frequency |
|---|---|---|
| free_spins | 12445 | 1 in 24.11 |

## Win distribution

| Win band (x bet) | Probability | Odds | RTP contribution |
|---|---|---|---|
| no win | 33.770000% | 1 in 2.96 | 0.000000% |
| (0, 1) | 59.174667% | 1 in 1.69 | 7.202123% |
| [1, 2) | 2.001000% | 1 in 49.98 | 2.704310% |
| [2, 5) | 1.865667% | 1 in 53.60 | 5.868117% |
| [5, 10) | 1.183000% | 1 in 84.53 | 8.385650% |
| [10, 20) | 0.977000% | 1 in 102.35 | 13.732010% |
| [20, 50) | 0.722333% | 1 in 138.44 | 21.864423% |
| [50, 100) | 0.201000% | 1 in 497.51 | 13.526163% |
| [100, 500) | 0.100667% | 1 in 993.38 | 18.122847% |
| [500, 1000) | 0.004000% | 1 in 25,000.00 | 2.492363% |
| [1000, 5000) | 0.000667% | 1 in 150,000.00 | 0.775780% |

## Paytable 1: cluster

_credits_

| Symbol | 5 | 8 | 12 | 16 | 20 |
|---|---|---|---|---|---|
| H1 | 6 | 17 | 57 | 172 | 573 |
| H2 | 4 | 11 | 34 | 115 | 286 |
| H3 | 3 | 9 | 23 | 72 | 172 |
| L1 | 1 | 4 | 11 | 34 | 86 |
| L2 | 1 | 3 | 9 | 29 | 72 |
| L3 | 1 | 3 | 7 | 23 | 57 |
| L4 | 1 | 2 | 6 | 17 | 43 |

## Scatter pays (S)

| Count | Pay (credits) |
|---|---|
| 3 | 29 |
| 4 | 143 |
| 5 | 573 |

## Base weights

| Symbol | Reel 1 | Reel 2 | Reel 3 | Reel 4 | Reel 5 | Reel 6 | Reel 7 | Reel 8 |
|---|---|---|---|---|---|---|---|---|
| H1 | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| H2 | 8 | 8 | 8 | 8 | 8 | 8 | 8 | 8 |
| H3 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |
| L1 | 14 | 14 | 14 | 14 | 14 | 14 | 14 | 14 |
| L2 | 16 | 16 | 16 | 16 | 16 | 16 | 16 | 16 |
| L3 | 18 | 18 | 18 | 18 | 18 | 18 | 18 | 18 |
| L4 | 20 | 20 | 20 | 20 | 20 | 20 | 20 | 20 |
| M | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| S | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| W | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |

## Mechanics

| Plugin | Catalogue | Stake Engine status |
|---|---|---|
| feat0.free_spins | #7 Free Spins, #75 Bonus Retrigger, #76 Bonus Extension, #77 Bonus Multiplication, #70 Bonus Respins, #23 Feature Upgrade, #69 Bonus Upgrade, #80 Bonus Countdown, #72 Bonus Choice, #73 Bonus Branching, #74 Bonus Fusion | ok |
| base.mod0.split | #42 Symbol Split, #27 Split Symbols | ok |
| base.mod1.upgrade | #39 Symbol Upgrade | ok |
| base.mod2.evolve | #45 Symbol Evolution | in_round |
| fs.free_spins.mod0.walking | #15 Walking Wild, #16 Shifting Symbols | in_round |
| fs.free_spins.mod1.sticky | #14 Sticky Symbols, #9 Wild / Expanding Wild / Sticky Wild | in_round |
| fs.free_spins.mod2.win_streak | #65 Win Streak | in_round |

## Bet modes

| Mode | Cost | Starts | Award |
|---|---|---|---|
| base | 1 |  | "" |
| bonus | 19 | free_spins | {"8": 6, "10": 3, "12": 1} |
