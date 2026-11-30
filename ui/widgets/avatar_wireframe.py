"""Widget oficial de Avatar Wireframe 2D en PySide6 (100 % código vectorial QPainter).

Integrado en:
- Panel derecho de `PreTestView` (Prueba Previa unificada)
- Panel lateral de `GamesView` y `RetroArchView` (Guía visual del gesto)
- Acordeón desplegable de `ProfilesView` (Previsualización sin encender cámara)

Soporta tanto:
- `set_gesture(gesture_label, button_name="")`: interpreta etiquetas en español y
  anima en bucle (`Neutro → Gesto → Neutro`), con fallback suave a pose neutra animada.
- `play_feature_gesture_loop(neutral_vec, target_vec, feature_names, button_name, label)`
  y `set_profile_button_gesture(profile, button_name, fallback_label="")`: anima los
  deltas reales de 27 features guardados en el perfil calibrado.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Sequence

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

from ui.theme.layout import COLORS, get_active_theme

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


@dataclass
class HeadArrowCue:
    """Indicador direccional verde neón (`#30D158`) para movimientos de cabeza."""

    active: bool = False
    dx: float = 0.0
    dy: float = 0.0
    roll: float = 0.0
    magnitude: float = 0.0
    is_roll_only: bool = False
    text: str = ""


@dataclass
class AvatarPose:
    """Geometría 2D normalizada en [-1, 1] lista para dibujar con QPainter."""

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


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _smoothstep(t: float) -> float:
    t = _clamp(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _normalize_spanish_text(text: str) -> str:
    """Normaliza acentos y mayúsculas para interpretar etiquetas en español de forma robusta."""
    raw = str(text or "").strip().lower()
    decomposed = unicodedata.normalize("NFKD", raw)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.split())


def gesture_label_to_feature_deltas(
    gesture_label: str, button_name: str = ""
) -> tuple[np.ndarray, bool]:
    """Traduce una etiqueta de gesto en español a un vector normalizado de 27 deltas.

    Devuelve `(delta_vec, matched)` donde `matched=False` activa el fallback de pose neutra animada.
    """
    text = _normalize_spanish_text(gesture_label)
    deltas = {name: 0.0 for name in DEFAULT_FEATURE_NAMES}
    matched = False

    if not text:
        return np.zeros(len(DEFAULT_FEATURE_NAMES), dtype=np.float64), False

    has_left = any(w in text for w in ("izquierd", "izq"))
    has_right = any(w in text for w in ("derech", "der"))
    has_up = any(w in text for w in ("arriba", "levantar", "subir", "alzar", "elevar", "alto"))
    has_down = any(w in text for w in ("abajo", "bajar", "descender", "asentir"))
    has_brow = any(w in text for w in ("ceja", "ceno", "frente", "sorpresa"))
    has_eye = any(w in text for w in ("ojo", "guino", "guinar", "parpad", "pestan"))
    has_mouth = any(w in text for w in ("boca", "labio", "mandibula", "sonr", "beso", "puchero", "soplar", "silb"))
    has_cheek = any(w in text for w in ("mejilla", "cachete", "nariz"))
    has_head = any(w in text for w in ("cabeza", "mirada", "mirar", "voltear", "girar", "inclinar", "ladear"))

    # 1) Cejas
    if has_brow:
        if any(w in text for w in ("frunc", "enoj", "molest")) or (has_down and not has_up):
            deltas["brow_furrow"] = -2.2
            deltas["brow_left_inner_y"] = -1.7
            deltas["brow_right_inner_y"] = -1.7
            deltas["brow_left_mid_y"] = -1.1
            deltas["brow_right_mid_y"] = -1.1
            matched = True
        else:
            if has_left and not has_right:
                deltas["brow_left_inner_y"] = 2.2
                deltas["brow_left_mid_y"] = 2.5
                deltas["brow_left_outer_y"] = 2.1
            elif has_right and not has_left:
                deltas["brow_right_inner_y"] = 2.2
                deltas["brow_right_mid_y"] = 2.5
                deltas["brow_right_outer_y"] = 2.1
            else:
                for k in (
                    "brow_left_inner_y",
                    "brow_left_mid_y",
                    "brow_left_outer_y",
                    "brow_right_inner_y",
                    "brow_right_mid_y",
                    "brow_right_outer_y",
                ):
                    deltas[k] = 2.3
            matched = True

    # 2) Ojos / guiños / parpadeos
    if has_eye:
        if "abrir" in text or "agrand" in text:
            deltas["eye_left_ear"] = 1.6
            deltas["eye_right_ear"] = 1.6
            matched = True
        elif has_left and not has_right:
            deltas["eye_left_ear"] = -2.5
            deltas["eye_blink_left"] = 2.2
            matched = True
        elif has_right and not has_left:
            deltas["eye_right_ear"] = -2.5
            deltas["eye_blink_right"] = 2.2
            matched = True
        else:
            deltas["eye_left_ear"] = -2.3
            deltas["eye_right_ear"] = -2.3
            deltas["eye_blink_left"] = 2.1
            deltas["eye_blink_right"] = 2.1
            matched = True

    # 3) Boca / sonrisa / mandíbula
    if has_mouth:
        if any(w in text for w in ("abrir", "abierta", "bostez", "mandibula", "grit")):
            deltas["mouth_open"] = 2.6
            deltas["jaw_drop"] = 2.2
            matched = True
        if any(w in text for w in ("sonr", "reir", "risa")):
            if has_left and not has_right:
                deltas["mouth_corner_left_y"] = 2.4
                deltas["mouth_width"] = 1.0
            elif has_right and not has_left:
                deltas["mouth_corner_right_y"] = 2.4
                deltas["mouth_width"] = 1.0
            else:
                deltas["mouth_corner_left_y"] = 2.2
                deltas["mouth_corner_right_y"] = 2.2
                deltas["mouth_width"] = 1.8
                deltas["cheek_lift_avg"] = 1.3
            matched = True
        if any(w in text for w in ("beso", "frunc", "soplar", "silb", "apret", "cerrar")):
            deltas["mouth_width"] = -2.1
            if any(w in text for w in ("beso", "soplar", "silb")):
                deltas["mouth_open"] = max(deltas["mouth_open"], 0.55)
            matched = True
        if any(w in text for w in ("puchero", "triste")) or (has_down and "comisur" in text):
            deltas["mouth_corner_left_y"] = -2.0
            deltas["mouth_corner_right_y"] = -2.0
            matched = True
        if (has_left or has_right) and not any(w in text for w in ("sonr", "reir")):
            if has_left and not has_right:
                deltas["mouth_shift_x"] = -2.4
                matched = True
            elif has_right and not has_left:
                deltas["mouth_shift_x"] = 2.4
                matched = True
        if "superior" in text and has_up:
            deltas["upper_lip_raise"] = 2.2
            matched = True

    # 4) Mejillas / nariz
    if has_cheek:
        deltas["cheek_lift_avg"] = 2.2
        if "nariz" in text:
            deltas["upper_lip_raise"] = 1.8
        matched = True

    # 5) Cabeza / mirada (si menciona cabeza/mirada o si solo indica dirección pura sin ojo/boca/ceja)
    pure_dir = (not has_brow) and (not has_eye) and (not has_mouth) and (not has_cheek)
    if has_head or pure_dir:
        is_tilt = any(w in text for w in ("inclinar", "ladear", "torcer")) and (has_left or has_right)
        if is_tilt:
            deltas["head_roll"] = -2.1 if has_left else 2.1
            matched = True
        else:
            if has_up:
                deltas["head_pitch"] = -2.2
                matched = True
            elif has_down:
                deltas["head_pitch"] = 2.2
                matched = True
            if has_left and not has_right:
                deltas["head_yaw"] = -2.3
                matched = True
            elif has_right and not has_left:
                deltas["head_yaw"] = 2.3
                matched = True

    # Si nada coincidió pero el botón es direccional explícito y el texto está vacío/genérico,
    # mantener fallback seguro a pose neutra animada (`matched = False`).
    vec = np.array([deltas[n] for n in DEFAULT_FEATURE_NAMES], dtype=np.float64)
    return vec, matched


def detect_normalized_deltas(
    neutral_vec: Optional[Sequence[float] | np.ndarray],
    target_vec: Optional[Sequence[float] | np.ndarray],
    feature_names: Sequence[str] = DEFAULT_FEATURE_NAMES,
    feature_scales: Optional[Mapping[str, float]] = None,
) -> dict[str, float]:
    """Calcula deltas normalizados soportando tanto vectores crudos como ya normalizados."""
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
            names[i]: float(_clamp(tgt[i], -6.0, 6.0)) if math.isfinite(float(tgt[i])) else 0.0
            for i in range(dim)
        }

    neu = np.asarray(neutral_vec, dtype=np.float64).reshape(-1)
    if len(neu) < dim:
        return {
            names[i]: float(_clamp(tgt[i], -6.0, 6.0)) if math.isfinite(float(tgt[i])) else 0.0
            for i in range(dim)
        }

    anchor_indices = [names.index(a) for a in _RAW_ANCHOR_FEATURES if a in names[:dim]]
    treat_as_raw = False
    if len(anchor_indices) >= 4:
        neu_a = neu[anchor_indices]
        tgt_a = tgt[anchor_indices]
        if float(np.median(np.abs(neu_a))) > 0.08:
            err_raw = float(np.median(np.abs(tgt_a - neu_a)))
            err_zero = float(np.median(np.abs(tgt_a)))
            same_sign = int(np.sum((neu_a * tgt_a) > 0.0))
            if (
                err_raw < 0.45 * max(err_zero, 1e-6)
                and same_sign >= max(4, len(anchor_indices) - 2)
                and float(np.max(np.abs(tgt_a))) < 1.5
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

    left_brow = np.array(
        [[-0.56, -0.34], [-0.45, -0.39], [-0.33, -0.41], [-0.21, -0.39], [-0.12, -0.35]],
        dtype=np.float64,
    )
    right_brow = np.array(
        [[0.12, -0.35], [0.21, -0.39], [0.33, -0.41], [0.45, -0.39], [0.56, -0.34]],
        dtype=np.float64,
    )

    def _make_eye(cx: float, sign: float) -> tuple[np.ndarray, np.ndarray]:
        xs = np.linspace(-0.175, 0.175, 7) * sign + cx
        cy = -0.18
        arch_u = np.array([0.0, -0.048, -0.072, -0.076, -0.066, -0.042, 0.0])
        arch_l = np.array([0.0, 0.032, 0.050, 0.054, 0.048, 0.030, 0.0])
        return np.column_stack([xs, cy + arch_u]), np.column_stack([xs, cy + arch_l])

    left_eye_upper, left_eye_lower = _make_eye(-0.34, 1.0)
    right_eye_upper, right_eye_lower = _make_eye(0.34, -1.0)

    nose_bridge = np.array([[0.0, -0.25], [0.0, -0.11], [0.0, 0.04], [0.0, 0.16]], dtype=np.float64)
    nose_base = np.array(
        [[-0.145, 0.175], [-0.085, 0.215], [0.0, 0.228], [0.085, 0.215], [0.145, 0.175]],
        dtype=np.float64,
    )
    outer_lip_upper = np.array(
        [
            [-0.275, 0.465], [-0.205, 0.435], [-0.130, 0.405], [-0.055, 0.392], [0.0, 0.408],
            [0.055, 0.392], [0.130, 0.405], [0.205, 0.435], [0.275, 0.465],
        ],
        dtype=np.float64,
    )
    outer_lip_lower = np.array(
        [
            [-0.275, 0.465], [-0.205, 0.505], [-0.130, 0.538], [-0.060, 0.554], [0.0, 0.558],
            [0.060, 0.554], [0.130, 0.538], [0.205, 0.505], [0.275, 0.465],
        ],
        dtype=np.float64,
    )
    inner_lip_upper = np.array(
        [[-0.245, 0.465], [-0.165, 0.460], [-0.080, 0.456], [0.0, 0.460], [0.080, 0.456], [0.165, 0.460], [0.245, 0.465]],
        dtype=np.float64,
    )
    inner_lip_lower = np.array(
        [[-0.245, 0.465], [-0.165, 0.472], [-0.080, 0.476], [0.0, 0.478], [0.080, 0.476], [0.165, 0.472], [0.245, 0.465]],
        dtype=np.float64,
    )
    left_cheek = np.array([[-0.56, 0.04], [-0.48, 0.14], [-0.38, 0.21]], dtype=np.float64)
    right_cheek = np.array([[0.56, 0.04], [0.48, 0.14], [0.38, 0.21]], dtype=np.float64)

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
    pts: np.ndarray, yaw_norm: float, pitch_norm: float, depth: float, roll_rad: float
) -> np.ndarray:
    out = pts.copy()
    yaw_c = _clamp(yaw_norm, -3.5, 3.5)
    pitch_c = _clamp(pitch_norm, -3.5, 3.5)
    shift_x = yaw_c * 0.088 * depth
    shift_y = pitch_c * 0.085 * depth
    cos_y = max(0.68, math.cos(yaw_c * 0.24))
    x_curved = out[:, 0] * (1.0 - (1.0 - cos_y) * (0.35 + 0.55 * depth))
    side_compress = 1.0 - 0.11 * yaw_c * np.clip(out[:, 0], -1.0, 1.0) * depth
    out[:, 0] = x_curved * side_compress + shift_x
    cos_p = max(0.74, math.cos(pitch_c * 0.20))
    out[:, 1] = out[:, 1] * (1.0 - (1.0 - cos_p) * (0.20 + 0.45 * depth)) + shift_y
    return _rotate_2d(out, roll_rad)


def synthesize_pose_from_features(
    neutral_vec: Optional[Sequence[float] | np.ndarray],
    target_vec: Optional[Sequence[float] | np.ndarray],
    feature_names: Sequence[str] = DEFAULT_FEATURE_NAMES,
    blend: float = 1.0,
) -> AvatarPose:
    """Reconstruye la pose 2D a partir de los 27 deltas normalizados escalados por `blend`."""
    raw_deltas = detect_normalized_deltas(neutral_vec, target_vec, feature_names)
    t = _clamp(blend, 0.0, 1.0)
    d = {k: v * t for k, v in raw_deltas.items()}

    def g(name: str) -> float:
        return float(d.get(name, 0.0))

    parts = _build_canonical_neutral_parts()
    head_yaw = g("head_yaw")
    head_pitch = g("head_pitch")
    head_roll = g("head_roll")
    roll_rad = _clamp(head_roll * 0.16, -0.48, 0.48)

    # Cejas
    brow_furrow = _clamp(g("brow_furrow"), -3.0, 3.0)
    furrow_pinch = _clamp(-brow_furrow * 0.032, -0.04, 0.085)
    furrow_drop = max(0.0, -brow_furrow) * 0.025
    bl_out, bl_mid, bl_in = (
        _clamp(g("brow_left_outer_y"), -3.0, 3.5),
        _clamp(g("brow_left_mid_y"), -3.0, 3.5),
        _clamp(g("brow_left_inner_y"), -3.0, 3.5),
    )
    br_in, br_mid, br_out = (
        _clamp(g("brow_right_inner_y"), -3.0, 3.5),
        _clamp(g("brow_right_mid_y"), -3.0, 3.5),
        _clamp(g("brow_right_outer_y"), -3.0, 3.5),
    )
    left_brow_dy = np.array(
        [-bl_out, -(0.45 * bl_out + 0.55 * bl_mid), -bl_mid, -(0.55 * bl_mid + 0.45 * bl_in), -bl_in],
        dtype=np.float64,
    ) * 0.055
    left_brow_dy[3] += furrow_drop * 0.45
    left_brow_dy[4] += furrow_drop
    parts["left_brow"][:, 1] += left_brow_dy
    parts["left_brow"][3, 0] += furrow_pinch * 0.45
    parts["left_brow"][4, 0] += furrow_pinch

    right_brow_dy = np.array(
        [-br_in, -(0.45 * br_in + 0.55 * br_mid), -br_mid, -(0.55 * br_mid + 0.45 * br_out), -br_out],
        dtype=np.float64,
    ) * 0.055
    right_brow_dy[0] += furrow_drop
    right_brow_dy[1] += furrow_drop * 0.45
    parts["right_brow"][:, 1] += right_brow_dy
    parts["right_brow"][0, 0] -= furrow_pinch
    parts["right_brow"][1, 0] -= furrow_pinch * 0.45

    # Ojos
    eye_l_ear = _clamp(g("eye_left_ear"), -3.5, 3.0)
    eye_r_ear = _clamp(g("eye_right_ear"), -3.5, 3.0)
    blink_l = _clamp(g("eye_blink_left"), -1.5, 3.0)
    blink_r = _clamp(g("eye_blink_right"), -1.5, 3.0)
    cheek_lift = _clamp(g("cheek_lift_avg"), -2.5, 3.5)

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
        meet_y = cy + 0.018 * (1.0 - min(openness, 1.0)) - max(0.0, cheek_sq) * 0.012
        u = upper.copy()
        l = lower.copy()
        u[1:-1, 1] = meet_y + (upper[1:-1, 1] - cy) * openness
        l[1:-1, 1] = meet_y + (lower[1:-1, 1] - cy) * max(openness * 0.92, 0.03)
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

    # Boca y mandíbula
    mouth_open = _clamp(g("mouth_open"), -1.5, 4.0)
    jaw_drop = _clamp(g("jaw_drop"), -1.5, 4.0)
    mouth_width = _clamp(g("mouth_width"), -3.0, 3.5)
    corner_l_y = _clamp(g("mouth_corner_left_y"), -3.5, 3.5)
    corner_r_y = _clamp(g("mouth_corner_right_y"), -3.5, 3.5)
    mouth_shift_x = _clamp(g("mouth_shift_x"), -3.5, 3.5)
    upper_lip_raise = _clamp(g("upper_lip_raise"), -2.5, 3.5)
    corner_lift_avg = _clamp(g("mouth_corner_lift"), -3.0, 3.0)
    if abs(corner_l_y) < 0.05 and abs(corner_r_y) < 0.05 and abs(corner_lift_avg) > 0.1:
        corner_l_y = corner_lift_avg
        corner_r_y = corner_lift_avg

    open_drive = max(0.0, mouth_open * 0.85 + max(0.0, jaw_drop) * 0.35)
    jaw_drive = max(0.0, jaw_drop * 0.75 + max(0.0, mouth_open) * 0.45)
    width_scale = _clamp(1.0 + mouth_width * 0.13 - open_drive * 0.03, 0.58, 1.48)
    shift_x_val = mouth_shift_x * 0.068
    upper_raise_y = -upper_lip_raise * 0.034
    upper_open_dy = -open_drive * 0.022
    lower_open_dy = open_drive * 0.088
    c_l_dy, c_r_dy = -corner_l_y * 0.048, -corner_r_y * 0.048
    c_l_dx, c_r_dx = -max(0.0, corner_l_y) * 0.018, max(0.0, corner_r_y) * 0.018

    def _deform_lip(pts: np.ndarray, is_upper: bool, is_inner: bool) -> np.ndarray:
        out = pts.copy()
        u = np.linspace(-1.0, 1.0, len(out))
        center_w = np.cos(0.5 * math.pi * u) ** 1.35
        left_w = np.clip(-u, 0.0, 1.0) ** 1.4
        right_w = np.clip(u, 0.0, 1.0) ** 1.4
        out[:, 0] = out[:, 0] * width_scale + shift_x_val + left_w * c_l_dx + right_w * c_r_dx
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

    mid_inner_y = 0.5 * (parts["inner_lip_upper"][:, 1] + parts["inner_lip_lower"][:, 1])
    crossed = parts["inner_lip_upper"][:, 1] > parts["inner_lip_lower"][:, 1]
    parts["inner_lip_upper"][crossed, 1] = mid_inner_y[crossed]
    parts["inner_lip_lower"][crossed, 1] = mid_inner_y[crossed]

    contour = parts["contour"]
    chin_mask = np.clip((contour[:, 1] - 0.15) / 0.80, 0.0, 1.0) ** 1.5
    contour[:, 1] += chin_mask * jaw_drive * 0.095
    contour[:, 0] += chin_mask * shift_x_val * 0.25

    cheek_dy = -cheek_lift * 0.042
    parts["left_cheek"][:, 1] += cheek_dy
    parts["right_cheek"][:, 1] += cheek_dy
    parts["nose_base"][:, 1] += upper_raise_y * 0.28 + cheek_dy * 0.20

    depth_map = {
        "contour": 0.18, "left_cheek": 0.58, "right_cheek": 0.58,
        "left_brow": 0.72, "right_brow": 0.72,
        "left_eye_upper": 0.78, "left_eye_lower": 0.78,
        "right_eye_upper": 0.78, "right_eye_lower": 0.78,
        "outer_lip_upper": 0.92, "outer_lip_lower": 0.92,
        "inner_lip_upper": 0.92, "inner_lip_lower": 0.92,
        "nose_bridge": 1.05, "nose_base": 1.15,
    }
    for key, depth in depth_map.items():
        parts[key] = _apply_head_perspective(parts[key], head_yaw, head_pitch, depth, roll_rad)
    left_iris_c = _apply_head_perspective(left_iris_c.reshape(1, 2), head_yaw, head_pitch, 0.76, roll_rad)[0]
    right_iris_c = _apply_head_perspective(right_iris_c.reshape(1, 2), head_yaw, head_pitch, 0.76, roll_rad)[0]

    # Flecha verde neón (#30D158) para movimiento de cabeza
    full_yaw = float(raw_deltas.get("head_yaw", 0.0))
    full_pitch = float(raw_deltas.get("head_pitch", 0.0))
    full_roll = float(raw_deltas.get("head_roll", 0.0))
    lin_mag = math.hypot(full_yaw, full_pitch)
    roll_mag = abs(full_roll)
    head_arrow = HeadArrowCue()
    if lin_mag >= 0.55 and lin_mag >= 0.75 * roll_mag:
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
        head_arrow.text = "Cabeza " + " / ".join(dirs) if dirs else "Cabeza"
    elif roll_mag >= 0.55:
        head_arrow.active = t > 0.12
        head_arrow.roll = head_roll
        head_arrow.magnitude = abs(head_roll)
        head_arrow.is_roll_only = True
        head_arrow.text = "Inclinar der." if full_roll > 0 else "Inclinar izq."

    emphasis = {
        "head": _clamp(max(lin_mag, roll_mag) / 1.4, 0.0, 1.0) * t,
        "left_brow": _clamp(max(abs(bl_in), abs(bl_mid), abs(bl_out), abs(brow_furrow) * 0.8) / 1.2, 0.0, 1.0),
        "right_brow": _clamp(max(abs(br_in), abs(br_mid), abs(br_out), abs(brow_furrow) * 0.8) / 1.2, 0.0, 1.0),
        "left_eye": _clamp(max(abs(eye_l_ear), abs(blink_l)) / 1.1, 0.0, 1.0),
        "right_eye": _clamp(max(abs(eye_r_ear), abs(blink_r)) / 1.1, 0.0, 1.0),
        "mouth": _clamp(
            max(
                abs(mouth_open), abs(jaw_drop), abs(mouth_width),
                abs(corner_l_y), abs(corner_r_y), abs(mouth_shift_x), abs(upper_lip_raise),
            ) / 1.1,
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
    )


class AvatarWireframeWidget(QWidget):
    """Avatar facial wireframe 2D en QPainter para guiar gestos calibrados en bucle."""

    CYCLE_MS = 1600
    FRAME_MS = 33  # ~30 FPS

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        compact: bool = False,
    ) -> None:
        super().__init__(parent)
        self._compact = bool(compact)
        if self._compact:
            self.setMinimumSize(180, 185)
        else:
            self.setMinimumSize(240, 240)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self._mode: str = "neutral"  # "neutral" | "gesture" | "idle_pulse"
        self._neutral_vec: Optional[np.ndarray] = None
        self._target_vec: Optional[np.ndarray] = None
        self._feature_names: tuple[str, ...] = DEFAULT_FEATURE_NAMES
        self._button_name: str = ""
        self._label: str = "Pose neutral"
        self._elapsed_ms: float = 0.0
        self._cycle_progress: float = 0.0
        self._blend_factor: float = 0.0
        self._pose: AvatarPose = synthesize_pose_from_features(None, None, DEFAULT_FEATURE_NAMES, 0.0)

        self._timer = QTimer(self)
        self._timer.setInterval(self.FRAME_MS)
        self._timer.timeout.connect(self._on_anim_tick)

    def set_gesture(self, gesture_label: str, button_name: str = "") -> None:
        """Interpreta una etiqueta en español y anima suavemente en bucle (`Neutro → Gesto → Neutro`).

        Si la etiqueta es personalizada/desconocida, activa un fallback seguro de pose neutra animada.
        """
        vec, matched = gesture_label_to_feature_deltas(gesture_label, button_name)
        self._button_name = str(button_name or "").strip()
        self._label = str(gesture_label or "").strip() or "Pose neutral"
        self._feature_names = DEFAULT_FEATURE_NAMES
        self._elapsed_ms = 0.0
        self._cycle_progress = 0.0
        self._blend_factor = 0.0

        if matched:
            self._mode = "gesture"
            self._neutral_vec = None
            self._target_vec = vec
            self._pose = synthesize_pose_from_features(None, vec, DEFAULT_FEATURE_NAMES, blend=0.0)
        else:
            # Fallback seguro: pose neutra animada suave (respiración / parpadeo sutil)
            self._mode = "idle_pulse"
            self._neutral_vec = None
            self._target_vec = None
            self._pose = synthesize_pose_from_features(None, None, DEFAULT_FEATURE_NAMES, blend=0.0)

        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def play_feature_gesture_loop(
        self,
        neutral_vec: Optional[Sequence[float] | np.ndarray],
        target_vec: Optional[Sequence[float] | np.ndarray],
        feature_names: Sequence[str] = DEFAULT_FEATURE_NAMES,
        button_name: str = "",
        label: str = "",
    ) -> None:
        """Anima en bucle los deltas reales guardados de 27 features."""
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
        self._elapsed_ms = 0.0
        self._cycle_progress = 0.0
        self._blend_factor = 0.0
        self._pose = synthesize_pose_from_features(
            self._neutral_vec, self._target_vec, self._feature_names, blend=0.0
        )
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def set_profile_button_gesture(
        self,
        profile: Any,
        button_name: str,
        fallback_label: str = "",
    ) -> None:
        """Usa las muestras reales de `profile` si existen, o cae a `set_gesture(label, button_name)`."""
        bname = str(button_name or "").strip()
        label = str(fallback_label or "").strip()
        if profile is not None and hasattr(profile, "buttons") and isinstance(profile.buttons, dict):
            entry = profile.buttons.get(bname)
            if isinstance(entry, dict):
                if not label:
                    label = str(entry.get("label", "")).strip()
                samples = entry.get("samples")
                if isinstance(samples, list) and samples:
                    try:
                        arr = np.asarray(samples, dtype=np.float64)
                        if arr.ndim == 2 and arr.shape[1] == len(DEFAULT_FEATURE_NAMES) and np.all(np.isfinite(arr)):
                            target_vec = np.median(arr, axis=0)
                            neutral_raw = getattr(getattr(profile, "neutral", None), "raw_vector", None)
                            deltas = detect_normalized_deltas(neutral_raw, target_vec, DEFAULT_FEATURE_NAMES)
                            if max((abs(v) for v in deltas.values()), default=0.0) >= 0.35:
                                self.play_feature_gesture_loop(
                                    neutral_vec=neutral_raw,
                                    target_vec=target_vec,
                                    feature_names=DEFAULT_FEATURE_NAMES,
                                    button_name=bname,
                                    label=label or bname,
                                )
                                return
                    except Exception:
                        pass
        self.set_gesture(label or bname, button_name=bname)

    def set_neutral(self, status_text: str = "Pose neutral") -> None:
        """Muestra la pose neutra en reposo con animación sutil de vida."""
        self._mode = "idle_pulse"
        self._neutral_vec = None
        self._target_vec = None
        self._button_name = ""
        self._label = status_text
        self._elapsed_ms = 0.0
        self._cycle_progress = 0.0
        self._blend_factor = 0.0
        self._pose = synthesize_pose_from_features(None, None, DEFAULT_FEATURE_NAMES, blend=0.0)
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def stop_animation(self) -> None:
        if self._timer.isActive():
            self._timer.stop()

    def resume_animation(self) -> None:
        if self._mode in ("gesture", "idle_pulse") and not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:
        self.stop_animation()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        self.resume_animation()
        super().showEvent(event)

    def _on_anim_tick(self) -> None:
        self._elapsed_ms = (self._elapsed_ms + self.FRAME_MS) % self.CYCLE_MS
        phase = self._elapsed_ms / float(self.CYCLE_MS)
        self._cycle_progress = phase

        if self._mode == "gesture":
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
                self._neutral_vec, self._target_vec, self._feature_names, blend=blend
            )
        elif self._mode == "idle_pulse":
            # Respiración neutra suave y parpadeo natural breve al final del ciclo
            pulse = 0.5 - 0.5 * math.cos(2.0 * math.pi * phase)
            idle_vec = np.zeros(len(DEFAULT_FEATURE_NAMES), dtype=np.float64)
            idle_vec[DEFAULT_FEATURE_NAMES.index("brow_left_mid_y")] = 0.18 * pulse
            idle_vec[DEFAULT_FEATURE_NAMES.index("brow_right_mid_y")] = 0.18 * pulse
            if 0.84 <= phase <= 0.94:
                blink = math.sin(math.pi * (phase - 0.84) / 0.10)
                idle_vec[DEFAULT_FEATURE_NAMES.index("eye_blink_left")] = 0.85 * blink
                idle_vec[DEFAULT_FEATURE_NAMES.index("eye_blink_right")] = 0.85 * blink
            self._blend_factor = pulse
            self._pose = synthesize_pose_from_features(None, idle_vec, DEFAULT_FEATURE_NAMES, blend=1.0)
        self.update()

    # ------------------------------------------------------------------
    # Renderizado QPainter
    # ------------------------------------------------------------------

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        is_light = get_active_theme() == "light"
        w = float(self.width())
        h = float(self.height())
        outer_rect = QRectF(0.5, 0.5, max(1.0, w - 1.0), max(1.0, h - 1.0))

        bg_hex = COLORS.get("bg_app", "#F4F6FA" if is_light else "#0F1117")
        painter.setBrush(QColor(bg_hex))
        painter.setPen(QPen(QColor(COLORS["border"]), 1.25))
        painter.drawRoundedRect(outer_rect, 12.0, 12.0)

        header_h = 34.0 if self._compact else 48.0
        footer_h = 26.0 if self._compact else 38.0
        face_rect = QRectF(
            12.0, header_h, max(60.0, w - 24.0), max(80.0, h - header_h - footer_h)
        )
        cx = face_rect.center().x()
        cy = face_rect.center().y() + 2.0
        scale = min(face_rect.width() / 2.30, face_rect.height() / 2.35)

        glow = QRadialGradient(QPointF(cx, cy), max(40.0, scale * 1.4))
        if is_light:
            glow.setColorAt(0.0, QColor(0, 102, 204, 24))
            glow.setColorAt(1.0, QColor(244, 246, 250, 0))
        else:
            glow.setColorAt(0.0, QColor(10, 132, 255, 22))
            glow.setColorAt(1.0, QColor(15, 17, 23, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(glow))
        painter.drawEllipse(QPointF(cx, cy), scale * 1.30, scale * 1.30)

        self._draw_face_wireframe(painter, self._pose, cx, cy, scale)

        if self._mode == "gesture" and self._pose.head_arrow.active:
            self._draw_head_arrow(painter, self._pose.head_arrow, cx, cy, scale)

        self._draw_header(painter, w)
        self._draw_footer(painter, w, h)
        painter.end()

    @staticmethod
    def _to_qpoints(pts: np.ndarray, cx: float, cy: float, scale: float) -> list[QPointF]:
        return [QPointF(cx + float(p[0]) * scale, cy + float(p[1]) * scale) for p in pts]

    @staticmethod
    def _build_smooth_path(qpts: list[QPointF], closed: bool = False) -> QPainterPath:
        path = QPainterPath()
        n = len(qpts)
        if n == 0:
            return path
        if n <= 2:
            path.moveTo(qpts[0])
            if n == 2:
                path.lineTo(qpts[1])
            return path
        if closed:
            start = QPointF(0.5 * (qpts[-1].x() + qpts[0].x()), 0.5 * (qpts[-1].y() + qpts[0].y()))
            path.moveTo(start)
            for i in range(n):
                curr = qpts[i]
                nxt = qpts[(i + 1) % n]
                path.quadTo(curr, QPointF(0.5 * (curr.x() + nxt.x()), 0.5 * (curr.y() + nxt.y())))
            path.closeSubpath()
        else:
            path.moveTo(qpts[0])
            for i in range(1, n - 1):
                path.quadTo(
                    qpts[i],
                    QPointF(0.5 * (qpts[i].x() + qpts[i + 1].x()), 0.5 * (qpts[i].y() + qpts[i + 1].y())),
                )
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
        is_light = get_active_theme() == "light"
        if is_light:
            base_line = QColor(51, 65, 85, 225)
            soft_line = QColor(100, 116, 139, 165)
            contour_base = QColor(30, 58, 102, 225)
            contour_fill = QColor(255, 255, 255, 220)
            brow_base = QColor(17, 24, 39, 235)
            accent_blue = QColor("#0066CC")
            accent_green = QColor("#16A34A")
        else:
            base_line = QColor(148, 178, 214, 215)
            soft_line = QColor(96, 122, 158, 145)
            contour_base = QColor(110, 146, 192, 215)
            contour_fill = QColor(23, 26, 34, 155)
            brow_base = QColor(186, 210, 238, 235)
            accent_blue = QColor("#0A84FF")
            accent_green = QColor("#30D158")

        emp = pose.emphasis
        head_emp = emp.get("head", 0.0)

        contour_col = self._blend_color(contour_base, accent_blue, head_emp * 0.75)
        painter.setBrush(contour_fill)
        painter.setPen(QPen(contour_col, 2.0, Qt.SolidLine, Qt.RoundCap))
        painter.drawPath(self._build_smooth_path(self._to_qpoints(pose.contour, cx, cy, scale), closed=True))

        painter.setBrush(Qt.NoBrush)
        cheek_col = self._blend_color(soft_line, accent_blue, emp.get("cheeks", 0.0))
        painter.setPen(QPen(cheek_col, 1.15, Qt.SolidLine, Qt.RoundCap))
        for arr in (pose.left_cheek, pose.right_cheek):
            painter.drawPath(self._build_smooth_path(self._to_qpoints(arr, cx, cy, scale)))

        nose_col = self._blend_color(base_line, accent_green, head_emp * 0.65)
        painter.setPen(QPen(nose_col, 1.6, Qt.SolidLine, Qt.RoundCap))
        painter.drawPath(self._build_smooth_path(self._to_qpoints(pose.nose_bridge, cx, cy, scale)))
        painter.drawPath(self._build_smooth_path(self._to_qpoints(pose.nose_base, cx, cy, scale)))

        for skey, arr in (("left_brow", pose.left_brow), ("right_brow", pose.right_brow)):
            be = emp.get(skey, 0.0)
            bcol = self._blend_color(brow_base, accent_blue, be)
            painter.setPen(QPen(bcol, 2.5 + be * 0.8, Qt.SolidLine, Qt.RoundCap))
            painter.drawPath(self._build_smooth_path(self._to_qpoints(arr, cx, cy, scale)))

        self._draw_eye(
            painter, pose.left_eye_upper, pose.left_eye_lower,
            pose.left_iris_center, pose.left_iris_radius, pose.left_eye_openness,
            emp.get("left_eye", 0.0), cx, cy, scale,
        )
        self._draw_eye(
            painter, pose.right_eye_upper, pose.right_eye_lower,
            pose.right_iris_center, pose.right_iris_radius, pose.right_eye_openness,
            emp.get("right_eye", 0.0), cx, cy, scale,
        )
        self._draw_lips(painter, pose, emp.get("mouth", 0.0), cx, cy, scale)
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
    ) -> None:
        is_light = get_active_theme() == "light"
        u_qpts = self._to_qpoints(upper, cx, cy, scale)
        l_qpts = self._to_qpoints(lower, cx, cy, scale)
        if is_light:
            accent_eye = QColor("#16A34A") if emphasis > 0.35 else QColor("#0066CC")
            eye_base = QColor(17, 24, 39, 230)
            sclera_fill = QColor(255, 255, 255, 235)
            iris_col = QColor("#0066CC")
            iris_fill = QColor(0, 102, 204, 65)
            pupil_fill = QColor(17, 24, 39, 240)
        else:
            accent_eye = QColor("#30D158") if emphasis > 0.35 else QColor("#0A84FF")
            eye_base = QColor(180, 212, 245, 235)
            sclera_fill = QColor(11, 16, 26, 210)
            iris_col = QColor("#0A84FF")
            iris_fill = QColor(10, 132, 255, 70)
            pupil_fill = QColor(10, 14, 22, 235)

        eye_col = self._blend_color(eye_base, accent_eye, emphasis)

        aperture = self._build_smooth_path(u_qpts, closed=False)
        lower_rev = list(reversed(l_qpts))
        if len(lower_rev) >= 3:
            for i in range(1, len(lower_rev) - 1):
                aperture.quadTo(
                    lower_rev[i],
                    QPointF(0.5 * (lower_rev[i].x() + lower_rev[i + 1].x()), 0.5 * (lower_rev[i].y() + lower_rev[i + 1].y())),
                )
            aperture.lineTo(lower_rev[-1])
        aperture.closeSubpath()

        if openness > 0.16:
            painter.save()
            painter.setPen(Qt.NoPen)
            painter.setBrush(sclera_fill)
            painter.drawPath(aperture)
            painter.setClipPath(aperture)
            ic = QPointF(cx + float(iris_center[0]) * scale, cy + float(iris_center[1]) * scale)
            ir = max(2.6, iris_radius * scale)
            painter.setPen(QPen(iris_col, 1.4))
            painter.setBrush(iris_fill)
            painter.drawEllipse(ic, ir, ir)
            painter.setPen(Qt.NoPen)
            painter.setBrush(pupil_fill)
            painter.drawEllipse(ic, ir * 0.45, ir * 0.45)
            painter.restore()

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(eye_col, 2.0 + emphasis * 0.5, Qt.SolidLine, Qt.RoundCap))
        painter.drawPath(self._build_smooth_path(u_qpts))
        painter.setPen(QPen(eye_col, 1.5 + emphasis * 0.4, Qt.SolidLine, Qt.RoundCap))
        painter.drawPath(self._build_smooth_path(l_qpts))

    def _draw_lips(
        self, painter: QPainter, pose: AvatarPose, emphasis: float, cx: float, cy: float, scale: float
    ) -> None:
        is_light = get_active_theme() == "light"
        ou = self._to_qpoints(pose.outer_lip_upper, cx, cy, scale)
        ol = self._to_qpoints(pose.outer_lip_lower, cx, cy, scale)
        iu = self._to_qpoints(pose.inner_lip_upper, cx, cy, scale)
        il = self._to_qpoints(pose.inner_lip_lower, cx, cy, scale)
        if is_light:
            accent_lip = QColor("#0066CC")
            lip_col = self._blend_color(QColor(30, 58, 102, 230), accent_lip, emphasis)
            inner_col = self._blend_color(QColor(71, 85, 105, 200), accent_lip, emphasis)
            cavity_fill = QColor(30, 41, 59, 190)
        else:
            accent_lip = QColor("#0A84FF")
            lip_col = self._blend_color(QColor(172, 200, 232, 225), accent_lip, emphasis)
            inner_col = self._blend_color(QColor(112, 140, 178, 190), accent_lip, emphasis)
            cavity_fill = QColor(8, 10, 16, 225)

        gap = abs(
            float(pose.inner_lip_lower[len(pose.inner_lip_lower) // 2, 1])
            - float(pose.inner_lip_upper[len(pose.inner_lip_upper) // 2, 1])
        )
        if gap > 0.025:
            painter.setPen(Qt.NoPen)
            painter.setBrush(cavity_fill)
            painter.drawPolygon(QPolygonF(iu + list(reversed(il))))

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(lip_col, 1.9 + emphasis * 0.5, Qt.SolidLine, Qt.RoundCap))
        painter.drawPath(self._build_smooth_path(ou))
        painter.drawPath(self._build_smooth_path(ol))
        painter.setPen(QPen(inner_col, 1.25 + emphasis * 0.3, Qt.SolidLine, Qt.RoundCap))
        painter.drawPath(self._build_smooth_path(iu))
        painter.drawPath(self._build_smooth_path(il))

    def _draw_head_arrow(
        self, painter: QPainter, arrow: HeadArrowCue, cx: float, cy: float, scale: float
    ) -> None:
        painter.save()
        is_light = get_active_theme() == "light"
        neon = QColor("#16A34A") if is_light else QColor("#30D158")
        glow_col = QColor(22, 163, 74, 55) if is_light else QColor(48, 209, 88, 65)
        glow_pen = QPen(glow_col, 7.5, Qt.SolidLine, Qt.RoundCap)
        main_pen = QPen(neon, 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

        if arrow.is_roll_only:
            arc_r = scale * 1.12
            arc_rect = QRectF(cx - arc_r, cy - arc_r, 2.0 * arc_r, 2.0 * arc_r)
            clockwise = arrow.roll > 0.0
            start_deg = 118.0 if clockwise else 62.0
            span_deg = -56.0 if clockwise else 56.0
            painter.setBrush(Qt.NoBrush)
            painter.setPen(glow_pen)
            painter.drawArc(arc_rect, int(start_deg * 16), int(span_deg * 16))
            painter.setPen(main_pen)
            painter.drawArc(arc_rect, int(start_deg * 16), int(span_deg * 16))
            end_rad = math.radians(start_deg + span_deg)
            tip = QPointF(cx + arc_r * math.cos(end_rad), cy - arc_r * math.sin(end_rad))
            tang = end_rad - (math.pi / 2.0 if clockwise else -math.pi / 2.0)
            self._draw_arrowhead(painter, tip, math.atan2(-math.sin(tang), math.cos(tang)), neon, 10.0)
        else:
            mag = max(math.hypot(arrow.dx, arrow.dy), 1e-4)
            ux, uy = arrow.dx / mag, arrow.dy / mag
            r_start = scale * 0.88
            r_len = scale * _clamp(0.24 + mag * 0.12, 0.24, 0.42)
            p0 = QPointF(cx + ux * r_start, cy + uy * r_start)
            p1 = QPointF(cx + ux * (r_start + r_len), cy + uy * (r_start + r_len))
            painter.setPen(glow_pen)
            painter.drawLine(p0, p1)
            painter.setPen(main_pen)
            painter.drawLine(p0, p1)
            self._draw_arrowhead(painter, p1, math.atan2(uy, ux), neon, 10.5)
        painter.restore()

    @staticmethod
    def _draw_arrowhead(
        painter: QPainter, tip: QPointF, angle_rad: float, color: QColor, size: float
    ) -> None:
        wing = 0.50
        p_l = QPointF(tip.x() - size * math.cos(angle_rad - wing), tip.y() - size * math.sin(angle_rad - wing))
        p_r = QPointF(tip.x() - size * math.cos(angle_rad + wing), tip.y() - size * math.sin(angle_rad + wing))
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(QPolygonF([tip, p_l, p_r]))

    def _draw_header(self, painter: QPainter, w: float) -> None:
        painter.save()
        is_light = get_active_theme() == "light"
        badge_text = self._button_name.upper() if self._button_name else "NEUTRO"
        badge_font = QFont("Segoe UI", 8 if self._compact else 9, QFont.Bold)
        painter.setFont(badge_font)
        fm = painter.fontMetrics()
        pill_w = min(max(62.0, float(fm.horizontalAdvance(badge_text)) + 16.0), w * 0.45)
        pill_h = 20.0 if self._compact else 24.0
        pill_rect = QRectF(10.0, 8.0, pill_w, pill_h)
        fg = QColor(COLORS["accent"]) if self._mode == "gesture" else QColor(COLORS["text_muted"])
        if self._mode == "gesture":
            bg = QColor(0, 102, 204, 28) if is_light else QColor(10, 132, 255, 36)
        else:
            bg = QColor(COLORS["bg_elevated"])
        painter.setPen(QPen(fg, 1.0))
        painter.setBrush(bg)
        painter.drawRoundedRect(pill_rect, pill_h * 0.5, pill_h * 0.5)
        painter.setPen(fg)
        painter.drawText(pill_rect, Qt.AlignCenter, badge_text)

        lbl_font = QFont("Segoe UI", 9 if self._compact else 10, QFont.DemiBold)
        painter.setFont(lbl_font)
        painter.setPen(QColor(COLORS["text_primary"]))
        lbl_rect = QRectF(pill_rect.right() + 8.0, 8.0, max(20.0, w - pill_rect.right() - 18.0), pill_h)
        elided = painter.fontMetrics().elidedText(self._label, Qt.ElideRight, int(lbl_rect.width()))
        painter.drawText(lbl_rect, Qt.AlignLeft | Qt.AlignVCenter, elided)
        painter.restore()

    def _draw_footer(self, painter: QPainter, w: float, h: float) -> None:
        painter.save()
        bar_x = 12.0
        bar_w = max(40.0, w - 24.0)
        bar_h = 4.0 if self._compact else 5.0
        bar_y = h - (10.0 if self._compact else 14.0)

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(COLORS["bg_elevated"]))
        painter.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 2.5, 2.5)

        if self._mode == "gesture":
            fill_w = max(5.0, bar_w * self._cycle_progress)
            grad = QLinearGradient(bar_x, bar_y, bar_x + fill_w, bar_y)
            grad.setColorAt(0.0, QColor(COLORS["accent"]))
            grad.setColorAt(1.0, QColor(COLORS["success"]))
            painter.setBrush(QBrush(grad))
            painter.drawRoundedRect(QRectF(bar_x, bar_y, fill_w, bar_h), 2.5, 2.5)
        painter.restore()
