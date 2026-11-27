"""Validación automática de calidad de imagen (iluminación y nitidez) antes y durante calibración.

Reglas y umbrales:
- R6.11 [C]: Iluminación, posición de cámara y oclusiones son condiciones de validez.
- Iluminación (brillo medio en escala de grises 0–255):
  - Demasiado oscuro: < 45 (o < 35 en modo portátil) -> alertar e invalidar muestra sin rechazo.
  - Sobreexpuesto / contraluz: > 225 (o > 235 en modo portátil) -> alertar e invalidar muestra.
- Nitidez (varianza del Laplaciano):
  - Umbral mínimo por defecto ajustado a 5.0 (modo portátil) para que webcams integradas de
    laptop con suavizado de sensor no queden bloqueadas (R6.11).
  - Modo estricto (cámara externa HD): min_sharpness = 25.0 configurable.
- C1: Sin dependencias de UI.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Sequence

import cv2
import numpy as np

DEFAULT_MIN_SHARPNESS: float = 5.0
STRICT_MIN_SHARPNESS: float = 25.0


class QualityIssue(str, Enum):
    INVALID_FRAME = "invalid_frame"
    TOO_DARK = "too_dark"
    OVEREXPOSED = "overexposed"
    BLURRY = "blurry"


@dataclass(frozen=True)
class ImageQualityConfig:
    """Umbrales configurables de iluminación y nitidez (R6.11)."""

    min_brightness: float = 45.0   # < 45: demasiado oscuro
    max_brightness: float = 225.0  # > 225: sobreexpuesto / contraluz
    min_sharpness: float = DEFAULT_MIN_SHARPNESS  # 5.0 por defecto: apto para webcams de portátil


def make_quality_config(laptop_mode: bool = True) -> ImageQualityConfig:
    """Construye la configuración de calidad para modo portátil (5.0) o modo estricto (25.0)."""
    if laptop_mode:
        return ImageQualityConfig(
            min_brightness=35.0,
            max_brightness=235.0,
            min_sharpness=DEFAULT_MIN_SHARPNESS,
        )
    return ImageQualityConfig(
        min_brightness=45.0,
        max_brightness=225.0,
        min_sharpness=STRICT_MIN_SHARPNESS,
    )


@dataclass(frozen=True)
class ImageQualityResult:
    """Resultado de evaluación de calidad de un fotograma o lote."""

    ok: bool
    brightness: float
    sharpness: float
    lighting_ok: bool
    sharpness_ok: bool
    issues: tuple[QualityIssue, ...] = field(default_factory=tuple)
    messages: tuple[str, ...] = field(default_factory=tuple)

    @property
    def summary(self) -> str:
        if self.ok:
            return (
                f"Calidad óptima — Iluminación: {self.brightness:.0f}/255 | "
                f"Nitidez: {self.sharpness:.1f}"
            )
        return " ".join(self.messages)


def _to_grayscale(frame: np.ndarray) -> np.ndarray:
    """Convierte BGR/BGRA/gris a escala de grises uint8."""
    if frame.ndim == 2:
        return frame.astype(np.uint8, copy=False)
    if frame.ndim == 3 and frame.shape[2] == 3:
        return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if frame.ndim == 3 and frame.shape[2] == 4:
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY)
    raise ValueError(f"Formato de imagen no soportado: shape={frame.shape}")


def compute_brightness(frame: np.ndarray) -> float:
    """Calcula el brillo medio en escala de grises (rango 0–255)."""
    gray = _to_grayscale(frame)
    return float(np.mean(gray))


def compute_sharpness(frame: np.ndarray) -> float:
    """Calcula la nitidez como varianza del Laplaciano."""
    gray = _to_grayscale(frame)
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    return float(lap.var())


def evaluate_frame_quality(
    frame: Optional[np.ndarray],
    config: Optional[ImageQualityConfig] = None,
) -> ImageQualityResult:
    """Evalúa iluminación (0–255) y nitidez (varianza Laplaciano) de un fotograma."""
    cfg = config or ImageQualityConfig()

    if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
        return ImageQualityResult(
            ok=False,
            brightness=0.0,
            sharpness=0.0,
            lighting_ok=False,
            sharpness_ok=False,
            issues=(QualityIssue.INVALID_FRAME,),
            messages=("No se recibió una imagen válida de la cámara.",),
        )

    gray = _to_grayscale(frame)
    brightness = float(np.mean(gray))
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())

    issues: list[QualityIssue] = []
    messages: list[str] = []

    lighting_ok = True
    if brightness < cfg.min_brightness:
        lighting_ok = False
        issues.append(QualityIssue.TOO_DARK)
        messages.append(
            f"Imagen demasiado oscura (brillo {brightness:.0f} < {cfg.min_brightness:.0f}). "
            "Mejora la iluminación frontal antes de calibrar."
        )
    elif brightness > cfg.max_brightness:
        lighting_ok = False
        issues.append(QualityIssue.OVEREXPOSED)
        messages.append(
            f"Imagen sobreexpuesta o a contraluz (brillo {brightness:.0f} > {cfg.max_brightness:.0f}). "
            "Reduce el brillo detrás de ti o ajusta la cámara."
        )

    sharpness_ok = True
    if sharpness < cfg.min_sharpness:
        sharpness_ok = False
        issues.append(QualityIssue.BLURRY)
        messages.append(
            f"Imagen demasiado borrosa u obstruida (nitidez {sharpness:.1f} < {cfg.min_sharpness:.1f}). "
            "Limpia o destapa la lente y enfoca la cámara."
        )

    return ImageQualityResult(
        ok=lighting_ok and sharpness_ok,
        brightness=brightness,
        sharpness=sharpness,
        lighting_ok=lighting_ok,
        sharpness_ok=sharpness_ok,
        issues=tuple(issues),
        messages=tuple(messages),
    )


def evaluate_frames_quality(
    frames: Sequence[np.ndarray],
    config: Optional[ImageQualityConfig] = None,
) -> ImageQualityResult:
    """Evalúa la mediana de brillo y nitidez sobre una ráfaga corta de fotogramas."""
    cfg = config or ImageQualityConfig()
    valid = [f for f in frames if isinstance(f, np.ndarray) and f.size > 0]
    if not valid:
        return evaluate_frame_quality(None, config=cfg)

    brightness_vals = [compute_brightness(f) for f in valid]
    sharpness_vals = [compute_sharpness(f) for f in valid]
    med_b = float(np.median(brightness_vals))
    med_s = float(np.median(sharpness_vals))

    issues: list[QualityIssue] = []
    messages: list[str] = []
    lighting_ok = True
    sharpness_ok = True

    if med_b < cfg.min_brightness:
        lighting_ok = False
        issues.append(QualityIssue.TOO_DARK)
        messages.append(
            f"Imagen demasiado oscura (brillo {med_b:.0f} < {cfg.min_brightness:.0f}). "
            "Mejora la iluminación frontal antes de calibrar."
        )
    elif med_b > cfg.max_brightness:
        lighting_ok = False
        issues.append(QualityIssue.OVEREXPOSED)
        messages.append(
            f"Imagen sobreexpuesta o a contraluz (brillo {med_b:.0f} > {cfg.max_brightness:.0f}). "
            "Evita luces intensas detrás de ti."
        )

    if med_s < cfg.min_sharpness:
        sharpness_ok = False
        issues.append(QualityIssue.BLURRY)
        messages.append(
            f"Imagen demasiado borrosa u obstruida (nitidez {med_s:.1f} < {cfg.min_sharpness:.1f}). "
            "Verifica que la lente no esté tapada ni desenfocada."
        )

    return ImageQualityResult(
        ok=lighting_ok and sharpness_ok,
        brightness=med_b,
        sharpness=med_s,
        lighting_ok=lighting_ok,
        sharpness_ok=sharpness_ok,
        issues=tuple(issues),
        messages=tuple(messages),
    )
