import itertools
from pathlib import Path

import pytest

from slotmath.config import GameConfig

ROOT = Path(__file__).resolve().parent.parent


def tiny_dict(**over):
    d = {
        "name": "tiny",
        "rows": 2,
        "reels": [
            ["A", "W", "B", "S", "C", "A"],
            ["B", "A", "W", "C", "S", "B", "A"],
            ["C", "A", "B", "W", "A", "S", "B", "C"],
        ],
        "paylines": [[0, 0, 0], [1, 1, 1], [0, 1, 0], [1, 0, 1]],
        "paytable": {
            "W": {"2": 10, "3": 50},
            "A": {"2": 2, "3": 10},
            "B": {"2": 1, "3": 8},
            "C": {"3": 5},
        },
        "wild": "W",
        "scatter": "S",
        "scatter_pays": {"2": 1, "3": 5},
    }
    d.update(over)
    return d


@pytest.fixture
def tiny():
    return GameConfig.from_dict(tiny_dict())


@pytest.fixture(scope="session")
def classic():
    return GameConfig.load(ROOT / "games" / "classic_5x3.json")


def all_stops(cfg):
    return itertools.product(*(range(n) for n in cfg.reel_lengths))
