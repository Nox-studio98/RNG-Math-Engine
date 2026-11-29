"""slotengine: a standalone, plugin-based slot mechanics engine.

    from slotengine import Game, play_round
    game = Game(json.load(open("my_game.json")))
    result = play_round(game, rng)            # rng: anything with randbelow(n)
    result.events, result.total_credits

Mechanics are plugins (``slotengine.mechanics``) registered with ``@mechanic``; the
catalogue mapping is in ``slotengine.catalogue``. No dependency on any server, wallet,
provider or frontend: the slotmath platform and the Stake export are adapters on top.
"""

from .core import Board, Cell, Draws, EngineError, Table
from .runtime import PLUGINS, Game, NeedDecision, Plugin, RoundResult, mechanic, play_round
from . import mechanics  # noqa: F401  (registers the built-in plugins)

__all__ = ["Board", "Cell", "Draws", "EngineError", "Table", "PLUGINS", "Game", "NeedDecision", "Plugin",
           "RoundResult", "mechanic", "play_round"]
__version__ = "1.0.0"
