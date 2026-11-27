"""Paleta oscura unificada de MOVA (design_reference.html), métricas y utilidades de imagen."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QImage, QPixmap

APP_LOGO_PATH: Path = Path(__file__).resolve().parent.parent / "assets" / "logo.png"


def load_app_icon(logo_path: Optional[Path] = None) -> QIcon:
    """Carga el icono oficial de MOVA (`ui/assets/logo.png`) como `QIcon`."""
    target = Path(logo_path) if logo_path is not None else APP_LOGO_PATH
    if not target.exists():
        fallback = Path("ui/assets/logo.png")
        if fallback.exists():
            target = fallback
    if target.exists():
        return QIcon(str(target))
    return QIcon()


@dataclass(frozen=True)
class LayoutMetrics:
    """Dimensiones centralizadas de ventanas (punto único de cambio D-13 / B6.5)."""

    main_width: int = 1280
    main_height: int = 800
    min_width: int = 1100
    min_height: int = 680
    sidebar_width: int = 230
    overlay_width: int = 296
    overlay_height: int = 292
    overlay_cam_width: int = 280
    overlay_cam_height: int = 186
    overlay_default_x: int = 18
    overlay_default_y: int = 18


LAYOUT = LayoutMetrics()

# Paleta oscura exacta de design_reference.html
COLORS: dict[str, str] = {
    "bg_root": "#0d0f14",
    "bg_surface": "#161a22",
    "bg_card": "#161a22",
    "bg_elevated": "#1f2430",
    "bg_card_hover": "#252b39",
    "border": "#262c39",
    "border_strong": "#343c4e",
    "text_primary": "#eef0f5",
    "text_secondary": "#c5cbd8",
    "text_muted": "#8b93a4",
    "accent": "#0a84ff",
    "accent_dark": "#006fe0",
    "accent_soft": "rgba(10, 132, 255, 0.16)",
    "purple": "#bf5af2",
    "success": "#30d158",
    "success_bg": "rgba(48, 209, 88, 0.16)",
    "warning": "#ff9f0a",
    "warning_bg": "rgba(255, 159, 10, 0.16)",
    "danger": "#ff453a",
    "danger_bg": "rgba(255, 69, 58, 0.16)",
}

# Degradados exactos de consolas según design_reference.html
CONSOLE_GRADIENTS: dict[str, tuple[str, str]] = {
    "atari2600": ("#7c2d12", "#1c0f08"),
    "nes": ("#6b7280", "#1f2937"),
    "snes": ("#6d28d9", "#1e1b4b"),
    "genesis": ("#1d4ed8", "#0b1330"),
    "prototipo": ("#0f766e", "#052e2b"),
}

CONSOLE_DISPLAY_TITLES: dict[str, str] = {
    "atari2600": "Atari 2600",
    "nes": "NES",
    "snes": "Super Nintendo",
    "genesis": "Sega Genesis",
    "prototipo": "Control cuadrado",
}

CONSOLE_ROM_EXTENSIONS: dict[str, str] = {
    "atari2600": "A26",
    "nes": "NES",
    "snes": "SFC",
    "genesis": "MD",
    "prototipo": "MOVA",
}

# Degradados de portadas de juegos (const H de design_reference.html)
COVER_GRADIENTS: tuple[tuple[str, str], ...] = (
    ("#ef4444", "#7c2d12"),
    ("#3b82f6", "#1e3a8a"),
    ("#10b981", "#064e3b"),
    ("#f59e0b", "#78350f"),
    ("#a855f7", "#4c1d95"),
    ("#ec4899", "#831843"),
    ("#06b6d4", "#164e63"),
    ("#84cc16", "#365314"),
)

APP_STYLESHEET = f"""
QMainWindow, QDialog {{
    background-color: {COLORS["bg_root"]};
    color: {COLORS["text_primary"]};
    font-family: "Segoe UI", "Inter", Arial, sans-serif;
    font-size: 14px;
}}

QWidget {{
    color: {COLORS["text_primary"]};
    font-family: "Segoe UI", "Inter", Arial, sans-serif;
}}

QFrame[card="true"] {{
    background-color: {COLORS["bg_surface"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 14px;
}}

QFrame[panel="true"] {{
    background-color: {COLORS["bg_surface"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 14px;
}}

QFrame[modalCard="true"] {{
    background-color: {COLORS["bg_surface"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 20px;
}}

QLabel[role="hero"] {{
    font-size: 28px;
    font-weight: 700;
    color: {COLORS["text_primary"]};
}}

QLabel[role="title"] {{
    font-size: 22px;
    font-weight: 700;
    color: {COLORS["text_primary"]};
}}

QLabel[role="section"] {{
    font-size: 16px;
    font-weight: 700;
    color: {COLORS["text_primary"]};
}}

QLabel[role="subtitle"] {{
    font-size: 13px;
    color: {COLORS["text_muted"]};
}}

QLabel[role="muted"] {{
    font-size: 12px;
    color: {COLORS["text_muted"]};
}}

QPushButton {{
    background-color: {COLORS["bg_elevated"]};
    color: {COLORS["text_primary"]};
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 9px 16px;
    font-weight: 600;
    font-size: 13px;
    min-height: 20px;
}}

QPushButton:hover {{
    background-color: {COLORS["bg_card_hover"]};
    border-color: {COLORS["border_strong"]};
}}

QPushButton:pressed {{
    background-color: {COLORS["bg_root"]};
}}

QPushButton:disabled {{
    background-color: #161a22;
    color: #555e70;
    border-color: #1f2430;
}}

QPushButton[variant="primary"] {{
    background-color: {COLORS["accent"]};
    color: #ffffff;
    border: 1px solid {COLORS["accent"]};
    font-weight: 700;
}}

QPushButton[variant="primary"]:hover {{
    background-color: #2693ff;
    border-color: #2693ff;
}}

QPushButton[variant="primary"]:disabled {{
    background-color: #1b2d45;
    color: #6b7d96;
    border-color: #1b2d45;
}}

QPushButton[variant="ghost"] {{
    background-color: transparent;
    color: {COLORS["text_primary"]};
    border: 1px solid {COLORS["border"]};
}}

QPushButton[variant="ghost"]:hover {{
    background-color: {COLORS["bg_elevated"]};
    border-color: {COLORS["accent"]};
}}

QPushButton[variant="link"] {{
    background-color: transparent;
    color: {COLORS["accent"]};
    border: none;
    padding: 4px 2px;
    font-weight: 600;
}}

QPushButton[variant="link"]:hover {{
    color: #40a0ff;
    text-decoration: underline;
}}

QPushButton[variant="success"] {{
    background-color: {COLORS["success"]};
    color: #07190d;
    border: 1px solid {COLORS["success"]};
    font-weight: 700;
}}

QPushButton[variant="success"]:hover {{
    background-color: #42dc69;
}}

QPushButton[variant="danger"] {{
    background-color: transparent;
    color: {COLORS["danger"]};
    border: 1px solid {COLORS["border"]};
    font-weight: 600;
}}

QPushButton[variant="danger"]:hover {{
    background-color: rgba(255, 69, 58, 0.14);
    border-color: {COLORS["danger"]};
}}

QPushButton[variant="dangerSolid"] {{
    background-color: {COLORS["danger"]};
    color: #ffffff;
    border: 1px solid {COLORS["danger"]};
    font-weight: 700;
}}

QPushButton[variant="dangerSolid"]:hover {{
    background-color: #ff5e54;
}}

QPushButton[variant="warning"] {{
    background-color: rgba(255, 159, 10, 0.18);
    color: {COLORS["warning"]};
    border: 1px solid {COLORS["warning"]};
    font-weight: 700;
}}

QPushButton[variant="warning"]:hover {{
    background-color: rgba(255, 159, 10, 0.28);
}}

QLineEdit, QComboBox {{
    background-color: {COLORS["bg_elevated"]};
    color: {COLORS["text_primary"]};
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 9px 12px;
    min-height: 20px;
    font-size: 13px;
}}

QLineEdit:focus, QComboBox:focus {{
    border: 2px solid {COLORS["accent"]};
}}

QLineEdit:disabled, QComboBox:disabled {{
    background-color: #131720;
    color: #5b6375;
    border: 1px solid #1f2430;
}}

QComboBox::drop-down {{
    border: none;
    width: 26px;
}}

QComboBox QAbstractItemView {{
    background-color: {COLORS["bg_surface"]};
    color: {COLORS["text_primary"]};
    selection-background-color: {COLORS["accent"]};
    selection-color: #ffffff;
    border: 1px solid {COLORS["border"]};
    border-radius: 8px;
    padding: 4px;
}}

QCheckBox {{
    spacing: 8px;
    color: {COLORS["text_primary"]};
    font-size: 13px;
}}

QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid {COLORS["border_strong"]};
    background-color: {COLORS["bg_elevated"]};
}}

QCheckBox::indicator:checked {{
    background-color: {COLORS["accent"]};
    border-color: {COLORS["accent"]};
}}

QRadioButton {{
    spacing: 8px;
    color: {COLORS["text_primary"]};
    font-size: 13px;
}}

QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 8px;
    border: 1px solid {COLORS["border_strong"]};
    background-color: {COLORS["bg_elevated"]};
}}

QRadioButton::indicator:checked {{
    background-color: {COLORS["accent"]};
    border: 3px solid {COLORS["bg_elevated"]};
}}

QProgressBar {{
    background-color: {COLORS["bg_elevated"]};
    border: none;
    border-radius: 6px;
    text-align: center;
    color: {COLORS["text_primary"]};
    font-weight: 600;
    font-size: 12px;
    min-height: 14px;
}}

QProgressBar::chunk {{
    background-color: {COLORS["accent"]};
    border-radius: 6px;
}}

QSlider::groove:horizontal {{
    border: none;
    height: 6px;
    background: {COLORS["bg_elevated"]};
    border-radius: 3px;
}}

QSlider::sub-page:horizontal {{
    background: {COLORS["accent"]};
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    background: {COLORS["accent"]};
    border: 2px solid #ffffff;
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 9px;
}}

QScrollArea {{
    border: none;
    background: transparent;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px 0;
}}

QScrollBar::handle:vertical {{
    background: {COLORS["border_strong"]};
    border-radius: 4px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: {COLORS["text_muted"]};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
}}

QScrollBar::handle:horizontal {{
    background: {COLORS["border_strong"]};
    border-radius: 4px;
    min-width: 28px;
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QListWidget {{
    background-color: {COLORS["bg_root"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 12px;
    padding: 6px;
    outline: none;
}}

QListWidget::item {{
    padding: 9px 12px;
    border-radius: 9px;
    margin: 2px 0;
    color: {COLORS["text_primary"]};
}}

QListWidget::item:hover {{
    background-color: {COLORS["bg_elevated"]};
}}

QListWidget::item:selected {{
    background-color: rgba(10, 132, 255, 0.22);
    color: #ffffff;
    border: 1px solid {COLORS["accent"]};
}}

QMessageBox {{
    background-color: {COLORS["bg_surface"]};
}}

QMessageBox QLabel {{
    color: {COLORS["text_primary"]};
}}

QInputDialog {{
    background-color: {COLORS["bg_surface"]};
}}

QToolTip {{
    background-color: {COLORS["bg_elevated"]};
    color: {COLORS["text_primary"]};
    border: 1px solid {COLORS["border_strong"]};
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 12px;
}}
"""


def tag_stylesheet(kind: str) -> str:
    """Devuelve estilos de píldora de estado (`ok`, `no`, `in`, `ac`, `mu`)."""
    palette = {
        "ok": ("rgba(48, 209, 88, 0.16)", COLORS["success"]),
        "no": ("rgba(255, 159, 10, 0.16)", COLORS["warning"]),
        "in": ("rgba(255, 69, 58, 0.16)", COLORS["danger"]),
        "ac": ("rgba(10, 132, 255, 0.18)", COLORS["accent"]),
        "mu": (COLORS["bg_elevated"], COLORS["text_muted"]),
    }
    bg, fg = palette.get(kind, palette["mu"])
    return (
        f"background-color: {bg}; color: {fg}; border: none; "
        "border-radius: 99px; padding: 3px 9px; font-size: 11px; font-weight: 700;"
    )


def cover_gradient(index: int) -> tuple[str, str]:
    """Devuelve el par `(color_inicio, color_fin)` para una portada de juego."""
    return COVER_GRADIENTS[index % len(COVER_GRADIENTS)]


# Contornos y subconjunto completo (~70 puntos bien distribuidos) de landmarks faciales:
# 6 puntos exactos de cada ojo (EAR), cejas, labios externo e interno, nariz/mejillas y óvalo facial.
EYE_LEFT_CONTOUR: tuple[int, ...] = (33, 160, 158, 133, 153, 144)
EYE_RIGHT_CONTOUR: tuple[int, ...] = (362, 385, 387, 263, 373, 380)
BROW_LEFT_CONTOUR: tuple[int, ...] = (70, 63, 105, 66, 107)
BROW_RIGHT_CONTOUR: tuple[int, ...] = (336, 296, 334, 293, 300)
OUTER_LIP_CONTOUR: tuple[int, ...] = (61, 40, 37, 0, 267, 270, 291, 321, 314, 17, 84, 91)
INNER_LIP_CONTOUR: tuple[int, ...] = (78, 81, 13, 311, 308, 402, 14, 178)
NOSE_CHEEK_LANDMARKS: tuple[int, ...] = (168, 6, 1, 98, 327, 205, 425)
FACE_OVAL_LANDMARKS: tuple[int, ...] = (
    10, 338, 297, 332, 284, 389, 454, 361, 397, 379, 400,
    152, 176, 150, 172, 132, 234, 162, 54, 67, 109,
)

OVERLAY_LANDMARK_INDICES: tuple[int, ...] = (
    *EYE_LEFT_CONTOUR,
    *EYE_RIGHT_CONTOUR,
    *BROW_LEFT_CONTOUR,
    *BROW_RIGHT_CONTOUR,
    *OUTER_LIP_CONTOUR,
    *INNER_LIP_CONTOUR,
    *NOSE_CHEEK_LANDMARKS,
    *FACE_OVAL_LANDMARKS,
)
_OVERLAY_LANDMARK_INDICES = OVERLAY_LANDMARK_INDICES
_EYE_LANDMARK_SET = frozenset(EYE_LEFT_CONTOUR + EYE_RIGHT_CONTOUR)
_LIP_LANDMARK_SET = frozenset(OUTER_LIP_CONTOUR + INNER_LIP_CONTOUR)


def _draw_contour(
    img: np.ndarray,
    landmarks: np.ndarray,
    indices: tuple[int, ...],
    color_bgr: tuple[int, int, int],
    closed: bool = True,
    thickness: int = 1,
) -> None:
    h, w = img.shape[:2]
    n_pts = landmarks.shape[0]
    pts = [
        (int(landmarks[idx, 0] * w), int(landmarks[idx, 1] * h))
        for idx in indices
        if idx < n_pts
    ]
    if len(pts) >= 2:
        arr = np.array(pts, dtype=np.int32).reshape((-1, 1, 2))
        cv2.polylines(
            img, [arr], isClosed=closed, color=color_bgr, thickness=thickness, lineType=cv2.LINE_AA
        )


def draw_landmarks_on_bgr(
    frame_bgr: np.ndarray,
    landmarks: Optional[np.ndarray],
    radius: int = 2,
) -> np.ndarray:
    """Devuelve una copia del fotograma BGR con ~70 landmarks y contornos sutiles de ojos y labios."""
    out = frame_bgr.copy()
    if landmarks is None or landmarks.ndim != 2:
        return out
    h, w = out.shape[:2]
    n_pts = landmarks.shape[0]

    # Contornos sutiles en ojos, cejas y labios (externo e interno)
    _draw_contour(out, landmarks, EYE_LEFT_CONTOUR, (215, 235, 115), closed=True, thickness=1)
    _draw_contour(out, landmarks, EYE_RIGHT_CONTOUR, (215, 235, 115), closed=True, thickness=1)
    _draw_contour(out, landmarks, BROW_LEFT_CONTOUR, (185, 215, 145), closed=False, thickness=1)
    _draw_contour(out, landmarks, BROW_RIGHT_CONTOUR, (185, 215, 145), closed=False, thickness=1)
    _draw_contour(out, landmarks, OUTER_LIP_CONTOUR, (150, 195, 245), closed=True, thickness=1)
    _draw_contour(out, landmarks, INNER_LIP_CONTOUR, (120, 175, 235), closed=True, thickness=1)

    for idx in OVERLAY_LANDMARK_INDICES:
        if idx < n_pts:
            x = int(landmarks[idx, 0] * w)
            y = int(landmarks[idx, 1] * h)
            if idx in _EYE_LANDMARK_SET:
                color = (255, 245, 130)
            elif idx in _LIP_LANDMARK_SET:
                color = (145, 215, 255)
            else:
                color = (80, 235, 190)
            cv2.circle(out, (x, y), radius, color, -1, cv2.LINE_AA)
    return out


def bgr_frame_to_qpixmap(
    frame_bgr: np.ndarray,
    landmarks: Optional[np.ndarray] = None,
    target_size: Optional[tuple[int, int]] = None,
) -> QPixmap:
    """Convierte un fotograma BGR de OpenCV (con landmarks opcionales) a `QPixmap`."""
    img = (
        draw_landmarks_on_bgr(frame_bgr, landmarks)
        if landmarks is not None
        else frame_bgr
    )
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    bytes_per_line = ch * w
    qimg = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888).copy()
    pix = QPixmap.fromImage(qimg)
    if target_size is not None:
        tw, th = target_size
        pix = pix.scaled(tw, th, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return pix
