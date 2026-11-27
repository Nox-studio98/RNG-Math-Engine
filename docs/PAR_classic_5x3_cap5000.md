# PAR sheet — Classic 5x3 - 20 lines (5000x cap)

- Config fingerprint (SHA-256): `c853fe5f05b00e428a2459d8237504820178cdfdac6fd2764349b719235a0f26`
- Layout: 5 reels x 3 rows, 20 paylines, reel lengths [32, 32, 32, 32, 32]
- Base-game cycle: 33,554,432 equally likely stop combinations

## 1. Return to player

| Component | RTP | Exact value |
|---|---|---|
| Base game (lines + scatter) | 63.0114% | `1321445/2097152` |
| Free-spin feature | 33.4083% | `29035582407/86911221760` |
| **Total** | **96.4197%** | `167599133639/173822443520` |
| Max win cap 5,000x: reduction | -0.000000% | numerical |
| **Total paid (after cap)** | **96.4197%** | `0.964197316781` |

Independent verification: analytic (symbol-count) RTP = `167599133639/173822443520` → **MATCH** with the full-cycle enumeration.

## 2. Volatility and frequencies (per paid round, x total bet)

| Metric | Value |
|---|---|
| Hit frequency (any win or feature) | 44.425% (1 in 2.25) |
| Standard deviation | 3.7394 |
| Max win cap | 5,000x total bet (P < 1e-14, below numerical precision) |
| Volatility index (95%, 1.96σ) | 7.3292 |
| Feature trigger | 1 in 39.73 |
| Avg free spins per trigger (incl. retriggers) | 10.5323 |
| Avg feature win per trigger | 13.2732x |
| Max single base spin win | 120.80x (1 in 16,777,216.00) |
| Rounds for ±0.1% RTP at 99% confidence | 92,787,107 |
| Rounds for ±0.5% RTP at 99% confidence | 3,711,485 |

## 3. Base spin win distribution (single spin, excluding feature continuation)

| Win band | Probability | Odds | RTP contribution |
|---|---|---|---|
| no win | 55.57477% | 1 in 1.80 | 0.0000% |
| (0, 1)x | 25.42969% | 1 in 3.93 | 11.7009% |
| [1, 2)x | 8.90073% | 1 in 11.24 | 12.2036% |
| [2, 5)x | 8.26983% | 1 in 12.09 | 22.4251% |
| [5, 10)x | 1.25961% | 1 in 79.39 | 8.3563% |
| [10, 20)x | 0.48775% | 1 in 205.02 | 5.7929% |
| [20, 50)x | 0.07076% | 1 in 1,413.18 | 2.1637% |
| [50, 100)x | 0.00667% | 1 in 14,993.04 | 0.3492% |
| [100, 500)x | 0.00018% | 1 in 550,072.66 | 0.0197% |

## 4. Line wins by symbol (per payline, base reels)

| Symbol | Count | Pay (x line bet) | Combos per line | Probability per line | RTP contribution |
|---|---|---|---|---|---|
| W | 5 | 1750 | 8 | 1 in 4,194,304.00 | 0.0417% |
| H1 | 5 | 700 | 568 | 1 in 59,074.70 | 1.1849% |
| W | 4 | 350 | 232 | 1 in 144,631.17 | 0.2420% |
| H2 | 5 | 280 | 1,968 | 1 in 17,050.02 | 1.6422% |
| H3 | 5 | 210 | 1,968 | 1 in 17,050.02 | 1.2317% |
| H1 | 4 | 140 | 5,336 | 1 in 6,288.31 | 2.2264% |
| M1 | 5 | 100 | 5,360 | 1 in 6,260.16 | 1.5974% |
| M2 | 5 | 80 | 5,360 | 1 in 6,260.16 | 1.2779% |
| H2 | 4 | 70 | 13,776 | 1 in 2,435.72 | 2.8739% |
| W | 3 | 70 | 2,992 | 1 in 11,214.72 | 0.6242% |
| H3 | 4 | 55 | 13,440 | 1 in 2,496.61 | 2.2030% |
| L1 | 5 | 55 | 5,280 | 1 in 6,355.01 | 0.8655% |
| L2 | 5 | 40 | 7,632 | 1 in 4,396.55 | 0.9098% |
| H1 | 3 | 35 | 39,424 | 1 in 851.12 | 4.1122% |
| L3 | 5 | 35 | 7,632 | 1 in 4,396.55 | 0.7961% |
| M1 | 4 | 35 | 28,512 | 1 in 1,176.85 | 2.9740% |
| M2 | 4 | 28 | 28,512 | 1 in 1,176.85 | 2.3792% |
| H2 | 3 | 20 | 82,944 | 1 in 404.54 | 4.9438% |
| H3 | 3 | 18 | 82,944 | 1 in 404.54 | 4.4495% |
| L1 | 4 | 18 | 28,512 | 1 in 1,176.85 | 1.5295% |
| L2 | 4 | 14 | 33,072 | 1 in 1,014.59 | 1.3799% |
| L3 | 4 | 10 | 33,072 | 1 in 1,014.59 | 0.9856% |
| M1 | 3 | 10 | 146,432 | 1 in 229.15 | 4.3640% |
| M2 | 3 | 8 | 146,432 | 1 in 229.15 | 3.4912% |
| L1 | 3 | 6 | 146,432 | 1 in 229.15 | 2.6184% |
| L2 | 3 | 5 | 176,384 | 1 in 190.24 | 2.6283% |
| L3 | 3 | 5 | 176,384 | 1 in 190.24 | 2.6283% |

Line hit probability per payline: 3.638%. Lines RTP 56.2007%, scatter RTP 6.8107% (base game, before feature).

## 5. Scatter distribution (base reels)

| Scatters | Combos | Probability | Pay (x total bet) | Free spins |
|---|---|---|---|---|
| 0 | 14,781,416 | 1 in 2.27 | 0 | 0 |
| 1 | 13,291,512 | 1 in 2.52 | 0 | 0 |
| 2 | 4,636,944 | 1 in 7.24 | 0 | 0 |
| 3 | 779,760 | 1 in 43.03 | 2 | 8 |
| 4 | 62,856 | 1 in 533.83 | 10 | 12 |
| 5 | 1,944 | 1 in 17,260.51 | 50 | 20 |

## 6. Reel strips and symbol counts

| Symbol | Reel 1 | Reel 2 | Reel 3 | Reel 4 | Reel 5 |
|---|---|---|---|---|---|
| L3 | 5 | 4 | 4 | 4 | 5 |
| L2 | 5 | 4 | 4 | 4 | 5 |
| H2 | 3 | 3 | 3 | 3 | 3 |
| M2 | 4 | 4 | 4 | 4 | 4 |
| W | 1 | 2 | 2 | 2 | 1 |
| M1 | 4 | 4 | 4 | 4 | 4 |
| S | 1 | 2 | 2 | 2 | 1 |
| L1 | 4 | 4 | 4 | 4 | 4 |
| H1 | 2 | 2 | 2 | 2 | 2 |
| H3 | 3 | 3 | 3 | 3 | 3 |
| **Total** | 32 | 32 | 32 | 32 | 32 |

- Reel 1 (stop 0 → 31): `L3 L2 H2 M2 W L3 M1 M2 S L2 L1 L3 H2 M2 H1 L1 L2 L3 M1 L1 H2 M2 L2 H3 H1 L1 H3 M1 L3 H3 L2 M1`
- Reel 2 (stop 0 → 31): `L1 S L2 M2 H3 M1 L3 M2 L2 L1 W S H1 L3 M2 L1 M1 H3 M2 W L3 H1 H2 L1 L2 M1 L3 H3 H2 M1 L2 H2`
- Reel 3 (stop 0 → 31): `L2 H1 L1 M1 H2 M2 W H3 H2 L2 M2 L3 H2 S H1 M1 H3 L2 L1 M1 L3 L1 M2 L3 S L1 L3 M1 W L2 H3 M2`
- Reel 4 (stop 0 → 31): `H2 M1 W M2 M1 L2 H3 L3 H1 M1 M2 L1 L3 L2 S W L1 H2 H3 L2 S L3 M1 L1 H3 M2 L2 L1 H2 L3 H1 M2`
- Reel 5 (stop 0 → 31): `L3 L2 H2 L1 M2 M1 L1 L2 W H2 H1 L2 L3 M1 S L1 H2 L2 M2 L3 H3 M2 L3 H3 M1 L3 L2 H1 L1 M1 M2 H3`

## 7. Paytable and rules

| Symbol | 1 of a kind | 2 of a kind | 3 of a kind | 4 of a kind | 5 of a kind |
|---|---|---|---|---|---|
| H1 | - | - | 35 | 140 | 700 |
| H2 | - | - | 20 | 70 | 280 |
| H3 | - | - | 18 | 55 | 210 |
| L1 | - | - | 6 | 18 | 55 |
| L2 | - | - | 5 | 14 | 40 |
| L3 | - | - | 5 | 10 | 35 |
| M1 | - | - | 10 | 35 | 100 |
| M2 | - | - | 8 | 28 | 80 |
| W | - | - | 70 | 350 | 1750 |

- Line pays are x line bet, left to right from reel 1, consecutive reels, highest win per line only.
- `W` is wild and substitutes for all symbols except `S`; a line pays the higher of the pure-wild win and the substituted win.
- `S` pays anywhere x total bet: {3: 2, 4: 10, 5: 50}.
- Free spins: awards {3: 8, 4: 12, 5: 20} by scatter count, all wins x2, retrigger on, played at the triggering bet.
- Max win: a round pays at most 5,000x total bet; when reached the round ends and remaining free spins are forfeited.
- Reel stop i shows strip[(i + row) mod length] on rows 0 (top) to rows-1.

## 8. Paylines (row index per reel, 0 = top)

- Line 1: [1, 1, 1, 1, 1]
- Line 2: [0, 0, 0, 0, 0]
- Line 3: [2, 2, 2, 2, 2]
- Line 4: [0, 1, 2, 1, 0]
- Line 5: [2, 1, 0, 1, 2]
- Line 6: [0, 0, 1, 2, 2]
- Line 7: [2, 2, 1, 0, 0]
- Line 8: [1, 0, 0, 0, 1]
- Line 9: [1, 2, 2, 2, 1]
- Line 10: [0, 1, 1, 1, 0]
- Line 11: [2, 1, 1, 1, 2]
- Line 12: [1, 0, 1, 2, 1]
- Line 13: [1, 2, 1, 0, 1]
- Line 14: [0, 1, 0, 1, 0]
- Line 15: [2, 1, 2, 1, 2]
- Line 16: [1, 1, 0, 1, 1]
- Line 17: [1, 1, 2, 1, 1]
- Line 18: [0, 0, 1, 0, 0]
- Line 19: [2, 2, 1, 2, 2]
- Line 20: [0, 2, 0, 2, 0]
