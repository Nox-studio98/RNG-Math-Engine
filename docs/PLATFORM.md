# Platform: jurisdiction, wallet, recovery, frontend

## 1. Choosing a jurisdiction

```
jurisdictions/*.json   market profile (UKGC, DE_GGL, MGA, CW_CGA, GENERIC, or your own)
games/*.json           math model (strips, paytable, feature, max_win_x)
products/*.json        one game deployed in one jurisdiction: bet levels, RNG mode, UI options
```

A **profile** defines: `min_rtp`, `max_win_x`, `max_stake` (minor currency
units per round), `max_stake_by_age`, `min_round_ms`, `autoplay`, `turbo`,
`slam_stop`, `feature_buy`, `display_net_position`, `display_session_time`,
`no_ldw_celebration`, `display_rtp` and `reality_check_minutes`.

> ⚠️ Every bundled profile has `"verified": false`. The values are a starting
> point only. **Confirm them with the regulator and the testing lab** before
> going live, then set `verified: true`.

**The stricter setting always wins.** The effective setting is the stricter of
the product and the jurisdiction. For example, if the product turns autoplay on
but the jurisdiction bans it, autoplay is off. The minimum round duration is the
larger of the two values.

**Where each rule is enforced:**

| Rule | Server | Frontend |
|---|---|---|
| Min RTP, max win cap, max stake, autoplay/turbo flags | `check_compliance`: the server **refuses to start** on any FAIL | — |
| Stake limit (by age as well) | Returns 403 if the bet is outside the allowed levels | Only shows allowed levels |
| Minimum round duration | Returns 429 if a round starts before `min_round_ms` | The animation never ends early |
| Autoplay / turbo | — | Hidden when banned |
| No celebration when win ≤ bet (LDW) | — | No win popup |
| Net position and session clock | Returns `stats` | Shown in the header |
| Reality check | — | Popup every N minutes |
| Max win cap | The engine ends the round at the cap | Shows "MAX WIN" |

```bash
python -m slotmath jurisdictions
```

```bash
python -m slotmath compliance products/*.json
```

## 2. Importing a new math model

```bash
python -m slotmath import-game my_game.json --jurisdiction UKGC --line-bets 1,2,5,10,25
```

This command:
1. Validates the config and writes it in canonical form to `games/`.
2. Computes the exact math (full cycle, plus the cap if there is one) and
   writes `docs/PAR_<id>.md`.
3. Creates `products/<id>_<jurisdiction>.json`, dropping any bet level above
   the stake limit and inheriting the autoplay, turbo and min-round settings.
4. Runs the compliance check. It exits with code 1 if anything FAILs.

On the next server start, the new game shows up in the lobby automatically. The
frontend needs no changes, because the layout, strips, paytable and rules all
come from the server.

## 3. Wallet

`slotmath/gameserver/wallet.py` defines the `Wallet` interface: `balance`,
`debit`, `credit` and `rollback`. **Every call carries a `tx_id` and must be
idempotent**: calling again with the same `tx_id` must not move money twice.

* `LocalWallet` is a ledger in SQLite, used for demos and tests.
* To integrate with an operator's wallet (seamless wallet), write a class with
  those 4 methods that calls the operator's API. Raise `InsufficientFunds` when
  the balance is too low. On a timeout or network error, raise any other
  exception; the engine will retry with the same `tx_id`.

## 4. Round lifecycle and recovery

```
NEW ──debit OK──► DEBITED (outcome drawn + stored) ──credit OK──► COMPLETED
 └─ insufficient funds / debit error ──► VOID (debit rolled back; no outcome drawn)
```

* **The bet is debited before the outcome is drawn.** No outcome is ever drawn
  and then thrown away.
* **Crash after the debit, before the outcome**: on restart, `recover()` rolls
  back the debit and marks the round VOID.
* **Wallet down while paying the win**: the round stays DEBITED and its outcome
  is final. `recover()` retries the credit with the same `tx_id` at startup and
  before each spin. The player can't spin again until the win is paid (409).
* **Client disconnected mid-presentation**: `GET /api/session/<id>` returns
  `unfinished_round`, and the frontend replays it from the start ("Khôi phục ván
  chơi…") and then sends `ack`.
* **The client resends a request** (retry): with the same `request_id` the
  server returns the original round. There is no second bet.

## 5. Game recall

`GET /api/history?session_id=…` returns the player's last N rounds for that
product: base and free-spin windows, line wins, nonce/commitment and config
fingerprint. The frontend shows them in the "Lịch sử" tab. The audit log
(`audit.jsonl`, hash-chained) also records every round.

## 6. Provably fair in the frontend

The "Provably fair" tab shows the commitment, client seed and nonce. "Đổi seed"
reveals the old seed and creates a new commitment. "Xác minh mọi ván" recomputes
**right in the browser** (WebCrypto, `frontend/pf-verify.js`): the SHA-256 of
the seed against the commitment, every reel stop of the base spin and free
spins, the windows against the strips, and the number of free spins against the
award table.

## 7. Running it

```bash
python -m slotmath serve --demo              # http://127.0.0.1:8000
```

```bash
python -m slotmath serve products/classic_5x3_ukgc.json --db prod.db --audit audit.jsonl
```

`--demo` turns on the demo deposit button. In production, leave it off and use
the operator's wallet.

**Production**: put the server behind the operator's gateway (TLS, session
tokens from the operator, rate limiting). The `session_id` is a bearer secret.
The server only listens on `127.0.0.1` by default.

## 8. HTTP API

| Method | Path | Body / query |
|---|---|---|
| GET | `/api/products` | |
| POST | `/api/session` | `player_id, product_id, age?, client_seed?` |
| GET | `/api/session/<id>` | |
| POST | `/api/spin` | `session_id, line_bet, request_id` |
| POST | `/api/ack` | `session_id, round_id` |
| GET | `/api/history` | `session_id, limit` |
| POST | `/api/seed/rotate` | `session_id, client_seed?` |
| GET | `/api/seeds` | `session_id` |
| POST | `/api/demo/deposit` | `session_id, amount` (only with `--demo`) |

Errors are JSON `{error, code}`: 402 `insufficient_funds`, 403 `forbidden`, 404
`not_found`, 409 `round_pending`, 429 `min_round_duration`.
