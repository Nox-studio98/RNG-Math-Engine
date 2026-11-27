# RNG design specification

Covers RNG source, seeding/reseeding, period, resistance to prediction and
manipulation, and how the RNG integrates with the game. Source: `slotmath/rng.py`.

## 1. Architecture

```
            ┌──────────────── live play ───────────────┐
 OS kernel  │ SystemRNG.randbelow(n)  ─┐                │
 CSPRNG ────┤                          ├─► draw_stops ─► evaluate_spin ─► settle (integers)
            │ HmacStream.randbelow(n) ─┘   (1 draw per reel, reel order)
            └─ provably-fair: HMAC-SHA256(server_seed, client_seed:nonce:block)
```

* The game requests exactly one integer per reel, `randbelow(len(strip))`, in
  reel order, for the base spin and for every free spin. Nothing else consumes
  RNG output.
* An outcome is fixed the moment the stops are drawn. Nothing in the code path
  (bet size, balance, session history, previous wins, the RTP running so far)
  can change or re-draw it. There is no "secondary decision" and no outcome
  adjustment. Near-misses are only what the reel strips naturally produce.

## 2. Mode A: `SystemRNG` (real-money, server-side)

| Property | Implementation |
|---|---|
| Source | Python `secrets.randbelow` → `os.urandom` → Linux `getrandom(2)` (kernel CSPRNG, ChaCha20-based) |
| Seeding | Done by the kernel from hardware/interrupt entropy. The application holds no seed and no user-space state. |
| Reseeding | Kernel reseeds continuously. No application action is needed. |
| Period | Not meaningful for a continuously reseeded CSPRNG. The underlying stream cipher state is 256-bit. |
| Prediction resistance | Output is computationally indistinguishable from random. No internal state is exposed to the application or to players. |
| Scaling | `secrets.randbelow` uses `getrandbits(k)` with rejection, so it has no modulo bias. |

Deployment requirements (operator):
* Run on a supported OS kernel (Linux ≥ 5.x recommended). Do not run in an
  environment where `getrandom` can block or fall back.
* If the jurisdiction or lab needs a hardware TRNG or a certified RNG module,
  wrap it in a class with the same `randbelow(n)` interface. The rest of the
  engine does not change.

## 3. Mode B: provably fair (`ProvablyFairSession`, `HmacStream`)

| Property | Implementation |
|---|---|
| Server seed | 32 bytes from `secrets.token_bytes` (OS CSPRNG) |
| Commitment | `SHA256(server_seed)` (hex), shown to the player **before** the client seed is accepted and before any round |
| Client seed | Chosen or changeable by the player after seeing the commitment, so the operator cannot pick a seed that suits a known client seed |
| Per-round stream | Block `b` = `HMAC-SHA256(key=server_seed, msg="{client_seed}:{nonce}:{b}")`, read as big-endian uint32 words |
| Nonce | Starts at 0 and increases by 1 per paid round. Free spins in a round keep reading the same stream. |
| Reveal | On seed rotation the server reveals `server_seed`. The player checks the hash and replays every round with `verify_round`. A revealed seed is never used again. |
| Period / capacity | Each round's stream holds 2^32 or more blocks of 8 words, far beyond any round's need (≈ 5 words per spin). Streams for different (client_seed, nonce) pairs are independent under the PRF assumption on HMAC-SHA256. |
| Prediction resistance | Without the 256-bit server seed, future outputs cannot be predicted (HMAC-SHA256 is a PRF). |

## 4. `DeterministicRNG` (test and simulation only)

This is the same HMAC construction with a public seed, so simulations and
regression tests use exactly the production sampling code. **Never use it for
live play.**

## 5. Integer scaling (no bias)

See `OUTCOME_MAPPING.md` §2.

## 6. Statistical evidence produced by this repository

* `python -m slotmath rngtest` runs chi-square uniformity at several ranges
  (2, 7, 32, 100, 256), serial pairs, gap, monobit, runs up/down, permutation
  (t = 3, 4) and Diehard birthday spacings.
* `python -m slotmath export-rng FILE --bytes N` writes raw output for external
  suites: `dieharder -a -g 201 -f FILE`, NIST SP 800-22 STS, TestU01 (file
  batteries). `--scaled N` writes scaled reel-stop values so the mapping itself
  can be tested.
* `python -m slotmath simulate` plays rounds through the live engine. It checks
  per-reel stop uniformity and that the simulated RTP is consistent with the
  exact RTP (z-test).
* `tests/test_rng.py::test_battery_detects_modulo_bias` shows the battery has
  the power to catch a classic scaling bug (`byte % n`).
