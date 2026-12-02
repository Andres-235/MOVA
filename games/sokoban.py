"""Minijuego 4: Sokoban — control ↑ ↓ ← → (+ A reiniciar nivel) + Start (pausa).

Reglas cubiertas: F.2 #3 [C], F.3.1–F.3.4 [C], R9.8 [C].
Incluye 10 niveles de dificultad progresiva verificados (variante Estándar) y,
en variante Extendido, menú navegable por gestos con dos modos de 15 niveles:
Clásico Extendido (15 niveles sin hielo) y Desafío de Hielo (niveles 11–15 con
baldosas deslizantes por turnos). Gráficos vectoriales retro: muros de ladrillo
con relieve, piso de piedra, baldosas de hielo cristalino, cajas de madera con
refuerzos diagonales que cambian a dorado/verde brillante sobre objetivo,
dianas luminosas y personaje direccional.
"""

from __future__ import annotations

import math
from typing import Any

from .base import (
    GAME_VARIANT_STANDARD,
    BaseMiniGame,
    GameEvent,
    MenuOption,
)

_DIR_VECTORS: dict[str, tuple[int, int]] = {
    "Arriba": (0, -1),
    "Abajo": (0, 1),
    "Izquierda": (-1, 0),
    "Derecha": (1, 0),
}

SOKOBAN_MODE_STANDARD_10 = "standard_10"
SOKOBAN_MODE_CLASSIC_15 = "classic_15"
SOKOBAN_MODE_ICE_15 = "ice_15"

SOKOBAN_MENU_OPTIONS: tuple[MenuOption, ...] = (
    MenuOption(
        SOKOBAN_MODE_CLASSIC_15,
        "Clásico Extendido (15 niveles)",
        "10 niveles base + 5 salas amplias con múltiples cajas, sin hielo",
    ),
    MenuOption(
        SOKOBAN_MODE_ICE_15,
        "Desafío de Hielo (15 niveles)",
        "Mismos 15 niveles con baldosas deslizantes en niveles 11–15",
    ),
)

_RESTART_LEVEL_KEYS: frozenset[str] = frozenset({"R", "r", "Espacio", "Space"})
_GAME_OVER_RESET_KEYS: frozenset[str] = frozenset(
    {"A", "Start", "Espacio", "Space", "Enter", "Return"}
)

# 10 niveles originales de dificultad progresiva (todos verificados resolubles por BFS)
SOKOBAN_LEVELS: tuple[tuple[str, ...], ...] = (
    # Nivel 1: introducción (1 caja, 1 paso)
    (
        "#######",
        "#     #",
        "# @$. #",
        "#     #",
        "#######",
    ),
    # Nivel 2: dos cajas en sala abierta (4 pasos)
    (
        "########",
        "#  .   #",
        "#  $   #",
        "# @$ . #",
        "#      #",
        "########",
    ),
    # Nivel 3: cruz de 3 cajas (5 pasos)
    (
        "#########",
        "#   .   #",
        "#  #$#  #",
        "# .$@$. #",
        "#       #",
        "#########",
    ),
    # Nivel 4: galería con pilares (3 cajas, 6 pasos)
    (
        "##########",
        "#    .   #",
        "# #  $ # #",
        "# . $@$. #",
        "# #    # #",
        "#        #",
        "##########",
    ),
    # Nivel 5: orden de empuje en almacén (3 cajas, 8 pasos)
    (
        "##########",
        "#  .     #",
        "#  $ ### #",
        "# @$   . #",
        "#  # $   #",
        "#    .   #",
        "##########",
    ),
    # Nivel 6: rodear muro central (2 cajas, 10 pasos)
    (
        "#########",
        "#   #   #",
        "# $ @ $ #",
        "# .   . #",
        "#       #",
        "#########",
    ),
    # Nivel 7: depósito de cuatro esquinas (4 cajas, 13 pasos)
    (
        "###########",
        "#  .   .  #",
        "#  $ # $  #",
        "#    @    #",
        "#  $ # $  #",
        "#  .   .  #",
        "###########",
    ),
    # Nivel 8: bóveda simétrica (4 cajas, 18 pasos)
    (
        "###########",
        "# .  #  . #",
        "# $     $ #",
        "#   #@#   #",
        "# $     $ #",
        "# .  #  . #",
        "#         #",
        "###########",
    ),
    # Nivel 9: doble cámara con compuerta (3 cajas, 19 pasos)
    (
        "##########",
        "#  .   . #",
        "#  $   $ #",
        "# #  @ # #",
        "#    $   #",
        "#    .   #",
        "##########",
    ),
    # Nivel 10: desafío final — almacén en U (2 cajas, 21 pasos)
    (
        "#########",
        "#   #   #",
        "# $ # . #",
        "# @   . #",
        "#   $   #",
        "#       #",
        "#########",
    ),
)

# 5 niveles adicionales de diseño original propio (niveles 11–15) con salas amplias
# y múltiples cajas. Los caracteres 'I' representan baldosas de hielo en modo Desafío de Hielo;
# en Clásico Extendido se reemplazan por suelo firme (' '). Todos verificados resolubles por BFS.
SOKOBAN_EXTRA_ICE_LEVELS: tuple[tuple[str, ...], ...] = (
    # Nivel 11: Galería de tres carriles (11x7, 3 cajas)
    (
        "###########",
        "#   ###   #",
        "# @$III . #",
        "#   ###   #",
        "#  $III . #",
        "#  $ II . #",
        "###########",
    ),
    # Nivel 12: Salón de pilares gemelos (12x7, 3 cajas)
    (
        "############",
        "#  . ##  . #",
        "#  I ##  I #",
        "# @$     $ #",
        "#  # ##  # #",
        "#  # $II . #",
        "############",
    ),
    # Nivel 13: Almacén escalonado (12x8, 3 cajas)
    (
        "############",
        "# .II $    #",
        "#### ### # #",
        "#    @   $ #",
        "# # #### I #",
        "# $ II.  . #",
        "#   ####   #",
        "############",
    ),
    # Nivel 14: Patio de cuatro vientos (11x9, 4 cajas)
    (
        "###########",
        "###. # .###",
        "###I # I###",
        "#  $ # $  #",
        "#    @    #",
        "#  $ # $  #",
        "###I # I###",
        "###. # .###",
        "###########",
    ),
    # Nivel 15: Gran bóveda ártica (13x9, 4 cajas)
    (
        "#############",
        "###.  #  .###",
        "###I  #  I###",
        "###$ ### $###",
        "#    #@#    #",
        "# $  I I  $ #",
        "###  # #  ###",
        "###. # # .###",
        "#############",
    ),
)

SOKOBAN_EXTRA_CLASSIC_LEVELS: tuple[tuple[str, ...], ...] = tuple(
    tuple(row.replace("I", " ") for row in level) for level in SOKOBAN_EXTRA_ICE_LEVELS
)

SOKOBAN_EXTENDED_CLASSIC_LEVELS: tuple[tuple[str, ...], ...] = (
    SOKOBAN_LEVELS + SOKOBAN_EXTRA_CLASSIC_LEVELS
)

SOKOBAN_EXTENDED_ICE_LEVELS: tuple[tuple[str, ...], ...] = (
    SOKOBAN_LEVELS + SOKOBAN_EXTRA_ICE_LEVELS
)


class SokobanGame(BaseMiniGame):
    """Sokoban de 10 niveles (Estándar) o 15 niveles con modo Clásico/Hielo (Extendido)."""

    title = "Sokoban"
    subtitle = "Empuja todas las cajas hacia las dianas luminosas (10 niveles)"
    score_key = "sokoban"
    controls_hint = "↑ ↓ ← → mover y empujar | A reiniciar nivel | Start pausa"

    def __init__(
        self,
        levels: tuple[tuple[str, ...], ...] | None = None,
        variant: str = GAME_VARIANT_STANDARD,
        hold_confirm_ms: int = 600,
    ) -> None:
        super().__init__(variant=variant, hold_confirm_ms=hold_confirm_ms)
        self._custom_levels = levels
        self.mode: str = (
            SOKOBAN_MODE_CLASSIC_15
            if self.is_extended_variant()
            else SOKOBAN_MODE_STANDARD_10
        )
        self.levels: tuple[tuple[str, ...], ...] = self._resolve_levels()
        self.level_index: int = 0
        self.walls: set[tuple[int, int]] = set()
        self.goals: set[tuple[int, int]] = set()
        self.boxes: set[tuple[int, int]] = set()
        self.ice: set[tuple[int, int]] = set()
        self.player: tuple[int, int] = (1, 1)
        self.facing: tuple[int, int] = (1, 0)
        self.grid_w: int = 0
        self.grid_h: int = 0
        self.moves: int = 0
        self.levels_completed: int = 0
        self.max_level_reached: int = 1
        self.best_session_score: int = 0
        self._anim_time_s: float = 0.0
        # Confirmación mantenida de A para reiniciar el nivel actual en Extendido
        self._restart_a_held: bool = False
        self._restart_a_hold_ms: float = 0.0
        self._restart_hold_progress: float = 0.0
        self._restart_hold_triggered: bool = False
        self._restart_hold_driven_by_host: bool = False

        if self.is_extended_variant():
            self.subtitle = "Empuja todas las cajas hacia las dianas (15 niveles)"
            self.controls_hint = (
                "↑ ↓ ← → mover y empujar | Mantén A o R/Espacio reiniciar nivel | Start pausa"
            )

        self.reset()
        if self.is_extended_variant() and self._custom_levels is None:
            self._internal_menu_index = self._mode_to_menu_index(self.mode)
            self.open_internal_menu()

    # ------------------------------------------------------------------
    # Configuración de modos y menú interno (solo variante Extendido)
    # ------------------------------------------------------------------

    def _resolve_levels(self) -> tuple[tuple[str, ...], ...]:
        if self._custom_levels is not None:
            return self._custom_levels
        if not self.is_extended_variant():
            return SOKOBAN_LEVELS
        if self.mode == SOKOBAN_MODE_ICE_15:
            return SOKOBAN_EXTENDED_ICE_LEVELS
        return SOKOBAN_EXTENDED_CLASSIC_LEVELS

    @staticmethod
    def _mode_to_menu_index(mode: str) -> int:
        return 1 if mode == SOKOBAN_MODE_ICE_15 else 0

    def get_internal_menu_title(self) -> str:
        return "Sokoban"

    def get_internal_menu_subtitle(self) -> str:
        return "Elige la modalidad de 15 niveles"

    def get_internal_menu_options(self) -> tuple[MenuOption, ...]:
        if self.is_extended_variant():
            return SOKOBAN_MENU_OPTIONS
        return ()

    def open_internal_menu(self) -> bool:
        self._reset_restart_hold_state()
        if self.is_extended_variant():
            self._internal_menu_index = self._mode_to_menu_index(self.mode)
        return super().open_internal_menu()

    def set_mode(self, mode: str) -> None:
        """Cambia la modalidad extendida (`classic_15` o `ice_15`)."""
        if not self.is_extended_variant():
            return
        normalized = (
            SOKOBAN_MODE_ICE_15
            if mode == SOKOBAN_MODE_ICE_15
            else SOKOBAN_MODE_CLASSIC_15
        )
        self.mode = normalized
        self._internal_menu_index = self._mode_to_menu_index(self.mode)
        self.levels = self._resolve_levels()
        self._sync_session_metadata()

    def on_internal_menu_selected(self, option_id: str) -> None:
        self.set_mode(option_id)
        self.close_internal_menu()
        self.reset()

    def _reset_restart_hold_state(self) -> None:
        self._restart_a_held = False
        self._restart_a_hold_ms = 0.0
        self._restart_hold_progress = 0.0
        self._restart_hold_triggered = False
        self._restart_hold_driven_by_host = False

    def _sync_session_metadata(self) -> None:
        self.best_session_score = max(self.best_session_score, self.score)
        self.max_level_reached = max(self.max_level_reached, self.level_index + 1)
        self.session_metadata.update(
            {
                "variant": self.variant,
                "mode": self.mode,
                "total_levels": len(self.levels),
                "current_level": self.level_index + 1,
                "levels_completed": self.levels_completed,
                "max_level_reached": self.max_level_reached,
                "score": self.score,
                "best_session_score": self.best_session_score,
                "ice_enabled": bool(
                    self.is_extended_variant() and self.mode == SOKOBAN_MODE_ICE_15
                ),
            }
        )

    def reset(self) -> None:
        self.levels = self._resolve_levels()
        self.level_index = 0
        self.levels_completed = 0
        self.score = 0
        self.game_over = False
        self.paused = False
        self.status_message = ""
        self._anim_time_s = 0.0
        self._reset_restart_hold_state()
        self._load_level(0)
        self._sync_session_metadata()

    def restart_current_level(self) -> None:
        """Reinicia únicamente el nivel en curso preservando progreso y récords."""
        self._load_level(self.level_index)
        self.status_message = "Nivel reiniciado."
        self._sync_session_metadata()

    def _load_level(self, idx: int) -> None:
        raw = self.levels[idx]
        self.walls.clear()
        self.goals.clear()
        self.boxes.clear()
        self.ice.clear()
        self.grid_h = len(raw)
        self.grid_w = max(len(row) for row in raw)
        self.moves = 0
        self.facing = (1, 0)
        allow_ice = self.is_extended_variant()

        for y, row in enumerate(raw):
            for x, ch in enumerate(row):
                if ch == "#":
                    self.walls.add((x, y))
                elif ch == ".":
                    self.goals.add((x, y))
                elif ch == "$":
                    self.boxes.add((x, y))
                elif ch == "*":
                    self.boxes.add((x, y))
                    self.goals.add((x, y))
                elif ch == "@":
                    self.player = (x, y)
                elif ch == "+":
                    self.player = (x, y)
                    self.goals.add((x, y))
                elif ch == "I" and allow_ice:
                    self.ice.add((x, y))

    def is_level_solved(self) -> bool:
        return bool(self.goals) and self.goals.issubset(self.boxes)

    def _in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.grid_w and 0 <= y < self.grid_h

    def _slide_position(
        self,
        start: tuple[int, int],
        dx: int,
        dy: int,
        blocked_boxes: set[tuple[int, int]],
    ) -> tuple[int, int]:
        """Desliza una entidad celda por celda sobre hielo ('I') en (dx, dy) de forma determinista."""
        cx, cy = start
        while (cx, cy) in self.ice:
            tx, ty = cx + dx, cy + dy
            if (
                not self._in_bounds(tx, ty)
                or (tx, ty) in self.walls
                or (tx, ty) in blocked_boxes
            ):
                break
            cx, cy = tx, ty
        return (cx, cy)

    def move_player(self, direction: str) -> bool:
        if self.game_over or self.paused or self.in_internal_menu:
            return False
        vec = _DIR_VECTORS.get(direction)
        if vec is None:
            return False
        dx, dy = vec
        # El personaje siempre orienta la mirada hacia donde intenta moverse
        self.facing = (dx, dy)
        px, py = self.player
        nx, ny = px + dx, py + dy

        if not self._in_bounds(nx, ny) or (nx, ny) in self.walls:
            return False

        if (nx, ny) in self.boxes:
            bx, by = nx + dx, ny + dy
            if (
                not self._in_bounds(bx, by)
                or (bx, by) in self.walls
                or (bx, by) in self.boxes
            ):
                return False
            self.boxes.remove((nx, ny))
            if (bx, by) in self.ice:
                final_box = self._slide_position((bx, by), dx, dy, self.boxes)
                self.boxes.add(final_box)
                # Al empujar una caja hacia una baldosa de hielo, la caja se desliza
                # hasta detenerse mientras el jugador queda en la casilla desde donde empujó.
                self.player = (px, py)
            else:
                self.boxes.add((bx, by))
                self.player = (nx, ny)
        else:
            if (nx, ny) in self.ice:
                self.player = self._slide_position((nx, ny), dx, dy, self.boxes)
            else:
                self.player = (nx, ny)

        self.moves += 1

        if self.is_level_solved():
            self.levels_completed += 1
            self.score += 100
            self.best_session_score = max(self.best_session_score, self.score)
            if self.level_index + 1 < len(self.levels):
                self.level_index += 1
                self.max_level_reached = max(
                    self.max_level_reached, self.level_index + 1
                )
                self.status_message = f"¡Nivel {self.level_index} superado!"
                self._load_level(self.level_index)
            else:
                self.max_level_reached = max(
                    self.max_level_reached, len(self.levels)
                )
                self.game_over = True
                self.status_message = (
                    f"¡Completaste los {len(self.levels)} niveles de Sokoban!"
                )
            self._sync_session_metadata()
        return True

    def handle_event(self, event: GameEvent) -> None:
        if not self.is_extended_variant():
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
            if event.button == "A":
                self.restart_current_level()
                return
            if event.button in _DIR_VECTORS:
                self.move_player(event.button)
            return

        # Variante Extendido: liberación limpia el temporizador de reinicio con A
        if event.kind == "release":
            if event.button == "A":
                self._reset_restart_hold_state()
            return

        if event.kind != "press":
            return

        if self.game_over:
            if event.button in _GAME_OVER_RESET_KEYS:
                self.reset()
            return

        if self.paused or self.in_internal_menu:
            return

        if event.button == "A":
            if not self._restart_a_held:
                self._restart_a_held = True
                self._restart_a_hold_ms = 0.0
                self._restart_hold_progress = 0.0
                self._restart_hold_triggered = False
                self._restart_hold_driven_by_host = False
            return

        if event.button in _RESTART_LEVEL_KEYS:
            self._reset_restart_hold_state()
            self.restart_current_level()
            return

        if event.button in _DIR_VECTORS:
            self.move_player(event.button)

    def set_hold_state(
        self, button: str, duration_ms: int, hold_confirm_ms: int = 600
    ) -> None:
        if not self.is_extended_variant():
            return
        if button != "A":
            return
        if self.paused or self.game_over or self.in_internal_menu:
            if duration_ms <= 0:
                self._reset_restart_hold_state()
            return
        target_ms = max(100, int(hold_confirm_ms))
        self.hold_confirm_ms = target_ms
        if duration_ms > 0:
            self._restart_hold_driven_by_host = True
            self._restart_a_held = True
            self._restart_hold_progress = min(
                1.0, float(duration_ms) / float(target_ms)
            )
            if duration_ms >= target_ms and not self._restart_hold_triggered:
                self._restart_hold_triggered = True
                self.restart_current_level()
        else:
            self._reset_restart_hold_state()

    def update(self, dt: float) -> None:
        if self.paused or self.game_over or self.in_internal_menu:
            return
        dt_s = max(0.0, float(dt))
        self._anim_time_s += dt_s
        if (
            self.is_extended_variant()
            and self._restart_a_held
            and not self._restart_hold_driven_by_host
            and not self._restart_hold_triggered
        ):
            self._restart_a_hold_ms += dt_s * 1000.0
            target_ms = max(100.0, float(self.hold_confirm_ms))
            self._restart_hold_progress = min(
                1.0, self._restart_a_hold_ms / target_ms
            )
            if self._restart_a_hold_ms >= target_ms:
                self._restart_hold_triggered = True
                self.restart_current_level()

    def draw(self, surface: Any, width: int = 640, height: int = 480) -> None:
        from PySide6.QtCore import QPointF, QRectF, Qt
        from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPen, QRadialGradient

        painter = surface
        painter.fillRect(0, 0, width, height, QColor("#090E1A"))

        top = 54
        pad = 22
        cell = min(
            max(20, (width - 2 * pad) // max(1, self.grid_w)),
            max(20, (height - top - pad) // max(1, self.grid_h)),
        )
        bw = cell * self.grid_w
        bh = cell * self.grid_h
        ox = (width - bw) // 2
        oy = top + (height - top - pad - bh) // 2

        # HUD
        painter.setPen(QColor("#F8FAFC"))
        painter.setFont(QFont("Segoe UI", 13, QFont.Bold))
        mode_tag = ""
        if self.is_extended_variant():
            mode_tag = (
                "  ·  Hielo" if self.mode == SOKOBAN_MODE_ICE_15 else "  ·  Clásico"
            )
        painter.drawText(
            ox,
            34,
            f"Sokoban{mode_tag}  |  Nivel {self.level_index + 1}/{len(self.levels)}  |  Puntos: {self.score}",
        )
        painter.setPen(QColor("#94A3B8"))
        painter.setFont(QFont("Segoe UI", 10))
        painter.drawText(
            QRectF(ox, 14, bw, 24),
            Qt.AlignRight | Qt.AlignVCenter,
            f"Pasos: {self.moves}  |  Cajas: {len(self.boxes & self.goals)}/{len(self.goals)}",
        )

        # 1) Piso de piedra retro, baldosas de hielo y muros de ladrillo con relieve
        for y in range(self.grid_h):
            for x in range(self.grid_w):
                rx = ox + x * cell
                ry = oy + y * cell
                if (x, y) in self.walls:
                    self._draw_brick_wall(painter, rx, ry, cell, QRectF, QColor, QBrush, QPen, Qt)
                elif (x, y) in self.ice:
                    self._draw_ice_tile(
                        painter, rx, ry, cell, QPointF, QRectF, QColor, QBrush, QPen, QLinearGradient, Qt
                    )
                else:
                    floor_col = QColor("#111B2E") if (x + y) % 2 == 0 else QColor("#152238")
                    painter.setPen(QPen(QColor("#0D1526"), 1))
                    painter.setBrush(QBrush(floor_col))
                    painter.drawRect(QRectF(rx, ry, cell, cell))

        # 2) Objetivos tipo diana luminosa
        pulse = 0.5 + 0.5 * math.sin(self._anim_time_s * 4.2)
        for gx, gy in self.goals:
            rx = ox + gx * cell
            ry = oy + gy * cell
            self._draw_target_bullseye(
                painter, rx, ry, cell, pulse, QPointF, QRectF, QColor, QBrush, QPen, QRadialGradient, Qt
            )

        # 3) Cajas de madera con refuerzos diagonales (dorado/verde brillante sobre objetivo)
        for bx, by in self.boxes:
            rx = ox + bx * cell
            ry = oy + by * cell
            on_goal = (bx, by) in self.goals
            self._draw_crate(
                painter, rx, ry, cell, on_goal, QPointF, QRectF, QColor, QBrush, QPen, QLinearGradient, Qt
            )

        # 4) Personaje estilizado orientado hacia self.facing
        px, py = self.player
        self._draw_player(
            painter,
            ox + px * cell,
            oy + py * cell,
            cell,
            QPointF,
            QRectF,
            QColor,
            QBrush,
            QPen,
            Qt,
        )

        # 5) Indicador de progreso al mantener A para reiniciar nivel (solo Extendido)
        if (
            self.is_extended_variant()
            and self._restart_hold_progress > 0.0
            and not self.in_internal_menu
            and not self.paused
            and not self.game_over
        ):
            bar_w = min(280.0, max(160.0, width * 0.42))
            bar_h = 26.0
            bar_x = (width - bar_w) / 2.0
            bar_y = height - bar_h - 10.0
            painter.setPen(QPen(QColor("#38BDF8"), 1.2))
            painter.setBrush(QBrush(QColor(15, 23, 42, 220)))
            painter.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 8.0, 8.0)
            fill_w = max(6.0, (bar_w - 6.0) * min(1.0, self._restart_hold_progress))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(56, 189, 248, 120)))
            painter.drawRoundedRect(
                QRectF(bar_x + 3.0, bar_y + 3.0, fill_w, bar_h - 6.0), 5.0, 5.0
            )
            painter.setPen(QColor("#E0F2FE"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
            painter.drawText(
                QRectF(bar_x, bar_y, bar_w, bar_h),
                Qt.AlignCenter,
                "Mantén A para reiniciar nivel…",
            )

    def _draw_ice_tile(
        self,
        painter: Any,
        rx: int,
        ry: int,
        cell: int,
        QPointF: Any,
        QRectF: Any,
        QColor: Any,
        QBrush: Any,
        QPen: Any,
        QLinearGradient: Any,
        Qt: Any,
    ) -> None:
        rect = QRectF(rx, ry, cell, cell)
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, QColor("#0C4A6E"))
        grad.setColorAt(0.5, QColor("#0284C7"))
        grad.setColorAt(1.0, QColor("#38BDF8"))
        painter.setPen(QPen(QColor("#7DD3FC"), 1.2))
        painter.setBrush(QBrush(grad))
        painter.drawRect(rect)

        # Brillos diagonales cristalinos
        painter.setPen(QPen(QColor(224, 242, 254, 150), max(1.2, cell * 0.045), Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(
            QPointF(rx + cell * 0.18, ry + cell * 0.42),
            QPointF(rx + cell * 0.44, ry + cell * 0.16),
        )
        painter.drawLine(
            QPointF(rx + cell * 0.36, ry + cell * 0.78),
            QPointF(rx + cell * 0.80, ry + cell * 0.34),
        )
        painter.setPen(QPen(QColor(240, 249, 255, 110), 1.0))
        painter.drawRect(QRectF(rx + 2, ry + 2, cell - 4, cell - 4))

    def _draw_brick_wall(
        self,
        painter: Any,
        rx: int,
        ry: int,
        cell: int,
        QRectF: Any,
        QColor: Any,
        QBrush: Any,
        QPen: Any,
        Qt: Any,
    ) -> None:
        # Base de mortero oscuro
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#1E293B")))
        painter.drawRect(QRectF(rx, ry, cell, cell))

        # 3 hileras de ladrillos escalonados con relieve superior e inferior
        rows = 3
        brick_h = (cell - 2) / float(rows)
        mortar = max(1.2, cell * 0.045)
        for row in range(rows):
            by = ry + 1 + row * brick_h
            bh = brick_h - mortar
            # Alternar patrón de ladrillos en filas pares e impares
            if row % 2 == 0:
                splits = [(0.0, 0.5), (0.5, 1.0)]
            else:
                splits = [(0.0, 0.25), (0.25, 0.75), (0.75, 1.0)]
            for s0, s1 in splits:
                bx = rx + 1 + s0 * (cell - 2) + (mortar * 0.5 if s0 > 0 else 0)
                bw = (s1 - s0) * (cell - 2) - (mortar * 0.5 if s0 > 0 else 0) - (mortar * 0.5 if s1 < 1 else 0)
                if bw <= 1 or bh <= 1:
                    continue
                # Cara del ladrillo (gris azulado cálido retro)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QColor("#52627A" if row % 2 == 0 else "#475569")))
                painter.drawRoundedRect(QRectF(bx, by, bw, bh), 2, 2)
                # Bisel claro arriba/izquierda
                painter.setPen(QPen(QColor("#94A3B8"), 1.0))
                painter.drawLine(int(bx + 1), int(by + 1), int(bx + bw - 1), int(by + 1))
                # Sombra abajo
                painter.setPen(QPen(QColor("#334155"), 1.2))
                painter.drawLine(int(bx + 1), int(by + bh - 1), int(bx + bw - 1), int(by + bh - 1))

    def _draw_target_bullseye(
        self,
        painter: Any,
        rx: int,
        ry: int,
        cell: int,
        pulse: float,
        QPointF: Any,
        QRectF: Any,
        QColor: Any,
        QBrush: Any,
        QPen: Any,
        QRadialGradient: Any,
        Qt: Any,
    ) -> None:
        cx = rx + cell * 0.5
        cy = ry + cell * 0.5
        outer_r = cell * (0.34 + 0.03 * pulse)

        # Halo luminoso
        halo = QRadialGradient(QPointF(cx, cy), outer_r * 1.25)
        halo.setColorAt(0.0, QColor(56, 189, 248, 120))
        halo.setColorAt(0.7, QColor(56, 189, 248, 45))
        halo.setColorAt(1.0, QColor(56, 189, 248, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(halo))
        painter.drawEllipse(QRectF(cx - outer_r * 1.25, cy - outer_r * 1.25, outer_r * 2.5, outer_r * 2.5))

        # Anillo exterior e interior de diana
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#38BDF8"), 2.2))
        painter.drawEllipse(QRectF(cx - outer_r, cy - outer_r, outer_r * 2.0, outer_r * 2.0))

        mid_r = outer_r * 0.58
        painter.setPen(QPen(QColor("#BAE6FD"), 1.6))
        painter.drawEllipse(QRectF(cx - mid_r, cy - mid_r, mid_r * 2.0, mid_r * 2.0))

        # Punto central brillante
        dot_r = max(2.2, cell * 0.08)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#FACC15")))
        painter.drawEllipse(QRectF(cx - dot_r, cy - dot_r, dot_r * 2.0, dot_r * 2.0))

    def _draw_crate(
        self,
        painter: Any,
        rx: int,
        ry: int,
        cell: int,
        on_goal: bool,
        QPointF: Any,
        QRectF: Any,
        QColor: Any,
        QBrush: Any,
        QPen: Any,
        QLinearGradient: Any,
        Qt: Any,
    ) -> None:
        m = max(3.0, cell * 0.10)
        box_rect = QRectF(rx + m, ry + m, cell - 2 * m, cell - 2 * m)

        # Halo dorado/verde si está colocada sobre el objetivo
        if on_goal:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(74, 222, 128, 65)))
            painter.drawRoundedRect(
                QRectF(rx + m - 3, ry + m - 3, cell - 2 * m + 6, cell - 2 * m + 6), 8, 8
            )

        # Fondo degradado: madera cálida vs verde-dorado brillante sobre diana
        grad = QLinearGradient(box_rect.topLeft(), box_rect.bottomRight())
        if on_goal:
            grad.setColorAt(0.0, QColor("#FDE047"))
            grad.setColorAt(0.45, QColor("#4ADE80"))
            grad.setColorAt(1.0, QColor("#15803D"))
            border_col = QColor("#FEF08A")
            inner_col = QColor("#166534")
            brace_col = QColor("#FACC15")
            rivet_col = QColor("#FEF9C3")
        else:
            grad.setColorAt(0.0, QColor("#D97706"))
            grad.setColorAt(0.55, QColor("#B45309"))
            grad.setColorAt(1.0, QColor("#78350F"))
            border_col = QColor("#FCD34D")
            inner_col = QColor("#92400E")
            brace_col = QColor("#F59E0B")
            rivet_col = QColor("#FDE68A")

        painter.setPen(QPen(border_col, 2.0))
        painter.setBrush(QBrush(grad))
        painter.drawRoundedRect(box_rect, 5, 5)

        # Panel interior hundido
        im = m + max(4.0, cell * 0.11)
        inner_rect = QRectF(rx + im, ry + im, cell - 2 * im, cell - 2 * im)
        painter.setPen(QPen(inner_col, 1.5))
        painter.setBrush(QBrush(QColor(15, 23, 42, 40)))
        painter.drawRect(inner_rect)

        # Refuerzos diagonales en X
        brace_pen = QPen(brace_col, max(2.2, cell * 0.085), Qt.SolidLine, Qt.RoundCap)
        painter.setPen(brace_pen)
        painter.drawLine(inner_rect.topLeft(), inner_rect.bottomRight())
        painter.drawLine(inner_rect.topRight(), inner_rect.bottomLeft())

        # Remaches metálicos en las 4 esquinas del marco
        rivet_r = max(1.5, cell * 0.042)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(rivet_col))
        off = m + max(2.4, cell * 0.06)
        for cx_r, cy_r in (
            (rx + off, ry + off),
            (rx + cell - off, ry + off),
            (rx + off, ry + cell - off),
            (rx + cell - off, ry + cell - off),
        ):
            painter.drawEllipse(QRectF(cx_r - rivet_r, cy_r - rivet_r, rivet_r * 2, rivet_r * 2))

        # Destello de check/estrella central cuando está en objetivo
        if on_goal:
            cx = rx + cell * 0.5
            cy = ry + cell * 0.5
            cr = cell * 0.14
            painter.setPen(QPen(QColor("#FFFFFF"), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawLine(QPointF(cx - cr * 0.8, cy), QPointF(cx - cr * 0.15, cy + cr * 0.65))
            painter.drawLine(QPointF(cx - cr * 0.15, cy + cr * 0.65), QPointF(cx + cr * 0.9, cy - cr * 0.7))

    def _draw_player(
        self,
        painter: Any,
        rx: int,
        ry: int,
        cell: int,
        QPointF: Any,
        QRectF: Any,
        QColor: Any,
        QBrush: Any,
        QPen: Any,
        Qt: Any,
    ) -> None:
        cx = rx + cell * 0.5
        cy = ry + cell * 0.5
        dx, dy = self.facing
        px, py = -dy, dx

        # Sombra en el piso
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(0, 0, 0, 100)))
        painter.drawEllipse(QRectF(cx - cell * 0.30, cy + cell * 0.22, cell * 0.60, cell * 0.20))

        # Manos / guantes extendidos en la dirección de empuje
        hand_r = max(2.6, cell * 0.11)
        hand_fwd = cell * 0.28
        hand_side = cell * 0.22
        painter.setPen(QPen(QColor("#0369A1"), 1.2))
        painter.setBrush(QBrush(QColor("#FDE68A")))
        for sign in (-1.0, 1.0):
            hx = cx + dx * hand_fwd + px * (sign * hand_side)
            hy = cy + dy * hand_fwd + py * (sign * hand_side)
            painter.drawEllipse(QRectF(hx - hand_r, hy - hand_r, hand_r * 2.0, hand_r * 2.0))

        # Torso / hombros (traje espacial retro celeste)
        body_r = cell * 0.31
        painter.setPen(QPen(QColor("#E0F2FE"), 1.8))
        painter.setBrush(QBrush(QColor("#0284C7")))
        painter.drawEllipse(QRectF(cx - body_r, cy - body_r, body_r * 2.0, body_r * 2.0))

        # Casco / cabeza estilizada
        head_r = cell * 0.22
        hx = cx + dx * (cell * 0.04)
        hy = cy + dy * (cell * 0.04)
        painter.setPen(QPen(QColor("#0C4A6E"), 1.4))
        painter.setBrush(QBrush(QColor("#38BDF8")))
        painter.drawEllipse(QRectF(hx - head_r, hy - head_r, head_r * 2.0, head_r * 2.0))

        # Ojos / visor orientados según la dirección de movimiento
        eye_r = max(1.8, cell * 0.068)
        eye_fwd = head_r * 0.45
        eye_side = head_r * 0.46
        painter.setPen(Qt.NoPen)
        for sign in (-1.0, 1.0):
            ex = hx + dx * eye_fwd + px * (sign * eye_side)
            ey = hy + dy * eye_fwd + py * (sign * eye_side)
            painter.setBrush(QBrush(QColor("#F8FAFC")))
            painter.drawEllipse(QRectF(ex - eye_r, ey - eye_r, eye_r * 2.0, eye_r * 2.0))
            pr = eye_r * 0.55
            painter.setBrush(QBrush(QColor("#0F172A")))
            painter.drawEllipse(
                QRectF(
                    ex + dx * (eye_r * 0.22) - pr,
                    ey + dy * (eye_r * 0.22) - pr,
                    pr * 2.0,
                    pr * 2.0,
                )
            )
