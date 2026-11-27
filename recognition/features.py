"""Extracción de características geométricas faciales normalizadas (R6.3–R6.5).

Principios inviolables:
- R6.3 [C]: Nunca depender de distancias absolutas en píxeles ni de la posición
  o distancia del rostro dentro del encuadre.
- R6.4 [C]: Características normalizadas, relaciones geométricas y cambios
  respecto a una pose neutral de referencia, gestionando desplazamiento y rotación.
- R6.5 [C]: La normalización geométrica aporta invariancia a posición, escala y
  rotación en el plano; el clasificador opera sobre estas proporciones.

Mejoras de desacoplamiento y precisión:
- `head_pitch` calculado exclusivamente desde el tercio superior rígido (cantos
  internos/externos de ojos 33, 133, 362, 263 y puente nasal superior 168),
  inmune a apertura mandibular o movimiento de cejas.
- Compensación proporcional a `head_pitch` en la elevación de cejas para evitar
  que mirar hacia arriba dispare falsamente el gesto de levantar cejas.
- Compensación 3D de `head_yaw` en `mouth_shift_x`, `mouth_smile_asym`,
  `mouth_corner_left_y`, `mouth_corner_right_y` y `cheek_lift_avg`, combinada
  con los blendshapes `mouthSmileLeft/Right` y `cheekSquintLeft/Right` para que
  girar la cabeza a izquierda/derecha no dispare falsamente gestos de boca o mejilla.
- Distancias 3D invariantes a cabeceo en boca (`mouth_open`, `mouth_width`,
  `mouth_aspect_ratio`, `jaw_drop`) para permitir mirar abajo + abrir boca a la vez.
- Eye Aspect Ratio (EAR) con los 6 puntos completos de cada ojo (33, 160, 158,
  133, 153, 144 y 362, 385, 387, 263, 373, 380) fusionado con blendshapes
  `eyeBlinkLeft` / `eyeBlinkRight` y desacoplado de movimientos de boca/mejillas.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping, Optional

import numpy as np

# Índices canónicos de MediaPipe Face Landmarker (468/478 puntos)
# Cantos de ojos (tercio superior rígido)
LM_LEFT_EYE_OUTER = 33
LM_LEFT_EYE_INNER = 133
LM_RIGHT_EYE_INNER = 362
LM_RIGHT_EYE_OUTER = 263

# Contorno completo de 6 puntos por ojo para EAR robusto:
# Izquierdo: (33, 160, 158, 133, 153, 144)
# Derecho:   (362, 385, 387, 263, 373, 380)
LM_LEFT_EYE_6PT: tuple[int, int, int, int, int, int] = (33, 160, 158, 133, 153, 144)
LM_RIGHT_EYE_6PT: tuple[int, int, int, int, int, int] = (362, 385, 387, 263, 373, 380)

LM_LEFT_EYE_TOP = 159
LM_LEFT_EYE_BOTTOM = 145
LM_LEFT_EYE_TOP_IN = 158
LM_LEFT_EYE_BOTTOM_IN = 153
LM_LEFT_EYE_TOP_OUT = 160
LM_LEFT_EYE_BOTTOM_OUT = 144

LM_RIGHT_EYE_TOP = 386
LM_RIGHT_EYE_BOTTOM = 374
LM_RIGHT_EYE_TOP_IN = 385
LM_RIGHT_EYE_BOTTOM_IN = 380
LM_RIGHT_EYE_TOP_OUT = 387
LM_RIGHT_EYE_BOTTOM_OUT = 373

LM_LEFT_BROW_INNER = 107
LM_LEFT_BROW_MID = 105
LM_LEFT_BROW_OUTER = 70

LM_RIGHT_BROW_INNER = 336
LM_RIGHT_BROW_MID = 334
LM_RIGHT_BROW_OUTER = 300

LM_NOSE_BRIDGE = 168
LM_NOSE_TIP = 1
LM_NOSTRIL_LEFT = 98
LM_NOSTRIL_RIGHT = 327

LM_FOREHEAD = 10
LM_CHIN = 152
LM_CHEEK_LEFT_OUTER = 234
LM_CHEEK_RIGHT_OUTER = 454
LM_CHEEK_LEFT_INNER = 205
LM_CHEEK_RIGHT_INNER = 425

LM_MOUTH_LEFT = 61
LM_MOUTH_RIGHT = 291
LM_LIP_UPPER_INNER = 13
LM_LIP_LOWER_INNER = 14
LM_LIP_UPPER_OUTER = 0
LM_LIP_LOWER_OUTER = 17

MIN_LANDMARKS_REQUIRED = 468


@dataclass(frozen=True)
class FeatureSpec:
    """Metadatos de una característica geométrica normalizada."""

    name: str
    scale: float  # Escala fisiológica aproximada de un gesto claro


# 27 características geométricas adimensionales + orientación 3D de cabeza + fusión ocular.
# Todas son invariantes a traslación (x, y) y a escala (distancia a la cámara).
FEATURE_SPECS: tuple[FeatureSpec, ...] = (
    # Orientación de cabeza (radianes / proporciones normalizadas)
    FeatureSpec("head_yaw", 0.22),
    FeatureSpec("head_pitch", 0.18),
    FeatureSpec("head_roll", 0.18),
    # Boca y mandíbula (distancias 3D normalizadas por distancia interocular 3D)
    FeatureSpec("mouth_open", 0.12),
    FeatureSpec("mouth_width", 0.08),
    FeatureSpec("mouth_aspect_ratio", 0.25),
    # Elevación de comisuras respecto al labio superior (compensada por yaw + pitch y blendshapes)
    FeatureSpec("mouth_corner_lift", 0.04),
    FeatureSpec("mouth_corner_left_y", 0.045),
    FeatureSpec("mouth_corner_right_y", 0.045),
    FeatureSpec("mouth_smile_asym", 0.045),
    FeatureSpec("mouth_shift_x", 0.06),
    FeatureSpec("upper_lip_raise", 0.05),
    FeatureSpec("jaw_drop", 0.10),
    # Cejas (alturas compensadas por head_pitch normalizadas por IOD)
    FeatureSpec("brow_left_inner_y", 0.045),
    FeatureSpec("brow_left_mid_y", 0.045),
    FeatureSpec("brow_left_outer_y", 0.045),
    FeatureSpec("brow_right_inner_y", 0.045),
    FeatureSpec("brow_right_mid_y", 0.045),
    FeatureSpec("brow_right_outer_y", 0.045),
    FeatureSpec("brow_furrow", 0.05),
    FeatureSpec("brow_asym", 0.045),
    # Ojos: EAR de 6 puntos + fusión con blendshapes eyeBlinkLeft / eyeBlinkRight
    FeatureSpec("eye_left_ear", 0.08),
    FeatureSpec("eye_right_ear", 0.08),
    FeatureSpec("eye_ear_asym", 0.08),
    # Mejillas / nariz (compensadas por yaw + pitch y fusionadas con cheekSquint)
    FeatureSpec("cheek_lift_avg", 0.05),
    # Fusión EAR + blendshapes oculares MediaPipe (inmune a luz fuerte)
    FeatureSpec("eye_blink_left", 0.35),
    FeatureSpec("eye_blink_right", 0.35),
)

FEATURE_NAMES: tuple[str, ...] = tuple(spec.name for spec in FEATURE_SPECS)
FEATURE_SCALES: np.ndarray = np.array(
    [spec.scale for spec in FEATURE_SPECS], dtype=np.float64
)
FEATURE_DIM: int = len(FEATURE_SPECS)

# Grupos de índices para desacoplamiento limpio entre ejes direccionales, boca/mejillas y ojos
HEAD_POSE_FEATURE_INDICES: frozenset[int] = frozenset(
    FEATURE_NAMES.index(n) for n in ("head_yaw", "head_pitch", "head_roll")
)
EYE_FEATURE_INDICES: frozenset[int] = frozenset(
    FEATURE_NAMES.index(n)
    for n in (
        "eye_left_ear",
        "eye_right_ear",
        "eye_ear_asym",
        "eye_blink_left",
        "eye_blink_right",
    )
)
BROW_FEATURE_INDICES: frozenset[int] = frozenset(
    FEATURE_NAMES.index(n)
    for n in (
        "brow_left_inner_y",
        "brow_left_mid_y",
        "brow_left_outer_y",
        "brow_right_inner_y",
        "brow_right_mid_y",
        "brow_right_outer_y",
        "brow_furrow",
        "brow_asym",
    )
)
MOUTH_CHEEK_FEATURE_INDICES: frozenset[int] = frozenset(
    FEATURE_NAMES.index(n)
    for n in (
        "mouth_open",
        "mouth_width",
        "mouth_aspect_ratio",
        "mouth_corner_lift",
        "mouth_corner_left_y",
        "mouth_corner_right_y",
        "mouth_smile_asym",
        "mouth_shift_x",
        "upper_lip_raise",
        "jaw_drop",
        "cheek_lift_avg",
    )
)

_IDX_HEAD_YAW = FEATURE_NAMES.index("head_yaw")
_IDX_MOUTH_OPEN = FEATURE_NAMES.index("mouth_open")
_IDX_MOUTH_CORNER_LIFT = FEATURE_NAMES.index("mouth_corner_lift")
_IDX_MOUTH_CORNER_L = FEATURE_NAMES.index("mouth_corner_left_y")
_IDX_MOUTH_CORNER_R = FEATURE_NAMES.index("mouth_corner_right_y")
_IDX_MOUTH_SMILE_ASYM = FEATURE_NAMES.index("mouth_smile_asym")
_IDX_MOUTH_SHIFT_X = FEATURE_NAMES.index("mouth_shift_x")
_IDX_CHEEK_LIFT = FEATURE_NAMES.index("cheek_lift_avg")
_IDX_EYE_L_EAR = FEATURE_NAMES.index("eye_left_ear")
_IDX_EYE_R_EAR = FEATURE_NAMES.index("eye_right_ear")
_IDX_EYE_ASYM = FEATURE_NAMES.index("eye_ear_asym")
_IDX_EYE_BLINK_L = FEATURE_NAMES.index("eye_blink_left")
_IDX_EYE_BLINK_R = FEATURE_NAMES.index("eye_blink_right")


def _rotation_matrix_to_euler(rot: np.ndarray) -> tuple[float, float, float]:
    """Extrae (yaw, pitch, roll) en radianes de una matriz de rotación 3x3."""
    sy = math.sqrt(float(rot[0, 0] * rot[0, 0] + rot[1, 0] * rot[1, 0]))
    if sy > 1e-6:
        pitch = math.atan2(float(rot[2, 1]), float(rot[2, 2]))
        yaw = math.atan2(float(-rot[2, 0]), sy)
        roll = math.atan2(float(rot[1, 0]), float(rot[0, 0]))
    else:
        pitch = math.atan2(float(-rot[1, 2]), float(rot[1, 1]))
        yaw = math.atan2(float(-rot[2, 0]), sy)
        roll = 0.0
    return yaw, pitch, roll


def compute_eye_aspect_ratio_6pt(
    pts: np.ndarray,
    indices: tuple[int, int, int, int, int, int],
) -> float:
    """Calcula el Eye Aspect Ratio (EAR) con los 6 puntos completos del contorno ocular.

    Fórmula canónica: EAR = (||p2 - p6|| + ||p3 - p5||) / (2 * ||p1 - p4||)
    usando distancias 3D para mantener invariancia ante inclinación/cabeceo de la cabeza.
    """
    p1, p2, p3, p4, p5, p6 = indices
    horiz = max(float(np.linalg.norm(pts[p1] - pts[p4])), 1e-4)
    v1 = float(np.linalg.norm(pts[p2] - pts[p6]))
    v2 = float(np.linalg.norm(pts[p3] - pts[p5]))
    return (v1 + v2) / (2.0 * horiz)


def _unpitch_vertical_height(
    rel_vec: np.ndarray,
    pitch: float,
    z_toward_camera: float,
) -> float:
    """Proyecta un desplazamiento relativo sobre el eje vertical rígido compensado por `head_pitch`.

    Deshace la rotación YZ inducida por `pitch` (`-dy * cos(pitch) + dz_cam * sin(pitch)`),
    evitando que inclinar la cabeza hacia arriba (`pitch < 0`) eleve falsamente las cejas.
    Positivo hacia arriba en el marco de la cabeza.
    """
    dy = float(rel_vec[1])
    dz_cam = float(rel_vec[2]) * z_toward_camera
    return -(dy * math.cos(pitch) - dz_cam * math.sin(pitch))


def _unyaw_points_3d(
    pts: np.ndarray,
    yaw: float,
    z_toward_camera: float,
) -> np.ndarray:
    """Deshace la rotación rígida `head_yaw` en el plano XZ alrededor del origen ocular.

    Si un punto rotó por +yaw (`x' = x cos + z_cam sin`, `z_cam' = -x sin + z_cam cos`),
    aplicar `-yaw` recupera las coordenadas frontales `(x, y, z_cam)` de forma exacta,
    eliminando el desplazamiento falso de boca (`mouth_shift_x`), comisuras y mejillas.
    """
    if abs(yaw) < 1e-6:
        return pts
    cos_y = math.cos(yaw)
    sin_y = math.sin(yaw)
    x = pts[:, 0]
    z_cam = pts[:, 2] * z_toward_camera
    out = pts.copy()
    out[:, 0] = x * cos_y - z_cam * sin_y
    out[:, 2] = (x * sin_y + z_cam * cos_y) * z_toward_camera
    return out


class GeometricFeatureExtractor:
    """Extrae vectores geométricos invariantes a posición, distancia, roll, pitch y yaw.

    No utiliza píxeles absolutos en ningún cálculo: trabaja sobre landmarks
    corregidos únicamente por relación de aspecto (aspect_ratio = W/H),
    centrados en el punto medio ocular, escalados por distancia interocular 3D
    y desrotados en roll, yaw y pitch del tercio superior rígido.
    """

    @property
    def feature_names(self) -> tuple[str, ...]:
        return FEATURE_NAMES

    @property
    def feature_dim(self) -> int:
        return FEATURE_DIM

    def extract_raw(
        self,
        landmarks: np.ndarray,
        frame_width: int = 640,
        frame_height: int = 480,
        transformation_matrix: Optional[np.ndarray] = None,
        blendshapes: Optional[Mapping[str, float]] = None,
    ) -> Optional[np.ndarray]:
        """Extrae el vector geométrico crudo (ya invariante a posición/escala).

        Devuelve None si los landmarks son inválidos o degenerados.
        """
        if landmarks is None or landmarks.ndim != 2 or landmarks.shape[0] < MIN_LANDMARKS_REQUIRED:
            return None
        if landmarks.shape[1] < 3:
            return None

        aspect = float(frame_width) / float(max(frame_height, 1))
        pts = np.empty((landmarks.shape[0], 3), dtype=np.float64)
        pts[:, 0] = landmarks[:, 0] * aspect
        pts[:, 1] = landmarks[:, 1]
        pts[:, 2] = landmarks[:, 2] * aspect

        left_eye_outer = pts[LM_LEFT_EYE_OUTER]
        right_eye_outer = pts[LM_RIGHT_EYE_OUTER]

        eye_vec = right_eye_outer - left_eye_outer
        iod_3d = float(np.linalg.norm(eye_vec))
        if not math.isfinite(iod_3d) or iod_3d < 1e-5:
            return None

        # 1. Centro de referencia en el punto medio ocular y normalización por IOD 3D
        origin = 0.5 * (left_eye_outer + right_eye_outer)
        norm = (pts - origin) / iod_3d

        # 2. Ángulo roll en el plano de imagen y desrotación XY del marco facial
        roll_geom = math.atan2(float(eye_vec[1]), float(eye_vec[0]))
        cos_r = math.cos(-roll_geom)
        sin_r = math.sin(-roll_geom)

        derot = norm.copy()
        derot[:, 0] = norm[:, 0] * cos_r - norm[:, 1] * sin_r
        derot[:, 1] = norm[:, 0] * sin_r + norm[:, 1] * cos_r

        # 3. Orientación rígida del tercio superior (cantos oculares 33,133,362,263 + puente nasal 168)
        eye_mid_raw = 0.25 * (
            derot[LM_LEFT_EYE_OUTER]
            + derot[LM_LEFT_EYE_INNER]
            + derot[LM_RIGHT_EYE_INNER]
            + derot[LM_RIGHT_EYE_OUTER]
        )
        bridge_raw = derot[LM_NOSE_BRIDGE]
        nose_tip_raw = derot[LM_NOSE_TIP]

        # Determinar la convención del eje Z (en MediaPipe real -Z apunta hacia la cámara)
        z_probe = float(nose_tip_raw[2] - eye_mid_raw[2])
        if abs(z_probe) <= 1e-6:
            z_probe = float(bridge_raw[2] - eye_mid_raw[2])
        z_toward_camera = 1.0 if z_probe >= 0.0 else -1.0

        # Yaw rígido 3D a partir del eje interocular (33 -> 263), inmune a boca/mejillas
        eye_axis = derot[LM_RIGHT_EYE_OUTER] - derot[LM_LEFT_EYE_OUTER]
        eye_axis_z_cam = float(eye_axis[2]) * z_toward_camera
        eye_axis_x = float(eye_axis[0])
        yaw_3d = (
            math.atan2(-eye_axis_z_cam, max(abs(eye_axis_x), 1e-6))
            if abs(eye_axis_z_cam) > 1e-6
            else 0.0
        )

        if (
            transformation_matrix is not None
            and transformation_matrix.shape == (4, 4)
            and np.all(np.isfinite(transformation_matrix))
        ):
            yaw_mat, _pitch_mat, roll_mat = _rotation_matrix_to_euler(
                transformation_matrix[:3, :3]
            )
            yaw = yaw_3d if abs(yaw_3d) > 1e-5 else yaw_mat
            roll = roll_geom if math.isfinite(roll_geom) else roll_mat
        else:
            if abs(yaw_3d) > 1e-5:
                yaw = yaw_3d
            else:
                cheek_mid_x = 0.5 * (
                    derot[LM_CHEEK_LEFT_OUTER, 0] + derot[LM_CHEEK_RIGHT_OUTER, 0]
                )
                cheek_span = max(
                    float(derot[LM_CHEEK_RIGHT_OUTER, 0] - derot[LM_CHEEK_LEFT_OUTER, 0]),
                    1e-4,
                )
                yaw = float((derot[LM_NOSE_TIP, 0] - cheek_mid_x) / cheek_span) * 1.4
            roll = roll_geom

        # Desrotar en yaw 3D para extraer pitch (desde normal facial 3D rígida) y geometría facial
        # en el marco frontal propio de la cabeza, eliminando interferencia de `head_yaw`, cejas,
        # párpados y apertura mandibular.
        frontal = _unyaw_points_3d(derot, yaw_3d, z_toward_camera)

        eye_mid = 0.25 * (
            frontal[LM_LEFT_EYE_OUTER]
            + frontal[LM_LEFT_EYE_INNER]
            + frontal[LM_RIGHT_EYE_INNER]
            + frontal[LM_RIGHT_EYE_OUTER]
        )
        # Normal facial 3D = cross_product(eje ocular rígido 33->263, eje vertical rígido eye_mid->nariz 1):
        # inmune a elevación de cejas/entrecejo (168), parpadeos (párpados) y apertura de mandíbula (152).
        eye_horiz_vec = frontal[LM_RIGHT_EYE_OUTER] - frontal[LM_LEFT_EYE_OUTER]
        u_x_cam = np.array(
            [
                float(eye_horiz_vec[0]),
                float(eye_horiz_vec[1]),
                float(eye_horiz_vec[2]) * z_toward_camera,
            ],
            dtype=np.float64,
        )
        v_nose = frontal[LM_NOSE_TIP] - eye_mid
        v_face_down_cam = np.array(
            [
                float(v_nose[0]),
                float(v_nose[1]),
                float(v_nose[2]) * z_toward_camera,
            ],
            dtype=np.float64,
        )
        facial_normal = np.cross(u_x_cam, v_face_down_cam)
        norm_y = float(facial_normal[1])
        norm_z = float(facial_normal[2])
        if math.hypot(norm_y, norm_z) > 1e-5 and abs(norm_y) > 1e-6:
            # Positivo al inclinar hacia abajo, negativo al mirar hacia arriba; centrado ~0 en neutral
            pitch = math.atan2(norm_z, -norm_y) - (math.pi / 4.0)
        else:
            pitch = float(v_nose[1]) * 2.0

        # 4. Geometría 3D de boca y mandíbula en marco frontal (invariante a yaw y pitch)
        lip_up = frontal[LM_LIP_UPPER_INNER]
        lip_lo = frontal[LM_LIP_LOWER_INNER]
        mouth_left = frontal[LM_MOUTH_LEFT]
        mouth_right = frontal[LM_MOUTH_RIGHT]
        mouth_center = 0.5 * (mouth_left + mouth_right)

        mouth_open = float(np.linalg.norm(lip_lo - lip_up))
        mouth_width = max(float(np.linalg.norm(mouth_right - mouth_left)), 1e-4)
        mouth_aspect_ratio = mouth_open / mouth_width

        # Elevación de comisuras compensada por yaw + pitch respecto al labio superior (maxilar)
        upper_lip_anchor = 0.5 * (lip_up + frontal[LM_LIP_UPPER_OUTER])
        geom_corner_left_y = _unpitch_vertical_height(
            mouth_left - upper_lip_anchor, pitch, z_toward_camera
        )
        geom_corner_right_y = _unpitch_vertical_height(
            mouth_right - upper_lip_anchor, pitch, z_toward_camera
        )
        # Desplazamiento horizontal de boca en marco des-girado en yaw (cero deriva por head_yaw)
        mouth_shift_x = float(mouth_center[0]) - float(frontal[LM_NOSE_TIP, 0])

        upper_lip_raise = -float(
            np.linalg.norm(frontal[LM_NOSE_TIP] - frontal[LM_LIP_UPPER_OUTER])
        )
        jaw_drop = float(
            np.linalg.norm(frontal[LM_CHIN] - frontal[LM_LIP_UPPER_OUTER])
        )

        # 5. Geometría de cejas compensada por yaw + pitch
        left_eye_center = 0.5 * (frontal[LM_LEFT_EYE_OUTER] + frontal[LM_LEFT_EYE_INNER])
        right_eye_center = 0.5 * (frontal[LM_RIGHT_EYE_OUTER] + frontal[LM_RIGHT_EYE_INNER])

        brow_l_in = _unpitch_vertical_height(
            frontal[LM_LEFT_BROW_INNER] - left_eye_center, pitch, z_toward_camera
        )
        brow_l_mid = _unpitch_vertical_height(
            frontal[LM_LEFT_BROW_MID] - left_eye_center, pitch, z_toward_camera
        )
        brow_l_out = _unpitch_vertical_height(
            frontal[LM_LEFT_BROW_OUTER] - left_eye_center, pitch, z_toward_camera
        )

        brow_r_in = _unpitch_vertical_height(
            frontal[LM_RIGHT_BROW_INNER] - right_eye_center, pitch, z_toward_camera
        )
        brow_r_mid = _unpitch_vertical_height(
            frontal[LM_RIGHT_BROW_MID] - right_eye_center, pitch, z_toward_camera
        )
        brow_r_out = _unpitch_vertical_height(
            frontal[LM_RIGHT_BROW_OUTER] - right_eye_center, pitch, z_toward_camera
        )

        brow_furrow = float(
            np.linalg.norm(frontal[LM_RIGHT_BROW_INNER] - frontal[LM_LEFT_BROW_INNER])
        )
        brow_asym = brow_l_mid - brow_r_mid

        # 6. Geometría ocular: EAR de 6 puntos completos por ojo
        eye_left_ear = compute_eye_aspect_ratio_6pt(frontal, LM_LEFT_EYE_6PT)
        eye_right_ear = compute_eye_aspect_ratio_6pt(frontal, LM_RIGHT_EYE_6PT)
        eye_ear_asym = eye_left_ear - eye_right_ear

        # 7. Elevación de mejillas (compensada por yaw + pitch) y fusión con blendshapes MediaPipe
        cheek_l = -_unpitch_vertical_height(
            frontal[LM_CHEEK_LEFT_INNER] - frontal[LM_LEFT_EYE_BOTTOM], pitch, z_toward_camera
        )
        cheek_r = -_unpitch_vertical_height(
            frontal[LM_CHEEK_RIGHT_INNER] - frontal[LM_RIGHT_EYE_BOTTOM], pitch, z_toward_camera
        )
        geom_cheek_lift = -0.5 * (cheek_l + cheek_r)

        ear_closure_l = float(np.clip((0.28 - eye_left_ear) / 0.20, 0.0, 1.0))
        ear_closure_r = float(np.clip((0.28 - eye_right_ear) / 0.20, 0.0, 1.0))

        if blendshapes:
            bs_blink_l = float(np.clip(blendshapes.get("eyeBlinkLeft", 0.0), 0.0, 1.0))
            bs_blink_r = float(np.clip(blendshapes.get("eyeBlinkRight", 0.0), 0.0, 1.0))
            bs_squint_l = float(np.clip(blendshapes.get("cheekSquintLeft", 0.0), 0.0, 1.0))
            bs_squint_r = float(np.clip(blendshapes.get("cheekSquintRight", 0.0), 0.0, 1.0))
            bs_smile_l = float(np.clip(blendshapes.get("mouthSmileLeft", 0.0), 0.0, 1.0))
            bs_smile_r = float(np.clip(blendshapes.get("mouthSmileRight", 0.0), 0.0, 1.0))

            # Fusionar sonrisa / mejilla con blendshapes MediaPipe usando pesos constantes
            # (la geometría 3D en `frontal` ya está des-girada por `head_yaw`, evitando cualquier
            # desplazamiento artificial de la línea base neutral al girar la cabeza).
            mouth_corner_left_y = 0.65 * geom_corner_left_y + 0.09 * bs_smile_l
            mouth_corner_right_y = 0.65 * geom_corner_right_y + 0.09 * bs_smile_r
            mouth_corner_lift = 0.5 * (mouth_corner_left_y + mouth_corner_right_y)
            mouth_smile_asym = mouth_corner_left_y - mouth_corner_right_y
            cheek_lift_avg = 0.65 * geom_cheek_lift + 0.08 * 0.5 * (
                bs_squint_l + bs_squint_r
            )

            ear_c_l = max(0.0, ear_closure_l - 0.40 * bs_squint_l)
            ear_c_r = max(0.0, ear_closure_r - 0.40 * bs_squint_r)
            eye_blink_left = 0.65 * bs_blink_l + 0.35 * ear_c_l
            eye_blink_right = 0.65 * bs_blink_r + 0.35 * ear_c_r

            if bs_blink_l < 0.25 and bs_squint_l > 0.30:
                eye_blink_left = min(eye_blink_left, bs_blink_l)
            if bs_blink_r < 0.25 and bs_squint_r > 0.30:
                eye_blink_right = min(eye_blink_right, bs_blink_r)
        else:
            mouth_corner_left_y = geom_corner_left_y
            mouth_corner_right_y = geom_corner_right_y
            mouth_corner_lift = 0.5 * (mouth_corner_left_y + mouth_corner_right_y)
            mouth_smile_asym = mouth_corner_left_y - mouth_corner_right_y
            cheek_lift_avg = geom_cheek_lift
            eye_blink_left = ear_closure_l
            eye_blink_right = ear_closure_r

        vec = np.array(
            [
                yaw,
                pitch,
                roll,
                mouth_open,
                mouth_width,
                mouth_aspect_ratio,
                mouth_corner_lift,
                mouth_corner_left_y,
                mouth_corner_right_y,
                mouth_smile_asym,
                mouth_shift_x,
                upper_lip_raise,
                jaw_drop,
                brow_l_in,
                brow_l_mid,
                brow_l_out,
                brow_r_in,
                brow_r_mid,
                brow_r_out,
                brow_furrow,
                brow_asym,
                eye_left_ear,
                eye_right_ear,
                eye_ear_asym,
                cheek_lift_avg,
                eye_blink_left,
                eye_blink_right,
            ],
            dtype=np.float64,
        )

        if not np.all(np.isfinite(vec)):
            return None
        return vec

    def normalize_against_neutral(
        self, raw_vector: np.ndarray, neutral_raw: np.ndarray
    ) -> np.ndarray:
        """Calcula el vector relativo a la pose neutral en unidades adimensionales.

        En pose neutral exacta, el vector resultante es ~0 en todas las dimensiones.
        Desacopla:
        - Elevación de mejillas / sonrisa / habla frente a métricas oculares.
        - Deriva residual de perspectiva en boca/mejilla bajo giro fuerte de cabeza (`head_yaw`).
        """
        raw = np.asarray(raw_vector, dtype=np.float64)
        neutral = np.asarray(neutral_raw, dtype=np.float64)
        if raw.shape != (FEATURE_DIM,) or neutral.shape != (FEATURE_DIM,):
            raise ValueError(
                f"Dimensiones incompatibles: raw={raw.shape}, neutral={neutral.shape}, esperado=({FEATURE_DIM},)"
            )
        delta = (raw - neutral) / FEATURE_SCALES

        # 1) Compensar deriva residual leve de boca/mejilla ante giro fuerte de cabeza (`head_yaw`)
        abs_yaw = abs(float(delta[_IDX_HEAD_YAW]))
        if abs_yaw > 0.90:
            yaw_supp = min(0.75, (abs_yaw - 0.90) * 0.45)
            for idx in (
                _IDX_MOUTH_SHIFT_X,
                _IDX_MOUTH_SMILE_ASYM,
                _IDX_MOUTH_CORNER_L,
                _IDX_MOUTH_CORNER_R,
                _IDX_CHEEK_LIFT,
            ):
                # Solo atenuar deriva leve (< 0.70); un gesto real de sonrisa/mejilla (> 1.0) pasa intacto
                if abs(float(delta[idx])) < 0.70:
                    delta[idx] *= 1.0 - yaw_supp

        # 2) Desacoplar elevación de mejillas / sonrisa / habla de caídas leves de EAR
        mouth_cheek_drive = max(
            0.0,
            float(delta[_IDX_CHEEK_LIFT]),
            float(delta[_IDX_MOUTH_CORNER_LIFT]),
            0.5 * float(delta[_IDX_MOUTH_OPEN]),
        )
        if mouth_cheek_drive > 0.75:
            suppression = min(1.0, (mouth_cheek_drive - 0.75) / 1.25)
            if delta[_IDX_EYE_BLINK_L] < 0.95:
                if delta[_IDX_EYE_L_EAR] < 0.0:
                    delta[_IDX_EYE_L_EAR] *= 1.0 - 0.85 * suppression
                if delta[_IDX_EYE_BLINK_L] > 0.0:
                    delta[_IDX_EYE_BLINK_L] *= 1.0 - 0.85 * suppression
            if delta[_IDX_EYE_BLINK_R] < 0.95:
                if delta[_IDX_EYE_R_EAR] < 0.0:
                    delta[_IDX_EYE_R_EAR] *= 1.0 - 0.85 * suppression
                if delta[_IDX_EYE_BLINK_R] > 0.0:
                    delta[_IDX_EYE_BLINK_R] *= 1.0 - 0.85 * suppression
            delta[_IDX_EYE_ASYM] = delta[_IDX_EYE_L_EAR] - delta[_IDX_EYE_R_EAR]

        return delta
