import os

import pytest

from slotmath.config import GameConfig
from slotmath.engine import SlotGame, verify_round
from slotmath.rng import DeterministicRNG, HmacStream, ProvablyFairSession, SystemRNG, commitment, draw_stops
from slotmath.stats import chi_square_uniform, run_battery

from conftest import tiny_dict


class _Words(HmacStream):
    def __init__(self, words):
        self._words = list(words)

    def _next_u32(self):
        return self._words.pop(0)


def test_rejection_sampling_boundary():
    n = 100
    limit = 2**32 - (2**32 % n)        # 4294967200
    assert _Words([limit - 1]).randbelow(n) == (limit - 1) % n
    # words >= limit are in the biased tail and must be discarded
    assert _Words([limit, 2**32 - 1, 7]).randbelow(n) == 7


@pytest.mark.parametrize("rng", [SystemRNG(), DeterministicRNG("x")])
def test_range(rng):
    for n in (1, 2, 3, 32, 1000, 2**32):
        for _ in range(200):
            assert 0 <= rng.randbelow(n) < n


def test_hmac_stream_deterministic_and_nonce_separated():
    a = [HmacStream(b"k", "c", 5).randbelow(1000) for _ in range(1)]
    b = [HmacStream(b"k", "c", 5).randbelow(1000) for _ in range(1)]
    assert a == b
    s1, s2 = HmacStream(b"k", "c", 5), HmacStream(b"k", "c", 6)
    assert [s1.randbelow(2**32) for _ in range(8)] != [s2.randbelow(2**32) for _ in range(8)]
    # crossing the 32-byte block boundary keeps working
    s = HmacStream(b"k", "c", 0)
    assert len({s.randbelow(2**32) for _ in range(100)}) == 100


def test_provably_fair_round_verifies():
    cfg = GameConfig.from_dict(tiny_dict(free_spins={"awards": {"2": 2}, "multiplier": 2}))
    game = SlotGame(cfg)
    sess = ProvablyFairSession("player-seed")
    played = [game.play_provably_fair(sess, line_bet=5) for _ in range(30)]
    seed = sess.reveal()
    assert commitment(bytes.fromhex(seed)) == sess.commitment
    for r in played:
        replay = verify_round(cfg, seed, sess.commitment, "player-seed", r.nonce)
        assert replay == r.outcome
        assert r.win == replay.total_credits * 5
    with pytest.raises(ValueError, match="commitment"):
        verify_round(cfg, os.urandom(32).hex(), sess.commitment, "player-seed", 0)


def test_battery_passes_good_rng():
    results = run_battery(DeterministicRNG("battery"), samples=50_000)
    assert sum(not r.passed(0.001) for r in results) <= 1


class _ModuloBiasRNG:
    """What NOT to do: one random byte mod n."""

    def randbelow(self, n):
        return os.urandom(1)[0] % n


def test_battery_detects_modulo_bias():
    xs = [_ModuloBiasRNG().randbelow(100) for _ in range(50_000)]
    assert chi_square_uniform(xs, 100).p_value < 1e-6


def test_draw_stops_one_per_reel():
    rng = DeterministicRNG(1)
    stops = draw_stops(rng, (5, 6, 7))
    assert len(stops) == 3 and all(0 <= s < n for s, n in zip(stops, (5, 6, 7)))


def test_bet_must_be_positive_int(tiny):
    g = SlotGame(tiny)
    for bad in (0, -1, 1.5):
        with pytest.raises(ValueError):
            g.play(bad)
