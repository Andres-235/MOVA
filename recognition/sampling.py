"""Calibración por botón: muestreo de 8 muestras × 2 segundos (R7.1–R7.11, B5.2).

Reglas implementadas exactamente según ESPECIFICACION_MOVA.md:
- R7.1 [C]: Cada botón/entrada lógica se configura por separado.
- R7.2 [C]: Se recogen 8 muestras por botón.
- R7.3 [C]: Cada muestra dura 2 segundos.
- R7.4 [C]: Una muestra es una ventana de 2 s resumida en un único vector
  (mediana de los fotogramas válidos de esa ventana).
- R7.5 [C]: Aviso / cuenta regresiva antes de cada muestra.
- R7.6 [DP-03]: Si se pierde el rostro durante los 2 s de una muestra, la muestra
  se invalida y se repite esa misma muestra; NO cuenta como rechazo.
- R7.7 [C]: Desde la 5.ª muestra se empieza a evaluar la consistencia del conjunto.
- R7.8 [C]: Si una muestra es muy diferente del patrón, se rechaza y se solicita repetirla.
- R7.9 [C]: Al acumular 4 muestras rechazadas para ese botón (consecutivas o no),
  se reinicia inmediatamente la captura de ese botón desde cero.
- R7.10 [C]: Si las muestras son demasiado distintas y no se identifica un patrón
  consistente, se pide empezar de nuevo con ese botón.
- R7.11 [P] / D-01: Todos los umbrales de consistencia son parámetros configurables.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional

import numpy as np


class SamplerPhase(str, Enum):
    IDLE = "idle"
    WAITING_READY = "waiting_ready"
    COUNTDOWN = "countdown"
    RECORDING = "recording"
    COMPLETED = "completed"


class SampleEvent(str, Enum):
    NONE = "none"
    SAMPLE_ACCEPTED = "sample_accepted"
    SAMPLE_INVALIDATED_NO_FACE = "sample_invalidated_no_face"
    SAMPLE_INVALIDATED_BAD_LIGHTING = "sample_invalidated_bad_lighting"
    SAMPLE_REJECTED_TOO_NEUTRAL = "sample_rejected_too_neutral"
    SAMPLE_REJECTED_INCONSISTENT = "sample_rejected_inconsistent"
    BUTTON_RESTARTED_MAX_REJECTIONS = "button_restarted_max_rejections"
    BUTTON_RESTARTED_NO_PATTERN = "button_restarted_no_pattern"
    BUTTON_COMPLETED = "button_completed"


@dataclass
class SamplingConfig:
    """Parámetros de calibración por botón (umbrales configurables [P], R7.11 / D-01)."""

    samples_required: int = 8  # R7.2 [C]
    sample_duration_s: float = 2.0  # R7.3 [C]
    countdown_s: float = 0.7  # R7.5 [C]: descanso rápido entre muestras (0.7 s) para evitar fatiga facial
    consistency_start_sample: int = 5  # R7.7 [C]: evaluar consistencia desde la 5.ª muestra
    max_rejections: int = 4  # R7.9 [C]: 4 rechazos acumulados -> reinicio inmediato
    min_valid_frames: int = 10  # Mínimo de fotogramas válidos dentro de la ventana de 2 s
    # Umbrales configurables [P] (R7.11, D-01):
    min_neutral_deviation: float = 0.35  # Evita calibrar la pose neutral por error
    consistency_distance_threshold: float = 0.75  # Distancia relativa máxima aceptada vs patrón
    final_dispersion_threshold: float = 0.80  # Dispersión máxima del conjunto de 8 muestras (R7.10)
    min_gesture_scale: float = 0.50  # Piso numérico para normalizar distancias relativas
    # R7.6 [DP-03]: cuántas pérdidas de rostro invalidan la muestra (1 = cualquier pérdida)
    max_face_loss_frames: int = 1


@dataclass(frozen=True)
class SamplerStatus:
    """Estado instantáneo de la máquina de muestreo de un botón."""

    button_name: str
    phase: SamplerPhase
    event: SampleEvent
    current_sample_index: int  # 1..8
    samples_accepted: int  # 0..8
    samples_required: int
    rejections: int  # 0..4 (no incluye invalidaciones por pérdida de rostro)
    max_rejections: int
    invalidations: int  # Contador informativo de muestras invalidadas por pérdida de rostro
    phase_progress: float  # 0.0..1.0
    remaining_s: float
    message: str
    last_distance: Optional[float] = None
    completed_samples: Optional[list[list[float]]] = None


def compute_consistency_distance(
    candidate: np.ndarray,
    accepted: list[np.ndarray],
    min_gesture_scale: float = 0.50,
) -> float:
    """Calcula la distancia relativa entre una muestra candidata y el patrón aceptado.

    Usa la mediana por dimensión de las muestras previas como prototipo y normaliza
    por la magnitud del patrón para ser comparable entre gestos suaves y amplios.
    """
    stack = np.vstack(accepted)
    prototype = np.median(stack, axis=0)
    proto_norm = max(float(np.linalg.norm(prototype)), min_gesture_scale)
    return float(np.linalg.norm(candidate - prototype) / proto_norm)


def compute_set_dispersion(
    samples: list[np.ndarray], min_gesture_scale: float = 0.50
) -> float:
    """Evalúa si el conjunto completo de muestras forma un patrón consistente (R7.10)."""
    stack = np.vstack(samples)
    prototype = np.median(stack, axis=0)
    proto_norm = max(float(np.linalg.norm(prototype)), min_gesture_scale)
    dists = np.linalg.norm(stack - prototype, axis=1) / proto_norm
    return float(np.median(dists))


class ButtonSampler:
    """Máquina de estados para calibrar un único botón (8 muestras × 2 s)."""

    def __init__(
        self, button_name: str, config: Optional[SamplingConfig] = None
    ) -> None:
        self.button_name = button_name
        self.config = config or SamplingConfig()
        self._phase: SamplerPhase = SamplerPhase.IDLE
        self._phase_start_s: Optional[float] = None
        self._accepted: list[np.ndarray] = []
        self._window_frames: list[np.ndarray] = []
        self._face_loss_count: int = 0
        self._rejections: int = 0
        self._invalidations: int = 0

    @property
    def phase(self) -> SamplerPhase:
        return self._phase

    @property
    def accepted_samples(self) -> list[list[float]]:
        return [vec.tolist() for vec in self._accepted]

    @property
    def rejections(self) -> int:
        return self._rejections

    @property
    def invalidations(self) -> int:
        return self._invalidations

    def prepare(self, label: str = "") -> SamplerStatus:
        """Coloca el botón en pausa de preparación antes de iniciar la muestra 1/8."""
        self._accepted = []
        self._window_frames = []
        self._face_loss_count = 0
        self._rejections = 0
        self._invalidations = 0
        self._phase = SamplerPhase.WAITING_READY
        self._phase_start_s = None
        self._ready_label = label.strip()
        return self._waiting_ready_status()

    def _waiting_ready_status(self) -> SamplerStatus:
        label_part = f" ({self._ready_label})" if getattr(self, "_ready_label", "") else ""
        return self._build_status(
            event=SampleEvent.NONE,
            phase_progress=0.0,
            remaining_s=self.config.countdown_s,
            message=(
                f"Prepárate para el gesto '{self.button_name}{label_part}' "
                "y presiona [ESPACIO] o haz clic en EMPEZAR"
            ),
        )

    def start(self, now_s: float) -> SamplerStatus:
        """Inicia la calibración del botón desde la muestra 1 con cuenta regresiva."""
        self._accepted = []
        self._window_frames = []
        self._face_loss_count = 0
        self._rejections = 0
        self._invalidations = 0
        self._begin_countdown(now_s)
        return self._build_status(
            event=SampleEvent.NONE,
            phase_progress=0.0,
            remaining_s=self.config.countdown_s,
            message=(
                f"Prepárate para '{self.button_name}' — "
                f"Muestra 1/{self.config.samples_required}"
            ),
        )

    def feed(
        self,
        face_detected: bool,
        normalized_features: Optional[np.ndarray],
        now_s: float,
        quality_ok: bool = True,
        quality_reason: str = "",
    ) -> SamplerStatus:
        """Procesa un fotograma y actualiza la máquina de calibración."""
        if self._phase == SamplerPhase.WAITING_READY:
            return self._waiting_ready_status()

        if self._phase == SamplerPhase.IDLE:
            return self.start(now_s)

        if self._phase == SamplerPhase.COMPLETED:
            return self._build_status(
                event=SampleEvent.BUTTON_COMPLETED,
                phase_progress=1.0,
                remaining_s=0.0,
                message=f"Botón '{self.button_name}' calibrado ({self.config.samples_required} muestras).",
                completed_samples=self.accepted_samples,
            )

        assert self._phase_start_s is not None
        elapsed = max(0.0, now_s - self._phase_start_s)

        # Fase 1: Cuenta regresiva previa a la muestra (R7.5)
        if self._phase == SamplerPhase.COUNTDOWN:
            if not quality_ok:
                # R6.11: pausar cuenta regresiva si la iluminación/calidad es inválida (no rechaza)
                self._phase_start_s = now_s
                reason = quality_reason or "Iluminación insuficiente o sobreexposición detectada."
                return self._build_status(
                    event=SampleEvent.NONE,
                    phase_progress=0.0,
                    remaining_s=self.config.countdown_s,
                    message=f"{reason} Ajusta la luz para continuar...",
                )
            if not face_detected:
                # Pausamos la cuenta regresiva si el rostro no está presente
                self._phase_start_s = now_s
                return self._build_status(
                    event=SampleEvent.NONE,
                    phase_progress=0.0,
                    remaining_s=self.config.countdown_s,
                    message="Rostro no detectado. Colócate frente a la cámara...",
                )
            if elapsed < self.config.countdown_s:
                rem = max(0.0, self.config.countdown_s - elapsed)
                prog = (
                    min(1.0, elapsed / self.config.countdown_s)
                    if self.config.countdown_s > 0
                    else 1.0
                )
                return self._build_status(
                    event=SampleEvent.NONE,
                    phase_progress=prog,
                    remaining_s=rem,
                    message=(
                        f"Muestra {self._current_sample_number()}/{self.config.samples_required}: "
                        f"prepárate ({rem:.1f} s)..."
                    ),
                )
            # Inicia grabación de 2 segundos
            self._phase = SamplerPhase.RECORDING
            self._phase_start_s = now_s
            self._window_frames = []
            self._face_loss_count = 0
            elapsed = 0.0

        # Fase 2: Grabación de ventana de 2 segundos (R7.3)
        # R6.11: fotograma con baja iluminación o sobreexposición invalida la muestra
        # pidiéndola de nuevo SIN consumir los 4 rechazos (R7.9).
        if not quality_ok:
            self._invalidations += 1
            self._window_frames = []
            self._face_loss_count = 0
            self._begin_countdown(now_s)
            reason = quality_reason or "Baja iluminación o sobreexposición detectada"
            return self._build_status(
                event=SampleEvent.SAMPLE_INVALIDATED_BAD_LIGHTING,
                phase_progress=0.0,
                remaining_s=self.config.countdown_s,
                message=(
                    f"Muestra {self._current_sample_number()} invalidada por calidad de imagen "
                    f"({reason}). NO cuenta como rechazo. Repitiendo..."
                ),
            )

        if not face_detected or normalized_features is None:
            self._face_loss_count += 1
            if self._face_loss_count >= self.config.max_face_loss_frames:
                # R7.6 [DP-03]: pérdida de rostro invalida y repite SIN contar rechazo
                self._invalidations += 1
                self._window_frames = []
                self._face_loss_count = 0
                self._begin_countdown(now_s)
                return self._build_status(
                    event=SampleEvent.SAMPLE_INVALIDATED_NO_FACE,
                    phase_progress=0.0,
                    remaining_s=self.config.countdown_s,
                    message=(
                        f"Rostro perdido durante la muestra {self._current_sample_number()}. "
                        "Muestra invalidada (NO cuenta como rechazo). Repitiendo..."
                    ),
                )
            rem = max(0.0, self.config.sample_duration_s - elapsed)
            return self._build_status(
                event=SampleEvent.NONE,
                phase_progress=min(1.0, elapsed / self.config.sample_duration_s),
                remaining_s=rem,
                message="Mantén tu rostro visible...",
            )

        self._window_frames.append(np.asarray(normalized_features, dtype=np.float64))

        if elapsed < self.config.sample_duration_s:
            rem = max(0.0, self.config.sample_duration_s - elapsed)
            prog = min(1.0, elapsed / self.config.sample_duration_s)
            return self._build_status(
                event=SampleEvent.NONE,
                phase_progress=prog,
                remaining_s=rem,
                message=(
                    f"Mantén el gesto — Muestra {self._current_sample_number()}/"
                    f"{self.config.samples_required} ({elapsed:.1f}/{self.config.sample_duration_s:.1f} s)"
                ),
            )

        # Ventana de 2 s completa: resumir en un único vector (mediana de frames válidos, R7.4)
        return self._finalize_window(now_s)

    def _finalize_window(self, now_s: float) -> SamplerStatus:
        if len(self._window_frames) < self.config.min_valid_frames:
            # Muy pocos fotogramas válidos: invalidar sin contar como rechazo
            self._invalidations += 1
            self._window_frames = []
            self._begin_countdown(now_s)
            return self._build_status(
                event=SampleEvent.SAMPLE_INVALIDATED_NO_FACE,
                phase_progress=0.0,
                remaining_s=self.config.countdown_s,
                message=(
                    f"Fotogramas insuficientes en muestra {self._current_sample_number()}. "
                    "Muestra invalidada (no cuenta como rechazo). Repitiendo..."
                ),
            )

        summary_vec = np.median(np.vstack(self._window_frames), axis=0)
        self._window_frames = []
        sample_num = self._current_sample_number()

        # Verificar que el gesto se distingue de la pose neutral
        neutral_dev = float(np.linalg.norm(summary_vec))
        if neutral_dev < self.config.min_neutral_deviation:
            return self._register_rejection(
                now_s=now_s,
                event=SampleEvent.SAMPLE_REJECTED_TOO_NEUTRAL,
                distance=neutral_dev,
                reason=(
                    f"Muestra {sample_num} demasiado cercana a la pose neutral "
                    f"({neutral_dev:.2f} < {self.config.min_neutral_deviation:.2f})."
                ),
            )

        # R7.7 [C]: desde la 5.ª muestra se evalúa consistencia contra el patrón previo
        dist: Optional[float] = None
        if sample_num >= self.config.consistency_start_sample and self._accepted:
            dist = compute_consistency_distance(
                candidate=summary_vec,
                accepted=self._accepted,
                min_gesture_scale=self.config.min_gesture_scale,
            )
            if dist > self.config.consistency_distance_threshold:
                return self._register_rejection(
                    now_s=now_s,
                    event=SampleEvent.SAMPLE_REJECTED_INCONSISTENT,
                    distance=dist,
                    reason=(
                        f"Muestra {sample_num} muy diferente del patrón "
                        f"(dist={dist:.2f} > {self.config.consistency_distance_threshold:.2f})."
                    ),
                )

        # Muestra aceptada
        self._accepted.append(summary_vec)

        # ¿Completamos las 8 muestras?
        if len(self._accepted) >= self.config.samples_required:
            # R7.10 [C]: verificar consistencia global del conjunto de 8 muestras
            dispersion = compute_set_dispersion(
                self._accepted, min_gesture_scale=self.config.min_gesture_scale
            )
            if dispersion > self.config.final_dispersion_threshold:
                self._reset_button(now_s)
                return self._build_status(
                    event=SampleEvent.BUTTON_RESTARTED_NO_PATTERN,
                    phase_progress=0.0,
                    remaining_s=self.config.countdown_s,
                    message=(
                        f"Las 8 muestras de '{self.button_name}' son demasiado distintas "
                        f"(dispersión={dispersion:.2f}). Reiniciando botón desde cero (R7.10)."
                    ),
                    last_distance=dispersion,
                )

            self._phase = SamplerPhase.COMPLETED
            return self._build_status(
                event=SampleEvent.BUTTON_COMPLETED,
                phase_progress=1.0,
                remaining_s=0.0,
                message=f"¡Botón '{self.button_name}' calibrado correctamente (8/8 muestras)!",
                last_distance=dist,
                completed_samples=self.accepted_samples,
            )

        # Preparar siguiente muestra con cuenta regresiva
        self._begin_countdown(now_s)
        return self._build_status(
            event=SampleEvent.SAMPLE_ACCEPTED,
            phase_progress=0.0,
            remaining_s=self.config.countdown_s,
            message=(
                f"Muestra {sample_num}/{self.config.samples_required} aceptada. "
                f"Siguiente: {self._current_sample_number()}/{self.config.samples_required}"
            ),
            last_distance=dist,
        )

    def _register_rejection(
        self, now_s: float, event: SampleEvent, distance: float, reason: str
    ) -> SamplerStatus:
        """Registra un rechazo y reinicia inmediatamente el botón al alcanzar 4 (R7.8, R7.9)."""
        self._rejections += 1
        if self._rejections >= self.config.max_rejections:
            self._reset_button(now_s)
            return self._build_status(
                event=SampleEvent.BUTTON_RESTARTED_MAX_REJECTIONS,
                phase_progress=0.0,
                remaining_s=self.config.countdown_s,
                message=(
                    f"Se acumularon {self.config.max_rejections} rechazos en "
                    f"'{self.button_name}'. Reiniciando botón desde cero (R7.9)."
                ),
                last_distance=distance,
            )

        self._begin_countdown(now_s)
        return self._build_status(
            event=event,
            phase_progress=0.0,
            remaining_s=self.config.countdown_s,
            message=(
                f"{reason} Rechazo {self._rejections}/{self.config.max_rejections}. "
                f"Repitiendo muestra {self._current_sample_number()}..."
            ),
            last_distance=distance,
        )

    def _reset_button(self, now_s: float) -> None:
        self._accepted = []
        self._window_frames = []
        self._face_loss_count = 0
        self._rejections = 0
        self._begin_countdown(now_s)

    def _begin_countdown(self, now_s: float) -> None:
        self._phase = SamplerPhase.COUNTDOWN
        self._phase_start_s = now_s
        self._window_frames = []
        self._face_loss_count = 0

    def _current_sample_number(self) -> int:
        return min(len(self._accepted) + 1, self.config.samples_required)

    def _build_status(
        self,
        event: SampleEvent,
        phase_progress: float,
        remaining_s: float,
        message: str,
        last_distance: Optional[float] = None,
        completed_samples: Optional[list[list[float]]] = None,
    ) -> SamplerStatus:
        return SamplerStatus(
            button_name=self.button_name,
            phase=self._phase,
            event=event,
            current_sample_index=self._current_sample_number(),
            samples_accepted=len(self._accepted),
            samples_required=self.config.samples_required,
            rejections=self._rejections,
            max_rejections=self.config.max_rejections,
            invalidations=self._invalidations,
            phase_progress=phase_progress,
            remaining_s=remaining_s,
            message=message,
            last_distance=last_distance,
            completed_samples=completed_samples,
        )
