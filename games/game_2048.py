"""Minijuego 2: 2048 — control ↑ ↓ ← → + Start (pausa).

Reglas cubiertas: F.2 #2 [C], F.3.1–F.3.4 [C], R9.8 [C].
Excelente para medir precisión de gestos discretos.
"""

from __future__ import annotations

import random
from typing import Any, Optional

from .base import BaseMiniGame, GameEvent

_TILE_COLORS: dict[int, tuple[str, str]] = {
    0: ("#1E293B", "#64748B"),
    2: ("#334155", "#F8FAFC"),
    4: ("#475569", "#F8FAFC"),
    8: ("#F97316", "#0F172A"),
    16: ("#EA580C", "#F8FAFC"),
    32: ("#EF4444", "#F8FAFC"),
    64: ("#DC2626", "#F8FAFC"),
    128: ("#EAB308", "#0F172A"),
    256: ("#CA8A04", "#F8FAFC"),
    512: ("#22C55E", "#0F172A"),
    1024: ("#0EA5E9", "#0F172A"),
    2048: ("#A855F7", "#F8FAFC"),
}


def _slide_and_merge_row(row: list[int]) -> tuple[list[int], int]:
    """Desliza una fila hacia la izquierda fusionando pares iguales una sola vez."""
    non_zero = [v for v in row if v != 0]
    merged: list[int] = []
    gained = 0
    idx = 0
    while idx < len(non_zero):
        if idx + 1 < len(non_zero) and non_zero[idx] == non_zero[idx + 1]:
            val = non_zero[idx] * 2
            merged.append(val)
            gained += val
            idx += 2
        else:
            merged.append(non_zero[idx])
            idx += 1
    while len(merged) < len(row):
        merged.append(0)
    return merged, gained


class Game2048(BaseMiniGame):
    """2048 clásico 4×4 controlado por las 4 direcciones y Start."""

    title = "2048"
    subtitle = "Combina fichas iguales hasta llegar a 2048"
    score_key = "game_2048"
    controls_hint = "↑ ↓ ← → deslizar fichas | A reiniciar al perder | Start pausa"

    def __init__(self, size: int = 4, rng: Optional[random.Random] = None) -> None:
        super().__init__()
        self.size = size
        self._rng = rng or random.Random()
        self.grid: list[list[int]] = []
        self.won: bool = False
        self.reset()

    def reset(self) -> None:
        self.grid = [[0] * self.size for _ in range(self.size)]
        self.score = 0
        self.game_over = False
        self.paused = False
        self.won = False
        self.status_message = ""
        self._spawn_tile()
        self._spawn_tile()

    def _spawn_tile(self) -> bool:
        empties = [
            (r, c)
            for r in range(self.size)
            for c in range(self.size)
            if self.grid[r][c] == 0
        ]
        if not empties:
            return False
        r, c = self._rng.choice(empties)
        self.grid[r][c] = 4 if self._rng.random() < 0.10 else 2
        return True

    def can_move(self) -> bool:
        for r in range(self.size):
            for c in range(self.size):
                val = self.grid[r][c]
                if val == 0:
                    return True
                if c + 1 < self.size and self.grid[r][c + 1] == val:
                    return True
                if r + 1 < self.size and self.grid[r + 1][c] == val:
                    return True
        return False

    def move(self, direction: str) -> bool:
        """Aplica un deslizamiento en `direction`. Devuelve True si el tablero cambió."""
        if self.game_over or self.paused:
            return False

        old = [row[:] for row in self.grid]
        gained = 0

        if direction == "Izquierda":
            for r in range(self.size):
                self.grid[r], pts = _slide_and_merge_row(self.grid[r])
                gained += pts
        elif direction == "Derecha":
            for r in range(self.size):
                rev, pts = _slide_and_merge_row(list(reversed(self.grid[r])))
                self.grid[r] = list(reversed(rev))
                gained += pts
        elif direction == "Arriba":
            for c in range(self.size):
                col = [self.grid[r][c] for r in range(self.size)]
                merged, pts = _slide_and_merge_row(col)
                gained += pts
                for r in range(self.size):
                    self.grid[r][c] = merged[r]
        elif direction == "Abajo":
            for c in range(self.size):
                col = [self.grid[r][c] for r in range(self.size - 1, -1, -1)]
                merged, pts = _slide_and_merge_row(col)
                gained += pts
                for idx, val in enumerate(merged):
                    self.grid[self.size - 1 - idx][c] = val
        else:
            return False

        if self.grid == old:
            return False

        self.score += gained
        if any(val >= 2048 for row in self.grid for val in row):
            self.won = True
            self.status_message = "¡Alcanzaste 2048! Puedes seguir jugando."

        self._spawn_tile()
        if not self.can_move():
            self.game_over = True
            self.status_message = "Sin movimientos disponibles."
        return True

    def handle_event(self, event: GameEvent) -> None:
        if event.kind != "press":
            return
        if event.button == "Start":
            if self.game_over:
                self.reset()
            else:
                self.toggle_pause()
            return
        if self.game_over:
            if event.button == "A":
                self.reset()
            return
        if self.paused:
            return
        if event.button in ("Arriba", "Abajo", "Izquierda", "Derecha"):
            self.move(event.button)

    def update(self, dt: float) -> None:
        # 2048 es 100 % dirigido por eventos discretos
        _ = dt

    def draw(self, surface: Any, width: int = 640, height: int = 480) -> None:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QBrush, QColor, QFont

        painter = surface
        painter.fillRect(0, 0, width, height, QColor("#0B1120"))

        margin_top = 56
        board_side = min(width - 48, height - margin_top - 24)
        ox = (width - board_side) // 2
        oy = margin_top + (height - margin_top - 24 - board_side) // 2

        # HUD
        painter.setPen(QColor("#F8FAFC"))
        painter.setFont(QFont("Segoe UI", 14, QFont.Bold))
        painter.drawText(ox, 34, f"2048  |  Puntos: {self.score}")
        if self.won and not self.game_over:
            painter.setPen(QColor("#4ADE80"))
            painter.setFont(QFont("Segoe UI", 10, QFont.Bold))
            painter.drawText(
                QRectF(ox, 16, board_side, 24), Qt.AlignRight | Qt.AlignVCenter, "¡META 2048!"
            )

        # Contenedor del tablero
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#0F172A")))
        painter.drawRoundedRect(QRectF(ox, oy, board_side, board_side), 14, 14)

        gap = 10
        cell = (board_side - gap * (self.size + 1)) / self.size

        for r in range(self.size):
            for c in range(self.size):
                val = self.grid[r][c]
                bg_hex, fg_hex = _TILE_COLORS.get(val, ("#EC4899", "#F8FAFC"))
                tx = ox + gap + c * (cell + gap)
                ty = oy + gap + r * (cell + gap)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QColor(bg_hex)))
                painter.drawRoundedRect(QRectF(tx, ty, cell, cell), 10, 10)
                if val > 0:
                    font_size = 24 if val < 100 else (20 if val < 1000 else 16)
                    painter.setPen(QColor(fg_hex))
                    painter.setFont(QFont("Segoe UI", font_size, QFont.Bold))
                    painter.drawText(
                        QRectF(tx, ty, cell, cell), Qt.AlignCenter, str(val)
                    )

        if self.paused or self.game_over:
            painter.fillRect(0, 0, width, height, QColor(10, 15, 30, 185))
            painter.setPen(QColor("#F8FAFC"))
            painter.setFont(QFont("Segoe UI", 24, QFont.Bold))
            painter.drawText(
                QRectF(0, height // 2 - 52, width, 42),
                Qt.AlignCenter,
                "PAUSA" if self.paused else "SIN MOVIMIENTOS",
            )
            painter.setPen(QColor("#CBD5E1"))
            painter.setFont(QFont("Segoe UI", 12))
            sub = (
                "Pulsa Start para continuar"
                if self.paused
                else f"Puntaje final: {self.score}. Pulsa A o Start para reiniciar."
            )
            painter.drawText(QRectF(24, height // 2, width - 48, 36), Qt.AlignCenter, sub)
