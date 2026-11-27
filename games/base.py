"""Contrato común para los 5 minijuegos propios de MOVA (Parte F, F.3.1, R9.8).

Reglas cubiertas:
- R9.8 [C]: Los minijuegos NUNCA acceden a la cámara ni al reconocedor directamente.
  Reciben únicamente eventos lógicos de las 6 entradas del control prototipo.
- F.3.1 [C]: Contrato mínimo `reset()`, `handle_event(event)`, `update(dt)`, `draw(surface)`
  y atributos `score`, `score_key`, `game_over`.
- F.3.4 [C]: La pausa en todos los minijuegos se controla con `Start`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Literal

PROTOTYPE_BUTTONS = ("Arriba", "Abajo", "Izquierda", "Derecha", "A", "Start")


@dataclass(frozen=True)
class GameEvent:
    """Evento lógico de entrada enviado por SendInput/teclado o gestor de acciones."""

    kind: Literal["press", "release"]
    button: str


class BaseMiniGame(ABC):
    """Clase base abstracta de los 5 minijuegos propios de MOVA."""

    title: str = "Minijuego"
    subtitle: str = ""
    score_key: str = "minigame"
    controls_hint: str = "↑ ↓ ← → mover | Start pausa"

    def __init__(self) -> None:
        self.score: int = 0
        self.game_over: bool = False
        self.paused: bool = False
        self.status_message: str = ""

    def toggle_pause(self) -> None:
        """Alterna pausa excepto si la partida ya terminó (F.3.4)."""
        if not self.game_over:
            self.paused = not self.paused

    def set_hold_state(
        self, button: str, duration_ms: int, hold_confirm_ms: int = 600
    ) -> None:
        """Hook opcional para juegos que usan pulsación mantenida (R7.17, F.4)."""

    @abstractmethod
    def reset(self) -> None:
        """Reinicia la partida desde cero."""

    @abstractmethod
    def handle_event(self, event: GameEvent) -> None:
        """Procesa un evento lógico de entrada (press / release)."""

    @abstractmethod
    def update(self, dt: float) -> None:
        """Avanza la simulación del juego `dt` segundos."""

    @abstractmethod
    def draw(self, surface: Any, width: int = 640, height: int = 480) -> None:
        """Dibuja el estado actual del juego sobre `surface` (QPainter)."""
