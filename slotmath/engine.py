"""Live-play engine: draw stops from an RNG, evaluate, play features, pay in integer money units.

A *round* is one paid base spin plus every free spin it leads to. All spins in
a round draw from the same RNG stream in order, so a provably-fair round is
fully determined by (server_seed, client_seed, nonce).
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import GameConfig
from .evaluator import SpinOutcome, evaluate_spin
from .rng import RNG, HmacStream, ProvablyFairSession, SystemRNG, commitment, draw_stops

# Safety stop for the free-spin loop. With E[retriggers per spin] < 1 (enforced by
# GameMath) reaching it has negligible probability, but no loop is unbounded.
MAX_FREE_SPINS_PER_ROUND = 10_000


@dataclass(frozen=True)
class RoundOutcome:
    base: SpinOutcome
    free_spins: tuple[SpinOutcome, ...]
    multiplier: int
    capped: bool = False                 # safety stop on free-spin count (should never happen)
    cap_credits: int | None = None       # max win cap in credits, if the game has one
    log_lr: float = 0.0                  # importance sampling: log P_real(round) / P_sampled(round)

    @property
    def base_credits(self) -> int:
        return self.base.total_credits

    @property
    def free_credits(self) -> int:
        return self.multiplier * sum(s.total_credits for s in self.free_spins)

    @property
    def raw_credits(self) -> int:
        return self.base_credits + self.free_credits

    @property
    def max_win_reached(self) -> bool:
        return self.cap_credits is not None and self.raw_credits >= self.cap_credits

    @property
    def total_credits(self) -> int:
        """Total win in line-bet units (after the max win cap)."""
        if self.cap_credits is not None:
            return min(self.raw_credits, self.cap_credits)
        return self.raw_credits


def play_round(cfg: GameConfig, rng: RNG, free_cfg: GameConfig | None = None) -> RoundOutcome:
    if getattr(cfg, "kind", "lines") == "engine":  # slotengine game (decisions follow the game's policy here)
        from slotengine import play_round as engine_round

        return engine_round(cfg, rng, policy=cfg.policy or {"*": "first"})
    if getattr(cfg, "kind", "lines") == "grid":  # cluster / anywhere / ways / lines on a grid, with cascades
        from .grid import play_grid_round

        return play_grid_round(cfg, rng, free_cfg)  # type: ignore[arg-type]
    cap = cfg.cap_credits
    base = evaluate_spin(cfg, draw_stops(rng, cfg.reel_lengths))
    fs = cfg.free_spins
    if fs is None or (cap is not None and base.total_credits >= cap):
        return RoundOutcome(base, (), fs.multiplier if fs else 1, cap_credits=cap)
    free_cfg = free_cfg or cfg.free_game()
    remaining = fs.award(base.scatter_count)
    spins: list[SpinOutcome] = []
    capped = False
    won = base.total_credits
    while remaining > 0:
        if len(spins) >= MAX_FREE_SPINS_PER_ROUND:
            capped = True
            break
        remaining -= 1
        out = evaluate_spin(free_cfg, draw_stops(rng, free_cfg.reel_lengths))
        spins.append(out)
        won += fs.multiplier * out.total_credits
        if cap is not None and won >= cap:
            break  # max win reached: round ends, remaining free spins forfeited
        if fs.retrigger:
            remaining += fs.award(out.scatter_count)
    return RoundOutcome(base, tuple(spins), fs.multiplier, capped, cap)


@dataclass(frozen=True)
class RoundResult:
    outcome: RoundOutcome
    line_bet: int      # money in minor units (e.g. cents)
    total_bet: int
    win: int           # money in minor units
    nonce: int | None = None


class SlotGame:
    def __init__(self, cfg: GameConfig, rng: RNG | None = None):
        self.cfg = cfg
        self.free_cfg = cfg.free_game() if cfg.free_spins else None
        self.rng = rng or SystemRNG()

    def _settle(self, outcome: RoundOutcome, line_bet: int, nonce: int | None = None) -> RoundResult:
        return RoundResult(outcome, line_bet, line_bet * self.cfg.n_lines, outcome.total_credits * line_bet, nonce)

    @staticmethod
    def _check_bet(line_bet: int) -> None:
        if not isinstance(line_bet, int) or line_bet <= 0:
            raise ValueError("line_bet must be a positive integer (minor currency units)")

    def play(self, line_bet: int = 1) -> RoundResult:
        # The outcome is drawn independently of bet size, balance or history.
        self._check_bet(line_bet)
        return self._settle(play_round(self.cfg, self.rng, self.free_cfg), line_bet)

    def play_provably_fair(self, session: ProvablyFairSession, line_bet: int = 1) -> RoundResult:
        self._check_bet(line_bet)
        nonce, stream = session.spin_rng()
        return self._settle(play_round(self.cfg, stream, self.free_cfg), line_bet, nonce)


def verify_round(
    cfg: GameConfig,
    server_seed_hex: str,
    expected_commitment: str,
    client_seed: str,
    nonce: int,
) -> RoundOutcome:
    """Player-side check: recompute a provably-fair round from the revealed seed.

    Raises ValueError if the revealed seed does not match the published commitment.
    """
    seed = bytes.fromhex(server_seed_hex)
    if commitment(seed) != expected_commitment.lower():
        raise ValueError("server seed does not match commitment: result cannot be trusted")
    return play_round(cfg, HmacStream(seed, client_seed, nonce))
