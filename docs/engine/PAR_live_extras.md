# PAR sheet — Live Extras

- Fingerprint: `175403f165b8d624b35fa5ce4f7dcab1789b19fcb08f0e433d2e51e14410051c`
- Method: Monte Carlo through slotengine (Mersenne Twister randrange), 99% confidence intervals; decision policy {'*': 'first', 'free_spins.choice': 'random', 'respin_offer.offer': 'no', 'gamble': 'collect', 'ladder.step': 'collect'}

## Summary

| Item | Value |
|---|---|
| Game | Live Extras |
| Fingerprint (SHA-256) | 175403f165b8d624b35fa5ce4f7dcab1789b19fcb08f0e433d2e51e14410051c |
| Board | 5 reels x 3 rows |
| Total bet (credits) | 20 |
| Max win cap (x bet) | 2000 |
| RTP | 98.333030% |
| RTP 99% CI low | 96.740551% |
| RTP 99% CI high | 99.925509% |
| Rounds simulated | 1000000 |
| Hit frequency | 81.716600% |
| Standard deviation | 6.18198 |
| Volatility index (95%) | 12.1167 |
| Rounds for ±0.1% RTP at 99% | 253598948 |
| Base game RTP | 41.883245% |
| Feature RTP | 56.449785% |

## RTP by bet mode

| Mode | Cost (x bet) | Rounds | RTP | CI low | CI high | Hit rate | Std dev | Max seen (x cost) |
|---|---|---|---|---|---|---|---|---|
| base | 1 | 1000000 | 98.333030% | 96.740551% | 99.925509% | 81.716600% | 6.18198 | 942.75 |

## Features

| Feature | Rounds with feature | Frequency |
|---|---|---|
| free_spins | 9566 | 1 in 104.54 |
| ladder | 10615 | 1 in 94.21 |
| vault | 32904 | 1 in 30.39 |
| jackpot GRAND | 6 | 1 in 166,666.67 |
| jackpot MINOR | 46 | 1 in 21,739.13 |

## Win distribution

| Win band (x bet) | Probability | Odds | RTP contribution |
|---|---|---|---|
| no win | 18.283400% | 1 in 5.47 | 0.000000% |
| (0, 1) | 67.535400% | 1 in 1.48 | 23.880470% |
| [1, 2) | 9.048200% | 1 in 11.05 | 12.024840% |
| [2, 5) | 2.717700% | 1 in 36.80 | 7.719585% |
| [5, 10) | 0.932100% | 1 in 107.28 | 6.594775% |
| [10, 20) | 0.718500% | 1 in 139.18 | 10.052085% |
| [20, 50) | 0.545800% | 1 in 183.22 | 16.723255% |
| [50, 100) | 0.155500% | 1 in 643.09 | 10.572765% |
| [100, 500) | 0.062100% | 1 in 1,610.31 | 9.970550% |
| [500, 1000) | 0.001300% | 1 in 76,923.08 | 0.794705% |

## Paytable 1: lines (both)

_credits_

| Symbol | 3 | 4 | 5 |
|---|---|---|---|
| A | 3 | 8 | 26 |
| K | 2 | 6 | 21 |
| Q | 2 | 5 | 16 |
| J | 1 | 4 | 13 |

## Base weights

| Symbol | Reel 1 | Reel 2 | Reel 3 | Reel 4 | Reel 5 |
|---|---|---|---|---|---|
| A | 6 | 6 | 6 | 6 | 6 |
| G | 1 | 1 | 1 | 1 | 1 |
| J | 9 | 9 | 9 | 9 | 9 |
| K | 7 | 7 | 7 | 7 | 7 |
| Q | 8 | 8 | 8 | 8 | 8 |
| S | 1 | 1 | 1 | 1 | 1 |
| W | 1 | 1 | 1 | 1 | 1 |

## Mechanics

| Plugin | Catalogue | Stake Engine status |
|---|---|---|
| feat0.free_spins | #7 Free Spins, #75 Bonus Retrigger, #76 Bonus Extension, #77 Bonus Multiplication, #70 Bonus Respins, #23 Feature Upgrade, #69 Bonus Upgrade, #80 Bonus Countdown, #72 Bonus Choice, #73 Bonus Branching, #74 Bonus Fusion | decision |
| feat1.pick | #8 Pick & Win, #68 Bonus Pick, #81 Bonus Collection | decision |
| feat2.ladder | #67 Bonus Ladder | forbidden |
| feat3.paid_respin | #31 Reel Respins | decision |
| round0.jackpot | #10 Progressive Jackpot, #78 Bonus Jackpot | forbidden |
| round1.gamble | #25 Gamble Feature, #67 Bonus Ladder | forbidden |
| base.mod0.collect | #20 Symbol Collection, #81 Bonus Collection, #26 Feature Meter / Charge Meter, #28 Persistent Progression | player_state |

## Bet modes

| Mode | Cost | Starts | Award |
|---|---|---|---|
| base | 1 |  | "" |
