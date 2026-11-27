# Certification submission guide

RNG and game certificates are issued by **independent testing laboratories
accredited to ISO/IEC 17025** for gaming, not by the regulator. Examples:
eCOGRA, Gaming Laboratories International (GLI), iTech Labs, Gaming Associates
(BMM Testlabs is another). The regulator in each target jurisdiction says which
labs and standards it accepts.

## 1. What the lab evaluates, and where it is in this repository

| Lab evaluates | Evidence here | Status |
|---|---|---|
| RNG source code and algorithm (PRNG/CSPRNG design) | `slotmath/rng.py`, `docs/RNG_DESIGN.md` | Ready |
| Seeding / reseeding, period, prediction and manipulation resistance | `docs/RNG_DESIGN.md` §2–3 | Ready (OS CSPRNG; HMAC-SHA256 for provably fair) |
| Scaling / outcome mapping (no bias) | `docs/OUTCOME_MAPPING.md`, `test_rejection_sampling_boundary` | Ready |
| Statistical randomness (Diehard-style, distribution checks) | `slotmath rngtest`, `slotmath export-rng` for the lab's own Dieharder / NIST STS / TestU01 runs | Ready. The lab will run its own suites on large samples (for example 10^8 to 10^9 values). |
| Reel mapping, paytable, feature logic | `slotmath/evaluator.py`, `slotmath/engine.py`, tests in `tests/test_math.py` | Ready for this game type (lines + scatter + free spins) |
| RTP accuracy | PAR sheet: exact rational RTP from full-cycle enumeration, cross-checked by an independent analytic method (must say MATCH). Monte Carlo through the live engine with a z-test. | Ready |
| Audit logs / game recall | `slotmath/audit.py` (hash-chained JSONL with every stop), `GET /api/history`, history panel in the frontend | Ready. Production should ship the audit log to WORM storage. |
| Jurisdictional rules | `jurisdictions/*.json`, `slotmath/jurisdiction.py`, `slotmath compliance`, enforcement table in `docs/PLATFORM.md` | Implemented. **Profile values must be confirmed** (`verified: false`). |
| Game recovery / interrupted rounds | `slotmath/gameserver/service.py` (round state machine, `recover()`), frontend replay | Ready |
| Max win cap | `max_win_x` in the game config, engine + `slotmath/capped.py` | Ready |

## 2. Submission package checklist

1. **Source code** of the RNG and game logic: this repository at a tagged
   commit.
2. **Build identification**: output of
   `python -m slotmath manifest games/<game>.json` (SHA-256 per file plus the
   combined BUILD hash). The lab records these values, and the production deploy
   must match them.
3. **Technical architecture document**: `docs/RNG_DESIGN.md`, plus the
   operator's platform diagram (wallet, game server, where the RNG runs, how the
   audit log is stored).
4. **Mathematical model / PAR sheet**:
   `python -m slotmath analyze games/<game>.json --out docs/PAR_<game>.md`.
5. **Outcome mapping / scaling spec**: `docs/OUTCOME_MAPPING.md`.
6. **Game rules / help screen text**: must match PAR sheet §7 exactly,
   including the RTP shown to players.
7. **RNG output samples** if the lab asks:
   `python -m slotmath export-rng sample.bin --bytes 1000000000`.
8. **Target jurisdiction(s) and standards**: for example GLI-19 (interactive
   gaming systems), GLI-11 (gaming devices), or local rules such as UKGC RTS or
   MGA. The lab confirms the exact versions.

## 3. Open items to decide before submission

* **Confirm jurisdiction profile values** with the regulator and the lab, then
  set `verified: true`. Add any rules the profile doesn't model yet (for
  example, ones specific to a market's licence conditions).
* **Operator wallet adapter**: implement the `Wallet` interface against the
  operator's API (idempotent by `tx_id`).
* **Operator authentication**: the server is meant to run behind the operator
  gateway (TLS, session tokens, rate limiting).
* **Hardware or certified RNG module**, if the jurisdiction requires one: wrap
  it with the same `randbelow(n)` interface.
* **Multiple RTP variants** (for example 94% / 96%): ship one config per
  variant. Each config has its own fingerprint and PAR sheet.
* **Runtime**: some labs prefer or require a compiled build. Python is fine as
  a reference implementation and math model. If production runs in another
  language, keep this engine as the oracle and compare outputs: same stops →
  same win.

## 4. Pre-submission self-check (run all; all must pass)

```bash
python -m pytest -q
python -m slotmath analyze games/classic_5x3.json --out docs/PAR_classic_5x3.md --target 0.9642 --tolerance 0.0001
python -m slotmath simulate games/classic_5x3.json --rounds 2000000
python -m slotmath rngtest --samples 1000000
python -m slotmath manifest games/classic_5x3.json
```
