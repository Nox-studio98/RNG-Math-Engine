"""One entry point for every game type: classic line games and grid games."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Union

from .config import GameConfig
from .grid import GridConfig

AnyGame = Union[GameConfig, GridConfig]


def game_from_dict(d: dict[str, Any]) -> AnyGame:
    return GridConfig.from_dict(d) if d.get("type") == "grid" else GameConfig.from_dict(d)


def load_game(path: str | Path) -> AnyGame:
    with open(path, encoding="utf-8") as fh:
        return game_from_dict(json.load(fh))


def is_grid(cfg: AnyGame) -> bool:
    return getattr(cfg, "kind", "lines") == "grid"


def compute_math(cfg: AnyGame, rounds: int = 1_000_000, progress=None, use_cache: bool = True):
    """GameMath (exact) for line games and enumerable grids; SimMath otherwise."""
    if is_grid(cfg):
        from .gridmath import grid_math

        return grid_math(cfg, rounds=rounds, progress=progress, use_cache=use_cache)
    from .gamemath import GameMath

    return GameMath.compute(cfg, progress=progress)
