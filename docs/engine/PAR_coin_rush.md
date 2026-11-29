# PAR sheet — Coin Rush

- Fingerprint: `c51261fd405accf95d36f589400ec17b06321ea88ab1725b9e18ba08674b3cb5`
- Method: Monte Carlo through slotengine (Mersenne Twister randrange), 99% confidence intervals; decision policy {'*': 'first'}

## Summary

| Item | Value |
|---|---|
| Game | Coin Rush |
| Fingerprint (SHA-256) | c51261fd405accf95d36f589400ec17b06321ea88ab1725b9e18ba08674b3cb5 |
| Board | 5 reels x 3 rows |
| Total bet (credits) | 100 |
| Max win cap (x bet) | 2500 |
| RTP | 96.759817% |
| RTP 99% CI low | 94.895388% |
| RTP 99% CI high | 98.624246% |
| Rounds simulated | 1000000 |
| Hit frequency | 55.569100% |
| Standard deviation | 7.23769 |
| Volatility index (95%) | 14.1859 |
| Rounds for ±0.1% RTP at 99% | 347609707 |
| Base game RTP | 45.354943% |
| Feature RTP | 51.404874% |

## RTP by bet mode

| Mode | Cost (x bet) | Rounds | RTP | CI low | CI high | Hit rate | Std dev | Max seen (x cost) |
|---|---|---|---|---|---|---|---|---|
| base | 1 | 1000000 | 96.759817% | 94.895388% | 98.624246% | 55.569100% | 7.23769 | 1,330.38 |
| hold | 76 | 300000 | 95.310375% | 94.771645% | 95.849105% | 100.000000% | 1.14548 | 32.8947 |

## Features

| Feature | Rounds with feature | Frequency |
|---|---|---|
| coin_rush | 645 | 1 in 1,550.39 |
| temple | 843 | 1 in 1,186.24 |
| temple.stage1 | 843 | 1 in 1,186.24 |
| temple.stage2 | 406 | 1 in 2,463.05 |
| wheel | 15864 | 1 in 63.04 |
| jackpot MAJOR | 226 | 1 in 4,424.78 |
| jackpot MINI | 74 | 1 in 13,513.51 |

## Win distribution

| Win band (x bet) | Probability | Odds | RTP contribution |
|---|---|---|---|
| no win | 44.430900% | 1 in 2.25 | 0.000000% |
| (0, 1) | 39.883800% | 1 in 2.51 | 17.068237% |
| [1, 2) | 8.915700% | 1 in 11.22 | 12.128368% |
| [2, 5) | 5.099500% | 1 in 19.61 | 14.162943% |
| [5, 10) | 0.300500% | 1 in 332.78 | 1.824527% |
| [10, 20) | 0.650300% | 1 in 153.78 | 9.877292% |
| [20, 50) | 0.454700% | 1 in 219.93 | 14.001822% |
| [50, 100) | 0.215100% | 1 in 464.90 | 16.088667% |
| [100, 500) | 0.048300% | 1 in 2,070.39 | 10.719274% |
| [500, 1000) | 0.001100% | 1 in 90,909.09 | 0.755649% |
| [1000, 5000) | 0.000100% | 1 in 1,000,000.00 | 0.133038% |

## Paytable 1: lines

_credits_

| Symbol | 3 | 4 | 5 |
|---|---|---|---|
| A | 30 | 76 | 227 |
| K | 24 | 60 | 181 |
| Q | 18 | 45 | 121 |
| J | 15 | 36 | 91 |
| W |  |  | 756 |

## Base reels: symbol counts

| Symbol | Reel 1 | Reel 2 | Reel 3 | Reel 4 | Reel 5 |
|---|---|---|---|---|---|
| A | 4 | 4 | 4 | 4 | 5 |
| B | 1 | 1 | 1 | 1 | 1 |
| C | 4 | 4 | 4 | 4 | 4 |
| J | 4 | 4 | 4 | 5 | 4 |
| K | 5 | 5 | 4 | 4 | 4 |
| Q | 5 | 4 | 5 | 4 | 4 |
| W | 1 | 2 | 2 | 2 | 2 |
| Total | 24 | 24 | 24 | 24 | 24 |

## Base reels: strips

| Stop | Reel 1 | Reel 2 | Reel 3 | Reel 4 | Reel 5 |
|---|---|---|---|---|---|
| 0 | A | K | Q | J | A |
| 1 | K | Q | J | A | K |
| 2 | Q | J | A | K | Q |
| 3 | J | A | C | C | C |
| 4 | C | C | K | Q | J |
| 5 | A | K | Q | J | A |
| 6 | K | W | W | W | K |
| 7 | W | Q | J | A | W |
| 8 | Q | J | A | K | Q |
| 9 | J | B | B | B | B |
| 10 | C | C | C | C | C |
| 11 | B | A | K | Q | J |
| 12 | K | K | Q | J | A |
| 13 | A | Q | J | A | K |
| 14 | Q | J | C | C | C |
| 15 | J | C | A | K | Q |
| 16 | C | A | K | Q | J |
| 17 | K | K | Q | J | A |
| 18 | Q | J | J | A | K |
| 19 | J | Q | C | C | C |
| 20 | A | C | A | K | Q |
| 21 | C | A | K | Q | J |
| 22 | K | W | W | W | W |
| 23 | Q | K | Q | J | A |

## Mechanics

| Plugin | Catalogue | Stake Engine status |
|---|---|---|
| feat0.hold_and_win | #6 Hold & Win, #10 Progressive Jackpot, #78 Bonus Jackpot, #39 Symbol Upgrade, #35 Reel Expansion | ok |
| feat1.wheel | #66 Bonus Wheel, #73 Bonus Branching, #78 Bonus Jackpot | ok |
| feat2.multi_stage | #24 Multi-stage Bonus, #74 Bonus Fusion | ok |
| feat2.multi_stage.stage0 | #8 Pick & Win, #68 Bonus Pick, #81 Bonus Collection | ok |
| feat2.multi_stage.stage1 | #79 Bonus Survival | ok |

## Bet modes

| Mode | Cost | Starts | Award |
|---|---|---|---|
| base | 1 |  | "" |
| hold | 76 | coin_rush | {"6": 10, "7": 4, "8": 1} |
