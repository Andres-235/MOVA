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
import functools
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

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        orig_draw = cls.__dict__.get("draw")
        if (
            orig_draw is None
            or getattr(orig_draw, "__isabstractmethod__", False)
            or getattr(orig_draw, "_mova_overlay_wrapped", False)
        ):
            return

        @functools.wraps(orig_draw)
        def _wrapped_draw(
            self: BaseMiniGame, surface: Any, width: int = 640, height: int = 480
        ) -> None:
            was_paused = self.paused
            was_game_over = self.game_over
            if was_paused or was_game_over:
                # Ocultar temporalmente el texto nativo de PAUSA/VICTORIA/FIN para que solo se dibuje la tarjeta limpia
                self.paused = False
                self.game_over = False
                try:
                    orig_draw(self, surface, width, height)
                finally:
                    self.paused = was_paused
                    self.game_over = was_game_over
                self.draw_status_overlay(surface, width, height)
            else:
                orig_draw(self, surface, width, height)

        setattr(_wrapped_draw, "_mova_overlay_wrapped", True)
        cls.draw = _wrapped_draw  # type: ignore[method-assign]

    def draw_status_overlay(
        self, surface: Any, width: int = 640, height: int = 480
    ) -> None:
        """Dibuja un panel oscuro semitransparente redondeado detrás de PAUSA / FIN DE LA PARTIDA."""
        if not (self.game_over or self.paused):
            return
        if surface is None or not hasattr(surface, "drawRoundedRect"):
            return
        try:
            from PySide6.QtCore import QRectF, Qt
            from PySide6.QtGui import QBrush, QColor, QFont, QPen
        except Exception:
            return

        w = max(1.0, float(width))
        h = max(1.0, float(height))

        surface.save()
        try:
            # Oscurecimiento suave del tablero para aislar sprites subyacentes
            surface.fillRect(0, 0, int(w), int(h), QColor(10, 12, 18, 130))

            card_w = min(470.0, max(320.0, w * 0.64))
            card_h = 192.0 if self.game_over else 154.0
            card_x = (w - card_w) / 2.0
            card_y = (h - card_h) / 2.0
            card_rect = QRectF(card_x, card_y, card_w, card_h)

            # Tarjeta oscura semitransparente (~86% opacidad), radio 14 px, borde sutil
            surface.setBrush(QBrush(QColor(15, 19, 28, 220)))
            surface.setPen(QPen(QColor(148, 163, 184, 115), 1.5))
            surface.drawRoundedRect(card_rect, 14.0, 14.0)

            title_font = QFont("Segoe UI", 18, QFont.Bold)
            sub_font = QFont("Segoe UI", 11, QFont.DemiBold)
            hint_font = QFont("Segoe UI", 10, QFont.Bold)

            if self.game_over:
                surface.setFont(title_font)
                surface.setPen(QColor("#F8FAFC"))
                surface.drawText(
                    QRectF(card_x + 16, card_y + 18, card_w - 32, 36),
                    Qt.AlignCenter,
                    "FIN DE LA PARTIDA",
                )

                clean_msg = str(self.status_message or "").strip()
                if clean_msg and str(self.score) not in clean_msg:
                    sub_text = f"{clean_msg}\nPuntos: {self.score}"
                elif clean_msg:
                    sub_text = clean_msg
                else:
                    sub_text = f"Puntuación final: {self.score}"
                surface.setFont(sub_font)
                surface.setPen(QColor("#E2E8F0"))
                surface.drawText(
                    QRectF(card_x + 20, card_y + 58, card_w - 40, 56),
                    Qt.AlignCenter | Qt.TextWordWrap,
                    sub_text,
                )

                pill_rect = QRectF(card_x + 24, card_y + card_h - 54, card_w - 48, 36)
                surface.setBrush(QBrush(QColor(10, 132, 255, 44)))
                surface.setPen(QPen(QColor(96, 165, 250, 165), 1.2))
                surface.drawRoundedRect(pill_rect, 10.0, 10.0)
                surface.setFont(hint_font)
                surface.setPen(QColor("#E0F2FE"))
                surface.drawText(
                    pill_rect,
                    Qt.AlignCenter,
                    "↻  Pulsa A o Espacio para reiniciar",
                )
            else:
                surface.setFont(title_font)
                surface.setPen(QColor("#F8FAFC"))
                surface.drawText(
                    QRectF(card_x + 16, card_y + 18, card_w - 32, 38),
                    Qt.AlignCenter,
                    "PAUSA",
                )

                surface.setFont(sub_font)
                surface.setPen(QColor("#CBD5E1"))
                surface.drawText(
                    QRectF(card_x + 18, card_y + 60, card_w - 36, 26),
                    Qt.AlignCenter,
                    "Partida en pausa",
                )

                pill_rect = QRectF(card_x + 24, card_y + card_h - 50, card_w - 48, 34)
                surface.setBrush(QBrush(QColor(148, 163, 184, 34)))
                surface.setPen(QPen(QColor(148, 163, 184, 120), 1.0))
                surface.drawRoundedRect(pill_rect, 10.0, 10.0)
                surface.setFont(hint_font)
                surface.setPen(QColor("#E2E8F0"))
                surface.drawText(
                    pill_rect,
                    Qt.AlignCenter,
                    "▶  Pulsa Start o Enter para continuar",
                )
        finally:
            surface.restore()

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
