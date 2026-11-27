"""Minijuego 5: Tres en raya (Triqui) — cursor ↑ ↓ ← → + confirmar manteniendo A 600 ms.

Reglas cubiertas exactamente según ESPECIFICACION_MOVA.md:
- F.2 #5 [C], F.4 [C], F.6.1 [C], R7.17 [C], DP-08 [C]:
  - Tablero clásico 3×3 por turnos contra CPU básica (aleatoria / regla simple, NO Minimax).
  - Gana quien alinee 3 fichas (fila, columna o diagonal).
  - El cursor se mueve con ↑ ↓ ← →; las direcciones NUNCA confirman.
  - Mantener `A` durante `600 ms` (configurable 300–1500 ms) llena un círculo de carga
    alrededor del cursor; al completar coloca la ficha `X`; soltar antes cancela sin colocar.
  - Mantener `A` nunca mueve el cursor.
  - La CPU coloca `O` automáticamente tras una breve pausa para que el turno se perciba.
  - `Start` pausa / reanuda.
"""

from __future__ import annotations

import random
from typing import Any, Optional

from .base import BaseMiniGame, GameEvent

_WIN_LINES: tuple[tuple[tuple[int, int], tuple[int, int], tuple[int, int]], ...] = (
    ((0, 0), (0, 1), (0, 2)),
    ((1, 0), (1, 1), (1, 2)),
    ((2, 0), (2, 1), (2, 2)),
    ((0, 0), (1, 0), (2, 0)),
    ((0, 1), (1, 1), (2, 1)),
    ((0, 2), (1, 2), (2, 2)),
    ((0, 0), (1, 1), (2, 2)),
    ((0, 2), (1, 1), (2, 0)),
)


class TicTacToeGame(BaseMiniGame):
    """Tres en raya 3×3 con confirmación por pulsación mantenida de 600 ms (F.4, F.6.1)."""

    title = "Tres en raya (Triqui)"
    subtitle = "Mueve el cursor con ↑ ↓ ← → y mantén A durante 600 ms para colocar tu ficha"
    score_key = "tictactoe"
    controls_hint = "↑ ↓ ← → mover cursor | Mantener A (600 ms) confirmar | Start pausa"

    def __init__(
        self,
        hold_confirm_ms: int = 600,
        cpu_delay_s: float = 0.45,
        rng: Optional[random.Random] = None,
    ) -> None:
        super().__init__()
        self.hold_confirm_ms: int = max(300, min(1500, int(hold_confirm_ms)))
        self.cpu_delay_s: float = cpu_delay_s
        self._rng = rng or random.Random()

        self.board: list[list[str]] = []
        self.cursor_row: int = 1
        self.cursor_col: int = 1
        self.turn: str = "X"  # "X" = jugador, "O" = CPU básica
        self.winner: Optional[str] = None  # "X", "O", "EMPATE", o None
        self.winning_line: Optional[tuple[tuple[int, int], ...]] = None
        self.wins: int = 0
        self.losses: int = 0
        self.draws: int = 0

        # Estado de pulsación mantenida sobre A (F.4)
        self._holding_a: bool = False
        self._hold_elapsed_ms: float = 0.0
        self._hold_consumed: bool = False
        self._cpu_timer_s: float = 0.0
        self.reset()

    @property
    def hold_progress(self) -> float:
        """Progreso de llenado del círculo de carga [0.0..1.0] (F.4)."""
        if not self._holding_a or self._hold_consumed:
            return 0.0
        return min(1.0, self._hold_elapsed_ms / float(self.hold_confirm_ms))

    @property
    def hold_elapsed_ms(self) -> int:
        return int(self._hold_elapsed_ms) if self._holding_a and not self._hold_consumed else 0

    def reset(self) -> None:
        self.wins = 0
        self.losses = 0
        self.draws = 0
        self.score = 0
        self.paused = False
        self.new_round()

    def new_round(self) -> None:
        """Inicia una nueva ronda conservando el marcador de la sesión."""
        self.board = [[""] * 3 for _ in range(3)]
        self.cursor_row = 1
        self.cursor_col = 1
        self.turn = "X"
        self.winner = None
        self.winning_line = None
        self.game_over = False
        self._holding_a = False
        self._hold_elapsed_ms = 0.0
        self._hold_consumed = False
        self._cpu_timer_s = 0.0
        self.status_message = "Tu turno (X): mantén A 600 ms para colocar"

    def set_hold_state(
        self, button: str, duration_ms: int, hold_confirm_ms: int = 600
    ) -> None:
        self.hold_confirm_ms = max(300, min(1500, int(hold_confirm_ms)))
        if button == "A" and self._holding_a and not self._hold_consumed:
            self._hold_elapsed_ms = max(self._hold_elapsed_ms, float(duration_ms))

    def handle_event(self, event: GameEvent) -> None:
        if event.kind == "release":
            if event.button == "A":
                # Soltar antes de 600 ms cancela sin colocar nada (F.4)
                self._holding_a = False
                self._hold_elapsed_ms = 0.0
                self._hold_consumed = False
            return

        if event.button == "Start":
            if self.game_over:
                self.new_round()
            else:
                self.toggle_pause()
                if self.paused:
                    self._holding_a = False
                    self._hold_elapsed_ms = 0.0
            return

        if self.paused:
            return

        if self.game_over:
            if event.button == "A":
                self.new_round()
            return

        # F.4: Las 4 direcciones SOLO mueven el cursor (nunca confirman)
        if event.button in ("Arriba", "Abajo", "Izquierda", "Derecha"):
            # Si estaba cargando A en otra casilla, cancelar la carga al moverse
            self._holding_a = False
            self._hold_elapsed_ms = 0.0
            if event.button == "Arriba":
                self.cursor_row = (self.cursor_row - 1) % 3
            elif event.button == "Abajo":
                self.cursor_row = (self.cursor_row + 1) % 3
            elif event.button == "Izquierda":
                self.cursor_col = (self.cursor_col - 1) % 3
            elif event.button == "Derecha":
                self.cursor_col = (self.cursor_col + 1) % 3
            return

        # F.4: Mantener A inicia el círculo de carga (no mueve el cursor)
        if event.button == "A" and self.turn == "X":
            if self.board[self.cursor_row][self.cursor_col] == "":
                self._holding_a = True
                self._hold_elapsed_ms = 0.0
                self._hold_consumed = False
            else:
                self.status_message = "Casilla ocupada. Elige otra con ↑ ↓ ← →."

    def update(self, dt: float) -> None:
        if self.paused or self.game_over:
            return
        dt = max(0.0, dt)

        # Turno del jugador: progreso de confirmación mantenida de 600 ms (F.4)
        if self.turn == "X" and self._holding_a and not self._hold_consumed:
            if self.board[self.cursor_row][self.cursor_col] != "":
                self._holding_a = False
                self._hold_elapsed_ms = 0.0
                return
            self._hold_elapsed_ms += dt * 1000.0
            if self._hold_elapsed_ms >= float(self.hold_confirm_ms):
                self._hold_consumed = True
                self._holding_a = False
                self._hold_elapsed_ms = 0.0
                self._place_mark(self.cursor_row, self.cursor_col, "X")
                if not self.game_over:
                    self.turn = "O"
                    self._cpu_timer_s = self.cpu_delay_s
                    self.status_message = "Turno de la CPU..."
            return

        # Turno de la CPU básica con breve pausa perceptible (F.6.1)
        if self.turn == "O":
            self._cpu_timer_s -= dt
            if self._cpu_timer_s <= 0.0:
                self._execute_basic_cpu_move()

    def _place_mark(self, row: int, col: int, mark: str) -> None:
        self.board[row][col] = mark
        line = self._find_winning_line(mark)
        if line is not None:
            self.winner = mark
            self.winning_line = line
            self.game_over = True
            if mark == "X":
                self.wins += 1
                self.score += 100
                self.status_message = "¡Ganaste la ronda! Pulsa A para otra ronda."
            else:
                self.losses += 1
                self.status_message = "Ganó la CPU. Pulsa A para otra ronda."
            return

        if all(cell != "" for r in self.board for cell in r):
            self.winner = "EMPATE"
            self.game_over = True
            self.draws += 1
            self.score += 25
            self.status_message = "¡Empate! Pulsa A para otra ronda."

    def _execute_basic_cpu_move(self) -> None:
        """CPU básica deliberadamente simple (NO Minimax, F.6.1)."""
        empties = [
            (r, c)
            for r in range(3)
            for c in range(3)
            if self.board[r][c] == ""
        ]
        if not empties:
            return
        r, c = self._rng.choice(empties)
        self._place_mark(r, c, "O")
        if not self.game_over:
            self.turn = "X"
            self.status_message = "Tu turno (X): mantén A 600 ms para confirmar"

    def _find_winning_line(self, mark: str) -> Optional[tuple[tuple[int, int], ...]]:
        for line in _WIN_LINES:
            if all(self.board[r][c] == mark for r, c in line):
                return line
        return None

    def draw(self, surface: Any, width: int = 640, height: int = 480) -> None:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QBrush, QColor, QFont, QPen

        painter = surface
        painter.fillRect(0, 0, width, height, QColor("#0B1120"))

        margin_top = 64
        margin_bottom = 44
        side = min(width - 64, height - margin_top - margin_bottom)
        side = max(180, side)
        ox = (width - side) // 2
        oy = margin_top + (height - margin_top - margin_bottom - side) // 2
        cell = side / 3.0

        # HUD superior
        painter.setPen(QColor("#F8FAFC"))
        painter.setFont(QFont("Segoe UI", 13, QFont.Bold))
        painter.drawText(
            QRectF(16, 12, width - 32, 24),
            Qt.AlignCenter,
            f"Tres en raya  |  Victorias: {self.wins}  Empates: {self.draws}  CPU: {self.losses}",
        )
        painter.setPen(QColor("#38BDF8"))
        painter.setFont(QFont("Segoe UI", 10))
        painter.drawText(
            QRectF(16, 36, width - 32, 22), Qt.AlignCenter, self.status_message
        )

        # Tablero 3×3
        for r in range(3):
            for c in range(3):
                cx = ox + c * cell
                cy = oy + r * cell
                is_cursor = (r == self.cursor_row and c == self.cursor_col)
                is_win_cell = (
                    self.winning_line is not None and (r, c) in self.winning_line
                )
                bg = QColor("#1E293B") if not is_win_cell else QColor("#14532D")
                painter.setBrush(QBrush(bg))
                border_col = QColor("#38BDF8") if is_cursor else QColor("#334155")
                border_w = 4 if is_cursor else 2
                painter.setPen(QPen(border_col, border_w))
                painter.drawRoundedRect(
                    QRectF(cx + 5, cy + 5, cell - 10, cell - 10), 12, 12
                )

                mark = self.board[r][c]
                if mark == "X":
                    painter.setPen(QPen(QColor("#38BDF8"), 7, Qt.SolidLine, Qt.RoundCap))
                    m = cell * 0.26
                    painter.drawLine(
                        int(cx + m), int(cy + m), int(cx + cell - m), int(cy + cell - m)
                    )
                    painter.drawLine(
                        int(cx + cell - m), int(cy + m), int(cx + m), int(cy + cell - m)
                    )
                elif mark == "O":
                    painter.setPen(QPen(QColor("#F97316"), 7))
                    painter.setBrush(Qt.NoBrush)
                    m = cell * 0.24
                    painter.drawEllipse(QRectF(cx + m, cy + m, cell - 2 * m, cell - 2 * m))

                # Círculo de carga de 600 ms alrededor del cursor (F.4, DP-08)
                if is_cursor and self.turn == "X" and not self.game_over:
                    ring_m = cell * 0.14
                    ring_rect = QRectF(
                        cx + ring_m, cy + ring_m, cell - 2 * ring_m, cell - 2 * ring_m
                    )
                    prog = self.hold_progress
                    if prog > 0.0:
                        painter.setPen(QPen(QColor("#334155"), 6))
                        painter.setBrush(Qt.NoBrush)
                        painter.drawEllipse(ring_rect)

                        ring_col = QColor("#22C55E") if prog >= 1.0 else QColor("#FACC15")
                        painter.setPen(QPen(ring_col, 7, Qt.SolidLine, Qt.RoundCap))
                        # Qt usa 1/16 de grado, sentido horario negativo desde las 12 (90°)
                        span = int(-360.0 * prog * 16)
                        painter.drawArc(ring_rect, 90 * 16, span)

                        painter.setPen(QColor("#F8FAFC"))
                        painter.setFont(QFont("Segoe UI", 10, QFont.Bold))
                        painter.drawText(
                            ring_rect,
                            Qt.AlignCenter,
                            f"{self.hold_elapsed_ms}/{self.hold_confirm_ms} ms",
                        )
                    elif mark == "":
                        painter.setPen(QColor("#64748B"))
                        painter.setFont(QFont("Segoe UI", 9))
                        painter.drawText(
                            QRectF(cx + 8, cy + cell - 28, cell - 16, 18),
                            Qt.AlignCenter,
                            "Mantén A",
                        )

        # Pie informativo
        painter.setPen(QColor("#94A3B8"))
        painter.setFont(QFont("Segoe UI", 9))
        painter.drawText(
            QRectF(16, height - 30, width - 32, 22),
            Qt.AlignCenter,
            f"Confirmación mantenida: {self.hold_confirm_ms} ms  |  Start: Pausa",
        )

        if self.paused:
            painter.fillRect(0, 0, width, height, QColor(10, 15, 30, 185))
            painter.setPen(QColor("#F8FAFC"))
            painter.setFont(QFont("Segoe UI", 24, QFont.Bold))
            painter.drawText(QRectF(0, height // 2 - 44, width, 42), Qt.AlignCenter, "PAUSA")
            painter.setPen(QColor("#CBD5E1"))
            painter.setFont(QFont("Segoe UI", 12))
            painter.drawText(
                QRectF(24, height // 2 + 4, width - 48, 32),
                Qt.AlignCenter,
                "Pulsa Start para reanudar",
            )
