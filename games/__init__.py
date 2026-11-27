"""Los 5 minijuegos propios del control prototipo de 6 entradas (Parte F)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .base import PROTOTYPE_BUTTONS, BaseMiniGame, GameEvent
from .game_2048 import Game2048
from .pong import PongGame
from .scores import DEFAULT_SCORES_PATH, ScoreStore
from .snake import SnakeGame
from .sokoban import SOKOBAN_LEVELS, SokobanGame
from .tictactoe import TicTacToeGame


@dataclass(frozen=True)
class MiniGameDescriptor:
    """Metadatos de catálogo de un minijuego propio de MOVA."""

    id: str
    title: str
    description: str
    inputs_used: str
    score_key: str
    factory: Callable[..., BaseMiniGame]


MINIGAME_CATALOG: tuple[MiniGameDescriptor, ...] = (
    MiniGameDescriptor(
        id="snake",
        title="La culebrita (Snake)",
        description="Guía la culebrita para comer manzanas sin chocar.",
        inputs_used="↑ ↓ ← → + Start (pausa)",
        score_key="snake",
        factory=SnakeGame,
    ),
    MiniGameDescriptor(
        id="game_2048",
        title="2048",
        description="Desliza y fusiona fichas numéricas con gestos discretos.",
        inputs_used="↑ ↓ ← → + Start (pausa)",
        score_key="game_2048",
        factory=Game2048,
    ),
    MiniGameDescriptor(
        id="pong",
        title="Pong",
        description="Clásico de reacción vertical contra la CPU.",
        inputs_used="↑ ↓ + A (sacar) + Start (pausa)",
        score_key="pong",
        factory=PongGame,
    ),
    MiniGameDescriptor(
        id="sokoban",
        title="Sokoban",
        description="Empuja las cajas sobre las dianas luminosas en 10 niveles.",
        inputs_used="↑ ↓ ← → + A (reiniciar nivel) + Start",
        score_key="sokoban",
        factory=SokobanGame,
    ),
    MiniGameDescriptor(
        id="tictactoe",
        title="Tres en raya (Triqui)",
        description="3×3 contra CPU básica con confirmación manteniendo A (600 ms).",
        inputs_used="↑ ↓ ← → + Mantener A (600 ms) + Start",
        score_key="tictactoe",
        factory=TicTacToeGame,
    ),
)

__all__ = [
    "BaseMiniGame",
    "DEFAULT_SCORES_PATH",
    "Game2048",
    "GameEvent",
    "MINIGAME_CATALOG",
    "MiniGameDescriptor",
    "PROTOTYPE_BUTTONS",
    "PongGame",
    "SOKOBAN_LEVELS",
    "ScoreStore",
    "SnakeGame",
    "SokobanGame",
    "TicTacToeGame",
]
