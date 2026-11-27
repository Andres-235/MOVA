"""Captura de pose neutral de referencia (B4.0, DP-02) y verificación de compatibilidad (R6.7, R6.8).

Reglas cubiertas:
- B4.0 [DP-02]: Antes de calibrar el primer botón, capturar 2 segundos mirando al frente en reposo.
  Si no se detecta rostro o la pose no es estable, se avisa y se repite.
- R6.7 / R6.8 / B7.3 [C]: Comprobación de compatibilidad geométrica del rostro neutral con
  la referencia de una configuración. No es reconocimiento biométrico de identidad (R6.15).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

import numpy as np

from .features import FEATURE_DIM, FEATURE_NAMES, FEATURE_SCALES


class NeutralCapturePhase(str, Enum):
    IDLE = "idle"
    WAITING_READY = "waiting_ready"
    CAPTURING = "capturing"
    RETRY_NO_FACE = "retry_no_face"
    RETRY_UNSTABLE = "retry_unstable"
    COMPLETED = "completed"


@dataclass
class NeutralCaptureConfig:
    """Parámetros configurables de captura neutral ([DP-02] / [P])."""

    duration_s: float = 2.0  # B4.0 / DP-02: 2 segundos mirando al frente
    min_valid_frames: int = 10  # Mínimo de fotogramas válidos dentro de los 2 s
    max_missing_frames: int = 2  # Si pierde el rostro durante la captura, se repite
    max_instability_mad: float = 0.45  # Dispersión máxima permitida (en unidades escaladas)
    compatibility_threshold: float = 1.8  # Umbral [P] para compatibilidad neutral (R6.7)


@dataclass(frozen=True)
class NeutralReference:
    """Referencia geométrica neutral guardada junto a una configuración."""

    raw_vector: list[float]
    spread: list[float]
    sample_count: int
    duration_s: float = 2.0
    feature_names: list[str] = field(default_factory=lambda: list(FEATURE_NAMES))
    version: int = 1

    def as_array(self) -> np.ndarray:
        arr = np.asarray(self.raw_vector, dtype=np.float64)
        if arr.shape != (FEATURE_DIM,):
            raise ValueError(
                f"Vector neutral con dimensión {arr.shape}, se esperaba ({FEATURE_DIM},)."
            )
        return arr

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "duration_s": self.duration_s,
            "sample_count": self.sample_count,
            "feature_names": list(self.feature_names),
            "raw_vector": [float(v) for v in self.raw_vector],
            "spread": [float(v) for v in self.spread],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NeutralReference":
        return cls(
            raw_vector=[float(v) for v in data["raw_vector"]],
            spread=[float(v) for v in data.get("spread", [0.0] * len(data["raw_vector"]))],
            sample_count=int(data.get("sample_count", 0)),
            duration_s=float(data.get("duration_s", 2.0)),
            feature_names=list(data.get("feature_names", FEATURE_NAMES)),
            version=int(data.get("version", 1)),
        )


@dataclass(frozen=True)
class NeutralCaptureStatus:
    """Estado incremental de la captura de pose neutral."""

    phase: NeutralCapturePhase
    progress: float  # 0.0 .. 1.0
    elapsed_s: float
    valid_frames: int
    message: str
    reference: Optional[NeutralReference] = None


@dataclass(frozen=True)
class NeutralCompatibilityResult:
    """Resultado de comprobación de compatibilidad neutral (R6.7, R6.8, B7.3)."""

    compatible: bool
    distance: float
    threshold: float
    message: str


class NeutralCalibrator:
    """Máquina de estados para capturar la pose neutral de 2 segundos (B4.0)."""

    def __init__(self, config: Optional[NeutralCaptureConfig] = None) -> None:
        self.config = config or NeutralCaptureConfig()
        self._phase: NeutralCapturePhase = NeutralCapturePhase.IDLE
        self._start_s: Optional[float] = None
        self._frames: list[np.ndarray] = []
        self._missing_frames: int = 0
        self._reference: Optional[NeutralReference] = None

    @property
    def phase(self) -> NeutralCapturePhase:
        return self._phase

    @property
    def reference(self) -> Optional[NeutralReference]:
        return self._reference

    def prepare(self) -> NeutralCaptureStatus:
        """Coloca el calibrador en espera previa hasta confirmación explícita del usuario."""
        self._phase = NeutralCapturePhase.WAITING_READY
        self._start_s = None
        self._frames = []
        self._missing_frames = 0
        self._reference = None
        return NeutralCaptureStatus(
            phase=NeutralCapturePhase.WAITING_READY,
            progress=0.0,
            elapsed_s=0.0,
            valid_frames=0,
            message=(
                "Acomódate frente a la cámara en pose neutral y presiona [ESPACIO] "
                "o haz clic en EMPEZAR"
            ),
        )

    def start(self, now_s: Optional[float] = None) -> None:
        """Inicia o reinicia la captura neutral."""
        self._phase = NeutralCapturePhase.CAPTURING
        self._start_s = now_s
        self._frames = []
        self._missing_frames = 0
        self._reference = None

    def feed(
        self,
        face_detected: bool,
        raw_features: Optional[np.ndarray],
        now_s: float,
        quality_ok: bool = True,
        quality_reason: str = "",
    ) -> NeutralCaptureStatus:
        """Alimenta un fotograma y devuelve el estado actualizado."""
        if self._phase == NeutralCapturePhase.WAITING_READY:
            return NeutralCaptureStatus(
                phase=NeutralCapturePhase.WAITING_READY,
                progress=0.0,
                elapsed_s=0.0,
                valid_frames=0,
                message=(
                    "Acomódate frente a la cámara en pose neutral y presiona [ESPACIO] "
                    "o haz clic en EMPEZAR"
                ),
            )

        if self._phase == NeutralCapturePhase.COMPLETED and self._reference is not None:
            return NeutralCaptureStatus(
                phase=NeutralCapturePhase.COMPLETED,
                progress=1.0,
                elapsed_s=self.config.duration_s,
                valid_frames=self._reference.sample_count,
                message="Pose neutral capturada correctamente.",
                reference=self._reference,
            )

        if self._phase != NeutralCapturePhase.CAPTURING:
            self.start(now_s=None)

        if not quality_ok:
            self._restart_window()
            reason = quality_reason or "Iluminación insuficiente o sobreexposición detectada."
            return NeutralCaptureStatus(
                phase=NeutralCapturePhase.RETRY_UNSTABLE,
                progress=0.0,
                elapsed_s=0.0,
                valid_frames=0,
                message=f"Captura neutral invalidada por calidad de imagen ({reason}). Repitiendo...",
            )

        if not face_detected or raw_features is None:
            self._missing_frames += 1
            if self._start_s is None:
                return NeutralCaptureStatus(
                    phase=NeutralCapturePhase.CAPTURING,
                    progress=0.0,
                    elapsed_s=0.0,
                    valid_frames=0,
                    message="Coloca tu rostro frente a la cámara en reposo...",
                )
            if self._missing_frames > self.config.max_missing_frames:
                self._restart_window()
                return NeutralCaptureStatus(
                    phase=NeutralCapturePhase.RETRY_NO_FACE,
                    progress=0.0,
                    elapsed_s=0.0,
                    valid_frames=0,
                    message="Se perdió el rostro durante la captura neutral. Repitiendo...",
                )
            elapsed = max(0.0, now_s - self._start_s)
            return NeutralCaptureStatus(
                phase=NeutralCapturePhase.CAPTURING,
                progress=min(1.0, elapsed / self.config.duration_s),
                elapsed_s=elapsed,
                valid_frames=len(self._frames),
                message="Mantén tu rostro visible y mirando al frente...",
            )

        if self._start_s is None:
            self._start_s = now_s

        self._missing_frames = 0
        self._frames.append(np.asarray(raw_features, dtype=np.float64))
        elapsed = max(0.0, now_s - self._start_s)
        progress = min(1.0, elapsed / self.config.duration_s)

        if elapsed < self.config.duration_s:
            return NeutralCaptureStatus(
                phase=NeutralCapturePhase.CAPTURING,
                progress=progress,
                elapsed_s=elapsed,
                valid_frames=len(self._frames),
                message=f"Mira al frente en reposo ({elapsed:.1f}/{self.config.duration_s:.1f} s)...",
            )

        # Ventana de 2 segundos completada: evaluar validez y estabilidad (B4.0 #3)
        if len(self._frames) < self.config.min_valid_frames:
            self._restart_window()
            return NeutralCaptureStatus(
                phase=NeutralCapturePhase.RETRY_NO_FACE,
                progress=0.0,
                elapsed_s=0.0,
                valid_frames=0,
                message="Pocos fotogramas válidos en pose neutral. Repitiendo...",
            )

        matrix = np.vstack(self._frames)
        median_vec = np.median(matrix, axis=0)
        # Estabilidad medida como MAD (desviación absoluta mediana) en escala normalizada
        scaled_dev = np.abs((matrix - median_vec) / FEATURE_SCALES)
        per_feature_mad = np.median(scaled_dev, axis=0)
        instability = float(np.sqrt(np.mean(per_feature_mad**2)))

        if instability > self.config.max_instability_mad:
            self._restart_window()
            return NeutralCaptureStatus(
                phase=NeutralCapturePhase.RETRY_UNSTABLE,
                progress=0.0,
                elapsed_s=0.0,
                valid_frames=0,
                message=(
                    f"Pose neutral inestable ({instability:.2f}). "
                    "Mantén el rostro quieto y relajado. Repitiendo..."
                ),
            )

        self._reference = NeutralReference(
            raw_vector=median_vec.tolist(),
            spread=per_feature_mad.tolist(),
            sample_count=len(self._frames),
            duration_s=self.config.duration_s,
            feature_names=list(FEATURE_NAMES),
        )
        self._phase = NeutralCapturePhase.COMPLETED
        return NeutralCaptureStatus(
            phase=NeutralCapturePhase.COMPLETED,
            progress=1.0,
            elapsed_s=self.config.duration_s,
            valid_frames=len(self._frames),
            message="Pose neutral capturada correctamente.",
            reference=self._reference,
        )

    def _restart_window(self) -> None:
        self._start_s = None
        self._frames = []
        self._missing_frames = 0
        self._phase = NeutralCapturePhase.CAPTURING


def check_neutral_compatibility(
    current_raw_vector: np.ndarray,
    neutral_ref: NeutralReference,
    threshold: float = 1.8,
) -> NeutralCompatibilityResult:
    """Evalúa si la pose neutral actual es compatible con la referencia (R6.7, R6.8).

    Usa distancia RMS sobre características geométricas normalizadas (no biometría).
    """
    current = np.asarray(current_raw_vector, dtype=np.float64)
    ref = neutral_ref.as_array()
    scaled_diff = (current - ref) / FEATURE_SCALES
    # Distancia RMS robusta (menos sensible a un único rasgo momentáneo)
    distance = float(np.sqrt(np.mean(scaled_diff**2)))
    compatible = distance <= threshold
    if compatible:
        msg = f"Referencia neutral compatible (distancia={distance:.2f} <= {threshold:.2f})."
    else:
        msg = (
            f"Referencia neutral incompatible (distancia={distance:.2f} > {threshold:.2f}). "
            "No se sobrescribirá la configuración automáticamente (R6.9)."
        )
    return NeutralCompatibilityResult(
        compatible=compatible,
        distance=distance,
        threshold=threshold,
        message=msg,
    )
