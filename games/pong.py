"""Minijuego 3: Pong — control ↑ ↓ (+ A para sacar/reiniciar) + Start (pausa).

Reglas cubiertas: F.2 #4 [C], F.3.1–F.3.4 [C], R9.8 [C].
IA de la CPU balanceada para control facial: velocidad de seguimiento reducida,
retardo y zona muerta de reacción, e imprecisión humana en rebotes rápidos.
"""

from __future__ import annotations

import math
import random
from typing import Any, Optional

from .base import BaseMiniGame, GameEvent


class PongGame(BaseMiniGame):
    """Pong accesible y ganable en coordenadas lógicas [0..1] × [0..1]."""

    title = "Pong"
    subtitle = "Rebota la pelota contra la CPU (primero en llegar a 5 puntos)"
    score_key = "pong"
    controls_hint = "↑ ↓ mover paleta | A sacar / reiniciar | Start pausa"

    def __init__(
        self,
        winning_score: int = 5,
        rng: Optional[random.Random] = None,
    ) -> None:
        super().__init__()
        self.winning_score = winning_score
        self._rng = rng or random.Random()

        self.paddle_h: float = 0.22
        self.paddle_w: float = 0.025
        self.player_x: float = 0.06
        self.cpu_x: float = 0.94

        # Balance de IA justa para control facial:
        # Jugador ágil (0.78) vs CPU más lenta (0.38), con retardo y zona muerta de reacción.
        self.paddle_speed: float = 0.78
        self.cpu_speed: float = 0.38
        self.cpu_idle_speed: float = 0.16
        self.cpu_reaction_delay_s: float = 0.18
        self.cpu_wall_reaction_delay_s: float = 0.11
        self.cpu_deadzone: float = 0.065
        self.cpu_aim_jitter: float = 0.065

        self.ball_radius: float = 0.018

        self.player_y: float = 0.5
        self.cpu_y: float = 0.5
        self.ball_x: float = 0.5
        self.ball_y: float = 0.5
        self.ball_vx: float = 0.0
        self.ball_vy: float = 0.0
        self.player_score: int = 0
        self.cpu_score: int = 0
        self.waiting_serve: bool = True
        self._serve_dir: int = 1
        self._held: set[str] = set()

        # Estado interno de reacción de la CPU
        self._cpu_reaction_timer_s: float = 0.0
        self._cpu_target_offset: float = 0.0
        self._ball_was_heading_to_cpu: bool = False
        self.reset()

    def reset(self) -> None:
        self.player_y = 0.5
        self.cpu_y = 0.5
        self.player_score = 0
        self.cpu_score = 0
        self.score = 0
        self.game_over = False
        self.paused = False
        self.status_message = "Pulsa A para sacar la pelota"
        self._held.clear()
        self._cpu_reaction_timer_s = 0.0
        self._cpu_target_offset = 0.0
        self._ball_was_heading_to_cpu = False
        self._prepare_serve(direction=1)

    def _prepare_serve(self, direction: int) -> None:
        self.ball_x = 0.5
        self.ball_y = 0.5
        self.ball_vx = 0.0
        self.ball_vy = 0.0
        self.waiting_serve = True
        self._serve_dir = direction
        self._cpu_reaction_timer_s = 0.0
        self._ball_was_heading_to_cpu = False

    def _trigger_cpu_reaction(self, delay_s: float) -> None:
        """Aplica retardo humano y ligero error de puntería en cada trayectoria hacia la CPU."""
        self._cpu_reaction_timer_s = max(self._cpu_reaction_timer_s, delay_s)
        self._cpu_target_offset = self._rng.uniform(
            -self.cpu_aim_jitter, self.cpu_aim_jitter
        )

    def launch_ball(self) -> None:
        if not self.waiting_serve or self.game_over:
            return
        self.waiting_serve = False
        speed = 0.54
        angle = 0.28
        self.ball_vx = math.cos(angle) * speed * self._serve_dir
        self.ball_vy = math.sin(angle) * speed
        self.status_message = ""
        if self.ball_vx > 0:
            self._ball_was_heading_to_cpu = True
            self._trigger_cpu_reaction(self.cpu_reaction_delay_s)
        else:
            self._ball_was_heading_to_cpu = False

    def handle_event(self, event: GameEvent) -> None:
        if event.kind == "release":
            self._held.discard(event.button)
            return

        if event.button == "Start":
            if self.game_over:
                self.reset()
            else:
                self.toggle_pause()
                if self.paused:
                    self._held.clear()
            return

        if self.game_over:
            if event.button == "A":
                self.reset()
            return

        if self.paused:
            return

        if event.button in ("Arriba", "Abajo"):
            self._held.add(event.button)
            if self.waiting_serve:
                self.launch_ball()
        elif event.button == "A":
            if self.waiting_serve:
                self.launch_ball()

    def _update_cpu_paddle(self, dt: float, half_p: float) -> None:
        """Actualiza la paleta de la CPU con velocidad reducida, retardo y zona muerta."""
        heading_to_cpu = self.ball_vx > 0.0

        # Si la pelota recién cambió hacia la CPU, activar retardo de reacción
        if heading_to_cpu and not self._ball_was_heading_to_cpu:
            self._trigger_cpu_reaction(self.cpu_reaction_delay_s)
        self._ball_was_heading_to_cpu = heading_to_cpu

        if not heading_to_cpu:
            # Cuando la pelota se aleja, regresa lentamente hacia el centro con zona muerta amplia
            diff_center = 0.5 - self.cpu_y
            if abs(diff_center) > 0.08:
                step = min(abs(diff_center), self.cpu_idle_speed * dt)
                self.cpu_y += step if diff_center > 0 else -step
            self.cpu_y = max(half_p, min(1.0 - half_p, self.cpu_y))
            return

        # Retardo de reacción antes de empezar a seguir el tiro
        if self._cpu_reaction_timer_s > 0.0:
            self._cpu_reaction_timer_s = max(0.0, self._cpu_reaction_timer_s - dt)
            return

        # Zona muerta de seguimiento y atenuación ante pelotas muy rápidas (sin reflejos perfectos)
        target_y = max(half_p, min(1.0 - half_p, self.ball_y + self._cpu_target_offset))
        diff = target_y - self.cpu_y
        if abs(diff) > self.cpu_deadzone:
            ball_speed = math.hypot(self.ball_vx, self.ball_vy)
            speed_penalty = 0.82 if ball_speed > 0.72 else 1.0
            eff_speed = self.cpu_speed * speed_penalty
            step = min(abs(diff) - self.cpu_deadzone * 0.35, eff_speed * dt)
            self.cpu_y += step if diff > 0 else -step

        self.cpu_y = max(half_p, min(1.0 - half_p, self.cpu_y))

    def update(self, dt: float) -> None:
        if self.game_over or self.paused:
            return
        dt = max(0.0, min(dt, 0.05))
        half_p = self.paddle_h * 0.5

        # Movimiento suave del jugador
        dy = 0.0
        if "Arriba" in self._held:
            dy -= 1.0
        if "Abajo" in self._held:
            dy += 1.0
        self.player_y = max(
            half_p, min(1.0 - half_p, self.player_y + dy * self.paddle_speed * dt)
        )

        if not self.waiting_serve:
            self._update_cpu_paddle(dt, half_p)

            # Movimiento de pelota
            self.ball_x += self.ball_vx * dt
            self.ball_y += self.ball_vy * dt

            # Rebote techo / piso
            bounced_wall = False
            if self.ball_y - self.ball_radius <= 0.0:
                self.ball_y = self.ball_radius
                self.ball_vy = abs(self.ball_vy)
                bounced_wall = True
            elif self.ball_y + self.ball_radius >= 1.0:
                self.ball_y = 1.0 - self.ball_radius
                self.ball_vy = -abs(self.ball_vy)
                bounced_wall = True

            if bounced_wall and self.ball_vx > 0.0:
                # Rebotes rápidos en pared toman una breve fracción de segundo en ser leídos por la CPU
                self._trigger_cpu_reaction(self.cpu_wall_reaction_delay_s)

            # Colisión paleta jugador (izquierda)
            if (
                self.ball_vx < 0
                and self.ball_x - self.ball_radius <= self.player_x + self.paddle_w * 0.5
                and self.ball_x >= self.player_x - self.paddle_w
                and abs(self.ball_y - self.player_y) <= half_p + self.ball_radius
            ):
                offset = (self.ball_y - self.player_y) / half_p
                speed = min(1.05, math.hypot(self.ball_vx, self.ball_vy) * 1.05)
                angle = max(-0.88, min(0.88, offset * 0.78))
                self.ball_vx = abs(math.cos(angle) * speed)
                self.ball_vy = math.sin(angle) * speed
                self.ball_x = self.player_x + self.paddle_w * 0.5 + self.ball_radius
                self._ball_was_heading_to_cpu = True
                self._trigger_cpu_reaction(self.cpu_reaction_delay_s)

            # Colisión paleta CPU (derecha)
            if (
                self.ball_vx > 0
                and self.ball_x + self.ball_radius >= self.cpu_x - self.paddle_w * 0.5
                and self.ball_x <= self.cpu_x + self.paddle_w
                and abs(self.ball_y - self.cpu_y) <= half_p + self.ball_radius
            ):
                offset = (self.ball_y - self.cpu_y) / half_p
                speed = min(0.95, math.hypot(self.ball_vx, self.ball_vy) * 1.02)
                angle = max(-0.75, min(0.75, offset * 0.68))
                self.ball_vx = -abs(math.cos(angle) * speed)
                self.ball_vy = math.sin(angle) * speed
                self.ball_x = self.cpu_x - self.paddle_w * 0.5 - self.ball_radius
                self._ball_was_heading_to_cpu = False

            # Puntos
            if self.ball_x < -0.02:
                self.cpu_score += 1
                self._check_match_end(next_dir=1)
            elif self.ball_x > 1.02:
                self.player_score += 1
                self.score = self.player_score * 10
                self._check_match_end(next_dir=-1)

    def _check_match_end(self, next_dir: int) -> None:
        if self.player_score >= self.winning_score:
            self.game_over = True
            self.status_message = "¡Ganaste el partido!"
        elif self.cpu_score >= self.winning_score:
            self.game_over = True
            self.status_message = "La CPU ganó este partido."
        else:
            self.status_message = "Pulsa A (o ↑/↓) para sacar"
            self._prepare_serve(direction=next_dir)

    def draw(self, surface: Any, width: int = 640, height: int = 480) -> None:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QBrush, QColor, QFont, QPen

        painter = surface
        painter.fillRect(0, 0, width, height, QColor("#0B1120"))

        top = 52
        pad = 20
        fw = max(120, width - 2 * pad)
        fh = max(120, height - top - pad)
        fx, fy = pad, top

        # Campo
        painter.fillRect(fx, fy, fw, fh, QColor("#0F172A"))
        painter.setPen(QPen(QColor("#38BDF8"), 2))
        painter.drawRect(fx, fy, fw, fh)

        # Línea central punteada
        dash_pen = QPen(QColor("#334155"), 2, Qt.DashLine)
        painter.setPen(dash_pen)
        painter.drawLine(fx + fw // 2, fy + 8, fx + fw // 2, fy + fh - 8)

        # HUD marcador
        painter.setPen(QColor("#F8FAFC"))
        painter.setFont(QFont("Segoe UI", 14, QFont.Bold))
        painter.drawText(
            QRectF(fx, 10, fw, 34),
            Qt.AlignCenter,
            f"Jugador  {self.player_score}  —  {self.cpu_score}  CPU",
        )

        # Paletas
        pw = max(10, int(self.paddle_w * fw))
        ph = max(24, int(self.paddle_h * fh))
        px = fx + int(self.player_x * fw) - pw // 2
        py = fy + int(self.player_y * fh) - ph // 2
        cx = fx + int(self.cpu_x * fw) - pw // 2
        cy = fy + int(self.cpu_y * fh) - ph // 2

        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#38BDF8")))
        painter.drawRoundedRect(QRectF(px, py, pw, ph), 5, 5)
        painter.setBrush(QBrush(QColor("#F97316")))
        painter.drawRoundedRect(QRectF(cx, cy, pw, ph), 5, 5)

        # Pelota
        br = max(7, int(self.ball_radius * min(fw, fh)))
        bx = fx + int(self.ball_x * fw)
        by = fy + int(self.ball_y * fh)
        painter.setBrush(QBrush(QColor("#F8FAFC")))
        painter.drawEllipse(QRectF(bx - br, by - br, 2 * br, 2 * br))

        if self.waiting_serve and not self.game_over and not self.paused:
            painter.setPen(QColor("#94A3B8"))
            painter.setFont(QFont("Segoe UI", 12, QFont.Bold))
            painter.drawText(
                QRectF(fx, fy + fh - 44, fw, 32),
                Qt.AlignCenter,
                "Pulsa A (o ↑ / ↓) para lanzar la pelota",
            )

        if self.paused or self.game_over:
            painter.fillRect(0, 0, width, height, QColor(10, 15, 30, 185))
            painter.setPen(QColor("#F8FAFC"))
            painter.setFont(QFont("Segoe UI", 24, QFont.Bold))
            painter.drawText(
                QRectF(0, height // 2 - 52, width, 42),
                Qt.AlignCenter,
                "PAUSA" if self.paused else "PARTIDO TERMINADO",
            )
            painter.setPen(QColor("#CBD5E1"))
            painter.setFont(QFont("Segoe UI", 12))
            sub = (
                "Pulsa Start para continuar"
                if self.paused
                else f"{self.status_message} ({self.player_score}-{self.cpu_score}). Pulsa A o Start para reiniciar."
            )
            painter.drawText(QRectF(24, height // 2, width - 48, 36), Qt.AlignCenter, sub)
