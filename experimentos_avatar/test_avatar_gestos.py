"""Laboratorio aislado del Avatar Wireframe con perfiles existentes (SOLO LECTURA).

Características:
- Importa `cv2`, `numpy` y `mediapipe` ANTES de `PySide6` y enlaza
  `concurrent.futures.ThreadPoolExecutor` / `ProcessPoolExecutor` reales en el hilo
  principal para compatibilidad con Python 3.15.
- Carga en modo SOLO LECTURA los perfiles ya guardados en `data/calibrations/` y
  `data/calibrations/accounts/` mediante `list_calibrations` y `load_calibration`.
- Nunca modifica archivos del proyecto ni escribe dentro de `data/calibrations/`.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# 1) Compatibilidad Python 3.15 + orden estricto de imports (ANTES de PySide6)
# ---------------------------------------------------------------------------
import concurrent.futures
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

concurrent.futures.ThreadPoolExecutor = ThreadPoolExecutor
concurrent.futures.ProcessPoolExecutor = ProcessPoolExecutor

import math
import sys
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

try:
    import mediapipe as mp
except Exception:  # pragma: no cover - entorno sin mediapipe
    mp = None

# Asegurar acceso a la raíz del proyecto y al módulo hermano `avatar_widget.py`
_THIS_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _THIS_DIR.parent
for _p in (str(_PROJECT_ROOT), str(_THIS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Imports de PySide6 DESPUÉS de cv2, numpy y mediapipe
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

# Imports estrictamente de solo lectura desde recognition/
from recognition.features import (
    FEATURE_NAMES,
    FEATURE_SCALES,
    FEATURE_SPECS,
    GeometricFeatureExtractor,
)
from recognition.storage import (
    DEFAULT_CALIBRATIONS_DIR,
    CalibrationProfile,
    list_calibrations,
    load_calibration,
)

from avatar_widget import (
    AvatarWireframeWidget,
    detect_normalized_deltas,
)


# ---------------------------------------------------------------------------
# Descubrimiento de perfiles existentes (100% SOLO LECTURA)
# ---------------------------------------------------------------------------

_BUTTON_ORDER: tuple[str, ...] = (
    "Arriba",
    "Abajo",
    "Izquierda",
    "Derecha",
    "A",
    "B",
    "X",
    "Y",
    "L",
    "R",
    "L1",
    "R1",
    "L2",
    "R2",
    "Start",
    "Select",
)

_FEATURE_FRIENDLY: dict[str, str] = {
    "head_yaw": "Giro cabeza",
    "head_pitch": "Cabeceo",
    "head_roll": "Inclinación",
    "mouth_open": "Boca abierta",
    "mouth_width": "Ancho boca",
    "mouth_aspect_ratio": "Forma boca",
    "mouth_corner_lift": "Sonrisa",
    "mouth_corner_left_y": "Comisura izq.",
    "mouth_corner_right_y": "Comisura der.",
    "mouth_smile_asym": "Sonrisa asim.",
    "mouth_shift_x": "Desvío boca",
    "upper_lip_raise": "Labio superior",
    "jaw_drop": "Mandíbula",
    "brow_left_inner_y": "Ceja izq. int.",
    "brow_left_mid_y": "Ceja izq.",
    "brow_left_outer_y": "Ceja izq. ext.",
    "brow_right_inner_y": "Ceja der. int.",
    "brow_right_mid_y": "Ceja der.",
    "brow_right_outer_y": "Ceja der. ext.",
    "brow_furrow": "Ceño fruncido",
    "brow_asym": "Asimetría cejas",
    "eye_left_ear": "Ojo izq. EAR",
    "eye_right_ear": "Ojo der. EAR",
    "eye_ear_asym": "Guiño asim.",
    "cheek_lift_avg": "Mejillas",
    "eye_blink_left": "Guiño izq.",
    "eye_blink_right": "Guiño der.",
}


@dataclass(frozen=True)
class LoadedProfileEntry:
    """Metadatos de un perfil real cargado en modo solo lectura."""

    path: Path
    account_label: str
    profile: CalibrationProfile

    @property
    def display_title(self) -> str:
        console = self.profile.console.upper()
        n_btn = len(self.profile.buttons)
        acc = f" · cuenta: {self.account_label}" if self.account_label else ""
        gen = " ★" if self.profile.is_general else ""
        return f"[{console}] {self.profile.name}{gen}{acc} ({n_btn} botones)"


def discover_existing_profiles_readonly(
    base_dir: Optional[Path] = None,
) -> list[LoadedProfileEntry]:
    """Descubre y carga en modo SOLO LECTURA perfiles en `data/calibrations/` y `accounts/`."""
    root = Path(base_dir) if base_dir is not None else Path(DEFAULT_CALIBRATIONS_DIR)
    candidates: list[tuple[str, Path]] = []

    if root.exists():
        for fpath in list_calibrations(directory=root):
            candidates.append(("", fpath))

        accounts_root = root / "accounts"
        if accounts_root.exists() and accounts_root.is_dir():
            for acc_dir in sorted(p for p in accounts_root.iterdir() if p.is_dir()):
                for fpath in list_calibrations(directory=acc_dir):
                    candidates.append((acc_dir.name, fpath))

    loaded: list[LoadedProfileEntry] = []
    for account_label, fpath in candidates:
        try:
            prof = load_calibration(fpath)
        except Exception:
            continue
        if not prof.buttons:
            continue
        loaded.append(LoadedProfileEntry(path=fpath, account_label=account_label, profile=prof))

    loaded.sort(
        key=lambda e: (
            e.account_label.lower(),
            e.profile.console.lower(),
            not e.profile.is_general,
            e.profile.name.lower(),
        )
    )
    return loaded


def _sort_button_names(names: list[str]) -> list[str]:
    rank = {name.lower(): idx for idx, name in enumerate(_BUTTON_ORDER)}
    return sorted(names, key=lambda n: (rank.get(n.lower(), 999), n.lower()))


def _compute_button_target_vector(entry: dict[str, Any]) -> Optional[np.ndarray]:
    """Calcula el vector representativo (mediana robusta) de las muestras guardadas."""
    samples = entry.get("samples")
    if not isinstance(samples, list) or not samples:
        return None
    arr = np.asarray(samples, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[1] != len(FEATURE_SPECS):
        return None
    if not np.all(np.isfinite(arr)):
        return None
    return np.median(arr, axis=0)


def _format_top_deltas(
    neutral_vec: Optional[np.ndarray], target_vec: Optional[np.ndarray], top_k: int = 3
) -> str:
    deltas = detect_normalized_deltas(neutral_vec, target_vec, FEATURE_NAMES)
    if not deltas:
        return "Sin deltas"
    ranked = sorted(deltas.items(), key=lambda kv: abs(kv[1]), reverse=True)
    parts: list[str] = []
    for name, val in ranked[:top_k]:
        if abs(val) < 0.25:
            continue
        friendly = _FEATURE_FRIENDLY.get(name, name)
        parts.append(f"{friendly} {val:+.1f}")
    return " · ".join(parts) if parts else "Movimiento sutil"


# ---------------------------------------------------------------------------
# Reconocedor ligero en memoria para la prueba rápida con cámara
# ---------------------------------------------------------------------------


class QuickProfileMatcher:
    """Clasificador ligero de solo lectura para probar imitando los gestos del perfil."""

    def __init__(self, profile: CalibrationProfile) -> None:
        self.profile = profile
        self.base_neutral = np.asarray(profile.neutral.raw_vector, dtype=np.float64)
        self.active_neutral = self.base_neutral.copy()
        self._prototypes: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, str]] = {}
        self._history: deque[Optional[str]] = deque(
            maxlen=max(1, int(profile.debounce_frames))
        )
        self._build_prototypes()

    def _build_prototypes(self) -> None:
        self._prototypes.clear()
        scales = np.asarray(FEATURE_SCALES, dtype=np.float64)
        for bname, entry in self.profile.buttons.items():
            samples = entry.get("samples")
            if not isinstance(samples, list) or not samples:
                continue
            arr = np.asarray(samples, dtype=np.float64)
            if arr.ndim != 2 or arr.shape[1] != len(FEATURE_NAMES):
                continue

            # Normalizar cada muestra de forma idéntica a avatar_widget (soporta raw y delta)
            norm_rows = []
            for row in arr:
                d_map = detect_normalized_deltas(self.base_neutral, row, FEATURE_NAMES)
                norm_rows.append([d_map.get(n, 0.0) for n in FEATURE_NAMES])
            norm_samples = np.asarray(norm_rows, dtype=np.float64)
            centroid = np.median(norm_samples, axis=0)

            raw_w = entry.get("weights")
            if isinstance(raw_w, list) and len(raw_w) == len(FEATURE_NAMES):
                w = np.maximum(np.asarray(raw_w, dtype=np.float64), 0.0)
            else:
                w = np.abs(centroid)
            if float(np.sum(w)) <= 1e-6:
                w = np.ones_like(scales)
            w = w / float(np.sum(w))

            label = str(entry.get("label") or bname)
            self._prototypes[bname] = (norm_samples, centroid, w, label)

    def set_live_neutral(self, raw_vec: np.ndarray) -> None:
        if raw_vec is not None and raw_vec.shape == self.active_neutral.shape:
            self.active_neutral = raw_vec.astype(np.float64).copy()
            self._history.clear()

    def reset_neutral(self) -> None:
        self.active_neutral = self.base_neutral.copy()
        self._history.clear()

    def predict(self, norm_vec: np.ndarray) -> tuple[Optional[str], str, float]:
        """Devuelve `(button_name, label, confidence_0_1)` usando el perfil cargado."""
        if not self._prototypes or norm_vec is None:
            return None, "Neutral", 0.0

        # Barrera 1: zona muerta respecto a neutral
        deadzone = float(getattr(self.profile, "deadzone_radius", 0.55))
        peak_motion = float(np.max(np.abs(norm_vec)))
        if peak_motion < max(0.35, deadzone * 0.85):
            self._history.append(None)
            return None, "Neutral", 0.0

        sens = float(getattr(self.profile, "sensitivity", 0.55))
        dist_threshold = 0.72 + (1.0 - max(0.15, min(0.95, sens))) * 1.15

        best_btn: Optional[str] = None
        best_label = "Neutral"
        best_score = 0.0

        for bname, (samples, centroid, w, label) in self._prototypes.items():
            # Similitud coseno ponderada (evita falsos positivos en dirección opuesta)
            num = float(np.sum(w * norm_vec * centroid))
            den = math.sqrt(
                max(float(np.sum(w * norm_vec * norm_vec)), 1e-9)
                * max(float(np.sum(w * centroid * centroid)), 1e-9)
            )
            cos_sim = num / den
            if cos_sim < 0.35:
                continue

            # Distancia ponderada a las muestras calibradas (top-2 más cercanas)
            diffs = samples - norm_vec[None, :]
            dists = np.sqrt(np.sum((diffs * diffs) * w[None, :], axis=1))
            k = min(2, len(dists))
            avg_dist = float(np.mean(np.partition(dists, k - 1)[:k]))
            if avg_dist > dist_threshold:
                continue

            dist_score = max(0.0, 1.0 - avg_dist / dist_threshold)
            score = 0.65 * dist_score + 0.35 * max(0.0, cos_sim)
            if score > best_score:
                best_score = score
                best_btn = bname
                best_label = label

        self._history.append(best_btn)
        if best_btn is not None and len(self._history) == self._history.maxlen:
            if all(item == best_btn for item in self._history):
                return best_btn, best_label, float(min(1.0, best_score))
        return None, "Neutral", float(best_score * 0.35)


# ---------------------------------------------------------------------------
# Hilo de cámara opcional (cv2.CAP_DSHOW + MediaPipe 478 landmarks)
# ---------------------------------------------------------------------------


def _find_face_landmarker_task() -> Optional[Path]:
    """Busca en modo solo lectura un archivo `face_landmarker*.task` dentro del proyecto."""
    common = (
        _PROJECT_ROOT / "models" / "face_landmarker.task",
        _PROJECT_ROOT / "assets" / "models" / "face_landmarker.task",
        _PROJECT_ROOT / "assets" / "face_landmarker.task",
        _PROJECT_ROOT / "data" / "models" / "face_landmarker.task",
        _PROJECT_ROOT / "data" / "face_landmarker.task",
        _PROJECT_ROOT / "recognition" / "face_landmarker.task",
        _PROJECT_ROOT / "face_landmarker.task",
    )
    for cand in common:
        if cand.is_file():
            return cand
    try:
        for found in _PROJECT_ROOT.rglob("face_landmarker*.task"):
            if found.is_file():
                return found
    except Exception:
        pass
    return None


class LiveCameraWorker(QThread):
    """Captura cámara con `cv2.CAP_DSHOW` y extrae 478 landmarks + vector de features."""

    frame_ready = Signal(object, object, object, object, int, int)
    # (landmarks_np_or_None, raw_vec_or_None, blendshapes_or_None, status_str, width, height)
    status_changed = Signal(str)
    error_occurred = Signal(str)

    def __init__(self, camera_index: int = 0, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._camera_index = int(camera_index)
        self._running = True
        self._extractor = GeometricFeatureExtractor()

    def stop(self) -> None:
        self._running = False

    def run(self) -> None:
        if mp is None:
            self.error_occurred.emit("MediaPipe no está disponible en este entorno.")
            return

        landmarker_tasks = None
        face_mesh_legacy = None

        # Intentar primero Tasks API (MediaPipe 0.10+), luego FaceMesh clásico
        task_model = _find_face_landmarker_task()
        if task_model is not None and hasattr(mp, "tasks"):
            try:
                from mediapipe.tasks import python as mp_python
                from mediapipe.tasks.python import vision as mp_vision

                options = mp_vision.FaceLandmarkerOptions(
                    base_options=mp_python.BaseOptions(model_asset_path=str(task_model)),
                    running_mode=mp_vision.RunningMode.IMAGE,
                    num_faces=1,
                    output_face_blendshapes=True,
                    output_facial_transformation_matrixes=True,
                )
                landmarker_tasks = mp_vision.FaceLandmarker.create_from_options(options)
            except Exception:
                landmarker_tasks = None

        if landmarker_tasks is None and hasattr(mp, "solutions") and hasattr(mp.solutions, "face_mesh"):
            try:
                face_mesh_legacy = mp.solutions.face_mesh.FaceMesh(
                    static_image_mode=False,
                    max_num_faces=1,
                    refine_landmarks=True,
                    min_detection_confidence=0.5,
                    min_tracking_confidence=0.5,
                )
            except Exception:
                face_mesh_legacy = None

        if landmarker_tasks is None and face_mesh_legacy is None:
            self.error_occurred.emit(
                "No se encontró modelo `face_landmarker.task` ni `mp.solutions.face_mesh`."
            )
            return

        cap = cv2.VideoCapture(self._camera_index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            # Intento secundario sin backend forzado si CAP_DSHOW falla
            cap.release()
            cap = cv2.VideoCapture(self._camera_index)
        if not cap.isOpened():
            self._cleanup(cap, landmarker_tasks, face_mesh_legacy)
            self.error_occurred.emit(
                f"No se pudo abrir la cámara {self._camera_index} (CAP_DSHOW)."
            )
            return

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self.status_changed.emit(f"Cámara {self._camera_index} activa")

        try:
            while self._running:
                ok, frame = cap.read()
                if not ok or frame is None:
                    self.msleep(20)
                    continue

                # Vista espejo natural para el usuario
                frame = cv2.flip(frame, 1)
                h, w = frame.shape[:2]
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

                pts: Optional[np.ndarray] = None
                blendshapes: Optional[dict[str, float]] = None
                trans_mat: Optional[np.ndarray] = None

                if landmarker_tasks is not None:
                    mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                    result = landmarker_tasks.detect(mp_img)
                    if result.face_landmarks:
                        lms = result.face_landmarks[0]
                        pts = np.array([[lm.x, lm.y, lm.z] for lm in lms], dtype=np.float64)
                    if result.face_blendshapes:
                        blendshapes = {
                            cat.category_name: float(cat.score)
                            for cat in result.face_blendshapes[0]
                        }
                    if result.facial_transformation_matrixes:
                        trans_mat = np.asarray(
                            result.facial_transformation_matrixes[0], dtype=np.float64
                        )
                elif face_mesh_legacy is not None:
                    result = face_mesh_legacy.process(rgb)
                    if result.multi_face_landmarks:
                        lms = result.multi_face_landmarks[0].landmark
                        pts = np.array([[lm.x, lm.y, lm.z] for lm in lms], dtype=np.float64)

                raw_vec = None
                if pts is not None:
                    raw_vec = self._extractor.extract_raw(
                        pts,
                        frame_width=w,
                        frame_height=h,
                        transformation_matrix=trans_mat,
                        blendshapes=blendshapes,
                    )

                self.frame_ready.emit(pts, raw_vec, blendshapes, "", w, h)
                self.msleep(16)
        finally:
            self._cleanup(cap, landmarker_tasks, face_mesh_legacy)

    @staticmethod
    def _cleanup(cap, landmarker_tasks, face_mesh_legacy) -> None:
        try:
            if cap is not None:
                cap.release()
        except Exception:
            pass
        try:
            if landmarker_tasks is not None:
                landmarker_tasks.close()
        except Exception:
            pass
        try:
            if face_mesh_legacy is not None:
                face_mesh_legacy.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Tarjeta de botón calibrado
# ---------------------------------------------------------------------------


class GestureButtonCard(QPushButton):
    """Botón oscuro seleccionable que muestra nombre, etiqueta y resumen de deltas."""

    def __init__(
        self,
        button_name: str,
        label: str,
        delta_hint: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.button_name = button_name
        self.gesture_label = label
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(86)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(3)

        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        self._title_lbl = QLabel(button_name)
        self._title_lbl.setObjectName("btnCardTitle")
        self._title_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        self._match_dot = QLabel("")
        self._match_dot.setObjectName("btnMatchPill")
        self._match_dot.setVisible(False)
        self._match_dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        top_row.addWidget(self._title_lbl)
        top_row.addStretch(1)
        top_row.addWidget(self._match_dot)
        layout.addLayout(top_row)

        self._label_lbl = QLabel(label or "Sin etiqueta")
        self._label_lbl.setObjectName("btnCardSubtitle")
        self._label_lbl.setWordWrap(True)
        self._label_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self._label_lbl)

        self._hint_lbl = QLabel(delta_hint)
        self._hint_lbl.setObjectName("btnCardHint")
        self._hint_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self._hint_lbl)

    def set_live_matched(self, matched: bool) -> None:
        self.setProperty("liveMatched", matched)
        self._match_dot.setText("DETECTADO" if matched else "")
        self._match_dot.setVisible(matched)
        self.style().unpolish(self)
        self.style().polish(self)


# ---------------------------------------------------------------------------
# Ventana principal del laboratorio aislado
# ---------------------------------------------------------------------------

DARK_STYLESHEET = """
QMainWindow, QWidget#rootWidget {
    background-color: #0d0f14;
    color: #e6ecf5;
    font-family: "Segoe UI", Arial, sans-serif;
}
QFrame#panelCard {
    background-color: #161a22;
    border: 1px solid #262c39;
    border-radius: 14px;
}
QFrame#subCard {
    background-color: #11151d;
    border: 1px solid #232936;
    border-radius: 10px;
}
QLabel#mainTitle {
    font-size: 17px;
    font-weight: 700;
    color: #f3f6fc;
}
QLabel#subTitle {
    font-size: 12px;
    color: #8b95a5;
}
QLabel#sectionHeader {
    font-size: 12px;
    font-weight: 700;
    color: #9fb0c8;
    letter-spacing: 0.4px;
}
QLabel#metaChip {
    background-color: #1d2330;
    color: #b7c4d8;
    border: 1px solid #2c3445;
    border-radius: 8px;
    padding: 4px 9px;
    font-size: 11px;
}
QLabel#readonlyChip {
    background-color: rgba(48, 209, 88, 0.14);
    color: #30d158;
    border: 1px solid rgba(48, 209, 88, 0.45);
    border-radius: 8px;
    padding: 4px 9px;
    font-size: 11px;
    font-weight: 600;
}
QComboBox {
    background-color: #0d0f14;
    color: #edf2fa;
    border: 1px solid #2a3140;
    border-radius: 9px;
    padding: 8px 12px;
    font-size: 13px;
}
QComboBox:hover {
    border-color: #0a84ff;
}
QComboBox::drop-down {
    border: none;
    width: 26px;
}
QComboBox QAbstractItemView {
    background-color: #161a22;
    color: #edf2fa;
    border: 1px solid #2c3445;
    selection-background-color: #0a84ff;
}
QPushButton#primaryBtn {
    background-color: #0a84ff;
    color: #ffffff;
    border: none;
    border-radius: 9px;
    padding: 8px 14px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#primaryBtn:hover {
    background-color: #2693ff;
}
QPushButton#primaryBtn:disabled {
    background-color: #253042;
    color: #778396;
}
QPushButton#secondaryBtn {
    background-color: #1d2330;
    color: #dce4f2;
    border: 1px solid #2d3546;
    border-radius: 9px;
    padding: 8px 12px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#secondaryBtn:hover {
    border-color: #0a84ff;
    background-color: #232b3b;
}
QPushButton#secondaryBtn:disabled {
    color: #636d7d;
    border-color: #232833;
}
GestureButtonCard {
    background-color: #11151d;
    border: 1px solid #262c39;
    border-radius: 11px;
    text-align: left;
}
GestureButtonCard:hover {
    background-color: #18202e;
    border-color: #3a4a66;
}
GestureButtonCard:checked {
    background-color: rgba(10, 132, 255, 0.18);
    border: 1.5px solid #0a84ff;
}
GestureButtonCard[liveMatched="true"] {
    background-color: rgba(48, 209, 88, 0.18);
    border: 1.5px solid #30d158;
}
QLabel#btnCardTitle {
    font-size: 14px;
    font-weight: 700;
    color: #f4f7fc;
}
QLabel#btnCardSubtitle {
    font-size: 12px;
    color: #b8c5d9;
}
QLabel#btnCardHint {
    font-size: 10px;
    color: #6f7c91;
}
QLabel#btnMatchPill {
    background-color: rgba(48, 209, 88, 0.20);
    color: #30d158;
    border: 1px solid #30d158;
    border-radius: 6px;
    padding: 1px 6px;
    font-size: 9px;
    font-weight: 700;
}
QCheckBox#liveToggle {
    font-size: 13px;
    font-weight: 600;
    color: #edf2fa;
    spacing: 8px;
}
QCheckBox#liveToggle::indicator {
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1.5px solid #39445a;
    background-color: #0d0f14;
}
QCheckBox#liveToggle::indicator:checked {
    background-color: #0a84ff;
    border-color: #0a84ff;
}
QProgressBar#confidenceBar {
    background-color: #0d0f14;
    border: 1px solid #262c39;
    border-radius: 5px;
    height: 10px;
    text-align: center;
}
QProgressBar#confidenceBar::chunk {
    background-color: #30d158;
    border-radius: 4px;
}
QScrollArea {
    background: transparent;
    border: none;
}
QScrollBar:vertical {
    background: #11151d;
    width: 8px;
    border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: #2b3344;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""


class AvatarGestureLabWindow(QMainWindow):
    """Ventana de pruebas del avatar wireframe con perfiles reales en modo solo lectura."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MOVA · Laboratorio Aislado del Avatar (Solo Lectura)")
        self.resize(1140, 740)
        self.setMinimumSize(940, 620)

        self._profiles: list[LoadedProfileEntry] = []
        self._current_entry: Optional[LoadedProfileEntry] = None
        self._button_cards: dict[str, GestureButtonCard] = {}
        self._selected_button: Optional[str] = None

        self._extractor = GeometricFeatureExtractor()
        self._matcher: Optional[QuickProfileMatcher] = None
        self._camera_worker: Optional[LiveCameraWorker] = None
        self._last_live_raw: Optional[np.ndarray] = None
        self._last_matched_btn: Optional[str] = None

        self._build_ui()
        self.setStyleSheet(DARK_STYLESHEET)
        self._reload_profiles()

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("rootWidget")
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(16, 14, 16, 16)
        outer.setSpacing(12)

        # Barra superior
        header_row = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        lbl_title = QLabel("Laboratorio Aislado del Avatar")
        lbl_title.setObjectName("mainTitle")
        lbl_sub = QLabel(
            "Reproduce en bucle los gestos reales guardados en data/calibrations/ sin recalibrar ni alterar perfiles."
        )
        lbl_sub.setObjectName("subTitle")
        title_box.addWidget(lbl_title)
        title_box.addWidget(lbl_sub)

        readonly_chip = QLabel("SOLO LECTURA · 27 FEATURES")
        readonly_chip.setObjectName("readonlyChip")

        header_row.addLayout(title_box, 1)
        header_row.addWidget(readonly_chip, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(header_row)

        # Dos paneles principales
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(10)
        splitter.setChildrenCollapsible(False)
        outer.addWidget(splitter, 1)

        # ---------------- PANEL IZQUIERDO ----------------
        left_card = QFrame()
        left_card.setObjectName("panelCard")
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(16, 16, 16, 16)
        left_layout.setSpacing(12)

        sec_profile = QLabel("PERFILES EXISTENTES")
        sec_profile.setObjectName("sectionHeader")
        left_layout.addWidget(sec_profile)

        combo_row = QHBoxLayout()
        combo_row.setSpacing(8)
        self._profile_combo = QComboBox()
        self._profile_combo.currentIndexChanged.connect(self._on_profile_selected)
        self._reload_btn = QPushButton("Recargar")
        self._reload_btn.setObjectName("secondaryBtn")
        self._reload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reload_btn.clicked.connect(self._reload_profiles)
        combo_row.addWidget(self._profile_combo, 1)
        combo_row.addWidget(self._reload_btn, 0)
        left_layout.addLayout(combo_row)

        # Chips de metadatos del perfil cargado
        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        self._chip_console = QLabel("Consola: —")
        self._chip_console.setObjectName("metaChip")
        self._chip_buttons = QLabel("Botones: 0")
        self._chip_buttons.setObjectName("metaChip")
        self._chip_sens = QLabel("Sensibilidad: —")
        self._chip_sens.setObjectName("metaChip")
        meta_row.addWidget(self._chip_console)
        meta_row.addWidget(self._chip_buttons)
        meta_row.addWidget(self._chip_sens)
        meta_row.addStretch(1)
        left_layout.addLayout(meta_row)

        sec_buttons = QLabel("BOTONES CALIBRADOS (CLIC PARA REPRODUCIR GESTO)")
        sec_buttons.setObjectName("sectionHeader")
        left_layout.addWidget(sec_buttons)

        self._scroll_area = QScrollArea()
        self._scroll_area.setWidgetResizable(True)
        self._buttons_container = QWidget()
        self._buttons_container.setStyleSheet("background: transparent;")
        self._buttons_grid = QGridLayout(self._buttons_container)
        self._buttons_grid.setContentsMargins(0, 0, 4, 0)
        self._buttons_grid.setHorizontalSpacing(10)
        self._buttons_grid.setVerticalSpacing(10)
        self._scroll_area.setWidget(self._buttons_container)
        left_layout.addWidget(self._scroll_area, 1)

        # ---------------- PANEL DERECHO ----------------
        right_card = QFrame()
        right_card.setObjectName("panelCard")
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(16, 16, 16, 16)
        right_layout.setSpacing(12)

        sec_avatar = QLabel("AVATAR GUÍA WIREFRAME")
        sec_avatar.setObjectName("sectionHeader")
        right_layout.addWidget(sec_avatar)

        self._avatar = AvatarWireframeWidget()
        right_layout.addWidget(self._avatar, 1)

        # Barra de telemetría de features dominantes del gesto actual
        self._delta_info_lbl = QLabel("Selecciona un botón calibrado para ver sus deltas faciales.")
        self._delta_info_lbl.setObjectName("subTitle")
        self._delta_info_lbl.setWordWrap(True)
        right_layout.addWidget(self._delta_info_lbl)

        # Tarjeta inferior: Prueba rápida con cámara opcional
        cam_card = QFrame()
        cam_card.setObjectName("subCard")
        cam_layout = QVBoxLayout(cam_card)
        cam_layout.setContentsMargins(14, 12, 14, 12)
        cam_layout.setSpacing(10)

        cam_controls = QHBoxLayout()
        cam_controls.setSpacing(10)

        self._live_checkbox = QCheckBox("Probar con cámara en vivo")
        self._live_checkbox.setObjectName("liveToggle")
        self._live_checkbox.setCursor(Qt.CursorShape.PointingHandCursor)
        self._live_checkbox.toggled.connect(self._on_live_toggled)

        cam_lbl = QLabel("Cámara:")
        cam_lbl.setObjectName("subTitle")
        self._camera_combo = QComboBox()
        self._camera_combo.addItem("0 (Principal)", 0)
        self._camera_combo.addItem("1 (Secundaria)", 1)
        self._camera_combo.setFixedWidth(138)
        self._camera_combo.currentIndexChanged.connect(self._on_camera_changed)

        self._capture_neutral_btn = QPushButton("Ajustar neutro en vivo")
        self._capture_neutral_btn.setObjectName("secondaryBtn")
        self._capture_neutral_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._capture_neutral_btn.setEnabled(False)
        self._capture_neutral_btn.setToolTip(
            "Usa tu pose actual solo en memoria para esta prueba (no modifica ningún archivo)."
        )
        self._capture_neutral_btn.clicked.connect(self._on_capture_live_neutral)

        cam_controls.addWidget(self._live_checkbox)
        cam_controls.addStretch(1)
        cam_controls.addWidget(cam_lbl)
        cam_controls.addWidget(self._camera_combo)
        cam_controls.addWidget(self._capture_neutral_btn)
        cam_layout.addLayout(cam_controls)

        # Lectura de reconocimiento en vivo
        rec_row = QHBoxLayout()
        rec_row.setSpacing(10)
        self._rec_status_lbl = QLabel("Cámara apagada · Modo guía de perfil")
        self._rec_status_lbl.setStyleSheet("font-size: 13px; font-weight: 600; color: #9fb0c8;")
        self._confidence_bar = QProgressBar()
        self._confidence_bar.setObjectName("confidenceBar")
        self._confidence_bar.setRange(0, 100)
        self._confidence_bar.setValue(0)
        self._confidence_bar.setTextVisible(False)
        self._confidence_bar.setFixedWidth(150)

        rec_row.addWidget(self._rec_status_lbl, 1)
        rec_row.addWidget(self._confidence_bar, 0)
        cam_layout.addLayout(rec_row)

        right_layout.addWidget(cam_card, 0)

        splitter.addWidget(left_card)
        splitter.addWidget(right_card)
        splitter.setSizes([470, 640])

    # ------------------------------------------------------------------
    # Carga de perfiles y selección de botones
    # ------------------------------------------------------------------

    def _reload_profiles(self) -> None:
        prev_path = self._current_entry.path if self._current_entry else None
        self._profiles = discover_existing_profiles_readonly()

        self._profile_combo.blockSignals(True)
        self._profile_combo.clear()
        restore_idx = 0
        for idx, entry in enumerate(self._profiles):
            self._profile_combo.addItem(entry.display_title)
            if prev_path is not None and entry.path == prev_path:
                restore_idx = idx
        self._profile_combo.blockSignals(False)

        if not self._profiles:
            self._current_entry = None
            self._matcher = None
            self._clear_button_grid()
            self._chip_console.setText("Consola: —")
            self._chip_buttons.setText("Botones: 0")
            self._chip_sens.setText("Sensibilidad: —")
            self._avatar.set_neutral_pose("No se encontraron perfiles en data/calibrations/")
            self._delta_info_lbl.setText(
                f"Directorio consultado: {Path(DEFAULT_CALIBRATIONS_DIR)}"
            )
            return

        self._profile_combo.setCurrentIndex(restore_idx)
        self._on_profile_selected(restore_idx)

    def _clear_button_grid(self) -> None:
        self._button_cards.clear()
        self._selected_button = None
        while self._buttons_grid.count():
            item = self._buttons_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _on_profile_selected(self, index: int) -> None:
        if index < 0 or index >= len(self._profiles):
            return
        entry = self._profiles[index]
        self._current_entry = entry
        prof = entry.profile
        self._matcher = QuickProfileMatcher(prof)

        self._chip_console.setText(f"Consola: {prof.console.upper()}")
        self._chip_buttons.setText(f"Botones: {len(prof.buttons)}")
        self._chip_sens.setText(f"Sensibilidad: {int(round(prof.sensitivity * 100))}%")

        self._clear_button_grid()
        neutral_vec = np.asarray(prof.neutral.raw_vector, dtype=np.float64)
        sorted_names = _sort_button_names(list(prof.buttons.keys()))

        for idx, bname in enumerate(sorted_names):
            bdata = prof.buttons[bname]
            label = str(bdata.get("label") or bname)
            target_vec = _compute_button_target_vector(bdata)
            hint = _format_top_deltas(neutral_vec, target_vec, top_k=2)

            card = GestureButtonCard(bname, label, hint)
            card.clicked.connect(lambda _checked=False, bn=bname: self._on_button_clicked(bn))
            row = idx // 2
            col = idx % 2
            self._buttons_grid.addWidget(card, row, col)
            self._button_cards[bname] = card

        self._buttons_grid.setRowStretch((len(sorted_names) + 1) // 2 + 1, 1)

        if sorted_names and not self._live_checkbox.isChecked():
            self._on_button_clicked(sorted_names[0])

    def _on_button_clicked(self, button_name: str) -> None:
        if self._current_entry is None:
            return
        prof = self._current_entry.profile
        bdata = prof.buttons.get(button_name)
        if not isinstance(bdata, dict):
            return

        # Si la cámara en vivo estaba activa, volver limpiamente al modo guía para reproducir el botón
        if self._live_checkbox.isChecked():
            self._live_checkbox.setChecked(False)

        self._selected_button = button_name
        for name, card in self._button_cards.items():
            card.setChecked(name == button_name)
            card.set_live_matched(False)

        neutral_vec = np.asarray(prof.neutral.raw_vector, dtype=np.float64)
        target_vec = _compute_button_target_vector(bdata)
        label = str(bdata.get("label") or button_name)

        self._avatar.play_feature_gesture_loop(
            neutral_vec=neutral_vec,
            target_vec=target_vec,
            feature_names=FEATURE_NAMES,
            button_name=button_name,
            label=label,
        )
        top_text = _format_top_deltas(neutral_vec, target_vec, top_k=4)
        self._delta_info_lbl.setText(f"Deltas dominantes ({button_name}): {top_text}")

    # ------------------------------------------------------------------
    # Modo prueba rápida con cámara en vivo (opcional)
    # ------------------------------------------------------------------

    def _on_live_toggled(self, checked: bool) -> None:
        if checked:
            self._start_camera()
        else:
            self._stop_camera()
            # Reanudar la animación del botón seleccionado al apagar la cámara
            if self._selected_button and self._current_entry is not None:
                bdata = self._current_entry.profile.buttons.get(self._selected_button)
                if isinstance(bdata, dict):
                    neutral_vec = np.asarray(
                        self._current_entry.profile.neutral.raw_vector, dtype=np.float64
                    )
                    target_vec = _compute_button_target_vector(bdata)
                    label = str(bdata.get("label") or self._selected_button)
                    self._avatar.play_feature_gesture_loop(
                        neutral_vec, target_vec, FEATURE_NAMES, self._selected_button, label
                    )
            else:
                self._avatar.set_neutral_pose()

    def _on_camera_changed(self, _index: int) -> None:
        if self._live_checkbox.isChecked():
            self._stop_camera()
            self._start_camera()

    def _start_camera(self) -> None:
        self._stop_camera()
        cam_idx = int(self._camera_combo.currentData() or 0)
        self._avatar.stop_animation()
        self._avatar.update_live_landmarks(None, f"Iniciando cámara {cam_idx}...")
        self._rec_status_lbl.setText(f"Abriendo cámara {cam_idx} (CAP_DSHOW)...")
        self._rec_status_lbl.setStyleSheet("font-size: 13px; font-weight: 600; color: #5ac8fa;")
        self._capture_neutral_btn.setEnabled(False)

        worker = LiveCameraWorker(camera_index=cam_idx, parent=self)
        worker.frame_ready.connect(self._on_live_frame)
        worker.status_changed.connect(self._on_camera_status)
        worker.error_occurred.connect(self._on_camera_error)
        self._camera_worker = worker
        worker.start()

    def _stop_camera(self) -> None:
        if self._camera_worker is not None:
            self._camera_worker.stop()
            self._camera_worker.wait(1800)
            self._camera_worker.deleteLater()
            self._camera_worker = None
        self._last_live_raw = None
        self._capture_neutral_btn.setEnabled(False)
        self._confidence_bar.setValue(0)
        self._rec_status_lbl.setText("Cámara apagada · Modo guía de perfil")
        self._rec_status_lbl.setStyleSheet("font-size: 13px; font-weight: 600; color: #9fb0c8;")
        self._clear_live_match_highlights()

    def _clear_live_match_highlights(self) -> None:
        self._last_matched_btn = None
        for card in self._button_cards.values():
            card.set_live_matched(False)

    def _on_camera_status(self, msg: str) -> None:
        self._capture_neutral_btn.setEnabled(True)
        self._rec_status_lbl.setText(f"{msg} · Imita un botón del perfil")

    def _on_camera_error(self, err_msg: str) -> None:
        self._stop_camera()
        self._live_checkbox.blockSignals(True)
        self._live_checkbox.setChecked(False)
        self._live_checkbox.blockSignals(False)
        self._rec_status_lbl.setText(err_msg)
        self._rec_status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #ff6961;")
        self._avatar.set_neutral_pose(err_msg)

    def _on_capture_live_neutral(self) -> None:
        if self._matcher is not None and self._last_live_raw is not None:
            self._matcher.set_live_neutral(self._last_live_raw)
            self._rec_status_lbl.setText("Neutro en vivo ajustado (solo memoria)")
            self._rec_status_lbl.setStyleSheet("font-size: 13px; font-weight: 600; color: #5ac8fa;")

    def _on_live_frame(
        self,
        pts: Optional[np.ndarray],
        raw_vec: Optional[np.ndarray],
        _blendshapes: Optional[dict[str, float]],
        _status: str,
        _w: int,
        _h: int,
    ) -> None:
        if not self._live_checkbox.isChecked():
            return

        if pts is None or raw_vec is None:
            self._avatar.update_live_landmarks(None, "Buscando rostro frente a la cámara...")
            self._confidence_bar.setValue(0)
            self._rec_status_lbl.setText("Sin rostro detectado")
            self._rec_status_lbl.setStyleSheet("font-size: 13px; font-weight: 600; color: #ff9f0a;")
            self._clear_live_match_highlights()
            return

        self._last_live_raw = raw_vec
        status_text = "Rostro en vivo · Neutral"
        matched_btn: Optional[str] = None
        matched_label = "Neutral"
        conf = 0.0

        if self._matcher is not None:
            try:
                norm_vec = self._extractor.normalize_against_neutral(
                    raw_vec, self._matcher.active_neutral
                )
                matched_btn, matched_label, conf = self._matcher.predict(norm_vec)
            except Exception:
                matched_btn = None

        if matched_btn is not None:
            status_text = f"Reconocido: {matched_btn} ({matched_label})"
            self._rec_status_lbl.setText(f"Reconocido: {matched_btn} — {matched_label}")
            self._rec_status_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #30d158;")
        else:
            self._rec_status_lbl.setText("Neutral · Imita cualquier botón del perfil")
            self._rec_status_lbl.setStyleSheet("font-size: 13px; font-weight: 600; color: #9fb0c8;")

        self._confidence_bar.setValue(int(round(conf * 100.0)))
        self._avatar.update_live_landmarks(pts, status_text=status_text)

        if matched_btn != self._last_matched_btn:
            self._last_matched_btn = matched_btn
            for name, card in self._button_cards.items():
                card.set_live_matched(name == matched_btn)

    def closeEvent(self, event) -> None:
        self._stop_camera()
        self._avatar.stop_animation()
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    app.setFont(QFont("Segoe UI", 10))
    window = AvatarGestureLabWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
