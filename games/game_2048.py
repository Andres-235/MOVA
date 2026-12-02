"""Minijuego 2: 2048 — control ↑ ↓ ← → + Start (pausa).

Reglas cubiertas: F.2 #2 [C], F.3.1–F.3.4 [C], R9.8 [C].
Excelente para medir precisión de gestos discretos.
"""

from __future__ import annotations

import math
import random
from typing import Any, Optional

from .base import (
    GAME_VARIANT_STANDARD,
    BaseMiniGame,
    GameEvent,
    MenuOption,
)

SIZE_CLASSIC_4X4 = "classic_4x4"
SIZE_WIDE_5X5 = "wide_5x5"
VICTORY_CONTINUE_INFINITE = "continue_infinite"
VICTORY_FINISH_MATCH = "finish_match"

_2048_SIZE_MENU_OPTIONS: tuple[MenuOption, ...] = (
    MenuOption(
        SIZE_CLASSIC_4X4,
        "Clásico (4×4)",
        "Tablero clásico de 4×4 casillas con deshacer y modo infinito",
    ),
    MenuOption(
        SIZE_WIDE_5X5,
        "Amplio (5×5)",
        "Tablero amplio de 5×5 con más espacio para cadenas largas",
    ),
)

_2048_VICTORY_MENU_OPTIONS: tuple[MenuOption, ...] = (
    MenuOption(
        VICTORY_CONTINUE_INFINITE,
        "Continuar hacia 4096+",
        "Sigue jugando en modo infinito sin detener la partida",
    ),
    MenuOption(
        VICTORY_FINISH_MATCH,
        "Terminar partida",
        "Finaliza la partida conservando tu puntuación",
    ),
)

# Paleta clásica (congelada para variante Estándar)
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

# Paleta cálida progresiva de alto contraste (variante Extendido)
_EXTENDED_TILE_COLORS: dict[int, tuple[str, str]] = {
    0: ("#332C28", "#786E68"),
    2: ("#FAF3E8", "#2B2118"),
    4: ("#F3E0C2", "#2B2118"),
    8: ("#F5AE65", "#1E1308"),
    16: ("#EE8340", "#FFFFFF"),
    32: ("#E45D3A", "#FFFFFF"),
    64: ("#CF392C", "#FFFFFF"),
    128: ("#EECA52", "#1F1606"),
    256: ("#E6B42E", "#1F1606"),
    512: ("#DC9A18", "#FFFFFF"),
    1024: ("#C7790E", "#FFFFFF"),
    2048: ("#F59E0B", "#1A0F04"),
    4096: ("#B45309", "#FFFFFF"),
    8192: ("#9A3412", "#FFFFFF"),
}


def _slide_and_merge_row_detailed(row: list[int]) -> tuple[list[int], int, list[int]]:
    """Desliza una fila hacia la izquierda y devuelve `(fila, puntos, indices_fusionados)`."""
    non_zero = [v for v in row if v != 0]
    merged: list[int] = []
    merged_indices: list[int] = []
    gained = 0
    idx = 0
    while idx < len(non_zero):
        if idx + 1 < len(non_zero) and non_zero[idx] == non_zero[idx + 1]:
            val = non_zero[idx] * 2
            merged_indices.append(len(merged))
            merged.append(val)
            gained += val
            idx += 2
        else:
            merged.append(non_zero[idx])
            idx += 1
    while len(merged) < len(row):
        merged.append(0)
    return merged, gained, merged_indices


def _slide_and_merge_row(row: list[int]) -> tuple[list[int], int]:
    """Desliza una fila hacia la izquierda fusionando pares iguales una sola vez."""
    merged, gained, _ = _slide_and_merge_row_detailed(row)
    return merged, gained


class Game2048(BaseMiniGame):
    """2048 clásico 4×4 (Estándar) y 4×4/5×5 con deshacer y modo infinito (Extendido)."""

    title = "2048"
    subtitle = "Combina fichas iguales hasta llegar a 2048"
    score_key = "game_2048"
    controls_hint = "↑ ↓ ← → deslizar fichas | A reiniciar al perder | Start pausa"
    MAX_UNDOS: int = 3
    MERGE_PULSE_DURATION_S: float = 0.22

    def __init__(
        self,
        size: int = 4,
        rng: Optional[random.Random] = None,
        variant: str = GAME_VARIANT_STANDARD,
        hold_confirm_ms: int = 600,
    ) -> None:
        super().__init__(variant=variant, hold_confirm_ms=hold_confirm_ms)
        self.size = int(size)
        if not self.is_extended_variant():
            self.size = int(size)
        self._rng = rng or random.Random()
        self.grid: list[list[int]] = []
        self.won: bool = False
        self.infinite_mode: bool = False
        self.victory_prompt_active: bool = False
        self.best_session_score: int = 0
        self.max_undos: int = self.MAX_UNDOS if self.is_extended_variant() else 0
        self.undos_remaining: int = self.max_undos
        self._undo_history: list[tuple[list[list[int]], int, bool, bool]] = []
        self._undo_holding_a: bool = False
        self._undo_hold_elapsed_ms: float = 0.0
        self._undo_hold_consumed: bool = False
        self._merge_pulses: dict[tuple[int, int], float] = {}
        self._internal_menu_kind: str = "size"
        self.reset()
        self._update_session_metadata()
        if self.is_extended_variant():
            self.open_internal_menu()

    @property
    def max_tile(self) -> int:
        return max((val for row in self.grid for val in row), default=0)

    @property
    def undo_hold_progress(self) -> float:
        if (
            not self.is_extended_variant()
            or not self._undo_holding_a
            or self._undo_hold_consumed
        ):
            return 0.0
        return min(1.0, self._undo_hold_elapsed_ms / float(max(100, self.hold_confirm_ms)))

    def get_internal_menu_title(self) -> str:
        if self._internal_menu_kind == "victory":
            return "¡Alcanzaste 2048!"
        return "2048 — Tamaño del tablero"

    def get_internal_menu_subtitle(self) -> str:
        if self._internal_menu_kind == "victory":
            return f"Puntos: {self.score}  ·  Elige si quieres continuar hacia 4096+"
        return "Elige el tamaño del tablero para comenzar"

    def get_internal_menu_options(self) -> tuple[MenuOption, ...]:
        if not self.is_extended_variant():
            return ()
        if self._internal_menu_kind == "victory":
            return _2048_VICTORY_MENU_OPTIONS
        return _2048_SIZE_MENU_OPTIONS

    def open_internal_menu(self) -> bool:
        if not self.is_extended_variant():
            return False
        self._internal_menu_kind = "size"
        self.victory_prompt_active = False
        self._internal_menu_index = 1 if self.size == 5 else 0
        self._cancel_undo_hold()
        return super().open_internal_menu()

    def _open_victory_menu(self) -> None:
        if not self.is_extended_variant():
            return
        self._internal_menu_kind = "victory"
        self.victory_prompt_active = True
        self._internal_menu_index = 0
        self._cancel_undo_hold()
        super().open_internal_menu()

    def close_internal_menu(self) -> None:
        self.victory_prompt_active = False
        self._internal_menu_kind = "size"
        super().close_internal_menu()

    def set_board_size(self, size: int) -> None:
        if not self.is_extended_variant():
            return
        self.size = 5 if int(size) == 5 else 4
        self._internal_menu_index = 1 if self.size == 5 else 0
        self._update_session_metadata()

    def on_internal_menu_selected(self, option_id: str) -> None:
        if self._internal_menu_kind == "victory":
            self.victory_prompt_active = False
            self._internal_menu_kind = "size"
            if option_id == VICTORY_CONTINUE_INFINITE:
                self.infinite_mode = True
                self.status_message = "Modo infinito activo: ¡hacia 4096+!"
                self.close_internal_menu()
                if not self.can_move():
                    self.game_over = True
                    self.status_message = "Sin movimientos disponibles."
            else:
                self.close_internal_menu()
                self.game_over = True
                self.status_message = f"¡Victoria en 2048! Puntos: {self.score}"
            self._update_session_metadata()
            return

        if option_id == SIZE_WIDE_5X5:
            self.set_board_size(5)
        else:
            self.set_board_size(4)
        self.reset()
        self.close_internal_menu()

    def _enter_pause_menu(self) -> None:
        self._cancel_undo_hold()
        super()._enter_pause_menu()

    def _cancel_undo_hold(self) -> None:
        self._undo_holding_a = False
        self._undo_hold_elapsed_ms = 0.0
        self._undo_hold_consumed = False

    def _sync_best_session_score(self) -> None:
        if self.score > self.best_session_score:
            self.best_session_score = self.score

    def _update_session_metadata(self) -> None:
        if self.is_extended_variant():
            self.session_metadata = {
                "variant": self.variant,
                "mode": f"grid_{self.size}x{self.size}",
                "board_size": f"{self.size}x{self.size}",
                "size": self.size,
                "max_tile": self.max_tile,
                "infinite_mode": self.infinite_mode,
                "undos_remaining": self.undos_remaining,
            }
        else:
            self.session_metadata = {"variant": self.variant}

    def reset(self) -> None:
        self._sync_best_session_score()
        self.grid = [[0] * self.size for _ in range(self.size)]
        self.score = 0
        self.game_over = False
        self.paused = False
        self.won = False
        self.infinite_mode = False
        self.victory_prompt_active = False
        self._internal_menu_kind = "size"
        self.status_message = ""
        self.max_undos = self.MAX_UNDOS if self.is_extended_variant() else 0
        self.undos_remaining = self.max_undos
        self._undo_history.clear()
        self._merge_pulses.clear()
        self._cancel_undo_hold()
        self._spawn_tile()
        self._spawn_tile()
        self._update_session_metadata()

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

    def can_undo(self) -> bool:
        return (
            self.is_extended_variant()
            and self.undos_remaining > 0
            and bool(self._undo_history)
            and not self.game_over
            and not self.paused
            and not self.in_internal_menu
        )

    def undo(self) -> bool:
        """Deshace el último movimiento (solo Extendido, hasta 3 usos por partida)."""
        if not self.can_undo():
            return False
        prev_grid, prev_score, prev_won, prev_inf = self._undo_history.pop()
        self.grid = [row[:] for row in prev_grid]
        self.score = prev_score
        self.won = prev_won
        self.infinite_mode = prev_inf
        self.undos_remaining = max(0, self.undos_remaining - 1)
        self._merge_pulses.clear()
        self.status_message = (
            f"Jugada deshecha ({self.undos_remaining}/{self.max_undos} restantes)"
        )
        self._update_session_metadata()
        return True

    def move(self, direction: str) -> bool:
        """Aplica un deslizamiento en `direction`. Devuelve True si el tablero cambió."""
        if self.game_over or self.paused or self.in_internal_menu:
            return False

        old = [row[:] for row in self.grid]
        old_score = self.score
        old_won = self.won
        old_inf = self.infinite_mode
        gained = 0
        merged_cells: list[tuple[int, int]] = []

        if direction == "Izquierda":
            for r in range(self.size):
                self.grid[r], pts, idxs = _slide_and_merge_row_detailed(self.grid[r])
                gained += pts
                for col_i in idxs:
                    merged_cells.append((r, col_i))
        elif direction == "Derecha":
            for r in range(self.size):
                rev, pts, idxs = _slide_and_merge_row_detailed(list(reversed(self.grid[r])))
                self.grid[r] = list(reversed(rev))
                gained += pts
                for rev_i in idxs:
                    merged_cells.append((r, self.size - 1 - rev_i))
        elif direction == "Arriba":
            for c in range(self.size):
                col = [self.grid[r][c] for r in range(self.size)]
                merged, pts, idxs = _slide_and_merge_row_detailed(col)
                gained += pts
                for r in range(self.size):
                    self.grid[r][c] = merged[r]
                for row_i in idxs:
                    merged_cells.append((row_i, c))
        elif direction == "Abajo":
            for c in range(self.size):
                col = [self.grid[r][c] for r in range(self.size - 1, -1, -1)]
                merged, pts, idxs = _slide_and_merge_row_detailed(col)
                gained += pts
                for idx, val in enumerate(merged):
                    self.grid[self.size - 1 - idx][c] = val
                for rev_i in idxs:
                    merged_cells.append((self.size - 1 - rev_i, c))
        else:
            return False

        if self.grid == old:
            return False

        if self.is_extended_variant():
            self._undo_history.append((old, old_score, old_won, old_inf))
            if len(self._undo_history) > self.MAX_UNDOS:
                del self._undo_history[:-self.MAX_UNDOS]
            for pos in merged_cells:
                self._merge_pulses[pos] = 1.0

        self.score += gained
        self._sync_best_session_score()

        reached_2048 = any(val >= 2048 for row in self.grid for val in row)
        if not self.is_extended_variant():
            if reached_2048:
                self.won = True
                self.status_message = "¡Alcanzaste 2048! Puedes seguir jugando."
            self._spawn_tile()
            if not self.can_move():
                self.game_over = True
                self.status_message = "Sin movimientos disponibles."
            return True

        # Variante Extendido: modo infinito al alcanzar 2048 por primera vez
        self._spawn_tile()
        if reached_2048 and not self.won and not self.infinite_mode:
            self.won = True
            self.status_message = "¡Alcanzaste 2048!"
            self._update_session_metadata()
            self._open_victory_menu()
            return True

        if not self.can_move():
            self.game_over = True
            self.status_message = "Sin movimientos disponibles."
        self._update_session_metadata()
        return True

    def set_hold_state(
        self, button: str, duration_ms: int, hold_confirm_ms: int = 600
    ) -> None:
        self.hold_confirm_ms = max(100, int(hold_confirm_ms))
        if not self.is_extended_variant() or button != "A":
            return
        if duration_ms <= 0:
            self._cancel_undo_hold()
            return
        if self._undo_hold_consumed or self.paused or self.game_over or self.in_internal_menu:
            return
        if not self.can_undo():
            return
        self._undo_holding_a = True
        self._undo_hold_elapsed_ms = max(self._undo_hold_elapsed_ms, float(duration_ms))
        if self._undo_hold_elapsed_ms >= float(self.hold_confirm_ms):
            self._undo_hold_consumed = True
            self._undo_holding_a = False
            self._undo_hold_elapsed_ms = 0.0
            self.undo()

    def handle_event(self, event: GameEvent) -> None:
        if event.kind == "release":
            if event.button == "A":
                self._cancel_undo_hold()
            return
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
            self._cancel_undo_hold()
            self.move(event.button)
            return

        if not self.is_extended_variant():
            return

        if event.button.lower() in ("u", "backspace"):
            self._cancel_undo_hold()
            self.undo()
            return

        if event.button == "A":
            if self.can_undo():
                self._undo_holding_a = True
                self._undo_hold_elapsed_ms = 0.0
                self._undo_hold_consumed = False
            elif self.undos_remaining <= 0:
                self.status_message = "Sin usos de deshacer restantes (0/3)."
            else:
                self.status_message = "Aún no hay jugadas para deshacer."

    def update(self, dt: float) -> None:
        if not self.is_extended_variant():
            _ = dt
            return
        dt = max(0.0, float(dt))
        if self._merge_pulses:
            step = dt / self.MERGE_PULSE_DURATION_S
            expired: list[tuple[int, int]] = []
            for pos, rem in self._merge_pulses.items():
                nxt = rem - step
                if nxt <= 0.0:
                    expired.append(pos)
                else:
                    self._merge_pulses[pos] = nxt
            for pos in expired:
                self._merge_pulses.pop(pos, None)

        if (
            self._undo_holding_a
            and not self._undo_hold_consumed
            and not self.paused
            and not self.game_over
        ):
            if not self.can_undo():
                self._cancel_undo_hold()
                return
            self._undo_hold_elapsed_ms += dt * 1000.0
            if self._undo_hold_elapsed_ms >= float(self.hold_confirm_ms):
                self._undo_hold_consumed = True
                self._undo_holding_a = False
                self._undo_hold_elapsed_ms = 0.0
                self.undo()

    def _draw_extended(self, surface: Any, width: int, height: int) -> None:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QBrush, QColor, QFont, QPen

        painter = surface
        painter.fillRect(0, 0, width, height, QColor("#14110F"))

        margin_top = 64
        board_side = min(width - 48, height - margin_top - 24)
        board_side = max(180, board_side)
        ox = (width - board_side) // 2
        oy = margin_top + (height - margin_top - 24 - board_side) // 2

        # HUD superior extendido: título, puntuación y usos de deshacer restantes
        size_txt = f"{self.size}×{self.size}"
        painter.setPen(QColor("#FAF3E8"))
        painter.setFont(QFont("Segoe UI", 13, QFont.Bold))
        painter.drawText(
            QRectF(ox, 10, board_side * 0.60, 26),
            Qt.AlignLeft | Qt.AlignVCenter,
            f"2048 ({size_txt})  |  Puntos: {self.score}",
        )

        # Píldora de deshacer en HUD con barra de progreso al mantener A
        undo_w = min(172.0, max(126.0, board_side * 0.38))
        undo_rect = QRectF(ox + board_side - undo_w, 10.0, undo_w, 26.0)
        undo_avail = self.undos_remaining > 0
        painter.setBrush(
            QBrush(QColor("#2F2722") if undo_avail else QColor("#221D1A"))
        )
        painter.setPen(
            QPen(QColor("#F5AE65") if undo_avail else QColor("#574D46"), 1.2)
        )
        painter.drawRoundedRect(undo_rect, 8.0, 8.0)

        prog = self.undo_hold_progress
        if prog > 0.0:
            fill_rect = QRectF(
                undo_rect.x() + 2.0,
                undo_rect.y() + undo_rect.height() - 5.0,
                max(6.0, (undo_rect.width() - 4.0) * prog),
                3.0,
            )
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor("#F59E0B")))
            painter.drawRoundedRect(fill_rect, 1.5, 1.5)

        painter.setPen(QColor("#FDE68A") if undo_avail else QColor("#8C8078"))
        painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
        painter.drawText(
            undo_rect,
            Qt.AlignCenter,
            f"Deshacer: {self.undos_remaining}/{self.max_undos} (A / U)",
        )

        # Sub-línea de estado / modo infinito
        sub_txt = self.status_message
        if self.infinite_mode and not sub_txt:
            sub_txt = f"Modo infinito activo  ·  Ficha máx.: {self.max_tile}"
        elif not sub_txt:
            sub_txt = f"Mejor sesión: {self.best_session_score}  ·  Ficha máx.: {self.max_tile}"
        painter.setPen(QColor("#D6C7B8"))
        painter.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        painter.drawText(
            QRectF(ox, 38, board_side, 20),
            Qt.AlignLeft | Qt.AlignVCenter,
            sub_txt,
        )
        if self.infinite_mode:
            painter.setPen(QColor("#FBBF24"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
            painter.drawText(
                QRectF(ox, 38, board_side, 20),
                Qt.AlignRight | Qt.AlignVCenter,
                "∞ 4096+",
            )

        # Bandeja del tablero con relieve suave (sombra + cuerpo + borde superior iluminado)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(0, 0, 0, 110)))
        painter.drawRoundedRect(QRectF(ox, oy + 4, board_side, board_side), 16, 16)

        painter.setBrush(QBrush(QColor("#26211E")))
        painter.setPen(QPen(QColor("#433A34"), 1.6))
        painter.drawRoundedRect(QRectF(ox, oy, board_side, board_side), 16, 16)

        gap = 8 if self.size >= 5 else 10
        cell = (board_side - gap * (self.size + 1)) / self.size

        for r in range(self.size):
            for c in range(self.size):
                val = self.grid[r][c]
                bg_hex, fg_hex = _EXTENDED_TILE_COLORS.get(val, ("#7C2D12", "#FFFFFF"))
                tx = ox + gap + c * (cell + gap)
                ty = oy + gap + r * (cell + gap)

                # Hueco de celda base con relieve hundido
                painter.setBrush(QBrush(QColor("#332C28")))
                painter.setPen(QPen(QColor("#453C36"), 1.0))
                painter.drawRoundedRect(QRectF(tx, ty, cell, cell), 10, 10)

                if val <= 0:
                    continue

                pulse = self._merge_pulses.get((r, c), 0.0)
                scale = 1.0 + 0.14 * math.sin(pulse * math.pi) if pulse > 0.0 else 1.0
                dw = cell * scale
                dx = tx - (dw - cell) * 0.5
                dy = ty - (dw - cell) * 0.5
                tile_rect = QRectF(dx, dy, dw, dw)

                # Sombra suave de relieve bajo la ficha
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QColor(0, 0, 0, 80)))
                painter.drawRoundedRect(QRectF(dx, dy + 3.0, dw, dw), 10, 10)

                # Cuerpo de la ficha
                painter.setBrush(QBrush(QColor(bg_hex)))
                if pulse > 0.0:
                    painter.setPen(QPen(QColor("#FEF08A"), 2.4))
                elif val >= 2048:
                    painter.setPen(QPen(QColor("#FDE68A"), 2.0))
                else:
                    painter.setPen(QPen(QColor(255, 255, 255, 42), 1.1))
                painter.drawRoundedRect(tile_rect, 10, 10)

                # Brillo superior sutil (relieve)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QColor(255, 255, 255, 28)))
                painter.drawRoundedRect(
                    QRectF(dx + 3.0, dy + 2.0, dw - 6.0, max(4.0, dw * 0.22)),
                    6,
                    6,
                )

                digits = len(str(val))
                base_ratio = 0.42 if digits <= 2 else (0.34 if digits == 3 else 0.27)
                font_size = max(10, min(26, int(cell * base_ratio)))
                painter.setPen(QColor(fg_hex))
                painter.setFont(QFont("Segoe UI", font_size, QFont.Bold))
                painter.drawText(tile_rect, Qt.AlignCenter, str(val))

    def draw(self, surface: Any, width: int = 640, height: int = 480) -> None:
        if self.is_extended_variant():
            self._draw_extended(surface, width, height)
            return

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
