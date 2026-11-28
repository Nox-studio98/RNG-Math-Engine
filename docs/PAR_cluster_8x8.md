# PAR sheet — Deep Reef Clusters 8x8

- Config fingerprint (SHA-256): `0562c1ab218cd2192d6d04abc87f23d1b3bb22665e70fc19340dfe27560664b5`
- Board: 8 columns x 8 rows; mechanic: cluster pays (min 5, 4-way adjacency)
- Fill: reel strips [95, 95, 95, 95, 95, 95, 95, 95]
- Cascade: on, multipliers [1, 1, 2, 3, 5]
- Total bet = 100 credits; all pays below are credits

## 1. Method

**Monte Carlo.** 1,000,000 complete rounds were played through the live engine (simulation RNG: Mersenne Twister, unbiased `randrange`, base seed 1, 53 s). The exact cycle is too large to enumerate. The 99% confidence interval of RTP is [94.5155%, 97.0482%] (±1.2663%).

Reproduce: `python -m slotmath analyze <game.json> --rounds 1000000 --seed 1`

## 2. Return to player

| Component | RTP |
|---|---|
| Base game (incl. cascades, scatter) | 37.5271% |
| Free-spin feature | 58.2547% |
| **Total (after cap)** | **95.7818% ± 1.2663%** (99%) |

## 3. Volatility and frequencies (per paid round, x total bet)

| Metric | Value |
|---|---|
| Hit frequency (win or feature) | 63.339% (1 in 1.58) |
| Standard deviation | 4.9159 |
| Volatility index (95%) | 9.635 |
| Feature trigger | 1 in 33.8 |
| Avg free spins per trigger | 10.89 |
| Avg paying cascades per base spin | 0.907 |
| Highest round win observed | 205.43x |
| Max win cap 5,000x reached | 0 times (not observed) |
| Rounds for ±0.1% RTP at 99% | 160,359,502 |

## 4. Round win distribution

| Win band (x bet) | Probability | RTP contribution |
|---|---|---|
| no win | 36.66120% | 0.0000% |
| (0, 1) | 53.55250% | 20.4189% |
| [1, 2) | 5.53260% | 7.4154% |
| [2, 5) | 1.45390% | 4.1788% |
| [5, 10) | 0.62630% | 4.6443% |
| [10, 20) | 1.04530% | 15.2754% |
| [20, 50) | 0.90180% | 27.3674% |
| [50, 100) | 0.19900% | 13.1488% |
| [100, 500) | 0.02740% | 3.3328% |

## 5. Base-game RTP by symbol (incl. cascade multipliers)

| Symbol | RTP contribution |
|---|---|
| L3 | 7.9983% |
| L1 | 7.6048% |
| L4 | 6.1567% |
| L2 | 5.9136% |
| H3 | 3.3737% |
| H2 | 1.4687% |
| H1 | 0.1950% |
| scatter pays | 4.8164% |

Paying cascades per base spin: 0: 37.749%, 1: 41.360%, 2: 15.174%, 3: 4.315%, 4: 1.071%, 5: 0.263%, 6: 0.056%, 7: 0.010%, 8: 0.002%, 9: 0.001%

## 6. Paytable (credits; total bet = 100)

| Symbol | cluster size >= 5 | cluster size >= 8 | cluster size >= 12 | cluster size >= 16 | cluster size >= 20 |
|---|---|---|---|---|---|
| H1 | 137 | 411 | 1370 | 4110 | 13700 |
| H2 | 82 | 274 | 822 | 2740 | 6850 |
| H3 | 55 | 164 | 548 | 1644 | 4110 |
| L1 | 27 | 82 | 274 | 822 | 2055 |
| L2 | 21 | 68 | 206 | 685 | 1644 |
| L3 | 14 | 55 | 137 | 548 | 1370 |
| L4 | 14 | 41 | 110 | 411 | 1096 |

- `W` is wild: it joins/substitutes for every paying symbol.
- `S` scatter, counted on the final board after cascades; pays (credits, highest tier <= count): {3: 100, 4: 500, 5: 2000}.
- Free spins: awards {3: 8, 4: 10, 5: 12}, wins x1, retrigger on, cascade multipliers [1, 2, 3, 5, 8] (persist across free spins).
- Max win 5,000x total bet per round; the round ends when reached.

## 7. Fill

- Column 1 (95): `L4 L3 L2 L1 H1 H1 L3 L4 L3 L1 L4 L3 L1 L1 L1 L2 H3 L4 H2 L3 H3 L3 H3 L2 H3 L3 H2 L3 L4 H2 W L3 H1 H2 L2 L2 L4 L1 L4 H2 L3 L2 H2 L2 H1 L2 L1 L2 L1 W L2 L3 L4 L4 L3 S L1 L1 L4 L3 H1 L3 H2 L4 L1 L4 L1 H3 H2 L4 L4 L4 H3 L2 L4 L3 L2 L2 L3 H3 L4 L4 H3 L1 H3 L3 L2 L4 L3 H1 L4 H3 L2 L1 L2`
- Column 2 (95): `L2 L4 H3 H2 L1 L1 H3 H2 H1 H3 L4 L2 L1 L4 H1 H3 H2 L4 L2 L1 L2 L2 L4 H2 L4 L3 L4 L3 L3 L1 L1 L1 L4 L4 L1 L2 L2 L4 H3 H3 L3 W H3 L2 L3 L4 L4 L3 L1 L4 L3 L2 L3 L3 L2 H2 L4 H3 L4 L4 H1 L2 L3 L1 L3 L3 H2 L4 L2 L3 L4 L4 H1 L2 H3 L3 L3 H1 L1 L1 L4 L2 S H3 L2 W L3 H2 L1 L3 L3 L1 L2 H2 H1`
- Column 3 (95): `H2 H3 L1 L3 L2 L4 H3 L2 L2 L3 H1 L3 L3 L1 L4 H2 L4 L2 L1 L1 H1 L3 H2 L3 L3 L1 L2 S L3 H2 H1 L4 L3 L1 L4 L1 H3 H3 H3 L2 L3 W H2 L1 L2 L4 L2 L4 L3 L3 L3 L4 H2 W L4 L3 L2 L3 L4 H1 L4 H1 L1 L4 H3 L1 L4 H1 L2 L4 L2 L4 L4 L1 L2 L3 L4 L2 L1 H2 H3 L2 H3 H2 L3 L2 L4 L2 L4 H3 L1 L1 L4 L3 H3`
- Column 4 (95): `L3 L2 L1 L3 H3 H2 H1 L4 L3 L1 L1 L1 H2 L4 L4 L2 L1 L3 L4 H3 L4 W L1 H1 H2 L4 H3 L1 L3 H2 L2 L3 L2 L3 H2 L4 L3 H3 L2 L3 L2 L4 L2 W L4 L2 L2 H3 H3 L4 H3 L1 L4 L3 H3 L4 L3 H3 L1 H2 L4 H2 L1 L2 H1 L3 L4 H2 H1 L1 L1 H3 L3 L3 L4 L3 S L4 L4 L1 L2 L4 L3 L3 L4 L2 L2 L2 H1 L2 L1 L3 L4 H1 L2`
- Column 5 (95): `L4 L3 L2 W L3 L4 H3 L3 H3 L3 L1 L4 L4 H3 L1 H2 H3 L4 L3 H2 L3 H1 L2 H2 L3 H2 L1 H2 L4 H1 L3 H1 H3 L2 L3 L2 L4 L1 L1 L4 L4 L2 H2 L1 L4 L3 H3 L3 H3 L2 L4 L1 L1 S L2 L2 H2 L2 L4 H1 H3 L4 L2 L1 W L4 L4 H1 L1 L3 L2 L2 L3 L3 L3 L3 L1 H1 L2 L3 L2 L2 L4 H3 L4 L3 L1 L1 H2 L4 L4 L1 L2 L4 H3`
- Column 6 (95): `L1 L4 L4 H3 L2 H1 L2 L2 L4 S H3 H3 L3 L3 L4 L3 H2 H2 L1 L2 L4 H1 L4 H2 L4 L2 L3 L3 H3 L3 L2 L4 L1 L1 L1 L1 L1 H1 L2 L3 L2 L4 L1 L3 L3 L3 L4 L4 L3 L4 L1 L4 H3 L2 H2 L3 L4 L1 L2 H3 L3 L4 L1 H2 L1 W H3 L3 L3 L4 L3 H3 W L2 L2 H1 L4 L4 L4 H2 L1 L3 L2 H2 H3 L2 H1 L1 H3 L2 L2 L4 L3 H1 H2`
- Column 7 (95): `H3 L4 L2 L2 L3 L2 H2 L2 L2 L4 H1 W H2 H2 L3 L4 H3 L2 L1 L2 L3 L1 L4 L4 H2 H2 H1 L4 H1 L1 S L3 H1 L3 H3 L4 L3 L1 L4 L1 L4 L4 L1 H3 L1 L3 L1 L3 H3 W L3 L2 L1 L4 H1 L4 L4 H3 L2 L2 L2 L4 H3 L2 L3 H2 L4 L4 L1 L4 L3 L3 L3 L3 H2 L2 L3 L3 L2 L2 L1 L1 L4 L1 H3 L4 L4 H3 H3 L3 L2 L3 H1 H2 L1`
- Column 8 (95): `L1 H3 L2 L3 H2 H1 L4 L4 L2 L2 H2 L1 W H1 L2 H1 H2 L2 L1 L4 L4 L2 L4 L3 H3 L2 H3 H3 H3 L4 L3 L4 H2 L1 L4 L1 L2 L1 L2 L3 L3 L4 L4 H3 L2 L1 L3 L2 L4 H3 L4 H2 L3 L1 H1 L4 L2 L3 L3 L3 L3 H2 H3 L2 L1 H1 L1 L2 L1 L3 L3 H3 H1 L1 L4 L1 L4 W L1 L3 L3 H2 L2 L4 L2 L4 H3 L4 L4 S L3 H2 L3 L4 L3`
