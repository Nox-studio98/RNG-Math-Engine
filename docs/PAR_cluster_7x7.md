# PAR sheet — Crystal Clusters 7x7

- Config fingerprint (SHA-256): `1bd9a7321d202accc5019eba84dcc6abca13dce4d9b04cd3cd641df25da13528`
- Board: 7 columns x 7 rows; mechanic: cluster pays (min 5, 4-way adjacency)
- Fill: independent weighted draw per cell
- Cascade: on, multipliers [1]
- Total bet = 100 credits; all pays below are credits

## 1. Method

**Monte Carlo.** 1,000,000 complete rounds were played through the live engine (simulation RNG: Mersenne Twister, unbiased `randrange`, base seed 1, 58 s). The exact cycle is too large to enumerate. The 99% confidence interval of RTP is [95.2382%, 97.8199%] (±1.2908%).

Reproduce: `python -m slotmath analyze <game.json> --rounds 1000000 --seed 1`

## 2. Return to player

| Component | RTP |
|---|---|
| Base game (incl. cascades, scatter) | 43.3074% |
| Free-spin feature | 53.2216% |
| **Total (after cap)** | **96.5291% ± 1.2908%** (99%) |

## 3. Volatility and frequencies (per paid round, x total bet)

| Metric | Value |
|---|---|
| Hit frequency (win or feature) | 49.343% (1 in 2.03) |
| Standard deviation | 5.0110 |
| Volatility index (95%) | 9.822 |
| Feature trigger | 1 in 17.1 |
| Avg free spins per trigger | 15.62 |
| Avg paying cascades per base spin | 0.598 |
| Highest round win observed | 500.00x |
| Max win cap 500x reached | 2 times (1 in 500,000) |
| Rounds for ±0.1% RTP at 99% | 166,627,631 |

## 4. Round win distribution

| Win band (x bet) | Probability | RTP contribution |
|---|---|---|
| no win | 50.65660% | 0.0000% |
| (0, 1) | 38.27910% | 7.7059% |
| [1, 2) | 3.60100% | 5.1378% |
| [2, 5) | 3.14930% | 9.8945% |
| [5, 10) | 1.94700% | 13.7373% |
| [10, 20) | 1.18810% | 16.6102% |
| [20, 50) | 0.99350% | 29.4745% |
| [50, 100) | 0.15980% | 10.3884% |
| [100, 500) | 0.02540% | 3.4805% |
| [500, 1000) | 0.00020% | 0.1000% |

## 5. Base-game RTP by symbol (incl. cascade multipliers)

| Symbol | RTP contribution |
|---|---|
| L4 | 0.9659% |
| L3 | 0.7621% |
| L2 | 0.6939% |
| L1 | 0.6681% |
| H3 | 0.2905% |
| H2 | 0.2086% |
| H1 | 0.1527% |
| scatter pays | 13.4822% |

Paying cascades per base spin: 0: 53.572%, 1: 35.635%, 2: 8.669%, 3: 1.726%, 4: 0.327%, 5: 0.059%, 6: 0.011%, 7: 0.002%, 8: 0.000%

## 6. Paytable (credits; total bet = 100)

| Symbol | cluster size >= 5 | cluster size >= 8 | cluster size >= 12 | cluster size >= 16 | cluster size >= 20 |
|---|---|---|---|---|---|
| H1 | 29 | 87 | 290 | 870 | 2900 |
| H2 | 17 | 58 | 174 | 580 | 1450 |
| H3 | 12 | 35 | 116 | 348 | 870 |
| L1 | 6 | 17 | 58 | 174 | 435 |
| L2 | 4 | 14 | 44 | 145 | 348 |
| L3 | 3 | 12 | 29 | 116 | 290 |
| L4 | 3 | 9 | 23 | 87 | 232 |

- `W` is wild: it joins/substitutes for every paying symbol.
- `S` scatter, counted on the final board after cascades; pays (credits, highest tier <= count): {3: 100, 4: 500, 5: 2000}.
- Free spins: awards {3: 8, 4: 10, 5: 12}, wins x1, retrigger on, cascade multipliers [1].
- Max win 500x total bet per round; the round ends when reached.

## 7. Fill

| Symbol | Col 1 | Col 2 | Col 3 | Col 4 | Col 5 | Col 6 | Col 7 |
|---|---|---|---|---|---|---|---|
| H1 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| H2 | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| H3 | 6 | 6 | 6 | 6 | 6 | 6 | 6 |
| L1 | 9 | 9 | 9 | 9 | 9 | 9 | 9 |
| L2 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |
| L3 | 11 | 11 | 11 | 11 | 11 | 11 | 11 |
| L4 | 12 | 12 | 12 | 12 | 12 | 12 | 12 |
| M | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| S | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| W | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
