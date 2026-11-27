"""Random number generation for reel stops.

Requirements (in the spirit of GLI-19 / GLI-11 RNG clauses):

* **Unpredictable** — production draws come from the OS CSPRNG.
* **Uniform, no scaling bias** — integers in ``[0, n)`` are produced by
  rejection sampling, never by a bare ``x % n`` or float scaling.
* **Independent** — each reel stop is a separate draw; no draw depends on a
  previous outcome, bet size or balance.
* **Verifiable** (provably-fair mode) — the server commits to
  ``SHA256(server_seed)`` before play; after the seed is revealed anyone can
  recompute every stop from (server_seed, client_seed, nonce).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Protocol

_U32 = 1 << 32


class RNG(Protocol):
    def randbelow(self, n: int) -> int:
        """Uniform integer in [0, n)."""
        ...


class SystemRNG:
    """OS CSPRNG (``secrets`` -> ``os.urandom``). Use this for real-money play."""

    def randbelow(self, n: int) -> int:
        if n <= 0:
            raise ValueError("n must be positive")
        return secrets.randbelow(n)  # already unbiased (rejection on getrandbits)


class HmacStream:
    """Deterministic byte stream: HMAC-SHA256(key, f"{client_seed}:{nonce}:{block}").

    Unsigned 32-bit words are consumed in order; ``randbelow`` rejects words in the
    biased tail so every value in [0, n) has exactly the same probability.
    """

    def __init__(self, key: bytes, client_seed: str, nonce: int):
        if nonce < 0:
            raise ValueError("nonce must be non-negative")
        self._key = key
        self._prefix = f"{client_seed}:{nonce}:".encode()
        self._block = 0
        self._buf = b""
        self._pos = 0

    def _next_u32(self) -> int:
        if self._pos + 4 > len(self._buf):
            self._buf = hmac.new(self._key, self._prefix + str(self._block).encode(), hashlib.sha256).digest()
            self._block += 1
            self._pos = 0
        word = int.from_bytes(self._buf[self._pos:self._pos + 4], "big")
        self._pos += 4
        return word

    def randbelow(self, n: int) -> int:
        if not 0 < n <= _U32:
            raise ValueError("n must be in 1..2**32")
        limit = _U32 - (_U32 % n)  # largest multiple of n that fits in 32 bits
        while True:
            x = self._next_u32()
            if x < limit:
                return x % n


def commitment(server_seed: bytes) -> str:
    """Public hash of the server seed, published before any spin uses it."""
    return hashlib.sha256(server_seed).hexdigest()


def new_server_seed() -> bytes:
    return secrets.token_bytes(32)


class ProvablyFairSession:
    """One server seed shared by many spins; each spin uses the next nonce.

    Flow:
      1. Server creates the session and shows ``commitment`` to the player.
      2. Player sets (or accepts) ``client_seed``.
      3. Spin k uses nonce k — ``spin_rng()`` returns its stream.
      4. On seed rotation the server reveals ``server_seed``; the player checks
         ``SHA256(seed) == commitment`` and replays each spin with ``verify_spin``.
    """

    def __init__(self, client_seed: str, server_seed: bytes | None = None):
        self.server_seed = server_seed if server_seed is not None else new_server_seed()
        self.client_seed = client_seed
        self.commitment = commitment(self.server_seed)
        self.nonce = 0

    def spin_rng(self) -> tuple[int, HmacStream]:
        nonce = self.nonce
        self.nonce += 1
        return nonce, HmacStream(self.server_seed, self.client_seed, nonce)

    def reveal(self) -> str:
        """Hex server seed. Only call when rotating — never reuse it afterwards."""
        return self.server_seed.hex()


class DeterministicRNG:
    """Seeded, reproducible stream for simulations and regression tests.

    Built on the same HMAC construction as provably fair, so simulations exercise
    the exact production sampling code. Not for live play (the seed is known).
    """

    def __init__(self, seed: int | str | bytes):
        key = seed if isinstance(seed, bytes) else str(seed).encode()
        self._stream = HmacStream(key, "sim", 0)

    def randbelow(self, n: int) -> int:
        return self._stream.randbelow(n)


def draw_stops(rng: RNG, reel_lengths: tuple[int, ...] | list[int]) -> tuple[int, ...]:
    """One independent uniform stop per reel, drawn in reel order."""
    return tuple(rng.randbelow(n) for n in reel_lengths)
