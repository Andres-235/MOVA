"""Minijuego 4: Sokoban — control ↑ ↓ ← → (+ A reiniciar nivel) + Start (pausa).

Reglas cubiertas: F.2 #3 [C], F.3.1–F.3.4 [C], R9.8 [C].
Incluye 10 niveles de dificultad progresiva verificados y gráficos vectoriales retro:
muros de ladrillo con relieve, cajas de madera con refuerzos diagonales que cambian
a dorado/verde brillante sobre objetivo, dianas luminosas y personaje direccional.
"""

from __future__ import annotations

import math
from typing import Any

from .base import BaseMiniGame, GameEvent

_DIR_VECTORS: dict[str, tuple[int, int]] = {
    "Arriba": (0, -1),
    "Abajo": (0, 1),
    "Izquierda": (-1, 0),
    "Derecha": (1, 0),
}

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


class SokobanGame(BaseMiniGame):
    """Sokoban de 10 niveles con gráficos vectoriales retro y personaje direccional."""

    title = "Sokoban"
    subtitle = "Empuja todas las cajas hacia las dianas luminosas (10 niveles)"
    score_key = "sokoban"
    controls_hint = "↑ ↓ ← → mover y empujar | A reiniciar nivel | Start pausa"

    def __init__(self, levels: tuple[tuple[str, ...], ...] = SOKOBAN_LEVELS) -> None:
        super().__init__()
        self.levels = levels
        self.level_index: int = 0
        self.walls: set[tuple[int, int]] = set()
        self.goals: set[tuple[int, int]] = set()
        self.boxes: set[tuple[int, int]] = set()
        self.player: tuple[int, int] = (1, 1)
        self.facing: tuple[int, int] = (1, 0)
        self.grid_w: int = 0
        self.grid_h: int = 0
        self.moves: int = 0
        self.levels_completed: int = 0
        self._anim_time_s: float = 0.0
        self.reset()

    def reset(self) -> None:
        self.level_index = 0
        self.levels_completed = 0
        self.score = 0
        self.game_over = False
        self.paused = False
        self.status_message = ""
        self._anim_time_s = 0.0
        self._load_level(0)

    def _load_level(self, idx: int) -> None:
        raw = self.levels[idx]
        self.walls.clear()
        self.goals.clear()
        self.boxes.clear()
        self.grid_h = len(raw)
        self.grid_w = max(len(row) for row in raw)
        self.moves = 0
        self.facing = (1, 0)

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

    def is_level_solved(self) -> bool:
        return bool(self.goals) and self.goals.issubset(self.boxes)

    def move_player(self, direction: str) -> bool:
        if self.game_over or self.paused:
            return False
        vec = _DIR_VECTORS.get(direction)
        if vec is None:
            return False
        dx, dy = vec
        # El personaje siempre orienta la mirada hacia donde intenta moverse
        self.facing = (dx, dy)
        nx, ny = self.player[0] + dx, self.player[1] + dy

        if (nx, ny) in self.walls:
            return False

        if (nx, ny) in self.boxes:
            bx, by = nx + dx, ny + dy
            if (bx, by) in self.walls or (bx, by) in self.boxes:
                return False
            self.boxes.remove((nx, ny))
            self.boxes.add((bx, by))

        self.player = (nx, ny)
        self.moves += 1

        if self.is_level_solved():
            self.levels_completed += 1
            self.score += 100
            if self.level_index + 1 < len(self.levels):
                self.level_index += 1
                self.status_message = f"¡Nivel {self.level_index} superado!"
                self._load_level(self.level_index)
            else:
                self.game_over = True
                self.status_message = "¡Completaste los 10 niveles de Sokoban!"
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
        if event.button == "A":
            self._load_level(self.level_index)
            self.status_message = "Nivel reiniciado."
            return
        if event.button in _DIR_VECTORS:
            self.move_player(event.button)

    def update(self, dt: float) -> None:
        if not self.paused and not self.game_over:
            self._anim_time_s += max(0.0, dt)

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
        painter.drawText(
            ox,
            34,
            f"Sokoban  |  Nivel {self.level_index + 1}/{len(self.levels)}  |  Puntos: {self.score}",
        )
        painter.setPen(QColor("#94A3B8"))
        painter.setFont(QFont("Segoe UI", 10))
        painter.drawText(
            QRectF(ox, 14, bw, 24),
            Qt.AlignRight | Qt.AlignVCenter,
            f"Pasos: {self.moves}  |  Cajas: {len(self.boxes & self.goals)}/{len(self.goals)}",
        )

        # 1) Piso de piedra retro y muros de ladrillo con relieve
        for y in range(self.grid_h):
            for x in range(self.grid_w):
                rx = ox + x * cell
                ry = oy + y * cell
                if (x, y) in self.walls:
                    self._draw_brick_wall(painter, rx, ry, cell, QRectF, QColor, QBrush, QPen, Qt)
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

        if self.paused or self.game_over:
            painter.fillRect(0, 0, width, height, QColor(10, 15, 30, 185))
            painter.setPen(QColor("#F8FAFC"))
            painter.setFont(QFont("Segoe UI", 24, QFont.Bold))
            painter.drawText(
                QRectF(0, height // 2 - 52, width, 42),
                Qt.AlignCenter,
                "PAUSA" if self.paused else "¡VICTORIA!",
            )
            painter.setPen(QColor("#CBD5E1"))
            painter.setFont(QFont("Segoe UI", 12))
            sub = (
                "Pulsa Start para continuar"
                if self.paused
                else f"{self.status_message} Puntos: {self.score}. Pulsa A o Start para jugar de nuevo."
            )
            painter.drawText(QRectF(24, height // 2, width - 48, 36), Qt.AlignCenter, sub)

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
