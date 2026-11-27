"""Gestor de acciones (capa intermedia de C1): 3 barreras, tope de 3 activas y hold en ms.

Reglas implementadas:
- A7.16 [C]: Las 3 barreras anti-falsos positivos independientes y acumulativas:
  1. Zona muerta neutral (evaluada en el clasificador y verificada aquí).
  2. Umbral de similitud = sensibilidad general de la configuración (R6.13).
  3. Filtro temporal (debounce) de 2–3 fotogramas consecutivos (~100–150 ms a 20 fps).
- R7.12 / R7.13 [C]: Hasta 3 acciones simultáneas; si superan 3, se toman las 3 más fuertes.
- R7.16 [C]: Mantener una entrada mientras el gesto se reconoce (press/release sostenido).
- R7.17 [C]: Exponer duración de pulsación acumulada en milisegundos por entrada activa.
- DP-08 / F.4 [C]: Duración de confirmación mantenida inicial de 600 ms (configurable 300–1500 ms).
- R9.4 / R10.19 [C]: Al perder el rostro, liberar inmediatamente todas las entradas sin pausar (R10.11).
- R10.17 [C]: En estado pausado, ningún gesto actúa salvo el botón de despausa (`Start`).
"""

from __future__ import annotations

import ctypes
import platform
import time
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Callable, Optional

from recognition.interfaces import ClassificationResult

from .interfaces import InputSink


def get_foreground_window_pid() -> Optional[int]:
    """Devuelve el PID del proceso propietario de la ventana activa vía Win32 `GetForegroundWindow`."""
    if platform.system() != "Windows":
        return None
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        return int(pid.value) if pid.value else None
    except Exception:
        return None


@dataclass
class ActionManagerConfig:
    """Parámetros configurables del gestor de acciones."""

    # Barrera 2 (A7.16, R6.13): umbral general de similitud [0.0..1.0]
    sensitivity_threshold: float = 0.55
    # Barrera 3 (A7.16): fotogramas consecutivos mínimos para presionar (2–3 recomendado)
    debounce_frames: int = 3
    # Fotogramas consecutivos para soltar (1 = liberación inmediata al dejar el gesto)
    release_debounce_frames: int = 1
    # R7.12 / R7.13 [C]: máximo de acciones simultáneas
    max_simultaneous: int = 3
    # DP-08 / F.4 [C]: duración de pulsación mantenida (600 ms inicial, rango 300–1500)
    hold_confirm_ms: int = 600
    # Filtro anti-parpadeo natural corto (< 200 ms) para gestos oculares sostenidos
    eye_blink_filter_ms: int = 200
    # R10.17 [C]: botón permitido durante pausa
    pause_button: str = "Start"

    def __post_init__(self) -> None:
        if not (0.05 <= self.sensitivity_threshold <= 0.99):
            raise ValueError("sensitivity_threshold debe estar en [0.05, 0.99].")
        if self.debounce_frames < 1:
            raise ValueError("debounce_frames debe ser >= 1.")
        if self.release_debounce_frames < 1:
            raise ValueError("release_debounce_frames debe ser >= 1.")
        if not (1 <= self.max_simultaneous <= 3):
            raise ValueError("max_simultaneous debe estar en [1, 3] (R7.12).")
        if not (300 <= self.hold_confirm_ms <= 1500):
            raise ValueError("hold_confirm_ms debe estar en [300, 1500] ms (DP-08, F.4).")
        if self.eye_blink_filter_ms < 0:
            raise ValueError("eye_blink_filter_ms debe ser >= 0.")


@dataclass(frozen=True)
class ActionState:
    """Instantánea del estado de acciones tras procesar un fotograma."""

    active_buttons: tuple[str, ...] = ()
    hold_durations_ms: dict[str, int] = field(default_factory=dict)
    hold_progress: dict[str, float] = field(default_factory=dict)
    hold_confirmed: tuple[str, ...] = ()
    newly_pressed: tuple[str, ...] = ()
    newly_released: tuple[str, ...] = ()
    face_detected: bool = False
    in_deadzone: bool = True
    paused: bool = False
    focus_paused: bool = False
    scores: dict[str, float] = field(default_factory=dict)


class ActionManager:
    """Coordina las 3 barreras anti-falsos, el tope de 3 entradas, hold en ms y el InputSink."""

    def __init__(
        self,
        sink: InputSink,
        config: Optional[ActionManagerConfig] = None,
    ) -> None:
        self._sink = sink
        self.config = config or ActionManagerConfig()
        self._paused: bool = False
        self._focus_paused: bool = False
        self._allowed_foreground_pids: Optional[set[int]] = None
        self._foreground_pid_provider: Callable[[], Optional[int]] = get_foreground_window_pid
        self._active: set[str] = set()
        self._press_start_ms: dict[str, int] = {}
        self._on_streak: dict[str, int] = {}
        self._off_streak: dict[str, int] = {}
        self._eye_candidate_start_ms: dict[str, int] = {}

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def focus_paused(self) -> bool:
        return self._focus_paused

    def set_foreground_guard(
        self,
        allowed_pids: Optional[set[int]],
        foreground_pid_provider: Optional[Callable[[], Optional[int]]] = None,
    ) -> None:
        """Restringe el envío de eventos `SendInput` a los PIDs permitidos (MOVA o RetroArch).

        Si `allowed_pids` es `None`, desactiva la guardia de primer plano.
        """
        if foreground_pid_provider is not None:
            self._foreground_pid_provider = foreground_pid_provider
        elif allowed_pids is None:
            self._foreground_pid_provider = get_foreground_window_pid

        if allowed_pids is None:
            self._allowed_foreground_pids = None
            self._focus_paused = False
        else:
            self._allowed_foreground_pids = {int(pid) for pid in allowed_pids if int(pid) > 0}
            if not self.is_foreground_allowed():
                self._focus_paused = True
                self.release_all()
            else:
                self._focus_paused = False

    def is_foreground_allowed(self) -> bool:
        """Indica si la ventana activa en primer plano pertenece a MOVA o RetroArch."""
        if self._allowed_foreground_pids is None:
            return True
        fg_pid = self._foreground_pid_provider()
        return fg_pid is not None and int(fg_pid) in self._allowed_foreground_pids

    def set_paused(self, paused: bool) -> None:
        """Cambia el estado de pausa; al pausar libera entradas no permitidas (R10.17)."""
        self._paused = bool(paused)
        if self._paused:
            to_release = [b for b in self._active if b != self.config.pause_button]
            for btn in to_release:
                self._sink.release(btn)
                self._active.discard(btn)
                self._press_start_ms.pop(btn, None)
                self._on_streak[btn] = 0

    def release_all(self) -> None:
        """Libera de inmediato todas las entradas y reinicia contadores (R9.4, R10.19)."""
        self._sink.release_all()
        self._active.clear()
        self._press_start_ms.clear()
        self._on_streak.clear()
        self._off_streak.clear()
        self._eye_candidate_start_ms.clear()

    def get_hold_duration_ms(self, button: str, now_ms: Optional[int] = None) -> int:
        """Devuelve la duración acumulada en ms de una entrada activa (R7.17)."""
        start = self._press_start_ms.get(button)
        if start is None:
            return 0
        current = int(time.perf_counter() * 1000) if now_ms is None else int(now_ms)
        return max(0, current - start)

    def update(
        self,
        result: Optional[ClassificationResult],
        face_detected: bool,
        now_ms: Optional[int] = None,
    ) -> ActionState:
        """Procesa el resultado del clasificador para un fotograma y actualiza `InputSink`."""
        current_ms = int(time.perf_counter() * 1000) if now_ms is None else int(now_ms)

        # Guardia de primer plano (GetForegroundWindow): si la ventana activa pertenece a otra
        # aplicación, pausar automáticamente la salida de teclado y liberar teclas activas.
        if self._allowed_foreground_pids is not None and not self.is_foreground_allowed():
            previously_active = tuple(sorted(self._active))
            self.release_all()
            self._focus_paused = True
            return ActionState(
                active_buttons=(),
                hold_durations_ms={},
                hold_progress={},
                hold_confirmed=(),
                newly_pressed=(),
                newly_released=previously_active,
                face_detected=bool(face_detected and result is not None),
                in_deadzone=True if result is None else result.in_deadzone,
                paused=self._paused,
                focus_paused=True,
                scores=dict(result.scores) if result is not None else {},
            )

        self._focus_paused = False

        # R9.4 / R10.19 [C]: pérdida de rostro -> liberar inmediatamente TODAS las entradas
        # R10.11 [C]: NO se pausa el juego automáticamente.
        if not face_detected or result is None:
            previously_active = tuple(sorted(self._active))
            self.release_all()
            return ActionState(
                active_buttons=(),
                hold_durations_ms={},
                hold_progress={},
                hold_confirmed=(),
                newly_pressed=(),
                newly_released=previously_active,
                face_detected=False,
                in_deadzone=True,
                paused=self._paused,
                focus_paused=False,
                scores={},
            )

        scores = dict(result.scores)
        all_buttons = set(scores.keys()) | set(self._active)

        # Barrera 1 (zona muerta) + Barrera 2 (sensibilidad general por botón)
        passing_candidates: list[tuple[str, float]] = []
        if not result.in_deadzone:
            threshold = self.config.sensitivity_threshold
            for btn, score in scores.items():
                # R10.17 [C]: en pausa solo puede actuar el gesto de despausar
                if self._paused and btn != self.config.pause_button:
                    continue
                if score >= threshold:
                    passing_candidates.append((btn, score))

        # R7.12 / R7.13 #4 [C]: si más de 3 botones superan el umbral, conservar los 3 más fuertes
        passing_candidates.sort(
            key=lambda item: (item[1], 1 if item[0] in self._active else 0),
            reverse=True,
        )
        top_passing = {
            btn for btn, _ in passing_candidates[: self.config.max_simultaneous]
        }

        # Barrera 3 (A7.16): Filtro temporal (debounce de 2–3 fotogramas seguidos)
        # + filtro anti-parpadeo natural corto (< 200 ms) para gestos oculares sostenidos.
        eye_buttons = result.eye_buttons
        next_active: set[str] = set(self._active)
        for btn in all_buttons:
            if btn in top_passing:
                self._on_streak[btn] = self._on_streak.get(btn, 0) + 1
                self._off_streak[btn] = 0
                if self._on_streak[btn] >= self.config.debounce_frames:
                    if btn in eye_buttons and self.config.eye_blink_filter_ms > 0:
                        start_ms = self._eye_candidate_start_ms.setdefault(btn, current_ms)
                        if (current_ms - start_ms) >= self.config.eye_blink_filter_ms:
                            next_active.add(btn)
                    else:
                        next_active.add(btn)
                elif btn in eye_buttons and self.config.eye_blink_filter_ms > 0:
                    self._eye_candidate_start_ms.setdefault(btn, current_ms)
            else:
                self._on_streak[btn] = 0
                self._eye_candidate_start_ms.pop(btn, None)
                self._off_streak[btn] = self._off_streak.get(btn, 0) + 1
                if btn in next_active and self._off_streak[btn] >= self.config.release_debounce_frames:
                    next_active.discard(btn)

        # Garantizar invariante estricto de tope máximo de 3 activas (R7.12)
        if len(next_active) > self.config.max_simultaneous:
            ranked = sorted(
                next_active,
                key=lambda b: scores.get(b, 0.0),
                reverse=True,
            )
            next_active = set(ranked[: self.config.max_simultaneous])

        # Sincronizar transiciones press / release con InputSink
        released = sorted(self._active - next_active)
        pressed = sorted(next_active - self._active)

        for btn in released:
            self._sink.release(btn)
            self._press_start_ms.pop(btn, None)

        for btn in pressed:
            self._sink.press(btn)
            self._press_start_ms[btn] = current_ms

        self._active = next_active

        # Ordenar botones activos por similitud descendente (coherente con los 3 indicadores)
        ordered_active = tuple(
            sorted(self._active, key=lambda b: scores.get(b, 0.0), reverse=True)
        )

        # R7.17 [C]: duración acumulada en ms por cada entrada activa + progreso de 600 ms (F.4)
        hold_ms: dict[str, int] = {}
        hold_prog: dict[str, float] = {}
        confirmed: list[str] = []
        target_hold = float(self.config.hold_confirm_ms)

        for btn in ordered_active:
            dur = max(0, current_ms - self._press_start_ms[btn])
            hold_ms[btn] = dur
            hold_prog[btn] = min(1.0, dur / target_hold)
            if dur >= self.config.hold_confirm_ms:
                confirmed.append(btn)

        return ActionState(
            active_buttons=ordered_active,
            hold_durations_ms=hold_ms,
            hold_progress=hold_prog,
            hold_confirmed=tuple(confirmed),
            newly_pressed=tuple(pressed),
            newly_released=tuple(released),
            face_detected=True,
            in_deadzone=result.in_deadzone,
            paused=self._paused,
            focus_paused=False,
            scores=scores,
        )
