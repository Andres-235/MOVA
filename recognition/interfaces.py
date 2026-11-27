"""Interfaces abstractas de la capa de captura y reconocimiento (Parte C1).

Reglas de acoplamiento (C1):
- Ninguna capa conoce la clase concreta de la siguiente.
- El reconocedor no importa nada de la UI.
- La implementación concreta de captura facial queda aislada tras `FaceProvider` (R6.2, D-03).
- El algoritmo de clasificación queda aislado tras `GestureClassifier` (R7.13, D-02).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np


@dataclass(frozen=True)
class FaceObservation:
    """Observación producida por el hilo de captura e inferencia facial."""

    timestamp_ms: int
    face_detected: bool
    landmarks: Optional[np.ndarray] = None  # shape (N, 3) normalizados [0..1]
    transformation_matrix: Optional[np.ndarray] = None  # shape (4, 4) si disponible
    blendshapes: Optional[dict[str, float]] = None  # MediaPipe blendshapes (eyeBlinkLeft/Right, etc.)
    frame_width: int = 640
    frame_height: int = 480
    frame_bgr: Optional[np.ndarray] = None
    capture_fps: float = 0.0
    inference_latency_ms: float = 0.0
    camera_error: Optional[str] = None


@dataclass(frozen=True)
class ClassificationResult:
    """Resultado de evaluar un fotograma contra todos los botones calibrados."""

    scores: dict[str, float] = field(default_factory=dict)
    distances: dict[str, float] = field(default_factory=dict)
    neutral_distance: float = 0.0
    in_deadzone: bool = True
    eye_buttons: frozenset[str] = field(default_factory=frozenset)


class FaceProvider(ABC):
    """Interfaz abstracta para proveedores de landmarks faciales en tiempo real."""

    @abstractmethod
    def start(self) -> None:
        """Inicia la captura e inferencia en hilo dedicado."""

    @abstractmethod
    def stop(self) -> None:
        """Detiene el hilo y libera los recursos de cámara y modelo."""

    @abstractmethod
    def is_running(self) -> bool:
        """Indica si el proveedor está activo."""

    @abstractmethod
    def get_latest(self, timeout_s: Optional[float] = None) -> Optional[FaceObservation]:
        """Obtiene la observación más reciente sin acumular latencia."""


class GestureClassifier(ABC):
    """Interfaz abstracta para clasificadores independientes por botón (R7.13, D-02)."""

    @abstractmethod
    def load_configuration(self, buttons_data: dict[str, dict[str, Any]]) -> None:
        """Carga el diccionario de botones calibrados ({botón: {samples, label}})."""

    @abstractmethod
    def update_button(
        self, button: str, samples: list[list[float]], label: str = ""
    ) -> None:
        """Recarga de inmediato un único botón sin tocar los demás (R4.22)."""

    @abstractmethod
    def remove_button(self, button: str) -> None:
        """Elimina un botón del clasificador."""

    @abstractmethod
    def evaluate(self, feature_vector: np.ndarray) -> ClassificationResult:
        """Evalúa independientemente cada botón calibrado para el vector dado."""

    @abstractmethod
    def calibrated_buttons(self) -> list[str]:
        """Devuelve la lista de botones actualmente cargados."""
