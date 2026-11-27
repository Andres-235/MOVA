"""Widget wireframe 2D de rostro en PySide6 y reconstructor geométrico desde features.

Módulo independiente del laboratorio aislado `experimentos_avatar/`:
- No modifica archivos existentes del proyecto ni `data/calibrations/`.
- Reconstruye poses faciales expresivas a partir de los 27 features normalizados
  definidos en `recognition/features.py` (`FEATURE_SPECS` / `FEATURE_NAMES`).
- Soporta modo animación en bucle de gestos guardados (`play_feature_gesture_loop`)
  y modo espejo en vivo con 478 landmarks de MediaPipe (`update_live_landmarks`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Mapping, Optional, Sequence

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

# Respaldo autocontenido de nombres y escalas (coincide 1:1 con recognition/features.py)
DEFAULT_FEATURE_SCALES: dict[str, float] = {
    "head_yaw": 0.22,
    "head_pitch": 0.18,
    "head_roll": 0.18,
    "mouth_open": 0.12,
    "mouth_width": 0.08,
    "mouth_aspect_ratio": 0.25,
    "mouth_corner_lift": 0.04,
    "mouth_corner_left_y": 0.045,
    "mouth_corner_right_y": 0.045,
    "mouth_smile_asym": 0.045,
    "mouth_shift_x": 0.06,
    "upper_lip_raise": 0.05,
    "jaw_drop": 0.10,
    "brow_left_inner_y": 0.045,
    "brow_left_mid_y": 0.045,
    "brow_left_outer_y": 0.045,
    "brow_right_inner_y": 0.045,
    "brow_right_mid_y": 0.045,
    "brow_right_outer_y": 0.045,
    "brow_furrow": 0.05,
    "brow_asym": 0.045,
    "eye_left_ear": 0.08,
    "eye_right_ear": 0.08,
    "eye_ear_asym": 0.08,
    "cheek_lift_avg": 0.05,
    "eye_blink_left": 0.35,
    "eye_blink_right": 0.35,
}

DEFAULT_FEATURE_NAMES: tuple[str, ...] = tuple(DEFAULT_FEATURE_SCALES.keys())

# Características con línea base cruda claramente distinta de cero (usadas para detectar
# automáticamente si `target_vec` está en espacio crudo o ya normalizado respecto a neutral).
_RAW_ANCHOR_FEATURES: tuple[str, ...] = (
    "mouth_width",
    "jaw_drop",
    "brow_furrow",
    "upper_lip_raise",
    "eye_left_ear",
    "eye_right_ear",
    "brow_left_mid_y",
    "brow_right_mid_y",
)

# Índices canónicos de MediaPipe Face Mesh (468 / 478 landmarks) para modo espejo en vivo
_MP_FACE_OVAL = (
    10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288,
    397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136,
    172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109,
)
_MP_LEFT_BROW = (70, 63, 105, 66, 107)
_MP_RIGHT_BROW = (336, 296, 334, 293, 300)
_MP_LEFT_EYE_UPPER = (33, 246, 161, 160, 159, 158, 157, 173, 133)
_MP_LEFT_EYE_LOWER = (33, 7, 163, 144, 145, 153, 154, 155, 133)
_MP_RIGHT_EYE_UPPER = (362, 398, 384, 385, 386, 387, 388, 466, 263)
_MP_RIGHT_EYE_LOWER = (362, 382, 381, 380, 374, 373, 390, 249, 263)
_MP_NOSE_BRIDGE = (168, 6, 197, 195, 5, 4, 1)
_MP_NOSE_BASE = (98, 97, 2, 326, 327)
_MP_OUTER_LIP_UPPER = (61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291)
_MP_OUTER_LIP_LOWER = (61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291)
_MP_INNER_LIP_UPPER = (78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308)
_MP_INNER_LIP_LOWER = (78, 95, 88, 178, 87, 14, 317, 402, 318, 324, 308)
_MP_LEFT_CHEEK = (116, 123, 147, 213)
_MP_RIGHT_CHEEK = (345, 352, 376, 433)


@dataclass
class HeadArrowCue:
    """Indicador direccional verde neón para movimientos de cabeza (yaw/pitch/roll)."""

    active: bool = False
    dx: float = 0.0
    dy: float = 0.0
    roll: float = 0.0
    magnitude: float = 0.0
    is_roll_only: bool = False
    text: str = ""


@dataclass
class AvatarPose:
    """Geometría 2D normalizada (alrededor de [-1, 1]) lista para renderizar en QPainter."""

    contour: np.ndarray
    left_brow: np.ndarray
    right_brow: np.ndarray
    left_eye_upper: np.ndarray
    left_eye_lower: np.ndarray
    left_iris_center: np.ndarray
    left_iris_radius: float
    left_eye_openness: float
    right_eye_upper: np.ndarray
    right_eye_lower: np.ndarray
    right_iris_center: np.ndarray
    right_iris_radius: float
    right_eye_openness: float
    nose_bridge: np.ndarray
    nose_base: np.ndarray
    outer_lip_upper: np.ndarray
    outer_lip_lower: np.ndarray
    inner_lip_upper: np.ndarray
    inner_lip_lower: np.ndarray
    left_cheek: np.ndarray
    right_cheek: np.ndarray
    head_arrow: HeadArrowCue = field(default_factory=HeadArrowCue)
    emphasis: dict[str, float] = field(default_factory=dict)
    normalized_deltas: dict[str, float] = field(default_factory=dict)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _smoothstep(t: float) -> float:
    t = _clamp(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def detect_normalized_deltas(
    neutral_vec: Optional[Sequence[float] | np.ndarray],
    target_vec: Optional[Sequence[float] | np.ndarray],
    feature_names: Sequence[str] = DEFAULT_FEATURE_NAMES,
    feature_scales: Optional[Mapping[str, float]] = None,
) -> dict[str, float]:
    """Calcula los deltas normalizados respecto a la pose neutral.

    Detecta automáticamente si `target_vec` viene:
    - En espacio crudo (mismo espacio que `neutral_vec`, p. ej. salida de `extract_raw()`),
      en cuyo caso aplica `(target - neutral) / scale`.
    - Ya normalizado respecto a neutral (como las muestras guardadas tras
      `normalize_against_neutral()`), en cuyo caso usa `target` directamente.
    """
    names = tuple(feature_names) if feature_names else DEFAULT_FEATURE_NAMES
    scales_map = dict(DEFAULT_FEATURE_SCALES)
    if feature_scales:
        scales_map.update(feature_scales)

    if target_vec is None:
        return {n: 0.0 for n in names}

    tgt = np.asarray(target_vec, dtype=np.float64).reshape(-1)
    dim = min(len(names), len(tgt))
    if dim == 0:
        return {}

    if neutral_vec is None:
        return {
            names[i]: float(tgt[i]) if math.isfinite(float(tgt[i])) else 0.0
            for i in range(dim)
        }

    neu = np.asarray(neutral_vec, dtype=np.float64).reshape(-1)
    if len(neu) < dim:
        return {
            names[i]: float(tgt[i]) if math.isfinite(float(tgt[i])) else 0.0
            for i in range(dim)
        }

    # Determinar si `neutral_vec` es un vector crudo real y si `target_vec` está en espacio crudo
    anchor_indices = [names.index(a) for a in _RAW_ANCHOR_FEATURES if a in names[:dim]]
    treat_as_raw = False

    if len(anchor_indices) >= 4:
        neu_a = neu[anchor_indices]
        tgt_a = tgt[anchor_indices]
        neu_mag = float(np.median(np.abs(neu_a)))
        if neu_mag > 0.08:
            err_raw = float(np.median(np.abs(tgt_a - neu_a)))
            err_zero = float(np.median(np.abs(tgt_a)))
            same_sign = int(np.sum((neu_a * tgt_a) > 0.0))
            max_abs_tgt_a = float(np.max(np.abs(tgt_a)))
            # En espacio crudo, casi todos los anclajes comparten signo con neutral,
            # están mucho más cerca de neutral que de 0 y no superan ~1.35.
            if (
                err_raw < 0.45 * max(err_zero, 1e-6)
                and same_sign >= max(4, len(anchor_indices) - 2)
                and max_abs_tgt_a < 1.5
            ):
                treat_as_raw = True

    deltas: dict[str, float] = {}
    for i in range(dim):
        name = names[i]
        t_val = float(tgt[i])
        n_val = float(neu[i])
        if not math.isfinite(t_val):
            deltas[name] = 0.0
            continue
        if treat_as_raw:
            scale = max(float(scales_map.get(name, 0.1)), 1e-4)
            d = (t_val - (n_val if math.isfinite(n_val) else 0.0)) / scale
        else:
            d = t_val
        deltas[name] = float(_clamp(d, -6.0, 6.0))
    return deltas


def _build_canonical_neutral_parts() -> dict[str, np.ndarray]:
    """Construye la malla facial canónica neutra bien proporcionada en coordenadas [-1, 1]."""
    # Contorno facial (36 puntos simétricos desde frente -> sien -> mandíbula -> mentón -> sien)
    contour_half_right = np.array(
        [
            [0.00, -0.96],
            [0.18, -0.95],
            [0.35, -0.91],
            [0.50, -0.83],
            [0.62, -0.71],
            [0.70, -0.56],
            [0.74, -0.39],
            [0.75, -0.22],
            [0.74, -0.05],
            [0.72, 0.12],
            [0.68, 0.29],
            [0.62, 0.45],
            [0.53, 0.60],
            [0.42, 0.73],
            [0.29, 0.84],
            [0.15, 0.91],
            [0.00, 0.94],
        ],
        dtype=np.float64,
    )
    contour_half_left = contour_half_right[-2:0:-1].copy()
    contour_half_left[:, 0] *= -1.0
    contour = np.vstack([contour_half_right, contour_half_left])

    # Cejas (5 puntos cada una: exterior -> medio -> interior en izquierda; interior -> medio -> exterior en derecha)
    left_brow = np.array(
        [
            [-0.56, -0.34],
            [-0.45, -0.39],
            [-0.33, -0.41],
            [-0.21, -0.39],
            [-0.12, -0.35],
        ],
        dtype=np.float64,
    )
    right_brow = np.array(
        [
            [0.12, -0.35],
            [0.21, -0.39],
            [0.33, -0.41],
            [0.45, -0.39],
            [0.56, -0.34],
        ],
        dtype=np.float64,
    )

    # Ojos (párpado superior e inferior con 7 puntos de comisura externa a interna)
    def _make_eye(cx: float, sign: float) -> tuple[np.ndarray, np.ndarray]:
        xs = np.linspace(-0.175, 0.175, 7) * sign + cx
        cy = -0.18
        arch_u = np.array([0.0, -0.048, -0.072, -0.076, -0.066, -0.042, 0.0])
        arch_l = np.array([0.0, 0.032, 0.050, 0.054, 0.048, 0.030, 0.0])
        upper = np.column_stack([xs, cy + arch_u])
        lower = np.column_stack([xs, cy + arch_l])
        return upper, lower

    left_eye_upper, left_eye_lower = _make_eye(-0.34, 1.0)
    right_eye_upper, right_eye_lower = _make_eye(0.34, -1.0)

    # Puente y base nasal
    nose_bridge = np.array(
        [
            [0.00, -0.25],
            [0.00, -0.11],
            [0.00, 0.04],
            [0.00, 0.16],
        ],
        dtype=np.float64,
    )
    nose_base = np.array(
        [
            [-0.145, 0.175],
            [-0.085, 0.215],
            [0.000, 0.228],
            [0.085, 0.215],
            [0.145, 0.175],
        ],
        dtype=np.float64,
    )

    # Labios exterior e interior (9 puntos de comisura izquierda a comisura derecha)
    outer_lip_upper = np.array(
        [
            [-0.275, 0.465],
            [-0.205, 0.435],
            [-0.130, 0.405],
            [-0.055, 0.392],
            [0.000, 0.408],  # arco de cupido
            [0.055, 0.392],
            [0.130, 0.405],
            [0.205, 0.435],
            [0.275, 0.465],
        ],
        dtype=np.float64,
    )
    outer_lip_lower = np.array(
        [
            [-0.275, 0.465],
            [-0.205, 0.505],
            [-0.130, 0.538],
            [-0.060, 0.554],
            [0.000, 0.558],
            [0.060, 0.554],
            [0.130, 0.538],
            [0.205, 0.505],
            [0.275, 0.465],
        ],
        dtype=np.float64,
    )
    inner_lip_upper = np.array(
        [
            [-0.245, 0.465],
            [-0.165, 0.460],
            [-0.080, 0.456],
            [0.000, 0.460],
            [0.080, 0.456],
            [0.165, 0.460],
            [0.245, 0.465],
        ],
        dtype=np.float64,
    )
    inner_lip_lower = np.array(
        [
            [-0.245, 0.465],
            [-0.165, 0.472],
            [-0.080, 0.476],
            [0.000, 0.478],
            [0.080, 0.476],
            [0.165, 0.472],
            [0.245, 0.465],
        ],
        dtype=np.float64,
    )

    # Líneas sutiles de pómulos para transmitir elevación de mejillas y profundidad 3D
    left_cheek = np.array(
        [
            [-0.56, 0.04],
            [-0.48, 0.14],
            [-0.38, 0.21],
        ],
        dtype=np.float64,
    )
    right_cheek = np.array(
        [
            [0.56, 0.04],
            [0.48, 0.14],
            [0.38, 0.21],
        ],
        dtype=np.float64,
    )

    return {
        "contour": contour,
        "left_brow": left_brow,
        "right_brow": right_brow,
        "left_eye_upper": left_eye_upper,
        "left_eye_lower": left_eye_lower,
        "right_eye_upper": right_eye_upper,
        "right_eye_lower": right_eye_lower,
        "nose_bridge": nose_bridge,
        "nose_base": nose_base,
        "outer_lip_upper": outer_lip_upper,
        "outer_lip_lower": outer_lip_lower,
        "inner_lip_upper": inner_lip_upper,
        "inner_lip_lower": inner_lip_lower,
        "left_cheek": left_cheek,
        "right_cheek": right_cheek,
    }


def _rotate_2d(pts: np.ndarray, angle_rad: float) -> np.ndarray:
    if abs(angle_rad) < 1e-6:
        return pts
    c = math.cos(angle_rad)
    s = math.sin(angle_rad)
    out = pts.copy()
    out[:, 0] = pts[:, 0] * c - pts[:, 1] * s
    out[:, 1] = pts[:, 0] * s + pts[:, 1] * c
    return out


def _apply_head_perspective(
    pts: np.ndarray,
    yaw_norm: float,
    pitch_norm: float,
    depth: float,
    roll_rad: float,
) -> np.ndarray:
    """Desplaza rasgos internos con perspectiva 3D aproximada dentro del óvalo facial."""
    out = pts.copy()
    # Escorzo horizontal suave por yaw y desplazamiento proporcional a la profundidad del rasgo
    yaw_clamped = _clamp(yaw_norm, -3.5, 3.5)
    pitch_clamped = _clamp(pitch_norm, -3.5, 3.5)

    shift_x = yaw_clamped * 0.088 * depth
    shift_y = pitch_clamped * 0.085 * depth

    # Compresión lateral del lado hacia el que gira el rostro (efecto cilíndrico)
    yaw_rad = yaw_clamped * 0.24
    cos_y = max(0.68, math.cos(yaw_rad))
    x_curved = out[:, 0] * (1.0 - (1.0 - cos_y) * (0.35 + 0.55 * depth))
    # Ligera asimetría de perspectiva: el lado lejano se comprime más
    side_compress = 1.0 - 0.11 * yaw_clamped * np.clip(out[:, 0], -1.0, 1.0) * depth
    out[:, 0] = x_curved * side_compress + shift_x

    # Compresión vertical leve por cabeceo
    pitch_rad = pitch_clamped * 0.20
    cos_p = max(0.74, math.cos(pitch_rad))
    out[:, 1] = out[:, 1] * (1.0 - (1.0 - cos_p) * (0.20 + 0.45 * depth)) + shift_y

    return _rotate_2d(out, roll_rad)


def synthesize_pose_from_features(
    neutral_vec: Optional[Sequence[float] | np.ndarray],
    target_vec: Optional[Sequence[float] | np.ndarray],
    feature_names: Sequence[str] = DEFAULT_FEATURE_NAMES,
    blend: float = 1.0,
) -> AvatarPose:
    """Reconstructor geométrico desde los 27 features del perfil hacia la malla facial 2D.

    Aplica los deltas reales (escalados por `blend` en [0, 1] para animación fluida):
    - `head_yaw`, `head_pitch`, `head_roll` (perspectiva interna + flecha neón `#30d158`)
    - `brow_left_inner_y/mid_y/outer_y`, `brow_right_inner_y/mid_y/outer_y`, `brow_furrow`
    - `eye_left_ear`, `eye_right_ear`, `eye_blink_left`, `eye_blink_right`
    - `mouth_open`, `jaw_drop`, `mouth_width`, `mouth_corner_left_y`,
      `mouth_corner_right_y`, `mouth_shift_x`, `upper_lip_raise`, `cheek_lift_avg`
    """
    raw_deltas = detect_normalized_deltas(neutral_vec, target_vec, feature_names)
    t = _clamp(blend, 0.0, 1.0)
    d = {k: v * t for k, v in raw_deltas.items()}

    def g(name: str) -> float:
        return float(d.get(name, 0.0))

    parts = _build_canonical_neutral_parts()

    # 1) Orientación de cabeza
    head_yaw = g("head_yaw")
    head_pitch = g("head_pitch")
    head_roll = g("head_roll")
    roll_rad = _clamp(head_roll * 0.16, -0.48, 0.48)

    # 2) Cejas izquierda y derecha + ceño fruncido
    brow_furrow = _clamp(g("brow_furrow"), -3.0, 3.0)
    # En features.py brow_furrow < 0 significa acercamiento de cejas (fruncir)
    furrow_pinch = _clamp(-brow_furrow * 0.032, -0.04, 0.085)
    furrow_drop = max(0.0, -brow_furrow) * 0.025

    bl_out = _clamp(g("brow_left_outer_y"), -3.0, 3.5)
    bl_mid = _clamp(g("brow_left_mid_y"), -3.0, 3.5)
    bl_in = _clamp(g("brow_left_inner_y"), -3.0, 3.5)

    br_in = _clamp(g("brow_right_inner_y"), -3.0, 3.5)
    br_mid = _clamp(g("brow_right_mid_y"), -3.0, 3.5)
    br_out = _clamp(g("brow_right_outer_y"), -3.0, 3.5)

    # Mapeo a los 5 puntos de cada ceja (positivo = subir => -y en pantalla)
    left_brow_dy = np.array(
        [
            -bl_out,
            -(0.45 * bl_out + 0.55 * bl_mid),
            -bl_mid,
            -(0.55 * bl_mid + 0.45 * bl_in),
            -bl_in,
        ],
        dtype=np.float64,
    ) * 0.055
    left_brow_dy[3] += furrow_drop * 0.45
    left_brow_dy[4] += furrow_drop
    parts["left_brow"][:, 1] += left_brow_dy
    parts["left_brow"][3, 0] += furrow_pinch * 0.45
    parts["left_brow"][4, 0] += furrow_pinch

    right_brow_dy = np.array(
        [
            -br_in,
            -(0.45 * br_in + 0.55 * br_mid),
            -br_mid,
            -(0.55 * br_mid + 0.45 * br_out),
            -br_out,
        ],
        dtype=np.float64,
    ) * 0.055
    right_brow_dy[0] += furrow_drop
    right_brow_dy[1] += furrow_drop * 0.45
    parts["right_brow"][:, 1] += right_brow_dy
    parts["right_brow"][0, 0] -= furrow_pinch
    parts["right_brow"][1, 0] -= furrow_pinch * 0.45

    # 3) Ojos independientes (EAR + blink fusion)
    eye_l_ear = _clamp(g("eye_left_ear"), -3.5, 3.0)
    eye_r_ear = _clamp(g("eye_right_ear"), -3.5, 3.0)
    blink_l = _clamp(g("eye_blink_left"), -1.5, 3.0)
    blink_r = _clamp(g("eye_blink_right"), -1.5, 3.0)
    cheek_lift = _clamp(g("cheek_lift_avg"), -2.5, 3.5)

    # Combina blink (+) y caída de EAR (-) en cierre real [0.03 .. 1.40]
    close_l = max(blink_l * 0.68, -eye_l_ear * 0.55) if (blink_l > 0.15 or eye_l_ear < -0.15) else 0.0
    widen_l = max(0.0, eye_l_ear * 0.22 - max(0.0, blink_l) * 0.15)
    open_l = _clamp(1.0 - close_l + widen_l, 0.03, 1.38)

    close_r = max(blink_r * 0.68, -eye_r_ear * 0.55) if (blink_r > 0.15 or eye_r_ear < -0.15) else 0.0
    widen_r = max(0.0, eye_r_ear * 0.22 - max(0.0, blink_r) * 0.15)
    open_r = _clamp(1.0 - close_r + widen_r, 0.03, 1.38)

    def _deform_eye(
        upper: np.ndarray, lower: np.ndarray, openness: float, cheek_sq: float
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        cy = 0.5 * (upper[0, 1] + upper[-1, 1])
        # Al cerrar, el párpado superior desciende ~72% y el inferior sube ~28%
        meet_y = cy + 0.018 * (1.0 - min(openness, 1.0)) - max(0.0, cheek_sq) * 0.012
        u = upper.copy()
        l = lower.copy()
        # Mantener comisuras fijas (índices 0 y -1)
        u[1:-1, 1] = meet_y + (upper[1:-1, 1] - cy) * openness
        l[1:-1, 1] = meet_y + (lower[1:-1, 1] - cy) * max(openness * 0.92, 0.03)
        # Elevación sutil del párpado inferior cuando se suben mejillas
        if cheek_sq > 0.0:
            l[1:-1, 1] -= cheek_sq * 0.014 * np.array([0.5, 0.85, 1.0, 0.85, 0.5])
        center = np.array([0.5 * (u[0, 0] + u[-1, 0]), 0.5 * (u[3, 1] + l[3, 1])], dtype=np.float64)
        return u, l, center

    parts["left_eye_upper"], parts["left_eye_lower"], left_iris_c = _deform_eye(
        parts["left_eye_upper"], parts["left_eye_lower"], open_l, cheek_lift
    )
    parts["right_eye_upper"], parts["right_eye_lower"], right_iris_c = _deform_eye(
        parts["right_eye_upper"], parts["right_eye_lower"], open_r, cheek_lift
    )

    # 4) Boca, mandíbula y mejillas
    mouth_open = _clamp(g("mouth_open"), -1.5, 4.0)
    jaw_drop = _clamp(g("jaw_drop"), -1.5, 4.0)
    mouth_width = _clamp(g("mouth_width"), -3.0, 3.5)
    corner_l_y = _clamp(g("mouth_corner_left_y"), -3.5, 3.5)
    corner_r_y = _clamp(g("mouth_corner_right_y"), -3.5, 3.5)
    mouth_shift_x = _clamp(g("mouth_shift_x"), -3.5, 3.5)
    upper_lip_raise = _clamp(g("upper_lip_raise"), -2.5, 3.5)

    # Si mouth_corner_left_y y right_y son pequeños pero mouth_corner_lift es grande, complementar
    corner_lift_avg = _clamp(g("mouth_corner_lift"), -3.0, 3.0)
    if abs(corner_l_y) < 0.05 and abs(corner_r_y) < 0.05 and abs(corner_lift_avg) > 0.1:
        corner_l_y = corner_lift_avg
        corner_r_y = corner_lift_avg

    open_drive = max(0.0, mouth_open * 0.85 + max(0.0, jaw_drop) * 0.35)
    jaw_drive = max(0.0, jaw_drop * 0.75 + max(0.0, mouth_open) * 0.45)

    width_scale = _clamp(1.0 + mouth_width * 0.13 - open_drive * 0.03, 0.58, 1.48)
    shift_x_val = mouth_shift_x * 0.068
    upper_raise_y = -upper_lip_raise * 0.034  # positivo = sube hacia nariz (-y)
    # Apertura: labio superior sube un poco, labio inferior baja claramente
    upper_open_dy = -open_drive * 0.022
    lower_open_dy = open_drive * 0.088

    # Desplazamiento vertical por comisura (positivo en feature = sonrisa = -y)
    c_l_dy = -corner_l_y * 0.048
    c_r_dy = -corner_r_y * 0.048
    # Una sonrisa también ensancha suavemente esa comisura
    c_l_dx = -max(0.0, corner_l_y) * 0.018
    c_r_dx = max(0.0, corner_r_y) * 0.018

    def _deform_lip(pts: np.ndarray, is_upper: bool, is_inner: bool) -> np.ndarray:
        out = pts.copy()
        n = len(out)
        # Parámetro u in [-1, 1] de izquierda a derecha
        u = np.linspace(-1.0, 1.0, n)
        center_w = np.cos(0.5 * math.pi * u) ** 1.35
        left_w = np.clip(-u, 0.0, 1.0) ** 1.4
        right_w = np.clip(u, 0.0, 1.0) ** 1.4

        out[:, 0] = out[:, 0] * width_scale + shift_x_val
        out[:, 0] += left_w * c_l_dx + right_w * c_r_dx

        # Comisuras
        out[:, 1] += left_w * c_l_dy + right_w * c_r_dy
        if is_upper:
            out[:, 1] += center_w * (upper_raise_y + upper_open_dy * (1.2 if is_inner else 0.85))
        else:
            out[:, 1] += center_w * (lower_open_dy * (1.05 if is_inner else 1.15))
        return out

    parts["outer_lip_upper"] = _deform_lip(parts["outer_lip_upper"], True, False)
    parts["outer_lip_lower"] = _deform_lip(parts["outer_lip_lower"], False, False)
    parts["inner_lip_upper"] = _deform_lip(parts["inner_lip_upper"], True, True)
    parts["inner_lip_lower"] = _deform_lip(parts["inner_lip_lower"], False, True)

    # Evitar cruce vertical de labios internos cuando mouth_open es negativo/apretado
    mid_inner_y = 0.5 * (parts["inner_lip_upper"][:, 1] + parts["inner_lip_lower"][:, 1])
    crossed = parts["inner_lip_upper"][:, 1] > parts["inner_lip_lower"][:, 1]
    parts["inner_lip_upper"][crossed, 1] = mid_inner_y[crossed]
    parts["inner_lip_lower"][crossed, 1] = mid_inner_y[crossed]

    # Mentón / contorno inferior baja con `jaw_drop` y pómulos suben con `cheek_lift_avg`
    contour = parts["contour"]
    chin_mask = np.clip((contour[:, 1] - 0.15) / 0.80, 0.0, 1.0) ** 1.5
    contour[:, 1] += chin_mask * jaw_drive * 0.095
    # Sutil desplazamiento lateral de mandíbula con mouth_shift_x
    contour[:, 0] += chin_mask * shift_x_val * 0.25

    cheek_dy = -cheek_lift * 0.042
    parts["left_cheek"][:, 1] += cheek_dy
    parts["right_cheek"][:, 1] += cheek_dy
    # Base nasal sube ligeramente si se eleva el labio superior / arruga nariz
    parts["nose_base"][:, 1] += upper_raise_y * 0.28 + cheek_dy * 0.20

    # 5) Aplicar perspectiva 3D de cabeza (profundidad mayor para nariz/boca que contorno)
    depth_map = {
        "contour": 0.18,
        "left_cheek": 0.58,
        "right_cheek": 0.58,
        "left_brow": 0.72,
        "right_brow": 0.72,
        "left_eye_upper": 0.78,
        "left_eye_lower": 0.78,
        "right_eye_upper": 0.78,
        "right_eye_lower": 0.78,
        "outer_lip_upper": 0.92,
        "outer_lip_lower": 0.92,
        "inner_lip_upper": 0.92,
        "inner_lip_lower": 0.92,
        "nose_bridge": 1.05,
        "nose_base": 1.15,
    }
    for key, depth in depth_map.items():
        parts[key] = _apply_head_perspective(parts[key], head_yaw, head_pitch, depth, roll_rad)

    left_iris_c = _apply_head_perspective(
        left_iris_c.reshape(1, 2), head_yaw, head_pitch, 0.76, roll_rad
    )[0]
    right_iris_c = _apply_head_perspective(
        right_iris_c.reshape(1, 2), head_yaw, head_pitch, 0.76, roll_rad
    )[0]

    # 6) Flecha direccional de cabeza en verde neón (#30d158) al superar umbral
    full_yaw = float(raw_deltas.get("head_yaw", 0.0))
    full_pitch = float(raw_deltas.get("head_pitch", 0.0))
    full_roll = float(raw_deltas.get("head_roll", 0.0))
    lin_mag = math.hypot(full_yaw, full_pitch)
    roll_mag = abs(full_roll)

    head_arrow = HeadArrowCue()
    HEAD_ARROW_THRESHOLD = 0.55
    if lin_mag >= HEAD_ARROW_THRESHOLD and lin_mag >= 0.75 * roll_mag:
        head_arrow.active = t > 0.12
        head_arrow.dx = head_yaw
        head_arrow.dy = head_pitch
        head_arrow.roll = head_roll
        head_arrow.magnitude = math.hypot(head_yaw, head_pitch)
        dirs: list[str] = []
        if abs(full_pitch) >= 0.45:
            dirs.append("Abajo" if full_pitch > 0 else "Arriba")
        if abs(full_yaw) >= 0.45:
            dirs.append("Derecha" if full_yaw > 0 else "Izquierda")
        head_arrow.text = "Cabeza " + " / ".join(dirs) if dirs else "Movimiento de cabeza"
    elif roll_mag >= HEAD_ARROW_THRESHOLD:
        head_arrow.active = t > 0.12
        head_arrow.roll = head_roll
        head_arrow.magnitude = abs(head_roll)
        head_arrow.is_roll_only = True
        head_arrow.text = "Inclinar derecha" if full_roll > 0 else "Inclinar izquierda"

    # 7) Énfasis visual por región para destacar qué parte del rostro se mueve en el gesto
    emphasis = {
        "head": _clamp(max(lin_mag, roll_mag) / 1.4, 0.0, 1.0) * t,
        "left_brow": _clamp(
            max(abs(bl_in), abs(bl_mid), abs(bl_out), abs(brow_furrow) * 0.8) / 1.2, 0.0, 1.0
        ),
        "right_brow": _clamp(
            max(abs(br_in), abs(br_mid), abs(br_out), abs(brow_furrow) * 0.8) / 1.2, 0.0, 1.0
        ),
        "left_eye": _clamp(max(abs(eye_l_ear), abs(blink_l)) / 1.1, 0.0, 1.0),
        "right_eye": _clamp(max(abs(eye_r_ear), abs(blink_r)) / 1.1, 0.0, 1.0),
        "mouth": _clamp(
            max(
                abs(mouth_open),
                abs(jaw_drop),
                abs(mouth_width),
                abs(corner_l_y),
                abs(corner_r_y),
                abs(mouth_shift_x),
                abs(upper_lip_raise),
            )
            / 1.1,
            0.0,
            1.0,
        ),
        "cheeks": _clamp(abs(cheek_lift) / 1.2, 0.0, 1.0),
    }

    return AvatarPose(
        contour=parts["contour"],
        left_brow=parts["left_brow"],
        right_brow=parts["right_brow"],
        left_eye_upper=parts["left_eye_upper"],
        left_eye_lower=parts["left_eye_lower"],
        left_iris_center=left_iris_c,
        left_iris_radius=0.044,
        left_eye_openness=open_l,
        right_eye_upper=parts["right_eye_upper"],
        right_eye_lower=parts["right_eye_lower"],
        right_iris_center=right_iris_c,
        right_iris_radius=0.044,
        right_eye_openness=open_r,
        nose_bridge=parts["nose_bridge"],
        nose_base=parts["nose_base"],
        outer_lip_upper=parts["outer_lip_upper"],
        outer_lip_lower=parts["outer_lip_lower"],
        inner_lip_upper=parts["inner_lip_upper"],
        inner_lip_lower=parts["inner_lip_lower"],
        left_cheek=parts["left_cheek"],
        right_cheek=parts["right_cheek"],
        head_arrow=head_arrow,
        emphasis=emphasis,
        normalized_deltas=raw_deltas,
    )


def pose_from_mediapipe_landmarks(pts: np.ndarray) -> Optional[AvatarPose]:
    """Convierte 468/478 landmarks de MediaPipe en un `AvatarPose` centrado y escalado."""
    if pts is None:
        return None
    arr = np.asarray(pts, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[0] < 468 or arr.shape[1] < 2:
        return None

    xy = arr[:, :2].copy()
    oval_pts = xy[list(_MP_FACE_OVAL)]
    if not np.all(np.isfinite(oval_pts)):
        return None

    min_xy = np.min(oval_pts, axis=0)
    max_xy = np.max(oval_pts, axis=0)
    span = max_xy - min_xy
    scale = max(float(span[0]) / 1.52, float(span[1]) / 1.88, 1e-4)
    center = 0.5 * (min_xy + max_xy)
    norm_xy = (xy - center) / scale

    def pick(indices: tuple[int, ...]) -> np.ndarray:
        return norm_xy[list(indices)]

    left_eye_u = pick(_MP_LEFT_EYE_UPPER)
    left_eye_l = pick(_MP_LEFT_EYE_LOWER)
    right_eye_u = pick(_MP_RIGHT_EYE_UPPER)
    right_eye_l = pick(_MP_RIGHT_EYE_LOWER)

    # Apertura ocular aproximada para ocultar iris cuando el ojo está cerrado
    def _eye_open_ratio(u: np.ndarray, l: np.ndarray) -> float:
        w = max(float(np.linalg.norm(u[-1] - u[0])), 1e-4)
        h = float(np.linalg.norm(u[len(u) // 2] - l[len(l) // 2]))
        return _clamp((h / w) / 0.28, 0.03, 1.4)

    open_l = _eye_open_ratio(left_eye_u, left_eye_l)
    open_r = _eye_open_ratio(right_eye_u, right_eye_l)

    if arr.shape[0] >= 478:
        left_iris_c = norm_xy[468]
        right_iris_c = norm_xy[473]
        left_iris_r = float(
            np.mean(np.linalg.norm(norm_xy[[469, 470, 471, 472]] - left_iris_c, axis=1))
        )
        right_iris_r = float(
            np.mean(np.linalg.norm(norm_xy[[474, 475, 476, 477]] - right_iris_c, axis=1))
        )
        left_iris_r = _clamp(left_iris_r, 0.025, 0.065)
        right_iris_r = _clamp(right_iris_r, 0.025, 0.065)
    else:
        left_iris_c = 0.5 * (left_eye_u[len(left_eye_u) // 2] + left_eye_l[len(left_eye_l) // 2])
        right_iris_c = 0.5 * (right_eye_u[len(right_eye_u) // 2] + right_eye_l[len(right_eye_l) // 2])
        left_iris_r = 0.042
        right_iris_r = 0.042

    return AvatarPose(
        contour=pick(_MP_FACE_OVAL),
        left_brow=pick(_MP_LEFT_BROW),
        right_brow=pick(_MP_RIGHT_BROW),
        left_eye_upper=left_eye_u,
        left_eye_lower=left_eye_l,
        left_iris_center=left_iris_c,
        left_iris_radius=left_iris_r,
        left_eye_openness=open_l,
        right_eye_upper=right_eye_u,
        right_eye_lower=right_eye_l,
        right_iris_center=right_iris_c,
        right_iris_radius=right_iris_r,
        right_eye_openness=open_r,
        nose_bridge=pick(_MP_NOSE_BRIDGE),
        nose_base=pick(_MP_NOSE_BASE),
        outer_lip_upper=pick(_MP_OUTER_LIP_UPPER),
        outer_lip_lower=pick(_MP_OUTER_LIP_LOWER),
        inner_lip_upper=pick(_MP_INNER_LIP_UPPER),
        inner_lip_lower=pick(_MP_INNER_LIP_LOWER),
        left_cheek=pick(_MP_LEFT_CHEEK),
        right_cheek=pick(_MP_RIGHT_CHEEK),
        head_arrow=HeadArrowCue(active=False),
        emphasis={},
        normalized_deltas={},
    )


class AvatarWireframeWidget(QWidget):
    """Widget PySide6 que dibuja un avatar facial wireframe 2D estilizado.

    Modos principales:
    - `play_feature_gesture_loop(...)`: anima suavemente en bucle (30 FPS, ciclo 1.6 s:
      Neutro -> Gesto del perfil -> Neutro) con etiqueta, botón y barra de progreso.
    - `update_live_landmarks(pts, status_text="")`: espejo facial en vivo desde MediaPipe.
    """

    CYCLE_MS = 1600
    FRAME_MS = 33  # ~30 FPS

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(320, 360)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._mode: str = "idle"  # "idle" | "gesture" | "live"
        self._neutral_vec: Optional[np.ndarray] = None
        self._target_vec: Optional[np.ndarray] = None
        self._feature_names: tuple[str, ...] = DEFAULT_FEATURE_NAMES
        self._button_name: str = ""
        self._label: str = ""
        self._status_text: str = "Selecciona un botón calibrado"

        self._elapsed_ms: float = 0.0
        self._cycle_progress: float = 0.0
        self._blend_factor: float = 0.0
        self._pose: AvatarPose = synthesize_pose_from_features(None, None, DEFAULT_FEATURE_NAMES, 0.0)
        self._live_has_face: bool = False

        self._timer = QTimer(self)
        self._timer.setInterval(self.FRAME_MS)
        self._timer.timeout.connect(self._on_anim_tick)

    def play_feature_gesture_loop(
        self,
        neutral_vec: Optional[Sequence[float] | np.ndarray],
        target_vec: Optional[Sequence[float] | np.ndarray],
        feature_names: Sequence[str],
        button_name: str,
        label: str,
    ) -> None:
        """Anima en bucle (30 FPS, ciclo 1.6 s) el gesto calibrado del botón indicado."""
        self._mode = "gesture"
        self._neutral_vec = (
            None if neutral_vec is None else np.asarray(neutral_vec, dtype=np.float64).copy()
        )
        self._target_vec = (
            None if target_vec is None else np.asarray(target_vec, dtype=np.float64).copy()
        )
        self._feature_names = tuple(feature_names) if feature_names else DEFAULT_FEATURE_NAMES
        self._button_name = str(button_name or "").strip()
        self._label = str(label or "").strip()
        self._status_text = ""
        self._elapsed_ms = 0.0
        self._cycle_progress = 0.0
        self._blend_factor = 0.0
        self._pose = synthesize_pose_from_features(
            self._neutral_vec, self._target_vec, self._feature_names, blend=0.0
        )
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def update_live_landmarks(
        self, pts: Optional[np.ndarray], status_text: str = ""
    ) -> None:
        """Actualiza el avatar espejo en tiempo real usando los 478 landmarks de MediaPipe."""
        if self._timer.isActive():
            self._timer.stop()
        self._mode = "live"
        self._status_text = status_text
        live_pose = pose_from_mediapipe_landmarks(pts) if pts is not None else None
        if live_pose is not None:
            self._pose = live_pose
            self._live_has_face = True
        else:
            self._pose = synthesize_pose_from_features(None, None, DEFAULT_FEATURE_NAMES, 0.0)
            self._live_has_face = False
        self.update()

    def set_neutral_pose(self, status_text: str = "Selecciona un botón calibrado") -> None:
        """Detiene la animación y vuelve al rostro neutral en reposo."""
        if self._timer.isActive():
            self._timer.stop()
        self._mode = "idle"
        self._button_name = ""
        self._label = ""
        self._status_text = status_text
        self._cycle_progress = 0.0
        self._blend_factor = 0.0
        self._pose = synthesize_pose_from_features(None, None, DEFAULT_FEATURE_NAMES, 0.0)
        self.update()

    def stop_animation(self) -> None:
        if self._timer.isActive():
            self._timer.stop()

    def _on_anim_tick(self) -> None:
        if self._mode != "gesture":
            self._timer.stop()
            return
        self._elapsed_ms = (self._elapsed_ms + self.FRAME_MS) % self.CYCLE_MS
        phase = self._elapsed_ms / float(self.CYCLE_MS)
        self._cycle_progress = phase

        # Curva suave de 1.6 s: Neutro (0) -> Gesto (1, breve pausa en pico) -> Neutro (0)
        if phase < 0.36:
            blend = _smoothstep(phase / 0.36)
        elif phase < 0.64:
            blend = 1.0
        elif phase < 0.94:
            blend = 1.0 - _smoothstep((phase - 0.64) / 0.30)
        else:
            blend = 0.0

        self._blend_factor = blend
        self._pose = synthesize_pose_from_features(
            self._neutral_vec,
            self._target_vec,
            self._feature_names,
            blend=blend,
        )
        self.update()

    # ------------------------------------------------------------------
    # Renderizado QPainter
    # ------------------------------------------------------------------

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w = float(self.width())
        h = float(self.height())
        outer_rect = QRectF(0.5, 0.5, max(1.0, w - 1.0), max(1.0, h - 1.0))

        # Fondo oscuro #0d0f14 + borde #262c39
        painter.setBrush(QColor("#0d0f14"))
        painter.setPen(QPen(QColor("#262c39"), 1.5))
        painter.drawRoundedRect(outer_rect, 14.0, 14.0)

        # Halo radial sutil detrás del rostro
        header_h = 64.0
        footer_h = 54.0
        face_rect = QRectF(
            18.0,
            header_h,
            max(80.0, w - 36.0),
            max(120.0, h - header_h - footer_h),
        )
        cx = face_rect.center().x()
        cy = face_rect.center().y() + 4.0
        scale = min(face_rect.width() / 2.35, face_rect.height() / 2.45)

        glow = QRadialGradient(QPointF(cx, cy), max(60.0, scale * 1.45))
        if self._mode == "live":
            glow.setColorAt(0.0, QColor(48, 209, 88, 24 if self._live_has_face else 10))
        else:
            glow.setColorAt(0.0, QColor(10, 132, 255, 24))
        glow.setColorAt(1.0, QColor(13, 15, 20, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(glow))
        painter.drawEllipse(QPointF(cx, cy), scale * 1.35, scale * 1.35)

        # Retícula técnica muy sutil para sensación de laboratorio
        self._draw_subtle_grid(painter, face_rect, cx, cy, scale)

        # Dibujar wireframe facial
        self._draw_face_wireframe(painter, self._pose, cx, cy, scale)

        # Flecha direccional verde neón (#30d158) cuando hay desplazamiento de cabeza
        if self._mode == "gesture" and self._pose.head_arrow.active:
            self._draw_head_arrow(painter, self._pose.head_arrow, cx, cy, scale)

        # Cabecera (botón / etiqueta / estado en vivo)
        self._draw_header(painter, w)

        # Pie (barra de progreso del ciclo o estado en vivo)
        self._draw_footer(painter, w, h)

        painter.end()

    def _draw_subtle_grid(
        self, painter: QPainter, rect: QRectF, cx: float, cy: float, scale: float
    ) -> None:
        painter.save()
        grid_pen = QPen(QColor(38, 44, 57, 90), 1.0, Qt.PenStyle.DotLine)
        painter.setPen(grid_pen)
        painter.drawLine(QPointF(cx, rect.top() + 8.0), QPointF(cx, rect.bottom() - 8.0))
        painter.drawLine(QPointF(rect.left() + 14.0, cy), QPointF(rect.right() - 14.0, cy))
        ring_pen = QPen(QColor(38, 44, 57, 70), 1.0)
        painter.setPen(ring_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), scale * 1.12, scale * 1.12)
        painter.restore()

    @staticmethod
    def _to_qpoints(pts: np.ndarray, cx: float, cy: float, scale: float) -> list[QPointF]:
        return [QPointF(cx + float(p[0]) * scale, cy + float(p[1]) * scale) for p in pts]

    @staticmethod
    def _build_smooth_path(qpts: list[QPointF], closed: bool = False) -> QPainterPath:
        path = QPainterPath()
        n = len(qpts)
        if n == 0:
            return path
        if n == 1:
            path.moveTo(qpts[0])
            return path
        if n == 2:
            path.moveTo(qpts[0])
            path.lineTo(qpts[1])
            return path

        if closed:
            start = QPointF(
                0.5 * (qpts[-1].x() + qpts[0].x()),
                0.5 * (qpts[-1].y() + qpts[0].y()),
            )
            path.moveTo(start)
            for i in range(n):
                curr = qpts[i]
                nxt = qpts[(i + 1) % n]
                mid = QPointF(0.5 * (curr.x() + nxt.x()), 0.5 * (curr.y() + nxt.y()))
                path.quadTo(curr, mid)
            path.closeSubpath()
        else:
            path.moveTo(qpts[0])
            for i in range(1, n - 1):
                mid = QPointF(
                    0.5 * (qpts[i].x() + qpts[i + 1].x()),
                    0.5 * (qpts[i].y() + qpts[i + 1].y()),
                )
                path.quadTo(qpts[i], mid)
            path.lineTo(qpts[-1])
        return path

    @staticmethod
    def _blend_color(base: QColor, accent: QColor, factor: float) -> QColor:
        f = _clamp(factor, 0.0, 1.0)
        return QColor(
            int(base.red() + (accent.red() - base.red()) * f),
            int(base.green() + (accent.green() - base.green()) * f),
            int(base.blue() + (accent.blue() - base.blue()) * f),
            int(base.alpha() + (accent.alpha() - base.alpha()) * f),
        )

    def _draw_face_wireframe(
        self, painter: QPainter, pose: AvatarPose, cx: float, cy: float, scale: float
    ) -> None:
        painter.save()
        dimmed = self._mode == "live" and not self._live_has_face
        alpha_mult = 0.38 if dimmed else 1.0

        base_line = QColor(148, 178, 214, int(215 * alpha_mult))
        soft_line = QColor(96, 122, 158, int(155 * alpha_mult))
        accent_blue = QColor(56, 189, 248, int(255 * alpha_mult))
        accent_green = QColor(48, 209, 88, int(255 * alpha_mult))

        emp = pose.emphasis
        head_emp = emp.get("head", 0.0)
        contour_col = self._blend_color(
            QColor(110, 146, 192, int(215 * alpha_mult)),
            accent_green if self._mode == "live" else accent_blue,
            0.55 if self._mode == "live" else head_emp * 0.75,
        )

        # 1) Contorno facial con relleno translúcido muy suave
        contour_qpts = self._to_qpoints(pose.contour, cx, cy, scale)
        contour_path = self._build_smooth_path(contour_qpts, closed=True)
        painter.setBrush(QColor(22, 28, 40, int(135 * alpha_mult)))
        painter.setPen(QPen(contour_col, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(contour_path)

        # 2) Líneas sutiles de mejillas
        cheek_col = self._blend_color(soft_line, accent_blue, emp.get("cheeks", 0.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(cheek_col, 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for cheek_arr in (pose.left_cheek, pose.right_cheek):
            painter.drawPath(
                self._build_smooth_path(self._to_qpoints(cheek_arr, cx, cy, scale), closed=False)
            )

        # 3) Puente y base nasal
        nose_col = self._blend_color(base_line, accent_green, head_emp * 0.65)
        painter.setPen(QPen(nose_col, 1.75, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(
            self._build_smooth_path(self._to_qpoints(pose.nose_bridge, cx, cy, scale), closed=False)
        )
        painter.drawPath(
            self._build_smooth_path(self._to_qpoints(pose.nose_base, cx, cy, scale), closed=False)
        )

        # 4) Cejas izquierda y derecha
        for side_key, brow_arr in (("left_brow", pose.left_brow), ("right_brow", pose.right_brow)):
            b_emp = emp.get(side_key, 0.0)
            b_col = self._blend_color(QColor(186, 210, 238, int(235 * alpha_mult)), accent_blue, b_emp)
            b_pen = QPen(b_col, 2.8 + b_emp * 0.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(b_pen)
            painter.drawPath(
                self._build_smooth_path(self._to_qpoints(brow_arr, cx, cy, scale), closed=False)
            )

        # 5) Ojos (párpados + pupilas/iris recortados dentro de la apertura del ojo)
        self._draw_eye(
            painter,
            pose.left_eye_upper,
            pose.left_eye_lower,
            pose.left_iris_center,
            pose.left_iris_radius,
            pose.left_eye_openness,
            emp.get("left_eye", 0.0),
            cx,
            cy,
            scale,
            alpha_mult,
        )
        self._draw_eye(
            painter,
            pose.right_eye_upper,
            pose.right_eye_lower,
            pose.right_iris_center,
            pose.right_iris_radius,
            pose.right_eye_openness,
            emp.get("right_eye", 0.0),
            cx,
            cy,
            scale,
            alpha_mult,
        )

        # 6) Labios exterior e interior
        self._draw_lips(painter, pose, emp.get("mouth", 0.0), cx, cy, scale, alpha_mult)

        painter.restore()

    def _draw_eye(
        self,
        painter: QPainter,
        upper: np.ndarray,
        lower: np.ndarray,
        iris_center: np.ndarray,
        iris_radius: float,
        openness: float,
        emphasis: float,
        cx: float,
        cy: float,
        scale: float,
        alpha_mult: float,
    ) -> None:
        u_qpts = self._to_qpoints(upper, cx, cy, scale)
        l_qpts = self._to_qpoints(lower, cx, cy, scale)

        base_eye = QColor(180, 212, 245, int(235 * alpha_mult))
        accent_eye = QColor(48, 209, 88, int(255 * alpha_mult)) if emphasis > 0.35 else QColor(56, 189, 248, int(255 * alpha_mult))
        eye_col = self._blend_color(base_eye, accent_eye, emphasis)

        # Camino cerrado de la apertura ocular para relleno oscuro y recorte del iris
        aperture_path = self._build_smooth_path(u_qpts, closed=False)
        lower_rev = list(reversed(l_qpts))
        if len(lower_rev) >= 3:
            for i in range(1, len(lower_rev) - 1):
                mid = QPointF(
                    0.5 * (lower_rev[i].x() + lower_rev[i + 1].x()),
                    0.5 * (lower_rev[i].y() + lower_rev[i + 1].y()),
                )
                aperture_path.quadTo(lower_rev[i], mid)
            aperture_path.lineTo(lower_rev[-1])
        aperture_path.closeSubpath()

        if openness > 0.16:
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(11, 16, 26, int(210 * alpha_mult)))
            painter.drawPath(aperture_path)

            # Iris y pupila recortados a la apertura del párpado
            painter.setClipPath(aperture_path)
            ic = QPointF(cx + float(iris_center[0]) * scale, cy + float(iris_center[1]) * scale)
            ir = max(3.5, iris_radius * scale)
            iris_col = self._blend_color(
                QColor(56, 189, 248, int(225 * alpha_mult)),
                QColor(48, 209, 88, int(245 * alpha_mult)),
                0.6 if self._mode == "live" else emphasis * 0.5,
            )
            painter.setPen(QPen(iris_col, 1.6))
            painter.setBrush(QColor(iris_col.red(), iris_col.green(), iris_col.blue(), int(70 * alpha_mult)))
            painter.drawEllipse(ic, ir, ir)

            # Pupila interior y punto de brillo
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(10, 14, 22, int(235 * alpha_mult)))
            painter.drawEllipse(ic, ir * 0.46, ir * 0.46)
            painter.setBrush(QColor(235, 245, 255, int(210 * alpha_mult)))
            painter.drawEllipse(QPointF(ic.x() - ir * 0.24, ic.y() - ir * 0.24), max(1.2, ir * 0.16), max(1.2, ir * 0.16))
            painter.restore()

        # Párpado superior e inferior
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(eye_col, 2.2 + emphasis * 0.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(self._build_smooth_path(u_qpts, closed=False))
        painter.setPen(QPen(eye_col, 1.7 + emphasis * 0.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(self._build_smooth_path(l_qpts, closed=False))

    def _draw_lips(
        self,
        painter: QPainter,
        pose: AvatarPose,
        emphasis: float,
        cx: float,
        cy: float,
        scale: float,
        alpha_mult: float,
    ) -> None:
        ou = self._to_qpoints(pose.outer_lip_upper, cx, cy, scale)
        ol = self._to_qpoints(pose.outer_lip_lower, cx, cy, scale)
        iu = self._to_qpoints(pose.inner_lip_upper, cx, cy, scale)
        il = self._to_qpoints(pose.inner_lip_lower, cx, cy, scale)

        base_lip = QColor(172, 200, 232, int(225 * alpha_mult))
        accent_lip = QColor(56, 189, 248, int(255 * alpha_mult))
        lip_col = self._blend_color(base_lip, accent_lip, emphasis)
        inner_col = self._blend_color(QColor(112, 140, 178, int(190 * alpha_mult)), accent_lip, emphasis)

        # Cavidad bucal interior (visible cuando la boca se abre)
        inner_poly = QPolygonF(iu + list(reversed(il)))
        mouth_gap = abs(
            float(pose.inner_lip_lower[len(pose.inner_lip_lower) // 2, 1])
            - float(pose.inner_lip_upper[len(pose.inner_lip_upper) // 2, 1])
        )
        if mouth_gap > 0.025:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(8, 10, 16, int(225 * alpha_mult)))
            painter.drawPolygon(inner_poly)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(lip_col, 2.1 + emphasis * 0.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(self._build_smooth_path(ou, closed=False))
        painter.drawPath(self._build_smooth_path(ol, closed=False))

        painter.setPen(QPen(inner_col, 1.4 + emphasis * 0.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(self._build_smooth_path(iu, closed=False))
        painter.drawPath(self._build_smooth_path(il, closed=False))

    def _draw_head_arrow(
        self, painter: QPainter, arrow: HeadArrowCue, cx: float, cy: float, scale: float
    ) -> None:
        """Dibuja la flecha direccional en verde neón `#30d158` para movimientos de cabeza."""
        painter.save()
        neon = QColor("#30d158")
        glow_pen = QPen(QColor(48, 209, 88, 70), 9.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        main_pen = QPen(neon, 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

        if arrow.is_roll_only:
            # Arco curvo sobre la frente indicando inclinación lateral (roll)
            arc_r = scale * 1.16
            arc_rect = QRectF(cx - arc_r, cy - arc_r, 2.0 * arc_r, 2.0 * arc_r)
            clockwise = arrow.roll > 0.0
            start_deg = 118.0 if clockwise else 62.0
            span_deg = -56.0 if clockwise else 56.0
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(glow_pen)
            painter.drawArc(arc_rect, int(start_deg * 16), int(span_deg * 16))
            painter.setPen(main_pen)
            painter.drawArc(arc_rect, int(start_deg * 16), int(span_deg * 16))

            end_rad = math.radians(start_deg + span_deg)
            tip = QPointF(cx + arc_r * math.cos(end_rad), cy - arc_r * math.sin(end_rad))
            tang = end_rad - (math.pi / 2.0 if clockwise else -math.pi / 2.0)
            self._draw_arrowhead(painter, tip, math.atan2(-math.sin(tang), math.cos(tang)), neon, 12.0)
        else:
            mag = max(math.hypot(arrow.dx, arrow.dy), 1e-4)
            ux = arrow.dx / mag
            uy = arrow.dy / mag
            # Colocar flecha emergiendo del borde del óvalo facial hacia la dirección del giro
            r_start = scale * 0.90
            r_len = scale * _clamp(0.28 + mag * 0.14, 0.28, 0.50)
            p0 = QPointF(cx + ux * r_start, cy + uy * r_start)
            p1 = QPointF(cx + ux * (r_start + r_len), cy + uy * (r_start + r_len))

            painter.setPen(glow_pen)
            painter.drawLine(p0, p1)
            painter.setPen(main_pen)
            painter.drawLine(p0, p1)

            angle = math.atan2(uy, ux)
            self._draw_arrowhead(painter, p1, angle, neon, 13.0)

        painter.restore()

    @staticmethod
    def _draw_arrowhead(
        painter: QPainter, tip: QPointF, angle_rad: float, color: QColor, size: float
    ) -> None:
        wing_angle = 0.50
        p_left = QPointF(
            tip.x() - size * math.cos(angle_rad - wing_angle),
            tip.y() - size * math.sin(angle_rad - wing_angle),
        )
        p_right = QPointF(
            tip.x() - size * math.cos(angle_rad + wing_angle),
            tip.y() - size * math.sin(angle_rad + wing_angle),
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(QPolygonF([tip, p_left, p_right]))

    def _draw_header(self, painter: QPainter, w: float) -> None:
        painter.save()
        if self._mode == "live":
            badge_bg = QColor(48, 209, 88, 36) if self._live_has_face else QColor(255, 159, 10, 36)
            badge_fg = QColor("#30d158") if self._live_has_face else QColor("#ff9f0a")
            badge_text = "ESPEJO EN VIVO"
            sub_text = self._status_text or (
                "Rostro detectado (478 landmarks)" if self._live_has_face else "Buscando rostro..."
            )
        elif self._mode == "gesture":
            badge_bg = QColor(10, 132, 255, 42)
            badge_fg = QColor("#5ac8fa")
            badge_text = self._button_name.upper() if self._button_name else "GESTO"
            sub_text = self._label or "Gesto calibrado"
        else:
            badge_bg = QColor(38, 44, 57, 140)
            badge_fg = QColor("#9aa4b2")
            badge_text = "REPOSO"
            sub_text = self._status_text

        badge_font = QFont("Segoe UI", 9, QFont.Weight.Bold)
        painter.setFont(badge_font)
        fm = painter.fontMetrics()
        pill_w = max(86.0, float(fm.horizontalAdvance(badge_text)) + 24.0)
        pill_rect = QRectF(16.0, 14.0, min(pill_w, w - 32.0), 26.0)
        painter.setPen(QPen(badge_fg, 1.0))
        painter.setBrush(badge_bg)
        painter.drawRoundedRect(pill_rect, 13.0, 13.0)
        painter.setPen(badge_fg)
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, badge_text)

        # Indicador de dirección de cabeza si aplica
        if self._mode == "gesture" and self._pose.head_arrow.text:
            cue_text = self._pose.head_arrow.text
            cue_w = float(fm.horizontalAdvance(cue_text)) + 20.0
            cue_rect = QRectF(max(pill_rect.right() + 8.0, w - cue_w - 16.0), 14.0, cue_w, 26.0)
            if cue_rect.left() > pill_rect.right() + 4.0:
                painter.setPen(QPen(QColor("#30d158"), 1.0))
                painter.setBrush(QColor(48, 209, 88, 30))
                painter.drawRoundedRect(cue_rect, 13.0, 13.0)
                painter.setPen(QColor("#30d158"))
                painter.drawText(cue_rect, Qt.AlignmentFlag.AlignCenter, cue_text)

        # Subtítulo (etiqueta del usuario o estado)
        sub_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        painter.setFont(sub_font)
        painter.setPen(QColor("#e5eaf2"))
        painter.drawText(
            QRectF(18.0, 42.0, w - 36.0, 22.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            sub_text,
        )
        painter.restore()

    def _draw_footer(self, painter: QPainter, w: float, h: float) -> None:
        painter.save()
        bar_x = 18.0
        bar_w = max(40.0, w - 36.0)
        bar_y = h - 22.0
        bar_h = 6.0

        info_font = QFont("Segoe UI", 8)
        painter.setFont(info_font)

        if self._mode == "gesture":
            # Etiqueta de fase del ciclo
            if self._blend_factor < 0.12:
                phase_txt = "Neutro"
            elif self._blend_factor > 0.92:
                phase_txt = "Gesto objetivo"
            elif self._cycle_progress < 0.5:
                phase_txt = "Neutro → Gesto"
            else:
                phase_txt = "Gesto → Neutro"

            painter.setPen(QColor("#8b95a5"))
            painter.drawText(
                QRectF(bar_x, bar_y - 20.0, bar_w * 0.65, 16.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"Ciclo guía: {phase_txt}",
            )
            painter.drawText(
                QRectF(bar_x + bar_w * 0.65, bar_y - 20.0, bar_w * 0.35, 16.0),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{int(round(self._cycle_progress * 100))}%",
            )

            # Barra de progreso del ciclo 1.6 s
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#1e2430"))
            painter.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 3.0, 3.0)

            fill_w = max(6.0, bar_w * self._cycle_progress)
            grad = QLinearGradient(bar_x, bar_y, bar_x + fill_w, bar_y)
            grad.setColorAt(0.0, QColor("#0a84ff"))
            grad.setColorAt(1.0, QColor("#30d158"))
            painter.setBrush(QBrush(grad))
            painter.drawRoundedRect(QRectF(bar_x, bar_y, fill_w, bar_h), 3.0, 3.0)
        elif self._mode == "live":
            painter.setPen(QColor("#8b95a5"))
            painter.drawText(
                QRectF(bar_x, bar_y - 16.0, bar_w, 20.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "Modo espejo activo · Imita un gesto del perfil para probar el reconocimiento",
            )
        else:
            painter.setPen(QColor("#6e7787"))
            painter.drawText(
                QRectF(bar_x, bar_y - 16.0, bar_w, 20.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "Haz clic en un botón del panel izquierdo para reproducir su gesto guardado",
            )

        painter.restore()
