"""slotmath — fair RNG and exact, verifiable math for slot games."""

from .config import ConfigError, FreeSpins, GameConfig
from .engine import RoundOutcome, RoundResult, SlotGame, play_round, verify_round
from .gamemath import GameMath, analytic_rtp
from .rng import DeterministicRNG, HmacStream, ProvablyFairSession, SystemRNG, commitment

__all__ = [
    "ConfigError", "FreeSpins", "GameConfig",
    "RoundOutcome", "RoundResult", "SlotGame", "play_round", "verify_round",
    "GameMath", "analytic_rtp",
    "DeterministicRNG", "HmacStream", "ProvablyFairSession", "SystemRNG", "commitment",
]
__version__ = "0.1.0"
