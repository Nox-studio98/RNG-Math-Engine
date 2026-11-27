# Outcome mapping and scaling specification

## 1. RNG value → reel stop

For each reel `i` with strip length `L_i`, the engine draws
`stop_i = randbelow(L_i)` (uniform on `0..L_i-1`). Reels are drawn in order
1..R. Each draw is independent.

## 2. Scaling algorithm (rejection sampling)

`HmacStream.randbelow(n)` for `1 ≤ n ≤ 2^32`:

```
limit = 2^32 − (2^32 mod n)          # largest multiple of n ≤ 2^32
repeat:
    x = next uint32 from the stream
until x < limit
return x mod n
```

* Each residue `0..n−1` is produced by exactly `limit / n` values of `x`, so the
  result is exactly uniform: **zero bias**, not just a small bias.
* Discard probability per draw = `(2^32 mod n) / 2^32`, which is below 2^-16 for
  any n ≤ 65536. It is **0** whenever n is a power of two (for example, strips
  of 32).
* `SystemRNG` uses `secrets.randbelow`, which has the same guarantee
  (`getrandbits` + rejection).
* No floating point is used anywhere in outcome generation or evaluation.

Unit test: `tests/test_rng.py::test_rejection_sampling_boundary` checks that the
values just below `limit` are accepted and the values at or above it are
rejected.

## 3. Reel stop → visible window

Strips are circular. Reel `i` stopped at `s` shows `strip_i[(s + r) mod L_i]` on
row `r`, where row 0 is the top. Each of the `L_i` stops is equally likely, so
every symbol position on a strip lands on every row with probability `1 / L_i`.

## 4. Window → prize

`slotmath/evaluator.py`, rules restated in the PAR sheet §7:
* Line wins: left to right from reel 1, consecutive. The wild substitutes for
  everything except the scatter. Each line pays one win only, the higher of the
  pure-wild win and the substituted win. Pay = paytable × line bet.
* Scatter: total count anywhere in the window. Pay = scatter_pays[count] ×
  total bet.
* Free spins: `awards[count]` spins (retriggerable if configured), every win ×
  multiplier, same line bet.
* Money is integer minor units: `win = credits × line_bet`.

## 5. Traceability

* `GameConfig.fingerprint()` is the SHA-256 of the canonical config: strips,
  lines, pays and feature. It goes into every audit record and onto the PAR
  sheet.
* `python -m slotmath manifest games/*.json` prints the SHA-256 of every source
  file and config, plus a combined build hash, for the lab's build
  identification.
* Audit records (`slotmath/audit.py`) hold every reel stop of every spin in a
  round, so any round can be re-evaluated. Records are hash-chained so tampering
  can be detected.
