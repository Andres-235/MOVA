"""Paleta oscura unificada de MOVA (design_reference.html), métricas y utilidades de imagen."""

from __future__ import annotations

from dataclasses import dataclass
import inspect
from pathlib import Path
import re
import tempfile
from typing import Optional

import cv2
import numpy as np
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QImage, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QFrame, QScrollArea, QStackedWidget, QWidget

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
    sidebar_width: int = 232
    sidebar_collapsed_width: int = 68
    page_max_width: int = 1240
    page_margin_x: int = 32
    page_margin_y: int = 28
    overlay_width: int = 296
    overlay_height: int = 292
    overlay_cam_width: int = 280
    overlay_cam_height: int = 186
    overlay_default_x: int = 18
    overlay_default_y: int = 18


LAYOUT = LayoutMetrics()

# Paleta dual de MOVA (Oscuro / Claro) con actualización dinámica de `COLORS`
DARK_COLORS: dict[str, str] = {
    "theme": "dark",
    "bg_root": "#0F1117",
    "bg_app": "#0F1117",
    "bg_surface": "#161A23",
    "bg_card": "#161A23",
    "bg_elevated": "#1E2430",
    "bg_card_hover": "#252B3B",
    "border": "#2A2F3A",
    "border_strong": "#3A4150",
    "text_primary": "#F3F4F6",
    "text_secondary": "#C5CBD8",
    "text_muted": "#9CA3AF",
    "accent": "#0A84FF",
    "accent_hover": "#2997FF",
    "accent_dark": "#006FE0",
    "accent_soft": "rgba(10, 132, 255, 0.16)",
    "purple": "#0A84FF",
    "success": "#30D158",
    "success_bg": "rgba(48, 209, 88, 0.16)",
    "warning": "#FF9F0A",
    "warning_bg": "rgba(255, 159, 10, 0.16)",
    "danger": "#FF453A",
    "danger_bg": "rgba(255, 69, 58, 0.16)",
    "disabled_bg": "#1E222D",
    "disabled_border": "#2A2F3A",
    "disabled_text": "#6B7280",
    "input_disabled_bg": "#13161F",
    "input_disabled_text": "#5B6375",
    "btn_hover_bg": "#252A38",
    "primary_focus_border": "#FFFFFF",
    "checkbox_border": "#64748B",
    "success_btn_text": "#07190D",
    "text_on_accent": "#FFFFFF",
    "success_text": "#30D158",
    "warning_text": "#FF9F0A",
    "danger_text": "#FF453A",
    "continue_grad_0": "#171D2B",
    "continue_grad_1": "#162235",
    "console_prototipo": "#10B981",
    "console_atari2600": "#EC4899",
    "console_nes": "#EF4444",
    "console_snes": "#6366F1",
    "console_genesis": "#3B82F6",
}

LIGHT_COLORS: dict[str, str] = {
    "theme": "light",
    "bg_root": "#F4F6FA",
    "bg_app": "#F4F6FA",
    "bg_surface": "#FFFFFF",
    "bg_card": "#FFFFFF",
    "bg_elevated": "#E9EEF6",
    "bg_card_hover": "#DCE4F0",
    "border": "#D0D7E2",
    "border_strong": "#B6C2D4",
    "text_primary": "#111827",
    "text_secondary": "#374151",
    "text_muted": "#4B5563",
    "accent": "#0066CC",
    "accent_hover": "#0052A3",
    "accent_dark": "#00478F",
    "accent_soft": "rgba(0, 102, 204, 0.12)",
    "purple": "#0066CC",
    "success": "#16A34A",
    "success_bg": "rgba(22, 163, 74, 0.14)",
    "warning": "#D97706",
    "warning_bg": "rgba(217, 119, 6, 0.14)",
    "danger": "#DC2626",
    "danger_bg": "rgba(220, 38, 38, 0.12)",
    "disabled_bg": "#E5E9F0",
    "disabled_border": "#D0D7E2",
    "disabled_text": "#9CA3AF",
    "input_disabled_bg": "#EEF2F7",
    "input_disabled_text": "#9CA3AF",
    "btn_hover_bg": "#DCE4F0",
    "primary_focus_border": "#111827",
    "checkbox_border": "#64748B",
    "success_btn_text": "#FFFFFF",
    "text_on_accent": "#FFFFFF",
    "success_text": "#15803D",
    "warning_text": "#B45309",
    "danger_text": "#B91C1C",
    "continue_grad_0": "#EBF2FC",
    "continue_grad_1": "#E2ECFA",
    "console_prototipo": "#059669",
    "console_atari2600": "#DB2777",
    "console_nes": "#DC2626",
    "console_snes": "#4F46E5",
    "console_genesis": "#2563EB",
}

# Diccionario mutable compartido: se actualiza en caliente al alternar de tema
COLORS: dict[str, str] = dict(DARK_COLORS)
_CURRENT_THEME_MODE: str = "system"
_ACTIVE_RESOLVED_THEME: str = "dark"


def detect_system_theme() -> str:
    """Detecta el esquema de color del SO (`'light'` si `Qt.ColorScheme.Light`, `'dark'` si no)."""
    try:
        hints = QGuiApplication.styleHints()
        if hints is not None and hasattr(hints, "colorScheme"):
            scheme = hints.colorScheme()
            if hasattr(Qt, "ColorScheme") and scheme == Qt.ColorScheme.Light:
                return "light"
    except Exception:
        pass
    return "dark"


def resolve_theme_mode(theme_mode: str = "system") -> str:
    """Resuelve `'system' | 'dark' | 'light'` al tema efectivo (`'light'` o `'dark'`)."""
    mode = str(theme_mode or "system").strip().lower()
    if mode == "light":
        return "light"
    if mode == "dark":
        return "dark"
    return detect_system_theme()


def get_active_theme() -> str:
    """Devuelve el tema efectivo activo actualmente (`'light'` o `'dark'`)."""
    return "light" if COLORS.get("theme") == "light" else "dark"


def get_theme_palette(theme_mode: str = "system") -> dict[str, str]:
    """Devuelve `LIGHT_COLORS` o `DARK_COLORS` según el modo solicitado."""
    return LIGHT_COLORS if resolve_theme_mode(theme_mode) == "light" else DARK_COLORS

# Iconos vectoriales limpios estilo Lucide (atribución licencia ISC: https://lucide.dev)
SVG_ICONS: dict[str, str] = {
    "menu_toggle": (
        '<line x1="4" y1="6" x2="20" y2="6"/>'
        '<line x1="4" y1="12" x2="20" y2="12"/>'
        '<line x1="4" y1="18" x2="20" y2="18"/>'
    ),
    "home": (
        '<path d="M3 10.5L12 3l9 7.5"/>'
        '<path d="M5 9.5V20a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9.5"/>'
        '<path d="M9 21v-6h6v6"/>'
    ),
    "library": (
        '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>'
    ),
    "favorites": (
        '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3'
        'c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5'
        'c0 2.3 1.5 4.05 3 5.5l7 7Z"/>'
    ),
    "sliders": (
        '<line x1="4" y1="21" x2="4" y2="14"/>'
        '<line x1="4" y1="10" x2="4" y2="3"/>'
        '<line x1="12" y1="21" x2="12" y2="12"/>'
        '<line x1="12" y1="8" x2="12" y2="3"/>'
        '<line x1="20" y1="21" x2="20" y2="16"/>'
        '<line x1="20" y1="12" x2="20" y2="3"/>'
        '<line x1="2" y1="14" x2="6" y2="14"/>'
        '<line x1="10" y1="8" x2="14" y2="8"/>'
        '<line x1="18" y1="16" x2="22" y2="16"/>'
    ),
    "activity": '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    "bar_chart": (
        '<line x1="18" y1="20" x2="18" y2="10"/>'
        '<line x1="12" y1="20" x2="12" y2="4"/>'
        '<line x1="6" y1="20" x2="6" y2="14"/>'
    ),
    "settings": (
        '<circle cx="12" cy="12" r="3"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83'
        'l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0'
        'v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06'
        'a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82'
        'a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9'
        'a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06'
        'a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09'
        'a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06'
        'a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9'
        'a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"/>'
    ),
    "user": (
        '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/>'
        '<circle cx="12" cy="7" r="4"/>'
    ),
    "logout": (
        '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/>'
        '<polyline points="16 17 21 12 16 7"/>'
        '<line x1="21" y1="12" x2="9" y2="12"/>'
    ),
    "chevron_right": '<polyline points="9 18 15 12 9 6"/>',
    "chevron_down": '<polyline points="6 9 12 15 18 9"/>',
    "more_horizontal": (
        '<circle cx="12" cy="12" r="1"/>'
        '<circle cx="19" cy="12" r="1"/>'
        '<circle cx="5" cy="12" r="1"/>'
    ),
    "eye": (
        '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/>'
        '<circle cx="12" cy="12" r="3"/>'
    ),
    "eye_off": (
        '<path d="M9.88 9.88a3 3 0 1 0 4.24 4.24"/>'
        '<path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"/>'
        '<path d="M6.61 6.61A13.526 13.526 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/>'
        '<line x1="2" y1="2" x2="22" y2="22"/>'
    ),
}


_SVG_ICON_CACHE: dict[tuple[str, str, int, float], QIcon] = {}


def render_svg_icon(svg_body: str, color: str = "#E5E7EB", size: int = 20) -> QIcon:
    """Renderiza un icono SVG vectorial estilo Lucide (ISC) en HiDPI (`2x`/`3x`).

    Acepta tanto una clave de `SVG_ICONS` como trazos SVG directos.
    """
    app = QApplication.instance()
    screen_dpr = 2.0
    if app is not None and app.primaryScreen() is not None:
        screen_dpr = float(app.primaryScreen().devicePixelRatio())
    cache_key = (svg_body, color, int(size), screen_dpr)
    cached_icon = _SVG_ICON_CACHE.get(cache_key)
    if cached_icon is not None:
        return cached_icon

    body = SVG_ICONS.get(svg_body, svg_body)
    if "<svg" in body:
        svg_xml = body
    else:
        svg_xml = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
            'viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round">'
            f"{body}</svg>"
        )

    renderer = QSvgRenderer(QByteArray(svg_xml.encode("utf-8")))
    icon = QIcon()
    scale_factors = (2, 3) if screen_dpr <= 2.0 else (3, 2)

    for dpr in scale_factors:
        px = max(1, int(size * dpr))
        pixmap = QPixmap(px, px)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing, True)
        renderer.render(painter)
        painter.end()
        pixmap.setDevicePixelRatio(float(dpr))
        icon.addPixmap(pixmap)
    _SVG_ICON_CACHE[cache_key] = icon
    return icon


# Siluetas vectoriales originales y minimalistas de mandos por consola (arte propio MIT-safe)
CONSOLE_SILHOUETTE_SVGS: dict[str, str] = {
    "atari2600": (
        '<rect x="14" y="21" width="36" height="15" rx="3.5" fill="none" stroke="{color}" stroke-width="2.2"/>'
        '<circle cx="21" cy="27" r="2.6" fill="{color}"/>'
        '<circle cx="35" cy="28" r="4.5" fill="none" stroke="{color}" stroke-width="2"/>'
        '<line x1="35" y1="24" x2="35" y2="11" stroke="{color}" stroke-width="3.2" stroke-linecap="round"/>'
        '<circle cx="35" cy="8.5" r="3.8" fill="{color}"/>'
    ),
    "nes": (
        '<rect x="5" y="9" width="54" height="24" rx="4" fill="none" stroke="{color}" stroke-width="2.2"/>'
        '<path d="M16 15v12M10 21h12" stroke="{color}" stroke-width="3.4" stroke-linecap="round"/>'
        '<line x1="27" y1="24" x2="31" y2="24" stroke="{color}" stroke-width="2.2" stroke-linecap="round"/>'
        '<line x1="34" y1="24" x2="38" y2="24" stroke="{color}" stroke-width="2.2" stroke-linecap="round"/>'
        '<circle cx="45" cy="23" r="3" fill="{color}"/>'
        '<circle cx="52.5" cy="20" r="3" fill="{color}"/>'
    ),
    "snes": (
        '<path d="M18 11h28a10 10 0 0 1 0 20H41l-4-3H27l-4 3h-5a10 10 0 0 1 0-20Z" '
        'fill="none" stroke="{color}" stroke-width="2.2" stroke-linejoin="round"/>'
        '<path d="M17 16v10M12 21h10" stroke="{color}" stroke-width="3" stroke-linecap="round"/>'
        '<line x1="28" y1="22.5" x2="31" y2="20" stroke="{color}" stroke-width="2" stroke-linecap="round"/>'
        '<line x1="33.5" y1="22.5" x2="36.5" y2="20" stroke="{color}" stroke-width="2" stroke-linecap="round"/>'
        '<circle cx="47" cy="16.5" r="2.1" fill="{color}"/>'
        '<circle cx="47" cy="25.5" r="2.1" fill="{color}"/>'
        '<circle cx="42.5" cy="21" r="2.1" fill="{color}"/>'
        '<circle cx="51.5" cy="21" r="2.1" fill="{color}"/>'
    ),
    "genesis": (
        '<path d="M18 9c8-2 20-2 28 0 7 2 12 8 11 16-1 6-6 9-11 7l-6-3H24l-6 3'
        'c-5 2-10-1-11-7-1-8 4-14 11-16Z" fill="none" stroke="{color}" stroke-width="2.2" stroke-linejoin="round"/>'
        '<circle cx="19" cy="20" r="5.2" fill="none" stroke="{color}" stroke-width="2"/>'
        '<path d="M19 16.5v7M15.5 20h7" stroke="{color}" stroke-width="2.2" stroke-linecap="round"/>'
        '<circle cx="40" cy="23.5" r="2.1" fill="{color}"/>'
        '<circle cx="45.5" cy="21.5" r="2.1" fill="{color}"/>'
        '<circle cx="51" cy="19.5" r="2.1" fill="{color}"/>'
        '<circle cx="41.5" cy="17.5" r="1.5" fill="{color}" opacity="0.75"/>'
        '<circle cx="46.5" cy="16" r="1.5" fill="{color}" opacity="0.75"/>'
        '<circle cx="51.5" cy="14.5" r="1.5" fill="{color}" opacity="0.75"/>'
    ),
    "prototipo": (
        '<rect x="8" y="8" width="48" height="26" rx="7" fill="none" stroke="{color}" stroke-width="2.2"/>'
        '<path d="M20 14.5v13M13.5 21h13" stroke="{color}" stroke-width="3.4" stroke-linecap="round"/>'
        '<circle cx="44" cy="17.5" r="3.4" fill="{color}"/>'
        '<circle cx="38" cy="26" r="2.6" fill="none" stroke="{color}" stroke-width="2.2"/>'
    ),
}


def render_console_silhouette_pixmap(
    console_id: str,
    width: int = 60,
    height: int = 38,
    color: str = "#FFFFFF",
) -> QPixmap:
    """Renderiza la silueta SVG minimalista del mando de la consola en HiDPI."""
    cid = (console_id or "prototipo").strip().lower()
    body = CONSOLE_SILHOUETTE_SVGS.get(cid, CONSOLE_SILHOUETTE_SVGS["prototipo"]).format(
        color=color
    )
    svg_xml = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="40" viewBox="0 0 64 40">'
        f"{body}</svg>"
    )
    renderer = QSvgRenderer(QByteArray(svg_xml.encode("utf-8")))
    app = QApplication.instance()
    dpr = 2.0
    if app is not None and app.primaryScreen() is not None:
        dpr = max(2.0, min(3.0, float(app.primaryScreen().devicePixelRatio())))
    pixmap = QPixmap(max(1, int(width * dpr)), max(1, int(height * dpr)))
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


_ROM_EXT_RE = re.compile(
    r"\.(?:a26|nes|sfc|smc|md|bin|gen|rom|zip|7z|gb|gba|gbc|sms|gg)$",
    re.IGNORECASE,
)
_REGION_TOKENS: frozenset[str] = frozenset(
    {"ntsc", "pal", "usa", "eur", "europe", "jpn", "japan", "world"}
)
_UPPER_ACRONYMS: frozenset[str] = frozenset(
    {"ii", "iii", "iv", "vi", "vii", "nes", "snes", "hd", "3d", "2d", "dx", "ex", "vs", "tv", "rpg"}
)


def format_rom_title(raw_name: str) -> str:
    """Convierte nombres crudos de ROM (`sheepitup_ntsc`, `pacman_2600.a26`) en títulos legibles."""
    cleaned = _ROM_EXT_RE.sub("", str(raw_name or "").strip())
    if not cleaned:
        return "Juego sin título"

    # Normalizar guiones bajos y guiones separadores sin romper paréntesis ya existentes
    cleaned = cleaned.replace("_", " ")
    cleaned = re.sub(r"(?<=\w)-(?=\w)", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    tokens = cleaned.split(" ")
    words: list[str] = []
    tags: list[str] = []

    for tok in tokens:
        if tok.startswith("(") and tok.endswith(")") and len(tok) > 2:
            inner = tok[1:-1].strip()
            tags.append(f"({inner.upper() if inner.lower() in _REGION_TOKENS else inner})")
            continue
        low = tok.lower()
        if low in _REGION_TOKENS:
            tags.append(f"({low.upper()})")
        elif low in _UPPER_ACRONYMS:
            words.append(low.upper())
        elif tok.isdigit():
            words.append(tok)
        elif any(c.isupper() for c in tok[1:]):
            # Conservar camelCase/siglas mixtas existentes pero asegurar mayúscula inicial
            words.append(tok[0].upper() + tok[1:])
        else:
            words.append(tok.capitalize())

    base = " ".join(words).strip()
    if tags:
        return f"{base} {' '.join(tags)}".strip()
    return base or cleaned

# Degradados exactos de consolas según design_reference.html
CONSOLE_GRADIENTS: dict[str, tuple[str, str]] = {
    "atari2600": ("#db2777", "#500724"),
    "nes": ("#6b7280", "#1f2937"),
    "snes": ("#6d28d9", "#1e1b4b"),
    "genesis": ("#1d4ed8", "#0b1330"),
    "prototipo": ("#0f766e", "#052e2b"),
}


def console_accent_color(console_id: str) -> str:
    """Devuelve el color fijo adaptativo (Claro/Oscuro) de la consola indicada."""
    cid = str(console_id or "").strip().lower()
    key = f"console_{cid}"
    if key in COLORS:
        return COLORS[key]
    fallback = {
        "prototipo": "#059669" if get_active_theme() == "light" else "#10B981",
        "atari2600": "#DB2777" if get_active_theme() == "light" else "#EC4899",
        "nes": "#DC2626" if get_active_theme() == "light" else "#EF4444",
        "snes": "#4F46E5" if get_active_theme() == "light" else "#6366F1",
        "genesis": "#2563EB" if get_active_theme() == "light" else "#3B82F6",
    }
    return fallback.get(cid, COLORS["accent"])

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

_CHECKBOX_SVG_CONTENT: str = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" '
    'fill="none" stroke="#FFFFFF" stroke-width="3.2" stroke-linecap="round" '
    'stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>'
)


def _theme_cache_dir() -> Path:
    cache_dir = Path(tempfile.gettempdir()) / "mova_theme_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


def ensure_checkbox_svg() -> str:
    """Genera `mova_check.svg` en caché temporal y devuelve su ruta con barras normales (`/`) para QSS."""
    svg_path = _theme_cache_dir() / "mova_check.svg"
    try:
        if not svg_path.exists() or svg_path.read_text(encoding="utf-8") != _CHECKBOX_SVG_CONTENT:
            svg_path.write_text(_CHECKBOX_SVG_CONTENT, encoding="utf-8")
    except Exception:
        svg_path = Path(tempfile.gettempdir()) / "mova_check.svg"
        svg_path.write_text(_CHECKBOX_SVG_CONTENT, encoding="utf-8")
    return svg_path.as_posix()


def ensure_combo_arrow_svg(color: str, theme_key: str) -> str:
    """Genera el SVG de flecha para `QComboBox::down-arrow` en caché temporal y devuelve su ruta POSIX."""
    svg_xml = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="2.6" stroke-linecap="round" '
        'stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>'
    )
    svg_path = _theme_cache_dir() / f"mova_combo_arrow_{theme_key}.svg"
    try:
        if not svg_path.exists() or svg_path.read_text(encoding="utf-8") != svg_xml:
            svg_path.write_text(svg_xml, encoding="utf-8")
    except Exception:
        svg_path = Path(tempfile.gettempdir()) / f"mova_combo_arrow_{theme_key}.svg"
        svg_path.write_text(svg_xml, encoding="utf-8")
    return svg_path.as_posix()


def build_stylesheet(theme_mode: str = "system") -> str:
    """Construye la hoja de estilos QSS global para el tema resuelto (`dark` o `light`)."""
    p = get_theme_palette(theme_mode)
    check_svg_url = ensure_checkbox_svg()
    arrow_svg_url = ensure_combo_arrow_svg(p["text_secondary"], p["theme"])
    return f"""
QMainWindow, QDialog {{
    background-color: {p["bg_app"]};
    color: {p["text_primary"]};
    font-family: "Segoe UI", "Inter", Arial, sans-serif;
    font-size: 15px;
}}

QWidget#centralContainer, QStackedWidget#mainStack {{
    background-color: {p["bg_app"]};
}}

QWidget {{
    color: {p["text_primary"]};
    font-family: "Segoe UI", "Inter", Arial, sans-serif;
}}

QWidget[optionRow="true"] {{
    min-height: 44px;
}}

QFrame[card="true"] {{
    background-color: {p["bg_surface"]};
    border: 1px solid {p["border"]};
    border-radius: 14px;
}}

QFrame[panel="true"] {{
    background-color: {p["bg_surface"]};
    border: 1px solid {p["border"]};
    border-radius: 14px;
}}

QFrame[modalCard="true"] {{
    background-color: {p["bg_surface"]};
    border: 1px solid {p["border"]};
    border-radius: 20px;
}}

QLabel[role="hero"] {{
    font-size: 28px;
    font-weight: 800;
    color: {p["text_primary"]};
}}

QLabel[role="title"] {{
    font-size: 22px;
    font-weight: 700;
    color: {p["text_primary"]};
}}

QLabel[role="section"] {{
    font-size: 16px;
    font-weight: 700;
    color: {p["text_primary"]};
}}

QLabel[role="subtitle"] {{
    font-size: 13px;
    color: {p["text_muted"]};
}}

QLabel[role="muted"] {{
    font-size: 12.5px;
    color: {p["text_muted"]};
}}

QPushButton {{
    background-color: {p["bg_elevated"]};
    color: {p["text_primary"]};
    border: 2px solid transparent;
    border-radius: 10px;
    padding: 8px 14px;
    font-weight: 600;
    font-size: 14px;
    min-height: 20px;
}}

QPushButton:hover {{
    background-color: {p["btn_hover_bg"]};
    border-color: {p["border_strong"]};
}}

QPushButton:pressed {{
    background-color: {p["bg_app"]};
}}

QPushButton:focus {{
    border: 2px solid {p["accent"]};
}}

QPushButton:disabled {{
    background-color: {p["disabled_bg"]};
    border: 1px solid {p["disabled_border"]};
    color: {p["disabled_text"]};
}}

QPushButton[hideMenuIndicator="true"]::menu-indicator {{
    image: none;
    width: 0px;
    height: 0px;
}}

QPushButton[navBtn="true"], QPushButton[actionBtn="true"] {{
    min-height: 44px;
}}

QPushButton[variant="primary"] {{
    background-color: {p["accent"]};
    color: {p["text_on_accent"]};
    border: 2px solid {p["accent"]};
    font-weight: 700;
    min-height: 44px;
    padding: 8px 18px;
}}

QPushButton[variant="primary"]:hover {{
    background-color: {p["accent_hover"]};
    border-color: {p["accent_hover"]};
}}

QPushButton[variant="primary"]:focus {{
    border: 2px solid {p["primary_focus_border"]};
}}

QPushButton[variant="primary"]:disabled {{
    background-color: {p["disabled_bg"]};
    border: 1px solid {p["disabled_border"]};
    color: {p["disabled_text"]};
}}

QPushButton[variant="ghost"] {{
    background-color: transparent;
    color: {p["text_primary"]};
    border: 2px solid {p["border"]};
}}

QPushButton[variant="ghost"]:hover {{
    background-color: {p["bg_elevated"]};
    border-color: {p["accent"]};
}}

QPushButton[variant="ghost"]:focus {{
    border: 2px solid {p["accent"]};
}}

QPushButton[variant="link"] {{
    background-color: transparent;
    color: {p["accent"]};
    border: 2px solid transparent;
    padding: 4px 4px;
    font-weight: 600;
}}

QPushButton[variant="link"]:hover {{
    color: {p["accent_hover"]};
    text-decoration: underline;
}}

QPushButton[variant="link"]:focus {{
    border: 2px solid {p["accent"]};
}}

QPushButton[variant="success"] {{
    background-color: {p["success"]};
    color: {p["success_btn_text"]};
    border: 2px solid {p["success"]};
    font-weight: 700;
    min-height: 44px;
}}

QPushButton[variant="success"]:hover {{
    background-color: {p["success"]};
    border-color: {p["text_primary"]};
}}

QPushButton[variant="danger"] {{
    background-color: transparent;
    color: {p["danger_text"]};
    border: 2px solid {p["border"]};
    font-weight: 600;
}}

QPushButton[variant="danger"]:hover {{
    background-color: {p["danger_bg"]};
    border-color: {p["danger"]};
}}

QPushButton[variant="danger"]:focus {{
    border: 2px solid {p["danger"]};
}}

QPushButton[variant="dangerSolid"] {{
    background-color: {p["danger"]};
    color: {p["text_on_accent"]};
    border: 2px solid {p["danger"]};
    font-weight: 700;
    min-height: 44px;
}}

QPushButton[variant="dangerSolid"]:hover {{
    background-color: {p["danger"]};
    border-color: {p["text_primary"]};
}}

QPushButton[variant="warning"] {{
    background-color: {p["warning_bg"]};
    color: {p["warning_text"]};
    border: 2px solid {p["warning"]};
    font-weight: 700;
}}

QPushButton[variant="warning"]:hover {{
    background-color: {p["warning_bg"]};
}}

QPushButton[variant="ghost"]:disabled,
QPushButton[variant="success"]:disabled,
QPushButton[variant="danger"]:disabled,
QPushButton[variant="dangerSolid"]:disabled,
QPushButton[variant="warning"]:disabled {{
    background-color: {p["disabled_bg"]};
    border: 1px solid {p["disabled_border"]};
    color: {p["disabled_text"]};
}}

QLineEdit, QComboBox {{
    background-color: {p["bg_elevated"]};
    color: {p["text_primary"]};
    border: 2px solid transparent;
    border-radius: 10px;
    padding: 8px 12px;
    min-height: 22px;
    font-size: 14px;
}}

QLineEdit:focus {{
    border: 2px solid {p["accent"]};
}}

QComboBox:hover {{
    border: 2px solid {p["border_strong"]};
}}

QLineEdit:disabled, QComboBox:disabled {{
    background-color: {p["input_disabled_bg"]};
    color: {p["input_disabled_text"]};
    border: 2px solid {p["border"]};
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    border: none;
    width: 28px;
}}

QComboBox::down-arrow {{
    image: url({arrow_svg_url});
    width: 14px;
    height: 14px;
}}

QComboBox QAbstractItemView {{
    background-color: {p["bg_surface"]};
    color: {p["text_primary"]};
    selection-background-color: {p["accent"]};
    selection-color: {p["text_on_accent"]};
    border: 1px solid {p["border"]};
    border-radius: 8px;
    padding: 4px;
}}

QCheckBox {{
    spacing: 10px;
    color: {p["text_primary"]};
    font-size: 14px;
    border: 2px solid transparent;
    border-radius: 8px;
    padding: 2px;
}}

QCheckBox:focus {{
    border: 2px solid {p["accent"]};
}}

QCheckBox::indicator {{
    width: 22px;
    height: 22px;
    border-radius: 6px;
    border: 2px solid {p["checkbox_border"]};
    background-color: {p["bg_surface"]};
}}

QCheckBox::indicator:hover {{
    border-color: {p["accent"]};
}}

QCheckBox::indicator:checked {{
    background-color: {p["accent"]};
    border: 2px solid {p["accent"]};
    image: url({check_svg_url});
}}

QCheckBox::indicator:disabled {{
    background-color: {p["disabled_bg"]};
    border-color: {p["disabled_border"]};
}}

QRadioButton {{
    spacing: 8px;
    color: {p["text_primary"]};
    font-size: 14px;
}}

QRadioButton::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 9px;
    border: 2px solid {p["border_strong"]};
    background-color: {p["bg_elevated"]};
}}

QRadioButton::indicator:checked {{
    background-color: {p["accent"]};
    border: 3px solid {p["bg_elevated"]};
}}

QProgressBar {{
    background-color: {p["bg_elevated"]};
    border: 1px solid {p["border"]};
    border-radius: 6px;
    text-align: center;
    color: {p["text_primary"]};
    font-weight: 600;
    font-size: 12px;
    min-height: 14px;
}}

QProgressBar::chunk {{
    background-color: {p["accent"]};
    border-radius: 5px;
}}

QSlider {{
    min-height: 26px;
    background: transparent;
}}

QSlider::groove:horizontal {{
    border: none;
    height: 6px;
    background: {p["bg_elevated"]};
    border-radius: 3px;
}}

QSlider::sub-page:horizontal {{
    background: {p["accent"]};
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    background: {p["accent"]};
    border: 2px solid {p["text_on_accent"]};
    width: 16px;
    height: 16px;
    margin: -7px 0;
    border-radius: 10px;
}}

QSlider::handle:focus {{
    background: {p["accent_hover"]};
    border: 2px solid {p["text_on_accent"]};
}}

QMenu {{
    background-color: {p["bg_surface"]};
    color: {p["text_primary"]};
    border: 1px solid {p["border"]};
    border-radius: 12px;
    padding: 6px;
    font-size: 14px;
}}

QMenu::item {{
    padding: 9px 14px;
    border-radius: 8px;
    min-height: 24px;
}}

QMenu::item:selected {{
    background-color: {p["bg_elevated"]};
    color: {p["text_primary"]};
}}

QMenu::separator {{
    height: 1px;
    background-color: {p["border"]};
    margin: 5px 8px;
}}

QScrollArea {{
    border: none;
    background-color: {p["bg_app"]};
}}

QScrollArea > QWidget#qt_scrollarea_viewport {{
    background-color: {p["bg_app"]};
    border: none;
}}

QWidget[scrollContent="true"] {{
    background-color: {p["bg_app"]};
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px 0;
}}

QScrollBar::handle:vertical {{
    background: {p["border_strong"]};
    border-radius: 4px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: {p["text_muted"]};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
}}

QScrollBar::handle:horizontal {{
    background: {p["border_strong"]};
    border-radius: 4px;
    min-width: 28px;
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QListWidget {{
    background-color: {p["bg_app"]};
    border: 1px solid {p["border"]};
    border-radius: 12px;
    padding: 6px;
}}

QListWidget::item {{
    padding: 9px 12px;
    border-radius: 9px;
    margin: 2px 0;
    color: {p["text_primary"]};
}}

QListWidget::item:hover {{
    background-color: {p["bg_elevated"]};
}}

QListWidget::item:selected {{
    background-color: {p["accent_soft"]};
    color: {p["text_primary"]};
    border: 1px solid {p["accent"]};
}}

QMessageBox {{
    background-color: {p["bg_surface"]};
}}

QMessageBox QLabel {{
    color: {p["text_primary"]};
}}

QInputDialog {{
    background-color: {p["bg_surface"]};
}}

QToolTip {{
    background-color: {p["bg_elevated"]};
    color: {p["text_primary"]};
    border: 1px solid {p["border_strong"]};
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 13px;
}}
"""


APP_STYLESHEET: str = build_stylesheet("dark")


def style_scroll_area(scroll: QScrollArea, content: Optional[QWidget] = None) -> None:
    """Aplica el fondo activo (`COLORS['bg_app']`) al `QScrollArea`, su `viewport()` y contenedor."""
    bg = COLORS["bg_app"]
    if scroll.property("_mova_scroll_bg") == bg:
        target = content if content is not None else scroll.widget()
        if target is None or target.property("_mova_scroll_bg") == bg or not target.property("scrollContent"):
            return
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setStyleSheet(
        f"QScrollArea {{ border: none; background-color: {bg}; }}"
    )
    scroll.setProperty("_mova_scroll_bg", bg)
    vp = scroll.viewport()
    if vp is not None:
        vp_name = vp.objectName() or "qt_scrollarea_viewport"
        vp.setObjectName(vp_name)
        vp.setStyleSheet(
            f"QWidget#{vp_name} {{ background-color: {bg}; border: none; }}"
        )
    target = content if content is not None else scroll.widget()
    if target is not None and (
        target.property("scrollContent")
        or (not target.styleSheet() and not target.property("panel") and not target.property("card"))
    ):
        target.setProperty("scrollContent", True)
        c_name = target.objectName() or "scrollContent"
        target.setObjectName(c_name)
        target.setStyleSheet(
            f"QWidget#{c_name} {{ background-color: {bg}; }}"
        )
        target.setProperty("_mova_scroll_bg", bg)


_APPLYING_APP_THEME: bool = False
_THEME_APPLY_SEQ: int = 0
_STYLESHEET_CACHE: dict[str, str] = {}
_APPLY_THEME_NO_REQ_ARGS_CACHE: dict[type, bool] = {}


def get_theme_apply_seq() -> int:
    """Devuelve el contador monotónico de aplicaciones globales de tema."""
    return _THEME_APPLY_SEQ


def get_active_stylesheet() -> str:
    """Devuelve la hoja QSS cacheada del tema activo."""
    resolved = get_active_theme()
    qss = _STYLESHEET_CACHE.get(resolved)
    if qss is None:
        qss = build_stylesheet(resolved)
        _STYLESHEET_CACHE[resolved] = qss
    return qss


def build_app_palette(theme_mode: Optional[str] = None) -> QPalette:
    """Construye una `QPalette` ligera sincronizada con la paleta activa (`COLORS`)."""
    p = get_theme_palette(theme_mode) if theme_mode is not None else COLORS
    pal = QPalette()
    bg_app = QColor(p["bg_app"])
    bg_surface = QColor(p["bg_surface"])
    bg_elevated = QColor(p["bg_elevated"])
    text_primary = QColor(p["text_primary"])
    text_muted = QColor(p["text_muted"])
    accent = QColor(p["accent"])
    text_on_accent = QColor(p["text_on_accent"])
    pal.setColor(QPalette.Window, bg_app)
    pal.setColor(QPalette.WindowText, text_primary)
    pal.setColor(QPalette.Base, bg_surface)
    pal.setColor(QPalette.AlternateBase, bg_elevated)
    pal.setColor(QPalette.ToolTipBase, bg_elevated)
    pal.setColor(QPalette.ToolTipText, text_primary)
    pal.setColor(QPalette.Text, text_primary)
    pal.setColor(QPalette.Button, bg_elevated)
    pal.setColor(QPalette.ButtonText, text_primary)
    pal.setColor(QPalette.Highlight, accent)
    pal.setColor(QPalette.HighlightedText, text_on_accent)
    pal.setColor(QPalette.PlaceholderText, text_muted)
    return pal


def apply_window_background_palette(widget: QWidget) -> None:
    """Actualiza el color de fondo de un contenedor raíz mediante `QPalette` sin repolish masivo."""
    pal = widget.palette()
    bg = QColor(COLORS["bg_app"])
    fg = QColor(COLORS["text_primary"])
    pal.setColor(QPalette.Window, bg)
    pal.setColor(QPalette.WindowText, fg)
    widget.setAutoFillBackground(True)
    widget.setPalette(pal)


def _can_call_apply_theme(widget: QWidget) -> bool:
    cls = type(widget)
    cached = _APPLY_THEME_NO_REQ_ARGS_CACHE.get(cls)
    if cached is not None:
        return cached
    fn = getattr(widget, "apply_theme", None)
    if not callable(fn):
        _APPLY_THEME_NO_REQ_ARGS_CACHE[cls] = False
        return False
    try:
        sig = inspect.signature(fn)
        has_required = any(
            param.default is inspect.Parameter.empty
            and param.kind
            in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.KEYWORD_ONLY,
            )
            for param in sig.parameters.values()
        )
        ok = not has_required
    except Exception:
        ok = False
    _APPLY_THEME_NO_REQ_ARGS_CACHE[cls] = ok
    return ok


def apply_theme_to_widget_tree(
    root: QWidget,
    *,
    defer_hidden_stack_pages: bool = True,
    apply_stylesheet: bool = False,
) -> None:
    """Aplica hoja de estilos, scrollareas y `apply_theme()` solo a la rama visible de `root`.

    En cualquier `QStackedWidget` encontrado (cuando `defer_hidden_stack_pages=True`),
    estiliza y repinta de inmediato únicamente `currentWidget()` y marca las demás páginas con
    `_theme_dirty = True` sin recorrer sus hijos ni ejecutar su `apply_theme()`.
    """
    qss = get_active_stylesheet() if apply_stylesheet else ""
    skipped_ids: set[int] = set()
    active_stack_pages: list[QWidget] = []
    stack_list: list[QWidget] = [root]
    visited: list[QWidget] = []

    while stack_list:
        w = stack_list.pop()
        if id(w) in skipped_ids:
            continue
        visited.append(w)
        if defer_hidden_stack_pages and isinstance(w, QStackedWidget):
            cur = w.currentWidget()
            for i in range(w.count()):
                pg = w.widget(i)
                if pg is not None and pg is not cur:
                    setattr(pg, "_theme_dirty", True)
                    skipped_ids.add(id(pg))
            if cur is not None:
                setattr(cur, "_theme_dirty", False)
                active_stack_pages.append(cur)
        children = [
            ch
            for ch in w.children()
            if isinstance(ch, QWidget) and id(ch) not in skipped_ids
        ]
        for ch in reversed(children):
            stack_list.append(ch)

    if apply_stylesheet:
        if active_stack_pages:
            apply_window_background_palette(root)
            for pg in active_stack_pages:
                pg.setStyleSheet(qss)
                setattr(pg, "_theme_qss_seq", _THEME_APPLY_SEQ)
        else:
            root.setStyleSheet(qss)
            setattr(root, "_theme_qss_seq", _THEME_APPLY_SEQ)

    for w in visited:
        if isinstance(w, QScrollArea):
            style_scroll_area(w)

    for w in visited:
        if w is root and root.inherits("QMainWindow"):
            continue
        if _can_call_apply_theme(w):
            try:
                w.apply_theme()
            except Exception:
                pass

    setattr(root, "_theme_dirty", False)
    root.update()


def apply_app_theme(
    app: Optional[QApplication],
    theme_mode: str = "system",
    *,
    target_window: Optional[QWidget] = None,
) -> str:
    """Resuelve `'system' | 'dark' | 'light'`, actualiza `COLORS` y repinta solo la vista activa.

    Para evitar el repolish global de Qt sobre vistas ocultas en `QStackedWidget` (> 1 s),
    aplica la hoja QSS únicamente a la vista activa (`currentWidget()`) y ventanas visibles,
    marcando las demás vistas en segundo plano con `_theme_dirty = True`.
    """
    global _CURRENT_THEME_MODE, _ACTIVE_RESOLVED_THEME, APP_STYLESHEET
    global _APPLYING_APP_THEME, _THEME_APPLY_SEQ
    normalized = str(theme_mode or "system").strip().lower()
    if normalized not in ("system", "dark", "light"):
        normalized = "system"
    resolved = resolve_theme_mode(normalized)
    palette = LIGHT_COLORS if resolved == "light" else DARK_COLORS
    COLORS.clear()
    COLORS.update(palette)
    _CURRENT_THEME_MODE = normalized
    _ACTIVE_RESOLVED_THEME = resolved

    qss = _STYLESHEET_CACHE.get(resolved)
    if qss is None:
        qss = build_stylesheet(resolved)
        _STYLESHEET_CACHE[resolved] = qss
    APP_STYLESHEET = qss
    _THEME_APPLY_SEQ += 1

    target_app = app if app is not None else QApplication.instance()
    if target_app is not None:
        if not _APPLYING_APP_THEME:
            _APPLYING_APP_THEME = True
            try:
                if target_window is not None:
                    if target_app.styleSheet():
                        target_app.setStyleSheet("")
                    apply_theme_to_widget_tree(
                        target_window,
                        defer_hidden_stack_pages=True,
                        apply_stylesheet=True,
                    )
                    setattr(target_window, "_theme_applied_seq", _THEME_APPLY_SEQ)
                    for top in target_app.topLevelWidgets():
                        if top is target_window or getattr(top, "_is_closed", False):
                            continue
                        if not top.isVisible() or type(top) is QFrame:
                            continue
                        apply_theme_to_widget_tree(
                            top,
                            defer_hidden_stack_pages=True,
                            apply_stylesheet=True,
                        )
                        setattr(top, "_theme_applied_seq", _THEME_APPLY_SEQ)
                else:
                    tops = [
                        t
                        for t in target_app.topLevelWidgets()
                        if not getattr(t, "_is_closed", False)
                    ]
                    has_stacked_window = any(
                        bool(top.findChildren(QStackedWidget))
                        for top in tops
                        if top.inherits("QMainWindow")
                    )
                    if not has_stacked_window:
                        target_app.setPalette(build_app_palette(resolved))
                        target_app.setStyleSheet(qss)
                    elif target_app.styleSheet():
                        target_app.setStyleSheet("")

                    for top in tops:
                        if type(top) is QFrame and not top.isVisible():
                            continue
                        if top.inherits("QMainWindow") or top.isVisible() or not has_stacked_window:
                            apply_theme_to_widget_tree(
                                top,
                                defer_hidden_stack_pages=True,
                                apply_stylesheet=has_stacked_window,
                            )
                            setattr(top, "_theme_applied_seq", _THEME_APPLY_SEQ)
                        else:
                            setattr(top, "_theme_dirty", True)
            finally:
                _APPLYING_APP_THEME = False
    return resolved


def tag_stylesheet(kind: str) -> str:
    """Devuelve estilos de chip informativo no clicable (`ok`, `no`, `in`, `ac`, `mu`)."""
    palette = {
        "ok": (COLORS["success_bg"], COLORS["success_text"]),
        "no": (COLORS["warning_bg"], COLORS["warning_text"]),
        "in": (COLORS["danger_bg"], COLORS["danger_text"]),
        "ac": (COLORS["accent_soft"], COLORS["accent"]),
        "mu": (COLORS["bg_elevated"], COLORS["text_muted"]),
    }
    bg, fg = palette.get(kind, palette["mu"])
    return (
        f"background-color: {bg}; color: {fg}; border: none; "
        "border-radius: 12px; padding: 0px 10px; "
        "min-height: 24px; max-height: 26px; font-size: 13px; font-weight: 600;"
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
    rgb = np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    h, w, _ch = rgb.shape
    bytes_per_line = int(rgb.strides[0])
    image = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
    qimg = image.copy()
    pix = QPixmap.fromImage(qimg)
    if target_size is not None:
        tw, th = target_size
        pix = pix.scaled(tw, th, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return pix
