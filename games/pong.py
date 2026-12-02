"""Minijuego 3: Pong — control ↑ ↓ (+ A para sacar/reiniciar) + Start (pausa).

Reglas cubiertas: F.2 #4 [C], F.3.1–F.3.4 [C], R9.8 [C].
IA de la CPU balanceada para control facial: velocidad de seguimiento reducida,
retardo y zona muerta de reacción, e imprecisión humana en rebotes rápidos.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import random
from typing import Any, Optional

from .base import (
    GAME_VARIANT_STANDARD,
    BaseMiniGame,
    GameEvent,
    MenuOption,
)

PONG_MODE_RELAXED = "relaxed"
PONG_MODE_NORMAL = "normal"
PONG_MODE_CHALLENGE = "challenge"

_PONG_MENU_OPTIONS: tuple[MenuOption, ...] = (
    MenuOption(
        PONG_MODE_RELAXED,
        "Relajado",
        "Pelota más lenta y paleta más amplia para gestos con latencia",
    ),
    MenuOption(
        PONG_MODE_NORMAL,
        "Normal",
        "Ritmo estándar con estela y partículas al anotar",
    ),
    MenuOption(
        PONG_MODE_CHALLENGE,
        "Desafío",
        "2 parachoques luminosos centrales con rebote limpio y puntos extra",
    ),
)

_PONG_MODE_LABELS: dict[str, str] = {
    PONG_MODE_RELAXED: "Relajado",
    PONG_MODE_NORMAL: "Normal",
    PONG_MODE_CHALLENGE: "Desafío",
}


@dataclass
class PongBumper:
    """Parachoques luminoso estático en el modo Desafío de Pong extendido."""

    x: float
    y: float
    radius: float = 0.042
    flash_s: float = 0.0
    cooldown_s: float = 0.0


@dataclass
class PongParticle:
    """Partícula visual generada al anotar o rebotar en un parachoques."""

    x: float
    y: float
    vx: float
    vy: float
    life_s: float
    max_life_s: float
    color: str
    size: float = 4.0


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
        variant: str = GAME_VARIANT_STANDARD,
        hold_confirm_ms: int = 600,
    ) -> None:
        super().__init__(variant=variant, hold_confirm_ms=hold_confirm_ms)
        self.winning_score = winning_score
        self._rng = rng or random.Random()

        self.mode: str = PONG_MODE_NORMAL
        self.best_session_score: int = 0
        self.bumper_bonus_points: int = 5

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

        self.ball_serve_speed: float = 0.54
        self.player_max_ball_speed: float = 1.05
        self.cpu_max_ball_speed: float = 0.95
        self.ball_radius: float = 0.018

        self.player_y: float = 0.5
        self.cpu_y: float = 0.5
        self.ball_x: float = 0.5
        self.ball_y: float = 0.5
        self.ball_vx: float = 0.0
        self.ball_vy: float = 0.0
        self.player_score: int = 0
        self.cpu_score: int = 0
        self.bonus_score: int = 0
        self.bumper_hits: int = 0
        self._rally_bumper_hits: int = 0
        self._pending_bumper_bonus: int = 0
        self.bumpers: list[PongBumper] = []
        self.ball_trail: list[tuple[float, float]] = []
        self.particles: list[PongParticle] = []
        self.waiting_serve: bool = True
        self._serve_dir: int = 1
        self._held: set[str] = set()

        # Estado interno de reacción de la CPU
        self._cpu_reaction_timer_s: float = 0.0
        self._cpu_target_offset: float = 0.0
        self._ball_was_heading_to_cpu: bool = False
        self._apply_mode_config()
        self.reset()
        self._update_session_metadata()
        if self.is_extended_variant():
            self.open_internal_menu()

    def get_internal_menu_title(self) -> str:
        return "Pong — Modo de juego"

    def get_internal_menu_subtitle(self) -> str:
        return "Elige el ritmo y las reglas para comenzar"

    def get_internal_menu_options(self) -> tuple[MenuOption, ...]:
        if not self.is_extended_variant():
            return ()
        return _PONG_MENU_OPTIONS

    def set_mode(self, mode: str) -> None:
        if not self.is_extended_variant():
            return
        if mode not in _PONG_MODE_LABELS:
            mode = PONG_MODE_NORMAL
        self.mode = mode
        for idx, opt in enumerate(_PONG_MENU_OPTIONS):
            if opt.id == mode:
                self._internal_menu_index = idx
                break
        self._apply_mode_config()
        self._update_session_metadata()

    def on_internal_menu_selected(self, option_id: str) -> None:
        self.set_mode(option_id)
        self.reset()
        self.close_internal_menu()

    def _enter_pause_menu(self) -> None:
        self._held.clear()
        super()._enter_pause_menu()

    def _apply_mode_config(self) -> None:
        if not self.is_extended_variant() or self.mode == PONG_MODE_NORMAL:
            self.paddle_h = 0.22
            self.ball_serve_speed = 0.54
            self.player_max_ball_speed = 1.05
            self.cpu_max_ball_speed = 0.95
            self.cpu_speed = 0.38
            self.bumpers = []
        elif self.mode == PONG_MODE_RELAXED:
            self.paddle_h = 0.28
            self.ball_serve_speed = 0.38
            self.player_max_ball_speed = 0.72
            self.cpu_max_ball_speed = 0.66
            self.cpu_speed = 0.30
            self.bumpers = []
        elif self.mode == PONG_MODE_CHALLENGE:
            self.paddle_h = 0.22
            self.ball_serve_speed = 0.54
            self.player_max_ball_speed = 1.05
            self.cpu_max_ball_speed = 0.95
            self.cpu_speed = 0.40
            self.bumpers = [
                PongBumper(x=0.50, y=0.28, radius=0.042),
                PongBumper(x=0.50, y=0.72, radius=0.042),
            ]

    def _update_session_metadata(self) -> None:
        if self.is_extended_variant():
            self.session_metadata = {
                "variant": self.variant,
                "mode": self.mode,
                "mode_label": _PONG_MODE_LABELS.get(
                    self.mode, _PONG_MODE_LABELS[PONG_MODE_NORMAL]
                ),
            }
        else:
            self.session_metadata = {"variant": self.variant}

    def _sync_best_session_score(self) -> None:
        if self.score > self.best_session_score:
            self.best_session_score = self.score

    def reset(self) -> None:
        self._sync_best_session_score()
        self._apply_mode_config()
        self.player_y = 0.5
        self.cpu_y = 0.5
        self.player_score = 0
        self.cpu_score = 0
        self.bonus_score = 0
        self.bumper_hits = 0
        self._rally_bumper_hits = 0
        self._pending_bumper_bonus = 0
        self.score = 0
        self.game_over = False
        self.paused = False
        self.status_message = "Pulsa A para sacar la pelota"
        self._held.clear()
        self.ball_trail.clear()
        self.particles.clear()
        self._cpu_reaction_timer_s = 0.0
        self._cpu_target_offset = 0.0
        self._ball_was_heading_to_cpu = False
        self._prepare_serve(direction=1)
        self._update_session_metadata()

    def _prepare_serve(self, direction: int) -> None:
        self.ball_x = 0.5
        self.ball_y = 0.5
        self.ball_vx = 0.0
        self.ball_vy = 0.0
        self.waiting_serve = True
        self._serve_dir = direction
        self._rally_bumper_hits = 0
        self._pending_bumper_bonus = 0
        self.ball_trail.clear()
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
        speed = self.ball_serve_speed
        angle = 0.28
        self.ball_vx = math.cos(angle) * speed * self._serve_dir
        self.ball_vy = math.sin(angle) * speed
        self.status_message = ""
        self.ball_trail.clear()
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

    def _spawn_particles(
        self, x: float, y: float, color: str, count: int = 16, speed_scale: float = 0.45
    ) -> None:
        if not self.is_extended_variant():
            return
        for idx in range(count):
            ang = (2.0 * math.pi * idx) / float(max(1, count)) + self._rng.uniform(-0.18, 0.18)
            spd = speed_scale * self._rng.uniform(0.35, 1.0)
            life = self._rng.uniform(0.40, 0.72)
            self.particles.append(
                PongParticle(
                    x=max(0.01, min(0.99, x)),
                    y=max(0.02, min(0.98, y)),
                    vx=math.cos(ang) * spd,
                    vy=math.sin(ang) * spd,
                    life_s=life,
                    max_life_s=life,
                    color=color,
                    size=self._rng.uniform(3.0, 5.5),
                )
            )

    def _update_visual_effects(self, dt: float) -> None:
        if not self.is_extended_variant():
            return
        for bumper in self.bumpers:
            if bumper.flash_s > 0.0:
                bumper.flash_s = max(0.0, bumper.flash_s - dt)
            if bumper.cooldown_s > 0.0:
                bumper.cooldown_s = max(0.0, bumper.cooldown_s - dt)
        if self.particles:
            alive: list[PongParticle] = []
            for p in self.particles:
                p.life_s -= dt
                if p.life_s > 0.0:
                    p.x += p.vx * dt
                    p.y += p.vy * dt
                    p.vx *= 0.96
                    p.vy *= 0.96
                    alive.append(p)
            self.particles = alive

    def _handle_bumper_collisions(self) -> None:
        """Colisión elástica y predecible con los parachoques del modo Desafío."""
        if not self.is_extended_variant() or not self.bumpers:
            return
        for bumper in self.bumpers:
            dx = self.ball_x - bumper.x
            dy = self.ball_y - bumper.y
            dist = math.hypot(dx, dy)
            min_dist = bumper.radius + self.ball_radius
            if dist >= min_dist:
                continue

            if dist < 1e-6:
                nx = -1.0 if self.ball_vx >= 0.0 else 1.0
                ny = 0.0
            else:
                nx = dx / dist
                ny = dy / dist

            # Separar la pelota suavemente del parachoques
            push = min_dist + 0.002
            self.ball_x = max(0.02, min(0.98, bumper.x + nx * push))
            self.ball_y = max(
                self.ball_radius, min(1.0 - self.ball_radius, bumper.y + ny * push)
            )

            speed = math.hypot(self.ball_vx, self.ball_vy)
            dot = self.ball_vx * nx + self.ball_vy * ny
            if dot < 0.0 and speed > 1e-6:
                rvx = self.ball_vx - 2.0 * dot * nx
                rvy = self.ball_vy - 2.0 * dot * ny
                # Garantizar ángulo predecible y evitar rebotes verticales infinitos
                min_vx = 0.30 * speed
                if abs(rvx) < min_vx:
                    sign_x = 1.0 if (rvx > 0.0 or (rvx == 0.0 and nx >= 0.0)) else -1.0
                    rvx = sign_x * min_vx
                    rem_y = math.sqrt(max(0.0, speed * speed - rvx * rvx))
                    sign_y = 1.0 if rvy >= 0.0 else -1.0
                    rvy = sign_y * rem_y
                norm = math.hypot(rvx, rvy)
                if norm > 1e-6:
                    self.ball_vx = (rvx / norm) * speed
                    self.ball_vy = (rvy / norm) * speed

            if bumper.cooldown_s <= 0.0:
                bumper.cooldown_s = 0.08
                bumper.flash_s = 0.28
                self.bumper_hits += 1
                self._rally_bumper_hits += 1
                self._pending_bumper_bonus += self.bumper_bonus_points
                self._spawn_particles(
                    bumper.x + nx * bumper.radius,
                    bumper.y + ny * bumper.radius,
                    color="#FACC15",
                    count=8,
                    speed_scale=0.28,
                )
                if self.ball_vx > 0.0:
                    self._ball_was_heading_to_cpu = True
                    self._trigger_cpu_reaction(self.cpu_wall_reaction_delay_s)

    def update(self, dt: float) -> None:
        if self.game_over or self.paused:
            return
        dt = max(0.0, min(dt, 0.05))
        half_p = self.paddle_h * 0.5
        self._update_visual_effects(dt)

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

            if self.is_extended_variant():
                self.ball_trail.append((self.ball_x, self.ball_y))
                if len(self.ball_trail) > 12:
                    del self.ball_trail[:-12]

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

            # Parachoques luminosos del modo Desafío (solo Extendido)
            self._handle_bumper_collisions()

            # Colisión paleta jugador (izquierda)
            if (
                self.ball_vx < 0
                and self.ball_x - self.ball_radius <= self.player_x + self.paddle_w * 0.5
                and self.ball_x >= self.player_x - self.paddle_w
                and abs(self.ball_y - self.player_y) <= half_p + self.ball_radius
            ):
                offset = (self.ball_y - self.player_y) / half_p
                speed = min(
                    self.player_max_ball_speed,
                    math.hypot(self.ball_vx, self.ball_vy) * 1.05,
                )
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
                speed = min(
                    self.cpu_max_ball_speed,
                    math.hypot(self.ball_vx, self.ball_vy) * 1.02,
                )
                angle = max(-0.75, min(0.75, offset * 0.68))
                self.ball_vx = -abs(math.cos(angle) * speed)
                self.ball_vy = math.sin(angle) * speed
                self.ball_x = self.cpu_x - self.paddle_w * 0.5 - self.ball_radius
                self._ball_was_heading_to_cpu = False

            # Puntos
            if self.ball_x < -0.02:
                self.cpu_score += 1
                self._spawn_particles(0.03, self.ball_y, color="#F97316", count=18)
                self._check_match_end(next_dir=1)
            elif self.ball_x > 1.02:
                self.player_score += 1
                if self.is_extended_variant():
                    self.bonus_score += self._pending_bumper_bonus
                self.score = self.player_score * 10 + self.bonus_score
                self._sync_best_session_score()
                self._spawn_particles(0.97, self.ball_y, color="#38BDF8", count=20)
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
        if self.is_extended_variant():
            mode_label = _PONG_MODE_LABELS.get(
                self.mode, _PONG_MODE_LABELS[PONG_MODE_NORMAL]
            )
            bonus_txt = (
                f"  ·  Bono +{self._pending_bumper_bonus}"
                if self._pending_bumper_bonus > 0
                else (f"  ·  Pts: {self.score}" if self.bonus_score > 0 else "")
            )
            hud_text = f"Jugador  {self.player_score}  —  {self.cpu_score}  CPU   ({mode_label}{bonus_txt})"
        else:
            hud_text = f"Jugador  {self.player_score}  —  {self.cpu_score}  CPU"
        painter.drawText(
            QRectF(fx, 10, fw, 34),
            Qt.AlignCenter,
            hud_text,
        )

        # Parachoques luminosos estáticos (modo Desafío en Extendido)
        if self.is_extended_variant() and self.bumpers:
            for bumper in self.bumpers:
                bm_r = max(12.0, bumper.radius * min(fw, fh))
                bm_x = fx + bumper.x * fw
                bm_y = fy + bumper.y * fh
                flash_ratio = min(1.0, bumper.flash_s / 0.28) if bumper.flash_s > 0.0 else 0.0

                # Halo exterior suave
                glow_r = bm_r + 6.0 + flash_ratio * 5.0
                glow_col = QColor(250, 204, 21, int(55 + 115 * flash_ratio))
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(glow_col))
                painter.drawEllipse(QRectF(bm_x - glow_r, bm_y - glow_r, 2 * glow_r, 2 * glow_r))

                # Cuerpo del parachoques
                body_col = QColor("#FEF08A") if flash_ratio > 0.2 else QColor("#1E293B")
                ring_col = QColor("#FDE047") if flash_ratio > 0.2 else QColor("#FACC15")
                painter.setBrush(QBrush(body_col))
                painter.setPen(QPen(ring_col, 3.0))
                painter.drawEllipse(QRectF(bm_x - bm_r, bm_y - bm_r, 2 * bm_r, 2 * bm_r))

                # Núcleo luminoso
                core_r = bm_r * 0.42
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QColor("#FACC15")))
                painter.drawEllipse(QRectF(bm_x - core_r, bm_y - core_r, 2 * core_r, 2 * core_r))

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

        # Estela suave de la pelota (solo Extendido)
        br = max(7, int(self.ball_radius * min(fw, fh)))
        if self.is_extended_variant() and self.ball_trail:
            n_trail = len(self.ball_trail)
            for idx, (tx, ty) in enumerate(self.ball_trail):
                frac = float(idx + 1) / float(n_trail + 1)
                tr = max(2.5, br * (0.35 + 0.55 * frac))
                alpha = int(18 + 95 * (frac * frac))
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QColor(56, 189, 248, alpha)))
                px_t = fx + tx * fw
                py_t = fy + ty * fh
                painter.drawEllipse(QRectF(px_t - tr, py_t - tr, 2 * tr, 2 * tr))

        # Pelota
        bx = fx + int(self.ball_x * fw)
        by = fy + int(self.ball_y * fh)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#F8FAFC")))
        painter.drawEllipse(QRectF(bx - br, by - br, 2 * br, 2 * br))

        # Partículas al anotar / chocar con parachoques (solo Extendido)
        if self.is_extended_variant() and self.particles:
            painter.setPen(Qt.NoPen)
            for p in self.particles:
                alpha = max(0, min(255, int(255.0 * (p.life_s / max(0.01, p.max_life_s)))))
                col = QColor(p.color)
                col.setAlpha(alpha)
                painter.setBrush(QBrush(col))
                ppx = fx + p.x * fw
                ppy = fy + p.y * fh
                pr = max(1.5, p.size * (0.5 + 0.5 * (p.life_s / max(0.01, p.max_life_s))))
                painter.drawEllipse(QRectF(ppx - pr, ppy - pr, 2 * pr, 2 * pr))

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
