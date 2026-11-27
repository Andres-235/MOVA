"""Clasificador ligero KNN 1-vecino con evaluación independiente por botón (R7.12, R7.13).

Reglas y mejoras implementadas:
- R7.13 [C]: Evaluación independiente por botón en su propio subespacio.
  NO se usa un clasificador de clase única, para soportar hasta 3 acciones
  simultáneas (R7.12).
- Ponderación por subespacio activo de cada botón con desacoplamiento entre grupos:
  - Ejes direccionales (`Arriba`, `Abajo`, `Izquierda`, `Derecha`) vs. botones de acción
    (`A`, `B`, `X`, `Y`, `C`, `Fuego`, `Start`, `Select`, `Pausa/Select`): se suprime la
    interferencia cruzada entre orientación de cabeza y gestos de boca/mandíbula para
    permitir mirar hacia abajo + abrir la boca simultáneamente sin cancelarse.
  - Gestos oculares (cerrar/guiñar ojos): se ponen a `0.0` los pesos de boca/mejillas
    para que hablar o sonreír nunca dispare un guiño, y se identifica qué botones son
    oculares (`eye_buttons`) para aplicar el filtro anti-parpadeo de 200 ms en `ActionManager`.
- A7.16 [C] Barrera 1 (zona muerta): si el rostro está cerca de la pose neutral,
  se ignoran movimientos pequeños antes de comparar botones.
- R4.22 [C]: `update_button()` recarga un único botón de inmediato sin tocar los demás.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional, Sequence

import numpy as np

from .features import (
    BROW_FEATURE_INDICES,
    EYE_FEATURE_INDICES,
    FEATURE_DIM,
    FEATURE_NAMES,
    HEAD_POSE_FEATURE_INDICES,
    MOUTH_CHEEK_FEATURE_INDICES,
)
from .interfaces import ClassificationResult, GestureClassifier

DIRECTIONAL_BUTTONS: frozenset[str] = frozenset(
    {"Arriba", "Abajo", "Izquierda", "Derecha"}
)
HORIZONTAL_DIRECTIONAL_BUTTONS: frozenset[str] = frozenset({"Izquierda", "Derecha"})
VERTICAL_DIRECTIONAL_BUTTONS: frozenset[str] = frozenset({"Arriba", "Abajo"})
ACTION_BUTTONS: frozenset[str] = frozenset(
    {"A", "B", "X", "Y", "C", "Fuego", "Start", "Select", "Pausa/Select"}
)

_IDX_HEAD_YAW = FEATURE_NAMES.index("head_yaw")
_IDX_HEAD_PITCH = FEATURE_NAMES.index("head_pitch")
_IDX_HEAD_ROLL = FEATURE_NAMES.index("head_roll")
_IDX_EYE_L_EAR = FEATURE_NAMES.index("eye_left_ear")
_IDX_EYE_R_EAR = FEATURE_NAMES.index("eye_right_ear")
_IDX_EYE_ASYM = FEATURE_NAMES.index("eye_ear_asym")
_IDX_EYE_BLINK_L = FEATURE_NAMES.index("eye_blink_left")
_IDX_EYE_BLINK_R = FEATURE_NAMES.index("eye_blink_right")
_YAW_PRIORITY_MIN = 0.8
_PITCH_PRIORITY_MIN = 0.8


@dataclass
class ClassifierConfig:
    """Parámetros configurables del clasificador KNN por botón ([P])."""

    # Barrera 1 (A7.16): radio de zona muerta en norma L2 del vector relativo a neutral
    deadzone_radius: float = 0.55
    # Umbral relativo respecto al rasgo máximo del botón: rasgos < 25 % pasan a peso 0.0
    subspace_peak_ratio: float = 0.25
    # Atenuación cuando el jugador exagera el mismo gesto en la misma dirección (1.0 = simétrico)
    overshoot_damping: float = 0.35
    # Piso numérico por unidad de peso para la magnitud del gesto
    min_gesture_scale: float = 0.45
    # Umbral cruzado para desacoplar cabeza vs. boca/acción (rasgos secundarios < 60 % se anulan)
    cross_group_suppression_ratio: float = 0.60
    # Protección de asimetría ocular para guiños unilaterales (evita disparo por parpadeo bilateral):
    # - Cierre máximo permitido en el ojo opuesto al evaluar un guiño unilateral
    unilateral_wink_opposite_max: float = 0.85
    # - Relación máxima (cierre_opuesto / cierre_objetivo) aceptada en guiño unilateral
    unilateral_wink_opposite_ratio_max: float = 0.52
    # - Diferencia mínima de cierre (cierre_objetivo - cierre_opuesto) exigida en tiempo real
    unilateral_wink_min_asymmetry: float = 0.80


@dataclass
class _ButtonModel:
    name: str
    label: str
    samples: np.ndarray  # shape (N, D)
    prototype: np.ndarray  # shape (D,) mediana de las muestras respecto a neutral
    weights: np.ndarray  # shape (D,) pesos en [0.0, 1.0] del subespacio activo
    gesture_magnitude: float
    is_eye_gesture: bool = False
    unilateral_wink_side: Optional[str] = None  # "left" | "right" | None (bilateral o no ocular)


def _compute_eye_closure_strengths(vec: np.ndarray) -> tuple[float, float]:
    """Devuelve la intensidad de cierre `(ojo_izquierdo, ojo_derecho)` (>= 0).

    Prioriza la caída geométrica de apertura `EAR` combinada con `0.5 * eye_blink_*`
    para reducir el cruce bilateral de los blendshapes de MediaPipe al guiñar con fuerza.
    """
    if vec.size != FEATURE_DIM:
        return 0.0, 0.0
    left_ear_drop = max(0.0, float(-vec[_IDX_EYE_L_EAR]))
    right_ear_drop = max(0.0, float(-vec[_IDX_EYE_R_EAR]))
    left_blink = 0.5 * max(0.0, float(vec[_IDX_EYE_BLINK_L]))
    right_blink = 0.5 * max(0.0, float(vec[_IDX_EYE_BLINK_R]))
    left_closure = max(left_ear_drop, left_blink)
    right_closure = max(right_ear_drop, right_blink)
    return left_closure, right_closure


def _detect_unilateral_wink_side(
    prototype: np.ndarray,
    weights: np.ndarray,
    opposite_ratio_max: float = 0.52,
    min_asymmetry: float = 0.80,
) -> Optional[str]:
    """Detecta automáticamente si un botón ocular calibrado es un guiño unilateral (`left`/`right`).

    - Devuelve `"left"` si en las muestras calibradas el ojo izquierdo está cerrado/semicerrado
      y el derecho claramente abierto.
    - Devuelve `"right"` en el caso simétrico.
    - Devuelve `None` si ambos ojos se cierran a la vez (cierre bilateral intencional) o no es ocular.
    """
    if prototype.size != FEATURE_DIM or not _is_eye_dominant(weights):
        return None
    left_c, right_c = _compute_eye_closure_strengths(prototype)
    min_target_closure = 0.70

    if (
        left_c >= min_target_closure
        and right_c <= opposite_ratio_max * left_c
        and (left_c - right_c) >= min_asymmetry
    ):
        return "left"
    if (
        right_c >= min_target_closure
        and left_c <= opposite_ratio_max * right_c
        and (right_c - left_c) >= min_asymmetry
    ):
        return "right"
    return None


def _is_eye_dominant(weights: np.ndarray) -> bool:
    """Determina si un botón calibrado corresponde principalmente a un gesto ocular."""
    if weights.size != FEATURE_DIM:
        return False
    total = float(np.sum(weights))
    if total <= 1e-12:
        return False
    eye_sum = sum(float(weights[i]) for i in EYE_FEATURE_INDICES if i < weights.size)
    return (eye_sum / total) >= 0.50


def compute_subspace_weights(
    samples_or_prototype: np.ndarray | Sequence[Sequence[float]] | Sequence[float],
    peak_ratio: float = 0.25,
    button_name: Optional[str] = None,
    cross_group_suppression_ratio: float = 0.60,
) -> np.ndarray:
    """Calcula pesos `w_i` en `[0.0, 1.0]` del subespacio activo con desacoplamiento por grupo.

    Pasos:
    1. Obtiene la muestra mediana respecto al origen neutral y `abs(median_sample)`.
    2. Normaliza en `[0.0, 1.0]` dividiendo por la activación máxima.
    3. Pone a `0.0` los rasgos < `peak_ratio` (25 % del máximo).
    4. Desacopla ejes direccionales (cabeza) de botones de acción (boca/mandíbula/ojos) y
       separa estrictamente gestos oculares de movimientos de boca/mejillas.
    """
    arr = np.asarray(samples_or_prototype, dtype=np.float64)
    if arr.ndim == 2:
        median_sample = np.median(arr, axis=0)
        mean_sample = np.mean(arr, axis=0)
    elif arr.ndim == 1:
        median_sample = arr
        mean_sample = arr
    else:
        raise ValueError(f"Forma inválida para calcular pesos de subespacio: {arr.shape}")

    activation = np.abs(median_sample)
    max_activation = float(np.max(activation)) if activation.size > 0 else 0.0
    if max_activation <= 1e-12:
        return np.ones_like(activation, dtype=np.float64)

    normalized = activation / max_activation
    weights = np.where(normalized >= peak_ratio, normalized, 0.0).astype(np.float64)

    # Desacoplamiento limpio entre grupos cuando la dimensión coincide con FEATURE_DIM
    if weights.size == FEATURE_DIM:
        dominant_idx = int(np.argmax(activation))
        abs_mean_yaw = abs(float(mean_sample[_IDX_HEAD_YAW]))
        abs_med_yaw = abs(float(median_sample[_IDX_HEAD_YAW]))
        abs_mean_pitch = abs(float(mean_sample[_IDX_HEAD_PITCH]))
        abs_med_pitch = abs(float(median_sample[_IDX_HEAD_PITCH]))

        facial_energy = float(
            np.sum(
                [
                    activation[i]
                    for i in (
                        MOUTH_CHEEK_FEATURE_INDICES
                        | BROW_FEATURE_INDICES
                        | EYE_FEATURE_INDICES
                    )
                ]
            )
        )
        head_energy = float(np.sum([activation[i] for i in HEAD_POSE_FEATURE_INDICES]))
        is_facial_primary = (
            dominant_idx in (MOUTH_CHEEK_FEATURE_INDICES | BROW_FEATURE_INDICES | EYE_FEATURE_INDICES)
            or (button_name in ACTION_BUTTONS and facial_energy >= head_energy)
        )

        # 0a) Prioridad explícita de `head_yaw` en Izquierda / Derecha:
        # Si hay movimiento significativo en head_yaw (|mean_yaw| >= 0.8), anular boca/mejillas
        # (incl. mouth_shift_x, mouth_smile_asym, mouth_corner_*, cheek_lift_avg) y asignar 1.0 a head_yaw.
        if (
            button_name in HORIZONTAL_DIRECTIONAL_BUTTONS
            and (abs_mean_yaw >= _YAW_PRIORITY_MIN or abs_med_yaw >= _YAW_PRIORITY_MIN)
        ):
            for idx in (
                MOUTH_CHEEK_FEATURE_INDICES
                | BROW_FEATURE_INDICES
                | EYE_FEATURE_INDICES
            ):
                weights[idx] = 0.0
            weights[_IDX_HEAD_YAW] = 1.0

        # 0b) Prioridad explícita de `head_pitch` en Arriba / Abajo:
        # Si el botón direccional vertical está basado en head_pitch, anular ojos y cejas
        # (eye_* y brow_*) y boca/mejillas para que subir cejas o parpadear nunca dispare Arriba/Abajo.
        elif (
            button_name in VERTICAL_DIRECTIONAL_BUTTONS
            and (
                dominant_idx == _IDX_HEAD_PITCH
                or abs_mean_pitch >= _PITCH_PRIORITY_MIN
                or abs_med_pitch >= _PITCH_PRIORITY_MIN
            )
        ):
            for idx in (
                EYE_FEATURE_INDICES
                | BROW_FEATURE_INDICES
                | MOUTH_CHEEK_FEATURE_INDICES
            ):
                weights[idx] = 0.0
            weights[_IDX_HEAD_PITCH] = 1.0

        # 1) Gestos faciales (boca/mejillas/cejas/ojos) y botones de acción con energía facial:
        # forzar SIEMPRE a 0.0 los pesos de cabeza (head_yaw, head_pitch, head_roll) para que
        # girar o inclinar la cabeza nunca interfiera ni cancele gestos faciales.
        elif is_facial_primary:
            for idx in HEAD_POSE_FEATURE_INDICES:
                weights[idx] = 0.0

            if dominant_idx in EYE_FEATURE_INDICES:
                # Gestos oculares: anular completamente boca/mejillas
                for idx in MOUTH_CHEEK_FEATURE_INDICES:
                    weights[idx] = 0.0
            elif dominant_idx in MOUTH_CHEEK_FEATURE_INDICES:
                for idx in EYE_FEATURE_INDICES:
                    if normalized[idx] < cross_group_suppression_ratio:
                        weights[idx] = 0.0

        # 2) Otros gestos dominantes en cabeza (p. ej. head_roll direccional):
        # suprimir cruce con boca/mandíbula para permitir simultaneidad con acciones bucales.
        elif dominant_idx in HEAD_POSE_FEATURE_INDICES:
            for idx in MOUTH_CHEEK_FEATURE_INDICES:
                if (
                    button_name in DIRECTIONAL_BUTTONS
                    or normalized[idx] < cross_group_suppression_ratio
                ):
                    weights[idx] = 0.0

        # Seguro: nunca dejar el vector de pesos completamente en cero
        if float(np.sum(weights)) <= 1e-12:
            weights[dominant_idx] = 1.0

    return np.clip(weights, 0.0, 1.0)


class IndependentButtonKNN(GestureClassifier):
    """Clasificador KNN 1-vecino independiente por botón en su propio subespacio."""

    def __init__(self, config: Optional[ClassifierConfig] = None) -> None:
        self.config = config or ClassifierConfig()
        self._models: dict[str, _ButtonModel] = {}

    def fit(self, buttons_data: dict[str, dict[str, Any]]) -> "IndependentButtonKNN":
        """Ajusta el clasificador cargando todos los botones calibrados y sus subespacios."""
        self.load_configuration(buttons_data)
        return self

    def load_configuration(self, buttons_data: dict[str, dict[str, Any]]) -> None:
        """Carga todos los botones calibrados recalculando sus pesos de subespacio actualizados."""
        self._models.clear()
        for button_name, entry in buttons_data.items():
            samples = entry.get("samples", [])
            label = str(entry.get("label", ""))
            if samples:
                # Recalcular siempre los pesos desde las muestras para que perfiles guardados
                # previamente (ej. Configuración_General_2.json) hereden las reglas de desacoplamiento.
                self.update_button(
                    button_name,
                    samples,
                    label=label,
                    weights=None,
                )

    def update_button(
        self,
        button: str,
        samples: list[list[float]],
        label: str = "",
        weights: Optional[Sequence[float]] = None,
    ) -> None:
        """Recarga de inmediato el modelo de un único botón (R4.22, C4 #7)."""
        arr = np.asarray(samples, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[0] < 1:
            raise ValueError(
                f"Las muestras de '{button}' deben ser una matriz 2D no vacía; recibido {arr.shape}."
            )
        prototype = np.median(arr, axis=0)

        computed_weights: Optional[np.ndarray] = None
        if weights is not None:
            w_arr = np.asarray(weights, dtype=np.float64)
            if w_arr.shape == (arr.shape[1],) and np.all(np.isfinite(w_arr)) and np.sum(w_arr) > 0:
                computed_weights = np.clip(w_arr, 0.0, 1.0)

        if computed_weights is None:
            computed_weights = compute_subspace_weights(
                prototype,
                peak_ratio=self.config.subspace_peak_ratio,
                button_name=button,
                cross_group_suppression_ratio=self.config.cross_group_suppression_ratio,
            )

        weight_sum = max(float(np.sum(computed_weights)), 1e-12)
        magnitude = float(np.sqrt(np.sum(computed_weights * (prototype**2))))
        min_scale = self.config.min_gesture_scale * float(np.sqrt(weight_sum))

        is_eye = _is_eye_dominant(computed_weights)
        wink_side = _detect_unilateral_wink_side(
            prototype,
            computed_weights,
            opposite_ratio_max=self.config.unilateral_wink_opposite_ratio_max,
            min_asymmetry=self.config.unilateral_wink_min_asymmetry,
        )

        self._models[button] = _ButtonModel(
            name=button,
            label=label,
            samples=arr,
            prototype=prototype,
            weights=computed_weights,
            gesture_magnitude=max(magnitude, min_scale),
            is_eye_gesture=is_eye,
            unilateral_wink_side=wink_side,
        )

    def remove_button(self, button: str) -> None:
        self._models.pop(button, None)

    def calibrated_buttons(self) -> list[str]:
        return list(self._models.keys())

    def is_eye_button(self, button: str) -> bool:
        """Indica si el botón fue calibrado con un gesto ocular (cerrar/guiñar ojos)."""
        model = self._models.get(button)
        return bool(model.is_eye_gesture) if model is not None else False

    def get_unilateral_wink_side(self, button: str) -> Optional[str]:
        """Devuelve `'left'`/`'right'` si el botón es un guiño unilateral, o `None` si es bilateral/otro."""
        model = self._models.get(button)
        return model.unilateral_wink_side if model is not None else None

    def eye_buttons(self) -> frozenset[str]:
        """Devuelve el conjunto de botones cuyo gesto calibrado es ocular."""
        return frozenset(name for name, m in self._models.items() if m.is_eye_gesture)

    def get_button_label(self, button: str) -> str:
        model = self._models.get(button)
        return model.label if model is not None else ""

    def get_button_weights(self, button: str) -> Optional[np.ndarray]:
        """Devuelve una copia del vector de pesos `[0.0, 1.0]` del botón."""
        model = self._models.get(button)
        return model.weights.copy() if model is not None else None

    def evaluate(self, feature_vector: np.ndarray) -> ClassificationResult:
        """Evalúa todos los botones por separado aplicando Barrera 1 (zona muerta)."""
        x = np.asarray(feature_vector, dtype=np.float64)
        neutral_distance = float(np.linalg.norm(x))
        eye_btns = self.eye_buttons()

        # Barrera 1 (A7.16): Zona muerta respecto a la pose neutral
        if neutral_distance < self.config.deadzone_radius:
            return ClassificationResult(
                scores={name: 0.0 for name in self._models},
                distances={name: float("inf") for name in self._models},
                neutral_distance=neutral_distance,
                in_deadzone=True,
                eye_buttons=eye_btns,
            )

        scores: dict[str, float] = {}
        distances: dict[str, float] = {}
        damping = self.config.overshoot_damping
        live_left_c, live_right_c = _compute_eye_closure_strengths(x)

        for name, model in self._models.items():
            # Protección estricta de asimetría ocular para guiños unilaterales:
            # exige cierre claro del ojo objetivo (>= 0.85), ojo opuesto abierto y
            # asimetría suficiente; rechaza reposo, parpadeo bilateral, bajar mirada o guiño contrario.
            if model.unilateral_wink_side in ("left", "right") and x.size == FEATURE_DIM:
                if model.unilateral_wink_side == "left":
                    target_c, opposite_c = live_left_c, live_right_c
                else:
                    target_c, opposite_c = live_right_c, live_left_c

                valid_wink = (
                    target_c >= 0.85
                    and opposite_c <= self.config.unilateral_wink_opposite_max
                    and opposite_c <= self.config.unilateral_wink_opposite_ratio_max * target_c
                    and (target_c - opposite_c) >= self.config.unilateral_wink_min_asymmetry
                )
                if not valid_wink:
                    distances[name] = float("inf")
                    scores[name] = 0.0
                    continue

            # Diferencia respecto a cada una de las 8 muestras del botón (K=1 vecino)
            diff = x[np.newaxis, :] - model.samples  # shape (N, D)

            # Si el jugador mantiene el mismo gesto con mayor intensidad (overshoot en el
            # mismo signo), atenuamos suavemente el exceso para no soltar botones mantenidos.
            if damping < 1.0:
                same_sign = (x[np.newaxis, :] * model.samples) > 0.0
                stronger = np.abs(x[np.newaxis, :]) > np.abs(model.samples)
                overshoot_mask = same_sign & stronger
                diff = np.where(overshoot_mask, diff * damping, diff)

            # Distancia Euclidiana ponderada por subespacio activo w_i en [0.0, 1.0]:
            # los rasgos inactivos (w_i == 0.0) no penalizan gestos simultáneos de otras zonas.
            # En guiños unilaterales validados, evaluar usando el EAR del ojo objetivo y
            # `eye_ear_asym`, anulando `eye_blink_*` y el ojo opuesto para evitar ruido cruzado.
            eval_weights = model.weights
            if model.unilateral_wink_side in ("left", "right") and x.size == FEATURE_DIM:
                eval_weights = model.weights.copy()
                eval_weights[_IDX_EYE_BLINK_L] = 0.0
                eval_weights[_IDX_EYE_BLINK_R] = 0.0
                if model.unilateral_wink_side == "left":
                    target_ear_idx = _IDX_EYE_L_EAR
                    eval_weights[_IDX_EYE_R_EAR] = 0.0
                else:
                    target_ear_idx = _IDX_EYE_R_EAR
                    eval_weights[_IDX_EYE_L_EAR] = 0.0

                # Garantizar peso activo en EAR objetivo y eye_ear_asym si el prototipo los contiene;
                # solo si un perfil sintético no tiene señal EAR alguna, conservar el blink objetivo.
                if float(eval_weights[target_ear_idx] + eval_weights[_IDX_EYE_ASYM]) <= 1e-12:
                    has_ear_signal = (
                        abs(float(model.prototype[target_ear_idx])) > 1e-3
                        or abs(float(model.prototype[_IDX_EYE_ASYM])) > 1e-3
                    )
                    if has_ear_signal:
                        eval_weights[target_ear_idx] = 1.0
                        eval_weights[_IDX_EYE_ASYM] = 1.0
                    else:
                        target_blink_idx = (
                            _IDX_EYE_BLINK_L
                            if model.unilateral_wink_side == "left"
                            else _IDX_EYE_BLINK_R
                        )
                        eval_weights[target_blink_idx] = float(model.weights[target_blink_idx])

            weighted_sq = np.sum(eval_weights[np.newaxis, :] * (diff**2), axis=1)
            rel_dists = np.sqrt(weighted_sq) / model.gesture_magnitude
            min_dist = float(np.min(rel_dists))

            # Similitud intuitiva en [0.0, 1.0]: 1.0 = coincidencia exacta, 0.0 = neutral u opuesto
            similarity = float(max(0.0, 1.0 - min_dist))
            distances[name] = min_dist
            scores[name] = similarity

        return ClassificationResult(
            scores=scores,
            distances=distances,
            neutral_distance=neutral_distance,
            in_deadzone=False,
            eye_buttons=eye_btns,
        )


CalibrationClassifier = IndependentButtonKNN
