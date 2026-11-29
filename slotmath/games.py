"""One entry point for every game type: classic line games, grid games and slotengine games."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Union

from .config import GameConfig
from .grid import GridConfig

AnyGame = Union[GameConfig, GridConfig, Any]
CACHE_DIR = Path(__file__).resolve().parent.parent / "math_cache"


def game_from_dict(d: dict[str, Any]) -> AnyGame:
    t = d.get("type")
    if t == "grid":
        return GridConfig.from_dict(d)
    if t == "engine":
        from slotengine import Game

        return Game(d)
    return GameConfig.from_dict(d)


def load_game(path: str | Path) -> AnyGame:
    with open(path, encoding="utf-8") as fh:
        return game_from_dict(json.load(fh))


def is_grid(cfg: AnyGame) -> bool:
    return getattr(cfg, "kind", "lines") == "grid"


def is_engine(cfg: AnyGame) -> bool:
    return getattr(cfg, "kind", "lines") == "engine"


def engine_math(cfg, rounds: int = 1_000_000, mode: str = "base", progress=None, use_cache: bool = True):
    """Monte Carlo stats for a slotengine game, cached per (fingerprint, mode)."""
    from slotengine.sim import EngineStats, simulate

    path = CACHE_DIR / f"{cfg.fingerprint()}.{mode}.json"
    if use_cache and path.exists():
        st = EngineStats(**json.loads(path.read_text()))
        if st.fingerprint == cfg.fingerprint() and st.rounds >= rounds:
            return st
    st = simulate(cfg, rounds, mode=mode, progress=progress)
    if use_cache:
        CACHE_DIR.mkdir(exist_ok=True)
        path.write_text(json.dumps(st.to_dict(), indent=1))
    return st


def compute_math(cfg: AnyGame, rounds: int = 1_000_000, progress=None, use_cache: bool = True):
    """GameMath (exact) for line games and enumerable grids; Monte Carlo stats otherwise."""
    if is_engine(cfg):
        return engine_math(cfg, rounds, progress=progress, use_cache=use_cache)
    if is_grid(cfg):
        from .gridmath import grid_math

        return grid_math(cfg, rounds=rounds, progress=progress, use_cache=use_cache)
    from .gamemath import GameMath

    return GameMath.compute(cfg, progress=progress)
