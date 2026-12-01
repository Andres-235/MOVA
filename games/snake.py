"""Minijuego 1: La culebrita (Snake) — control ↑ ↓ ← → + Start (pausa).

Reglas cubiertas: F.2 #1 [C], F.3.1–F.3.4 [C], R9.8 [C].
Arte vectorial propio con cuerpo suavizado/conectado, degradado de escamas,
cabeza redondeada con ojos direccionales, lengua animada y manzana detallada.
"""

from __future__ import annotations

import math
import random
from collections import deque
from typing import Any, Optional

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

SNAKE_BOARD_PRESETS: tuple[tuple[str, str, int, int, str], ...] = (
    ("classic", "Clásico (20×15)", 20, 15, "Tablero clásico con celdas amplias"),
    ("wide", "Amplio (26×18)", 26, 18, "Más espacio para giros cómodos"),
    ("large", "Grande (32×22)", 32, 22, "Tablero grande para partidas largas"),
)
_PRESETS_BY_ID: dict[str, tuple[str, str, int, int, str]] = {
    p[0]: p for p in SNAKE_BOARD_PRESETS
}


def _lerp_channel(a: int, b: int, t: float) -> int:
    return int(round(a + (b - a) * max(0.0, min(1.0, t))))


class SnakeGame(BaseMiniGame):
    """La culebrita estilizada en tema oscuro con primitivas vectoriales (F.3.3)."""

    title = "La culebrita"
    subtitle = "Come las manzanas sin chocar con las paredes ni contigo mismo"
    score_key = "snake"
    controls_hint = "↑ ↓ ← → girar | A reiniciar al perder | Start pausa"

    GOLDEN_APPLE_POINTS: int = 40
    GOLDEN_APPLE_GROWTH: int = 2
    GOLDEN_APPLE_DURATION_S: float = 9.0
    GOLDEN_APPLE_MIN_APPLES: int = 4
    GOLDEN_APPLE_MAX_APPLES: int = 5

    def __init__(
        self,
        cols: int = 20,
        rows: int = 15,
        step_interval_s: float = 0.22,
        rng: Optional[random.Random] = None,
        variant: str = GAME_VARIANT_STANDARD,
        hold_confirm_ms: int = 600,
    ) -> None:
        super().__init__(variant=variant, hold_confirm_ms=hold_confirm_ms)
        self.cols = cols
        self.rows = rows
        self.base_step_s = step_interval_s
        self._rng = rng or random.Random()

        self.board_size_id: str = "classic"
        self.board_size: str = f"{self.cols}x{self.rows}"
        self.mode: str = f"{self.board_size_id}_{self.board_size}"
        for idx, (pid, _lbl, pcols, prows, _desc) in enumerate(SNAKE_BOARD_PRESETS):
            if pcols == self.cols and prows == self.rows:
                self.board_size_id = pid
                self._internal_menu_index = idx
                break

        self.snake: deque[tuple[int, int]] = deque()
        self.direction: tuple[int, int] = (1, 0)
        self._dir_queue: deque[tuple[int, int]] = deque()
        self.food: tuple[int, int] = (0, 0)
        self.golden_food: Optional[tuple[int, int]] = None
        self.golden_food_timer_s: float = 0.0
        self.golden_food_duration_s: float = self.GOLDEN_APPLE_DURATION_S
        self._normal_apples_since_golden: int = 0
        self._next_golden_threshold: int = self.GOLDEN_APPLE_MIN_APPLES
        self._accum_s: float = 0.0
        self._anim_time_s: float = 0.0
        self.best_session_score: int = 0

        self._update_board_metadata()
        self.reset()
        if self.is_extended_variant():
            self.open_internal_menu()

    def _update_board_metadata(self) -> None:
        self.board_size = f"{self.cols}x{self.rows}"
        if self.is_extended_variant():
            self.mode = f"{self.board_size_id}_{self.board_size}"
        else:
            self.mode = f"standard_{self.board_size}"
        self.session_metadata = {
            "variant": self.variant,
            "mode": self.mode,
            "board_size": self.board_size,
            "board_size_id": self.board_size_id,
            "cols": self.cols,
            "rows": self.rows,
        }

    def get_internal_menu_title(self) -> str:
        return "La culebrita — Tamaño del tablero"

    def get_internal_menu_subtitle(self) -> str:
        return "Modo Extendido · Manzanas doradas cada 4–5 manzanas (+40 pts)"

    def get_internal_menu_options(self) -> tuple[MenuOption, ...]:
        if not self.is_extended_variant():
            return ()
        return tuple(
            MenuOption(pid, label, desc)
            for pid, label, _c, _r, desc in SNAKE_BOARD_PRESETS
        )

    def set_board_size(self, preset_id: str) -> None:
        preset = _PRESETS_BY_ID.get(preset_id)
        if preset is None:
            return
        pid, _label, cols, rows, _desc = preset
        self.board_size_id = pid
        self.cols = cols
        self.rows = rows
        for idx, item in enumerate(SNAKE_BOARD_PRESETS):
            if item[0] == pid:
                self._internal_menu_index = idx
                break
        self._update_board_metadata()

    def on_internal_menu_selected(self, option_id: str) -> None:
        self.set_board_size(option_id)
        self.close_internal_menu()
        self.reset()

    def get_best_session_score(self) -> int:
        """Retorna el puntaje máximo alcanzado durante la sesión actual."""
        return max(int(getattr(self, "best_session_score", 0)), int(self.score))

    def reset(self) -> None:
        self.best_session_score = self.get_best_session_score()
        cx, cy = self.cols // 2, self.rows // 2
        self.snake = deque([(cx, cy), (cx - 1, cy), (cx - 2, cy)])
        self.direction = (1, 0)
        self._dir_queue.clear()
        self.score = 0
        self.game_over = False
        self.paused = False
        self.status_message = ""
        self.golden_food = None
        self.golden_food_timer_s = 0.0
        self._normal_apples_since_golden = 0
        self._next_golden_threshold = (
            self._rng.randint(self.GOLDEN_APPLE_MIN_APPLES, self.GOLDEN_APPLE_MAX_APPLES)
            if self.is_extended_variant()
            else self.GOLDEN_APPLE_MIN_APPLES
        )
        self._accum_s = 0.0
        self._anim_time_s = 0.0
        self._update_board_metadata()
        self._spawn_food()

    def _free_cells(self, *, exclude_food: bool = False, exclude_golden: bool = True) -> list[tuple[int, int]]:
        occupied = set(self.snake)
        if exclude_food:
            occupied.add(self.food)
        if exclude_golden and self.golden_food is not None:
            occupied.add(self.golden_food)
        return [
            (x, y)
            for x in range(self.cols)
            for y in range(self.rows)
            if (x, y) not in occupied
        ]

    def _spawn_food(self) -> None:
        free = self._free_cells(exclude_food=False, exclude_golden=True)
        if not free:
            self.game_over = True
            self.status_message = "¡Tablero completado!"
            return
        self.food = self._rng.choice(free)

    def _spawn_golden_food(self) -> bool:
        if not self.is_extended_variant():
            return False
        free = self._free_cells(exclude_food=True, exclude_golden=False)
        if not free:
            return False
        self.golden_food = self._rng.choice(free)
        self.golden_food_timer_s = self.golden_food_duration_s
        return True

    @property
    def step_interval_s(self) -> float:
        # Aceleración progresiva moderada para accesibilidad con gestos
        return max(0.11, self.base_step_s - (self.score // 50) * 0.012)

    def handle_event(self, event: GameEvent) -> None:
        if self.handle_menu_event(event):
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

        vec = _DIR_VECTORS.get(event.button)
        if vec is not None:
            ref_dir = self._dir_queue[-1] if self._dir_queue else self.direction
            # Evitar giro de 180° inmediato sobre sí misma
            if (vec[0] + ref_dir[0] != 0 or vec[1] + ref_dir[1] != 0) and vec != ref_dir:
                if len(self._dir_queue) < 2:
                    self._dir_queue.append(vec)

    def step(self) -> None:
        """Avanza exactamente un paso lógico en la grilla."""
        if self.game_over or self.paused or self.in_internal_menu:
            return
        if self._dir_queue:
            self.direction = self._dir_queue.popleft()

        hx, hy = self.snake[0]
        nx, ny = hx + self.direction[0], hy + self.direction[1]

        # Colisión con bordes
        if not (0 <= nx < self.cols and 0 <= ny < self.rows):
            self.game_over = True
            self.status_message = "¡Chocaste con el borde!"
            return

        will_eat_normal = (nx, ny) == self.food
        will_eat_golden = (
            self.is_extended_variant()
            and self.golden_food is not None
            and (nx, ny) == self.golden_food
        )
        will_eat = will_eat_normal or will_eat_golden
        body_to_check = list(self.snake) if will_eat else list(self.snake)[:-1]
        if (nx, ny) in body_to_check:
            self.game_over = True
            self.status_message = "¡Chocaste con tu propio cuerpo!"
            return

        self.snake.appendleft((nx, ny))
        if will_eat_normal:
            self.score += 10
            self.best_session_score = max(self.best_session_score, self.score)
            if self.is_extended_variant():
                self._normal_apples_since_golden += 1
                if (
                    self.golden_food is None
                    and self._normal_apples_since_golden >= self._next_golden_threshold
                ):
                    self._spawn_golden_food()
                    self._normal_apples_since_golden = 0
                    self._next_golden_threshold = self._rng.randint(
                        self.GOLDEN_APPLE_MIN_APPLES,
                        self.GOLDEN_APPLE_MAX_APPLES,
                    )
            self._spawn_food()
        elif will_eat_golden:
            self.score += self.GOLDEN_APPLE_POINTS
            self.best_session_score = max(self.best_session_score, self.score)
            # Crecer +2 segmentos totales (1 al no hacer pop + 1 duplicando la cola)
            extra = max(0, self.GOLDEN_APPLE_GROWTH - 1)
            for _ in range(extra):
                self.snake.append(self.snake[-1])
            self.golden_food = None
            self.golden_food_timer_s = 0.0
        else:
            self.snake.pop()

    def update(self, dt: float) -> None:
        if self.update_menu(dt):
            return
        if self.game_over or self.paused:
            return
        dt_clamped = max(0.0, dt)
        self._anim_time_s += dt_clamped
        if self.is_extended_variant() and self.golden_food is not None:
            self.golden_food_timer_s -= dt_clamped
            if self.golden_food_timer_s <= 0.0:
                self.golden_food = None
                self.golden_food_timer_s = 0.0
        self._accum_s += dt_clamped
        interval = self.step_interval_s
        while self._accum_s >= interval and not self.game_over:
            self._accum_s -= interval
            self.step()

    def draw(self, surface: Any, width: int = 640, height: int = 480) -> None:
        from PySide6.QtCore import QPointF, QRectF, Qt
        from PySide6.QtGui import (
            QBrush,
            QColor,
            QFont,
            QPainterPath,
            QPen,
            QPolygonF,
            QRadialGradient,
        )

        painter = surface
        painter.fillRect(0, 0, width, height, QColor("#090F1D"))

        margin_top = 48
        margin = 20
        avail_w = max(100, width - 2 * margin)
        avail_h = max(100, height - margin_top - margin)
        cell = max(8, min(avail_w // self.cols, avail_h // self.rows))
        board_w = cell * self.cols
        board_h = cell * self.rows
        ox = (width - board_w) // 2
        oy = margin_top + (avail_h - board_h) // 2

        # Arena con tablero ajedrezado sutil de alto contraste
        tile_a = QColor("#0F1A2B")
        tile_b = QColor("#132035")
        painter.setPen(Qt.NoPen)
        for r in range(self.rows):
            for c in range(self.cols):
                painter.setBrush(tile_a if (r + c) % 2 == 0 else tile_b)
                painter.drawRect(ox + c * cell, oy + r * cell, cell, cell)

        # Marco brillante del tablero
        painter.setPen(QPen(QColor("#38BDF8"), 2.5))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(ox - 1, oy - 1, board_w + 2, board_h + 2), 6, 6)

        # --- Manzana detallada con sombra, degradado, brillo y hoja ---
        self._draw_apple(painter, ox, oy, cell, QPointF, QRectF, QColor, QBrush, QPen, QPainterPath, QRadialGradient, Qt)

        # --- Manzana dorada temporal (solo Extendido) con anillo de cuenta regresiva ---
        if self.is_extended_variant() and self.golden_food is not None:
            self._draw_golden_apple(
                painter, ox, oy, cell, QPointF, QRectF, QColor, QBrush, QPen, QPainterPath, QRadialGradient, Qt
            )

        # --- Serpiente estilizada con cuerpo conectado, degradado, escamas, ojos y lengua ---
        self._draw_snake(painter, ox, oy, cell, QPointF, QRectF, QColor, QBrush, QPen, QPolygonF, Qt)

        # HUD superior
        painter.setPen(QColor("#F8FAFC"))
        painter.setFont(QFont("Segoe UI", 13, QFont.Bold))
        painter.drawText(ox, 32, f"La culebrita  |  Puntos: {self.score}")
        painter.setPen(QColor("#94A3B8"))
        painter.setFont(QFont("Segoe UI", 10))
        right_hud = f"Longitud: {len(self.snake)}"
        if self.is_extended_variant():
            right_hud = f"Tablero {self.cols}×{self.rows}  |  {right_hud}"
            if self.golden_food is not None:
                right_hud = f"★ {max(0.0, self.golden_food_timer_s):.1f}s  |  {right_hud}"
        painter.drawText(
            QRectF(ox, 12, board_w, 24),
            Qt.AlignRight | Qt.AlignVCenter,
            right_hud,
        )

        self._draw_overlay(painter, width, height)

    def _draw_apple(
        self,
        painter: Any,
        ox: int,
        oy: int,
        cell: int,
        QPointF: Any,
        QRectF: Any,
        QColor: Any,
        QBrush: Any,
        QPen: Any,
        QPainterPath: Any,
        QRadialGradient: Any,
        Qt: Any,
    ) -> None:
        fx, fy = self.food
        cx = ox + (fx + 0.5) * cell
        cy = oy + (fy + 0.5) * cell
        pulse = 1.0 + 0.04 * math.sin(self._anim_time_s * 5.0)
        r = cell * 0.38 * pulse

        # Sombra sutil debajo de la manzana
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(0, 0, 0, 95)))
        painter.drawEllipse(QRectF(cx - r * 0.85, cy + r * 0.62, r * 1.7, r * 0.45))

        # Cuerpo de la manzana con degradado radial
        grad = QRadialGradient(QPointF(cx - r * 0.3, cy - r * 0.3), r * 1.35)
        grad.setColorAt(0.0, QColor("#FDA4AF"))
        grad.setColorAt(0.32, QColor("#EF4444"))
        grad.setColorAt(1.0, QColor("#991B1B"))
        painter.setBrush(QBrush(grad))
        painter.setPen(QPen(QColor("#7F1D1D"), 1.2))
        painter.drawEllipse(QRectF(cx - r, cy - r * 0.88, r * 2.0, r * 1.88))

        # Brillo especular
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(255, 255, 255, 165)))
        painter.drawEllipse(QRectF(cx - r * 0.56, cy - r * 0.56, r * 0.46, r * 0.30))

        # Tallo curvo
        stem = QPainterPath()
        stem.moveTo(cx, cy - r * 0.78)
        stem.quadTo(cx + r * 0.12, cy - r * 1.25, cx + r * 0.30, cy - r * 1.30)
        painter.setPen(QPen(QColor("#92400E"), max(1.8, cell * 0.08), Qt.SolidLine, Qt.RoundCap))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(stem)

        # Hoja verde brillante
        leaf = QPainterPath()
        leaf.moveTo(cx + r * 0.08, cy - r * 1.02)
        leaf.quadTo(cx + r * 0.62, cy - r * 1.38, cx + r * 0.80, cy - r * 0.88)
        leaf.quadTo(cx + r * 0.42, cy - r * 0.74, cx + r * 0.08, cy - r * 1.02)
        painter.setPen(QPen(QColor("#15803D"), 1.0))
        painter.setBrush(QBrush(QColor("#4ADE80")))
        painter.drawPath(leaf)

    def _draw_golden_apple(
        self,
        painter: Any,
        ox: int,
        oy: int,
        cell: int,
        QPointF: Any,
        QRectF: Any,
        QColor: Any,
        QBrush: Any,
        QPen: Any,
        QPainterPath: Any,
        QRadialGradient: Any,
        Qt: Any,
    ) -> None:
        if self.golden_food is None:
            return
        gx, gy = self.golden_food
        cx = ox + (gx + 0.5) * cell
        cy = oy + (gy + 0.5) * cell
        pulse = 1.0 + 0.06 * math.sin(self._anim_time_s * 7.5)
        r = cell * 0.37 * pulse
        ratio = max(
            0.0,
            min(1.0, self.golden_food_timer_s / max(0.01, self.golden_food_duration_s)),
        )

        # Halo dorado brillante
        halo_r = cell * 0.78
        halo = QRadialGradient(QPointF(cx, cy), halo_r)
        halo.setColorAt(0.0, QColor(253, 224, 71, 130))
        halo.setColorAt(0.55, QColor(250, 204, 21, 55))
        halo.setColorAt(1.0, QColor(250, 204, 21, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(halo))
        painter.drawEllipse(QRectF(cx - halo_r, cy - halo_r, halo_r * 2.0, halo_r * 2.0))

        # Anillo visual de cuenta regresiva alrededor de la manzana dorada
        ring_r = cell * 0.52
        ring_rect = QRectF(cx - ring_r, cy - ring_r, ring_r * 2.0, ring_r * 2.0)
        ring_w = max(2.0, cell * 0.11)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(250, 204, 21, 65), ring_w))
        painter.drawEllipse(ring_rect)
        ring_color = QColor("#FDE047") if self.golden_food_timer_s > 2.5 else QColor("#FB923C")
        painter.setPen(QPen(ring_color, ring_w, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(ring_rect, 90 * 16, -int(round(ratio * 360.0 * 16.0)))

        # Cuerpo dorado con degradado metálico brillante
        grad = QRadialGradient(QPointF(cx - r * 0.32, cy - r * 0.32), r * 1.4)
        grad.setColorAt(0.0, QColor("#FEF9C3"))
        grad.setColorAt(0.35, QColor("#FACC15"))
        grad.setColorAt(1.0, QColor("#A16207"))
        painter.setBrush(QBrush(grad))
        painter.setPen(QPen(QColor("#854D0E"), 1.2))
        painter.drawEllipse(QRectF(cx - r, cy - r * 0.88, r * 2.0, r * 1.88))

        # Destello especular
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(255, 255, 255, 210)))
        painter.drawEllipse(QRectF(cx - r * 0.55, cy - r * 0.55, r * 0.48, r * 0.32))

        # Tallo y hoja
        stem = QPainterPath()
        stem.moveTo(cx, cy - r * 0.78)
        stem.quadTo(cx + r * 0.12, cy - r * 1.22, cx + r * 0.28, cy - r * 1.28)
        painter.setPen(QPen(QColor("#92400E"), max(1.6, cell * 0.075), Qt.SolidLine, Qt.RoundCap))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(stem)

        leaf = QPainterPath()
        leaf.moveTo(cx + r * 0.08, cy - r * 1.0)
        leaf.quadTo(cx + r * 0.58, cy - r * 1.32, cx + r * 0.76, cy - r * 0.86)
        leaf.quadTo(cx + r * 0.40, cy - r * 0.72, cx + r * 0.08, cy - r * 1.0)
        painter.setPen(QPen(QColor("#15803D"), 1.0))
        painter.setBrush(QBrush(QColor("#86EFAC")))
        painter.drawPath(leaf)

    def _draw_snake(
        self,
        painter: Any,
        ox: int,
        oy: int,
        cell: int,
        QPointF: Any,
        QRectF: Any,
        QColor: Any,
        QBrush: Any,
        QPen: Any,
        QPolygonF: Any,
        Qt: Any,
    ) -> None:
        segments = list(self.snake)
        if not segments:
            return

        n = len(segments)
        centers = [
            QPointF(ox + (sx + 0.5) * cell, oy + (sy + 0.5) * cell)
            for sx, sy in segments
        ]

        def _body_color(idx: int) -> Any:
            t = idx / float(max(1, n - 1))
            # Degradado brillante: cabeza verde lima (#4ADE80) -> cuerpo esmeralda (#10B981) -> cola teal (#0F766E)
            if t < 0.5:
                k = t * 2.0
                r = _lerp_channel(74, 16, k)
                g = _lerp_channel(222, 185, k)
                b = _lerp_channel(128, 129, k)
            else:
                k = (t - 0.5) * 2.0
                r = _lerp_channel(16, 15, k)
                g = _lerp_channel(185, 118, k)
                b = _lerp_channel(129, 110, k)
            return QColor(r, g, b)

        def _seg_radius(idx: int) -> float:
            if idx == 0:
                return cell * 0.46
            t = idx / float(max(1, n - 1))
            # Adelgazamiento suave hacia la cola
            return cell * (0.42 - 0.14 * (t ** 1.4))

        # 1) Sombra suave debajo de todo el cuerpo
        for i in range(n - 1, 0, -1):
            w_shadow = _seg_radius(i) * 2.0
            pen_sh = QPen(QColor(0, 0, 0, 80), w_shadow, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(pen_sh)
            painter.drawLine(
                QPointF(centers[i].x(), centers[i].y() + 2.5),
                QPointF(centers[i - 1].x(), centers[i - 1].y() + 2.5),
            )

        # 2) Contorno exterior oscuro para nitidez sobre el tablero
        for i in range(n - 1, 0, -1):
            w_out = _seg_radius(i) * 2.0 + 3.0
            painter.setPen(QPen(QColor("#064E3B"), w_out, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(centers[i], centers[i - 1])

        # 3) Cuerpo conectado con degradado continuo de cola a cabeza
        for i in range(n - 1, 0, -1):
            w_seg = _seg_radius(i) * 2.0
            painter.setPen(QPen(_body_color(i), w_seg, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(centers[i], centers[i - 1])

        # 4) Detalle sutil de escamas en cada segmento del cuerpo
        painter.setPen(Qt.NoPen)
        for i in range(1, n):
            r = _seg_radius(i)
            c = centers[i]
            scale_col = QColor(187, 247, 208, 70 if i % 2 == 0 else 42)
            painter.setBrush(QBrush(scale_col))
            sr = r * 0.48
            diamond = QPolygonF(
                [
                    QPointF(c.x(), c.y() - sr),
                    QPointF(c.x() + sr, c.y()),
                    QPointF(c.x(), c.y() + sr),
                    QPointF(c.x() - sr, c.y()),
                ]
            )
            painter.drawPolygon(diamond)

        # 5) Lengua animada bifurcada delante de la cabeza
        head = centers[0]
        dx, dy = self.direction
        px, py = -dy, dx  # vector perpendicular
        hr = _seg_radius(0)

        tongue_wave = math.sin(self._anim_time_s * 7.5)
        if not self.game_over and tongue_wave > -0.15:
            ext = (0.38 + 0.34 * max(0.0, tongue_wave)) * cell
            base_x = head.x() + dx * (hr * 0.85)
            base_y = head.y() + dy * (hr * 0.85)
            mid_x = base_x + dx * (ext * 0.68)
            mid_y = base_y + dy * (ext * 0.68)
            tip_x = base_x + dx * ext
            tip_y = base_y + dy * ext
            fork = cell * 0.12

            t_pen = QPen(QColor("#F43F5E"), max(1.8, cell * 0.08), Qt.SolidLine, Qt.RoundCap)
            painter.setPen(t_pen)
            painter.drawLine(QPointF(base_x, base_y), QPointF(mid_x, mid_y))
            painter.drawLine(
                QPointF(mid_x, mid_y), QPointF(tip_x + px * fork, tip_y + py * fork)
            )
            painter.drawLine(
                QPointF(mid_x, mid_y), QPointF(tip_x - px * fork, tip_y - py * fork)
            )

        # 6) Cabeza redondeada estilizada
        painter.setPen(QPen(QColor("#064E3B"), 2.0))
        painter.setBrush(QBrush(QColor("#4ADE80")))
        painter.drawEllipse(QRectF(head.x() - hr, head.y() - hr, hr * 2.0, hr * 2.0))

        # Brillo sutil en la frente
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(220, 252, 231, 95)))
        painter.drawEllipse(
            QRectF(
                head.x() - hr * 0.45,
                head.y() - hr * 0.55,
                hr * 0.90,
                hr * 0.55,
            )
        )

        # 7) Ojos orientados hacia la dirección de movimiento
        eye_fwd = hr * 0.32
        eye_side = hr * 0.48
        eye_r = max(2.8, cell * 0.145)
        pupil_r = max(1.6, eye_r * 0.56)
        pupil_shift = eye_r * 0.28

        for sign in (-1.0, 1.0):
            ex = head.x() + dx * eye_fwd + px * (sign * eye_side)
            ey = head.y() + dy * eye_fwd + py * (sign * eye_side)
            painter.setPen(QPen(QColor("#064E3B"), 1.0))
            painter.setBrush(QBrush(QColor("#F8FAFC")))
            painter.drawEllipse(QRectF(ex - eye_r, ey - eye_r, eye_r * 2.0, eye_r * 2.0))

            if self.game_over:
                # Ojos en X al chocar
                painter.setPen(QPen(QColor("#0F172A"), 1.6))
                d = eye_r * 0.55
                painter.drawLine(QPointF(ex - d, ey - d), QPointF(ex + d, ey + d))
                painter.drawLine(QPointF(ex + d, ey - d), QPointF(ex - d, ey + d))
            else:
                qx = ex + dx * pupil_shift
                qy = ey + dy * pupil_shift
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QColor("#0F172A")))
                painter.drawEllipse(
                    QRectF(qx - pupil_r, qy - pupil_r, pupil_r * 2.0, pupil_r * 2.0)
                )
                # Pequeño destello blanco en el ojo
                painter.setBrush(QBrush(QColor("#FFFFFF")))
                gr = max(0.8, pupil_r * 0.36)
                painter.drawEllipse(QRectF(qx - gr * 1.1, qy - gr * 1.1, gr * 2.0, gr * 2.0))

    def _draw_overlay(self, painter: Any, width: int, height: int) -> None:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QFont

        if not self.paused and not self.game_over:
            return
        painter.fillRect(0, 0, width, height, QColor(10, 15, 30, 185))
        painter.setPen(QColor("#F8FAFC"))
        painter.setFont(QFont("Segoe UI", 24, QFont.Bold))
        title = "PAUSA" if self.paused else "FIN DE LA PARTIDA"
        painter.drawText(
            QRectF(0, height // 2 - 56, width, 44),
            Qt.AlignCenter,
            title,
        )
        painter.setFont(QFont("Segoe UI", 12))
        painter.setPen(QColor("#CBD5E1"))
        sub = (
            "Pulsa Start para continuar"
            if self.paused
            else f"{self.status_message} — Puntos: {self.score}. Pulsa A o Start para reiniciar."
        )
        painter.drawText(QRectF(24, height // 2, width - 48, 36), Qt.AlignCenter, sub)
