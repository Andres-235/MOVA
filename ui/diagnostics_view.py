"""Vista Diagnóstico fiel a design_reference.html conectada a VisionService y DatabaseManager reales."""

from __future__ import annotations

import re
from typing import Optional

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from catalog.consolas import get_controller_profile
from core.platform import CheckStatus, EnvironmentReport
from database.connection import DatabaseStatus
from input.manager import ActionState
from recognition.quality import ImageQualityResult, make_quality_config
from recognition.storage import CalibrationProfile
from ui.theme.layout import (
    COLORS,
    CONSOLE_DISPLAY_TITLES,
    bgr_frame_to_qpixmap,
    style_scroll_area,
    tag_stylesheet,
)

_RAM_GB_FREE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*gb\s*(?:libre|libres|disponible|disponibles|free)",
    re.IGNORECASE,
)
_RAM_FREE_GB_RE = re.compile(
    r"(?:libre|libres|disponible|disponibles|free)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*gb",
    re.IGNORECASE,
)
_RAM_MB_FREE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*mb\s*(?:libre|libres|disponible|disponibles|free)",
    re.IGNORECASE,
)
_RAM_FREE_MB_RE = re.compile(
    r"(?:libre|libres|disponible|disponibles|free)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*mb",
    re.IGNORECASE,
)
_RAM_SLASH_GB_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:gb)?\s*/\s*\d+(?:\.\d+)?\s*gb",
    re.IGNORECASE,
)


def _extract_free_ram_gb(title: str, summary: str, detail: str) -> Optional[float]:
    """Extrae la RAM libre en GB desde un chequeo de entorno si corresponde a memoria."""
    t_low = str(title or "").lower()
    if "ram" not in t_low and "memoria" not in t_low:
        return None
    blob = f"{summary or ''} {detail or ''}".replace(",", ".")
    for pattern in (_RAM_GB_FREE_RE, _RAM_FREE_GB_RE):
        m = pattern.search(blob)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
    for pattern in (_RAM_MB_FREE_RE, _RAM_FREE_MB_RE):
        m = pattern.search(blob)
        if m:
            try:
                return float(m.group(1)) / 1024.0
            except ValueError:
                pass
    m = _RAM_SLASH_GB_RE.search(blob)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            pass
    return None


def _bar_style_idle() -> str:
    return (
        f"QProgressBar {{ background-color: {COLORS['bg_elevated']}; "
        f"border: 1px solid {COLORS['border']}; border-radius: 5px; text-align: center; "
        f"color: {COLORS['text_primary']}; font-weight: 700; min-height: 16px; }} "
        f"QProgressBar::chunk {{ background-color: {COLORS['accent']}; border-radius: 4px; }}"
    )


def _bar_style_active() -> str:
    return (
        f"QProgressBar {{ background-color: {COLORS['success_bg']}; "
        f"border: 1px solid {COLORS['success']}; border-radius: 5px; text-align: center; "
        f"color: {COLORS['text_primary']}; font-weight: 800; min-height: 16px; }} "
        f"QProgressBar::chunk {{ background-color: {COLORS['success']}; border-radius: 4px; }}"
    )


def _quality_bar_style() -> str:
    return (
        f"QProgressBar {{ background-color: {COLORS['bg_elevated']}; "
        f"border: 1px solid {COLORS['border']}; border-radius: 4px; "
        "max-height: 8px; min-height: 8px; } "
        f"QProgressBar::chunk {{ background-color: {COLORS['accent']}; border-radius: 3px; }}"
    )


class DiagnosticsView(QWidget):
    """Diagnóstico en tiempo real: estado general, cámara, almacenamiento local SQLite y probador de gestos."""

    back_requested = Signal()
    recheck_requested = Signal()
    laptop_mode_toggled = Signal(bool)
    live_tester_toggled = Signal(bool)
    sensitivity_changed = Signal(float)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._laptop_mode: bool = True
        self._tester_running: bool = False
        self._active_profile: Optional[CalibrationProfile] = None
        self._threshold: float = 0.55
        self._bar_rows: dict[str, tuple[QProgressBar, QLabel, QFrame, QLabel]] = {}
        self._bar_title_labels: dict[str, QLabel] = {}
        self._bar_active_flags: dict[str, bool] = {}
        self._stat_rows: list[tuple[QFrame, QLabel, QLabel, QLabel]] = []
        self._dot_tokens: dict[QLabel, str] = {}
        self._qrows: list[tuple[QLabel, QLabel, QProgressBar]] = []
        self._db_cards: list[tuple[QFrame, QLabel, QLabel, QLabel, QLabel]] = []
        self._check_rows: list[tuple[QFrame, QLabel, str, QLabel, Optional[QLabel], bool]] = []
        self._summary_state: str = "pending"
        self._live_face_state: str = "idle"
        self._db_tag_kind: str = "ok"
        self._sq_tag_kind: str = "ok"
        self._pg_tag_kind: str = "ac"
        self._bright_ok: Optional[bool] = None
        self._sharp_ok: Optional[bool] = None
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        self._scroll = scroll
        content = QWidget(scroll)
        self._content = content
        root = QVBoxLayout(content)
        root.setContentsMargins(32, 24, 32, 32)
        root.setSpacing(16)

        # Cabecera: ‹ Volver + Diagnóstico + almacenamiento local + Volver a comprobar
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self.btn_back = QPushButton("‹ Volver")
        self.btn_back.setCursor(Qt.PointingHandCursor)
        self.btn_back.clicked.connect(self.back_requested.emit)
        hdr.addWidget(self.btn_back)

        lbl_h = QLabel("Diagnóstico")
        lbl_h.setProperty("role", "hero")
        hdr.addWidget(lbl_h)
        hdr.addStretch()

        self.lbl_db_status = QLabel("Almacenamiento local SQLite")
        self.lbl_db_status.setStyleSheet(tag_stylesheet("ok"))
        hdr.addWidget(self.lbl_db_status)

        btn_recheck = QPushButton("Volver a comprobar")
        btn_recheck.setProperty("variant", "ghost")
        btn_recheck.setCursor(Qt.PointingHandCursor)
        btn_recheck.clicked.connect(self.recheck_requested.emit)
        hdr.addWidget(btn_recheck)
        root.addLayout(hdr)

        # Banner resumen claro de estado general en la parte superior (antes de la lista técnica)
        self.summary_banner = QFrame(content)
        self.summary_banner.setObjectName("diagSummaryBanner")
        sb_lay = QHBoxLayout(self.summary_banner)
        sb_lay.setContentsMargins(16, 14, 16, 14)
        sb_lay.setSpacing(12)

        self.lbl_summary_badge = QLabel("VERIFICANDO", self.summary_banner)
        self.lbl_summary_badge.setFixedHeight(26)
        self.lbl_summary_badge.setAlignment(Qt.AlignCenter)
        self.lbl_summary_badge.setFocusPolicy(Qt.NoFocus)
        sb_lay.addWidget(self.lbl_summary_badge, alignment=Qt.AlignVCenter)

        sb_txt = QVBoxLayout()
        sb_txt.setContentsMargins(0, 0, 0, 0)
        sb_txt.setSpacing(2)

        self.lbl_summary_headline = QLabel("Comprobando estado general del equipo…", self.summary_banner)
        sb_txt.addWidget(self.lbl_summary_headline)

        self.lbl_summary = QLabel("Ejecutando diagnóstico local...", self.summary_banner)
        self.lbl_summary.setWordWrap(True)
        sb_txt.addWidget(self.lbl_summary)
        sb_lay.addLayout(sb_txt, stretch=1)
        self._apply_summary_style()
        root.addWidget(self.summary_banner)

        # --- Dos columnas principales (.two): Cámara (izq) + Almacenamiento y entorno (der) ---
        two = QHBoxLayout()
        two.setSpacing(16)

        # Columna izquierda: Cámara real, FPS, latencia, brillo, nitidez y modo portátil (sin duplicados)
        cam_panel = QFrame(content)
        cam_panel.setProperty("panel", True)
        cv = QVBoxLayout(cam_panel)
        cv.setContentsMargins(20, 18, 20, 18)
        cv.setSpacing(10)

        lbl_ct = QLabel("Cámara")
        lbl_ct.setProperty("role", "section")
        cv.addWidget(lbl_ct)

        self.lbl_live_camera = QLabel("Pulsa «Iniciar probador en vivo» para ver la cámara real")
        self.lbl_live_camera.setAlignment(Qt.AlignCenter)
        self.lbl_live_camera.setFixedSize(380, 260)
        self.lbl_live_camera.setWordWrap(True)
        self.lbl_live_camera.setStyleSheet(
            f"background-color: {COLORS['bg_elevated']}; border: 1px solid {COLORS['border']}; "
            f"border-radius: 14px; color: {COLORS['text_secondary']}; font-size: 12.5px;"
        )
        cv.addWidget(self.lbl_live_camera, alignment=Qt.AlignCenter)

        self.lbl_live_face_status = QLabel("Estado: probador detenido")
        self.lbl_live_face_status.setAlignment(Qt.AlignCenter)
        self.lbl_live_face_status.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12px; font-weight: 600;"
        )
        cv.addWidget(self.lbl_live_face_status)

        # Métricas en vivo (solo FPS y latencia; Brillo y Nitidez tienen una única instancia abajo)
        self.lbl_stat_fps, self.dot_fps = self._add_stat_row(cv, "Cámara integrada", "-- fps")
        self.lbl_stat_lat, self.dot_lat = self._add_stat_row(cv, "Latencia gestos → tecla", "-- ms")

        # Instancia única de Brillo y Nitidez con barra visual y umbral activo
        self.lbl_bright_bar_val = QLabel("--")
        self.bar_brightness = QProgressBar()
        self.bar_brightness.setRange(0, 255)
        self.bar_brightness.setTextVisible(False)
        self.bar_brightness.setFixedHeight(8)
        self.bar_brightness.setStyleSheet(_quality_bar_style())
        bright_lay, self._lbl_bright_title = self._make_qrow(
            "Brillo (35–235)", self.lbl_bright_bar_val, self.bar_brightness
        )
        cv.addLayout(bright_lay)

        self.lbl_sharp_bar_val = QLabel("--")
        self.bar_sharpness = QProgressBar()
        self.bar_sharpness.setRange(0, 100)
        self.bar_sharpness.setTextVisible(False)
        self.bar_sharpness.setFixedHeight(8)
        self.bar_sharpness.setStyleSheet(_quality_bar_style())
        sharp_lay, self._lbl_sharp_title = self._make_qrow(
            "Nitidez (≥ 5,0)", self.lbl_sharp_bar_val, self.bar_sharpness
        )
        cv.addLayout(sharp_lay)

        # Instancia única del control Modo portátil
        self.chk_laptop_mode = QCheckBox("Modo portátil (webcam integrada, nitidez mín. 5,0)")
        self.chk_laptop_mode.setChecked(True)
        self.chk_laptop_mode.setCursor(Qt.PointingHandCursor)
        self.chk_laptop_mode.toggled.connect(self._on_laptop_toggled)
        cv.addWidget(self.chk_laptop_mode)

        self.lbl_quality_info = QLabel("Esperando lectura en vivo de cámara...")
        self.lbl_quality_info.setWordWrap(True)
        self.lbl_quality_info.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        cv.addWidget(self.lbl_quality_info)

        two.addWidget(cam_panel, stretch=1)

        # Columna derecha: Almacenamiento local SQLite + sincronización de cuenta + entorno local
        db_panel = QFrame(content)
        db_panel.setProperty("panel", True)
        self._db_panel = db_panel
        dv = QVBoxLayout(db_panel)
        dv.setContentsMargins(20, 18, 20, 18)
        dv.setSpacing(10)

        lbl_dt = QLabel("Almacenamiento")
        lbl_dt.setProperty("role", "section")
        dv.addWidget(lbl_dt)

        lbl_dsub = QLabel(
            "Tu cuenta y tus configuraciones se guardan de forma local en este equipo."
        )
        lbl_dsub.setProperty("role", "subtitle")
        lbl_dsub.setWordWrap(True)
        dv.addWidget(lbl_dsub)

        # Tarjetas claras orientadas al jugador (sin menciones a PostgreSQL)
        self.sq_card, self.lbl_sq_sub, self.lbl_sq_tag = self._make_db_card(
            "💾", "Almacenamiento local SQLite", "data/mova_local.db · activo en este equipo", "Activo", "ok"
        )
        self.pg_card, self.lbl_pg_sub, self.lbl_pg_tag = self._make_db_card(
            "🔄", "Sincronización de cuenta", "Guardado local automático en este equipo", "Local", "ac"
        )
        dv.addWidget(self.sq_card)
        dv.addWidget(self.pg_card)

        self.lbl_sum_account, _ = self._add_stat_row(dv, "Cuenta activa", "Jugador principal")
        self.lbl_sum_cfgs, _ = self._add_stat_row(dv, "Configuraciones guardadas", "0")
        self.lbl_sum_stats, _ = self._add_stat_row(dv, "Conteo local de partidas", "Activado")
        self.lbl_sum_telem, self.dot_telem = self._add_stat_row(dv, "Telemetría externa", "Desactivada")

        lbl_hw = QLabel("Comprobación de entorno local")
        self._lbl_hw = lbl_hw
        lbl_hw.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12px; font-weight: 700; padding-top: 6px;"
        )
        dv.addWidget(lbl_hw)

        self.checks_container = QVBoxLayout()
        self.checks_container.setSpacing(6)
        dv.addLayout(self.checks_container)
        dv.addStretch(1)

        two.addWidget(db_panel, stretch=1)
        root.addLayout(two)

        # --- Panel inferior completo: Probador de gestos en vivo (.gest) ---
        tester_card = QFrame(content)
        tester_card.setProperty("panel", True)
        tv = QVBoxLayout(tester_card)
        tv.setContentsMargins(20, 18, 20, 18)
        tv.setSpacing(12)

        t_hdr = QHBoxLayout()
        t_col = QVBoxLayout()
        t_col.setSpacing(2)
        t_title = QLabel("Probador de gestos en vivo")
        t_title.setProperty("role", "section")
        t_col.addWidget(t_title)
        t_sub = QLabel(
            "Haz un gesto frente a la cámara: la barra muestra la confianza por botón (sin inyectar teclas al sistema)."
        )
        t_sub.setProperty("role", "subtitle")
        t_col.addWidget(t_sub)
        t_hdr.addLayout(t_col, stretch=1)

        self.lbl_tester_profile = QLabel("Sin configuración activa")
        self.lbl_tester_profile.setStyleSheet(tag_stylesheet("mu"))
        t_hdr.addWidget(self.lbl_tester_profile)

        self.btn_toggle_tester = QPushButton("Iniciar probador en vivo")
        self.btn_toggle_tester.setProperty("variant", "primary")
        self.btn_toggle_tester.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_tester.clicked.connect(self._on_toggle_tester_clicked)
        t_hdr.addWidget(self.btn_toggle_tester)
        tv.addLayout(t_hdr)

        sens_row = QHBoxLayout()
        sens_row.setSpacing(10)
        lbl_sens_title = QLabel("Sensibilidad (umbral de disparo):")
        self._lbl_sens_title = lbl_sens_title
        lbl_sens_title.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; font-weight: 600;"
        )
        sens_row.addWidget(lbl_sens_title)

        self.slider_tester_sens = QSlider(Qt.Horizontal)
        self.slider_tester_sens.setRange(20, 90)
        self.slider_tester_sens.setValue(int(round(self._threshold * 100)))
        self.slider_tester_sens.valueChanged.connect(self._on_sensitivity_slider_changed)
        sens_row.addWidget(self.slider_tester_sens, stretch=1)

        self.lbl_tester_sens_val = QLabel(f"{int(round(self._threshold * 100))}%")
        self.lbl_tester_sens_val.setFixedWidth(44)
        self.lbl_tester_sens_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_tester_sens_val.setStyleSheet(
            f"color: {COLORS['accent']}; font-size: 13px; font-weight: 700;"
        )
        sens_row.addWidget(self.lbl_tester_sens_val)
        tv.addLayout(sens_row)

        self.lbl_bars_hint = QLabel(
            "Activa o calibra una configuración para probar las barras de confianza por botón."
        )
        self.lbl_bars_hint.setWordWrap(True)
        self.lbl_bars_hint.setProperty("role", "subtitle")
        tv.addWidget(self.lbl_bars_hint)

        self._bars_grid_host = QWidget(tester_card)
        self._bars_grid = QGridLayout(self._bars_grid_host)
        self._bars_grid.setContentsMargins(0, 0, 0, 0)
        self._bars_grid.setSpacing(12)
        tv.addWidget(self._bars_grid_host)

        root.addWidget(tester_card)
        root.addStretch(1)

        self._refresh_threshold_label()
        scroll.setWidget(content)
        style_scroll_area(scroll, content)
        outer.addWidget(scroll)

    # ------------------------------------------------------------------
    # Tema dinámico y helpers de construcción visual
    # ------------------------------------------------------------------

    def _apply_summary_style(self) -> None:
        if self._summary_state == "ok":
            self.summary_banner.setStyleSheet(
                f"QFrame#diagSummaryBanner {{ background-color: {COLORS['success_bg']}; "
                f"border: 1px solid {COLORS['success']}; border-radius: 12px; }}"
            )
            self.lbl_summary_badge.setText("LISTO")
            self.lbl_summary_badge.setStyleSheet(tag_stylesheet("ok"))
            self.lbl_summary_headline.setStyleSheet(
                f"color: {COLORS['success_text']}; font-size: 14.5px; font-weight: 800; "
                "border: none; background: transparent;"
            )
            self.lbl_summary.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 13px; font-weight: 500; "
                "border: none; background: transparent;"
            )
        elif self._summary_state == "warning":
            self.summary_banner.setStyleSheet(
                f"QFrame#diagSummaryBanner {{ background-color: {COLORS['warning_bg']}; "
                f"border: 1px solid {COLORS['warning']}; border-radius: 12px; }}"
            )
            self.lbl_summary_badge.setText("AVISO")
            self.lbl_summary_badge.setStyleSheet(tag_stylesheet("no"))
            self.lbl_summary_headline.setStyleSheet(
                f"color: {COLORS['warning_text']}; font-size: 14.5px; font-weight: 800; "
                "border: none; background: transparent;"
            )
            self.lbl_summary.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 13px; font-weight: 500; "
                "border: none; background: transparent;"
            )
        elif self._summary_state == "error":
            self.summary_banner.setStyleSheet(
                f"QFrame#diagSummaryBanner {{ background-color: {COLORS['danger_bg']}; "
                f"border: 1px solid {COLORS['danger']}; border-radius: 12px; }}"
            )
            self.lbl_summary_badge.setText("REVISAR")
            self.lbl_summary_badge.setStyleSheet(tag_stylesheet("in"))
            self.lbl_summary_headline.setStyleSheet(
                f"color: {COLORS['danger_text']}; font-size: 14.5px; font-weight: 800; "
                "border: none; background: transparent;"
            )
            self.lbl_summary.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 13px; font-weight: 500; "
                "border: none; background: transparent;"
            )
        else:
            self.summary_banner.setStyleSheet(
                f"QFrame#diagSummaryBanner {{ background-color: {COLORS['bg_surface']}; "
                f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
            )
            self.lbl_summary_badge.setText("VERIFICANDO")
            self.lbl_summary_badge.setStyleSheet(tag_stylesheet("mu"))
            self.lbl_summary_headline.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 14.5px; font-weight: 700; "
                "border: none; background: transparent;"
            )
            self.lbl_summary.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 13px; font-weight: 500; "
                "border: none; background: transparent;"
            )

    def _apply_live_face_status_style(self) -> None:
        if self._live_face_state == "waiting":
            self.lbl_live_face_status.setStyleSheet(
                f"color: {COLORS['accent']}; font-size: 12px; font-weight: 700;"
            )
        elif self._live_face_state == "ok":
            self.lbl_live_face_status.setStyleSheet(
                f"color: {COLORS['success_text']}; font-size: 12px; font-weight: 700;"
            )
        elif self._live_face_state == "danger":
            self.lbl_live_face_status.setStyleSheet(
                f"color: {COLORS['danger_text']}; font-size: 12px; font-weight: 700;"
            )
        else:
            self.lbl_live_face_status.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 12px; font-weight: 600;"
            )

    def _apply_quality_value_styles(self) -> None:
        b_color = (
            COLORS["text_primary"]
            if self._bright_ok is None
            else (COLORS["success_text"] if self._bright_ok else COLORS["warning_text"])
        )
        s_color = (
            COLORS["text_primary"]
            if self._sharp_ok is None
            else (COLORS["success_text"] if self._sharp_ok else COLORS["warning_text"])
        )
        self.lbl_bright_bar_val.setStyleSheet(
            f"color: {b_color}; font-size: 12.5px; font-weight: 700; background: transparent;"
        )
        self.lbl_sharp_bar_val.setStyleSheet(
            f"color: {s_color}; font-size: 12.5px; font-weight: 700; background: transparent;"
        )

    def apply_theme(self) -> None:
        style_scroll_area(self._scroll, self._content)
        self.lbl_db_status.setStyleSheet(tag_stylesheet(self._db_tag_kind))
        self.lbl_tester_profile.setStyleSheet(tag_stylesheet("mu"))
        self._apply_summary_style()
        self.lbl_live_camera.setStyleSheet(
            f"background-color: {COLORS['bg_elevated']}; border: 1px solid {COLORS['border']}; "
            f"border-radius: 14px; color: {COLORS['text_secondary']}; font-size: 12.5px;"
        )
        self._apply_live_face_status_style()
        self.lbl_quality_info.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12px;"
        )
        self._lbl_hw.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12px; font-weight: 700; padding-top: 6px;"
        )
        self._lbl_sens_title.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; font-weight: 600;"
        )
        self.lbl_tester_sens_val.setStyleSheet(
            f"color: {COLORS['accent']}; font-size: 13px; font-weight: 700;"
        )

        for row, dot, lbl_k, lbl_v in self._stat_rows:
            row.setStyleSheet(
                f"QFrame {{ background: transparent; border: none; border-bottom: 1px solid {COLORS['border']}; }}"
            )
            token = self._dot_tokens.get(dot, "success")
            dot.setStyleSheet(f"color: {COLORS[token]}; font-size: 9px; border: none; background: transparent;")
            lbl_k.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 13px; border: none; background: transparent;"
            )
            lbl_v.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 13.5px; font-weight: 600; "
                "border: none; background: transparent;"
            )

        qbar_css = _quality_bar_style()
        for lbl_t, _val_label, bar in self._qrows:
            lbl_t.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 12px; background: transparent;"
            )
            bar.setStyleSheet(qbar_css)
        self._apply_quality_value_styles()

        tag_kinds = (self._sq_tag_kind, self._pg_tag_kind)
        for idx, (card, ic, lbl_t, lbl_s, tag) in enumerate(self._db_cards):
            card.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
                f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
            )
            ic.setStyleSheet(
                f"background-color: {COLORS['bg_surface']}; border: 1px solid {COLORS['border']}; "
                "border-radius: 10px; font-size: 16px;"
            )
            lbl_t.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 13.5px; font-weight: 700; "
                "border: none; background: transparent;"
            )
            lbl_s.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 12px; border: none; background: transparent;"
            )
            tkind = tag_kinds[idx] if idx < len(tag_kinds) else "mu"
            tag.setStyleSheet(tag_stylesheet(tkind))

        for row, badge, kind, lbl_t, lbl_d, is_warn_detail in self._check_rows:
            row.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
                f"border: 1px solid {COLORS['warning'] if is_warn_detail else COLORS['border']}; "
                "border-radius: 10px; }}"
            )
            badge.setStyleSheet(tag_stylesheet(kind))
            lbl_t.setStyleSheet(
                f"font-weight: 600; font-size: 12.5px; color: {COLORS['text_primary']}; "
                "border: none; background: transparent;"
            )
            if lbl_d is not None:
                d_color = COLORS["warning_text"] if is_warn_detail else COLORS["text_secondary"]
                lbl_d.setStyleSheet(
                    f"color: {d_color}; font-size: 11.5px; font-weight: {'600' if is_warn_detail else '400'}; "
                    "border: none; background: transparent;"
                )

        idle_css = _bar_style_idle()
        active_css = _bar_style_active()
        for btn_name, (bar, lbl_state, gbox, lbl_pct) in self._bar_rows.items():
            triggered = bool(self._bar_active_flags.get(btn_name, False))
            obj = gbox.objectName()
            lbl_btn = self._bar_title_labels.get(btn_name)
            if lbl_btn is not None:
                lbl_btn.setStyleSheet(
                    f"color: {COLORS['text_primary']}; font-size: 14px; font-weight: 700; "
                    "border: none; background: transparent;"
                )
            lbl_pct.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 12px; font-weight: 600; "
                "border: none; background: transparent;"
            )
            if triggered:
                bar.setStyleSheet(active_css)
                gbox.setStyleSheet(
                    f"QFrame#{obj} {{ background-color: {COLORS['success_bg']}; "
                    f"border: 1px solid {COLORS['success']}; border-radius: 12px; }}"
                )
                lbl_state.setStyleSheet(
                    f"color: {COLORS['success_text']}; font-size: 11.5px; font-weight: 700; "
                    "border: none; background: transparent;"
                )
            else:
                bar.setStyleSheet(idle_css)
                gbox.setStyleSheet(
                    f"QFrame#{obj} {{ background-color: {COLORS['bg_elevated']}; "
                    f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
                )
                lbl_state.setStyleSheet(
                    f"color: {COLORS['text_secondary']}; font-size: 11.5px; "
                    "border: none; background: transparent;"
                )

    def _add_stat_row(
        self, parent_layout: QVBoxLayout, label: str, value: str
    ) -> tuple[QLabel, QLabel]:
        row = QFrame(parent_layout.parentWidget() or self)
        row.setStyleSheet(
            f"QFrame {{ background: transparent; border: none; border-bottom: 1px solid {COLORS['border']}; }}"
        )
        rh = QHBoxLayout(row)
        rh.setContentsMargins(0, 7, 0, 7)
        rh.setSpacing(9)

        dot = QLabel("●")
        dot.setStyleSheet(f"color: {COLORS['success']}; font-size: 9px; border: none; background: transparent;")
        rh.addWidget(dot)

        lbl_k = QLabel(label)
        lbl_k.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 13px; border: none; background: transparent;"
        )
        rh.addWidget(lbl_k, stretch=1)

        lbl_v = QLabel(value)
        lbl_v.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 13.5px; font-weight: 600; "
            "border: none; background: transparent;"
        )
        rh.addWidget(lbl_v)
        parent_layout.addWidget(row)
        self._stat_rows.append((row, dot, lbl_k, lbl_v))
        self._dot_tokens[dot] = "success"
        return lbl_v, dot

    def _make_qrow(
        self, title: str, val_label: QLabel, bar: QProgressBar
    ) -> tuple[QVBoxLayout, QLabel]:
        v = QVBoxLayout()
        v.setSpacing(4)
        top = QHBoxLayout()
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12px; background: transparent;"
        )
        top.addWidget(lbl_t)
        top.addStretch()
        val_label.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 12.5px; font-weight: 700; background: transparent;"
        )
        top.addWidget(val_label)
        v.addLayout(top)
        v.addWidget(bar)
        self._qrows.append((lbl_t, val_label, bar))
        return v, lbl_t

    def _make_db_card(
        self, icon: str, title: str, subtitle: str, tag_text: str, tag_kind: str
    ) -> tuple[QFrame, QLabel, QLabel]:
        card = QFrame(self._db_panel)
        card.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
        )
        h = QHBoxLayout(card)
        h.setContentsMargins(14, 12, 14, 12)
        h.setSpacing(12)

        ic = QLabel(icon)
        ic.setFixedSize(36, 36)
        ic.setAlignment(Qt.AlignCenter)
        ic.setStyleSheet(
            f"background-color: {COLORS['bg_surface']}; border: 1px solid {COLORS['border']}; "
            "border-radius: 10px; font-size: 16px;"
        )
        h.addWidget(ic)

        col = QVBoxLayout()
        col.setSpacing(2)
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 13.5px; font-weight: 700; "
            "border: none; background: transparent;"
        )
        col.addWidget(lbl_t)
        lbl_s = QLabel(subtitle)
        lbl_s.setWordWrap(True)
        lbl_s.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12px; border: none; background: transparent;"
        )
        col.addWidget(lbl_s)
        h.addLayout(col, stretch=1)

        tag = QLabel(tag_text)
        tag.setStyleSheet(tag_stylesheet(tag_kind))
        h.addWidget(tag)
        self._db_cards.append((card, ic, lbl_t, lbl_s, tag))
        return card, lbl_s, tag

    # ------------------------------------------------------------------
    # Probador de Gestos en Vivo (barras + cámara + métricas reales)
    # ------------------------------------------------------------------

    @property
    def is_live_tester_running(self) -> bool:
        return self._tester_running

    @property
    def live_progress_bars(self) -> dict[str, QProgressBar]:
        return {btn: row[0] for btn, row in self._bar_rows.items()}

    def is_button_highlighted_active(self, button_name: str) -> bool:
        return bool(self._bar_active_flags.get(button_name, False))

    def set_live_tester_running(self, running: bool) -> None:
        self._tester_running = bool(running)
        if self._tester_running:
            self.btn_toggle_tester.setText("Detener probador")
            self.btn_toggle_tester.setProperty("variant", "dangerSolid")
            self.lbl_live_face_status.setText("Estado: esperando señal de cámara...")
            self._live_face_state = "waiting"
            self._apply_live_face_status_style()
        else:
            self.btn_toggle_tester.setText("Iniciar probador en vivo")
            self.btn_toggle_tester.setProperty("variant", "primary")
            self.lbl_live_camera.clear()
            self.lbl_live_camera.setText("Pulsa «Iniciar probador en vivo» para ver la cámara real")
            self.lbl_live_face_status.setText("Estado: probador detenido")
            self._live_face_state = "idle"
            self._apply_live_face_status_style()
            self.update_live_scores(None)
        self.btn_toggle_tester.style().unpolish(self.btn_toggle_tester)
        self.btn_toggle_tester.style().polish(self.btn_toggle_tester)

    def _on_toggle_tester_clicked(self) -> None:
        self.live_tester_toggled.emit(not self._tester_running)

    def stop_probe(self, emit_signal: bool = False) -> None:
        was_running = self._tester_running
        if was_running:
            self.set_live_tester_running(False)
            if emit_signal:
                self.live_tester_toggled.emit(False)

    def start_probe(self) -> None:
        if not self._tester_running:
            self.live_tester_toggled.emit(True)

    def set_sensitivity_value(self, threshold: float) -> None:
        self._threshold = max(0.20, min(0.90, float(threshold)))
        val = int(round(self._threshold * 100))
        self.slider_tester_sens.blockSignals(True)
        self.slider_tester_sens.setValue(val)
        self.lbl_tester_sens_val.setText(f"{val}%")
        self.slider_tester_sens.blockSignals(False)

    def _on_sensitivity_slider_changed(self, value: int) -> None:
        self._threshold = round(value / 100.0, 2)
        self.lbl_tester_sens_val.setText(f"{value}%")
        self.sensitivity_changed.emit(self._threshold)

    def set_active_profile(self, profile: Optional[CalibrationProfile]) -> None:
        """Construye tarjetas `.gbox` con barras reales para todos los botones del perfil activo."""
        self._active_profile = profile
        while self._bars_grid.count():
            item = self._bars_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._bar_rows.clear()
        self._bar_title_labels.clear()
        self._bar_active_flags.clear()

        if profile is None or not profile.buttons:
            self.lbl_tester_profile.setText("Sin configuración activa")
            self.lbl_bars_hint.show()
            return

        self.set_sensitivity_value(profile.sensitivity)
        cname = CONSOLE_DISPLAY_TITLES.get(profile.console.strip().lower(), profile.console)
        self.lbl_tester_profile.setText(f"{profile.name} · {cname}")
        self.lbl_bars_hint.hide()

        ordered_buttons: list[str] = []
        try:
            ctrl = get_controller_profile(profile.console)
            for bname in ctrl.button_names:
                if bname in profile.buttons:
                    ordered_buttons.append(bname)
        except KeyError:
            pass
        for bname in profile.buttons:
            if bname not in ordered_buttons:
                ordered_buttons.append(bname)

        idle_css = _bar_style_idle()
        for idx, btn_name in enumerate(ordered_buttons):
            entry = profile.buttons.get(btn_name, {})
            gesture_label = str(entry.get("label", "")).strip()

            gbox = QFrame(self._bars_grid_host)
            gbox.setObjectName(f"gbox_{idx}")
            gbox.setStyleSheet(
                f"QFrame#gbox_{idx} {{ background-color: {COLORS['bg_elevated']}; "
                f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
            )
            gv = QVBoxLayout(gbox)
            gv.setContentsMargins(14, 12, 14, 12)
            gv.setSpacing(7)

            top = QHBoxLayout()
            lbl_btn = QLabel(btn_name)
            lbl_btn.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 14px; font-weight: 700; "
                "border: none; background: transparent;"
            )
            top.addWidget(lbl_btn)
            top.addStretch()
            lbl_pct = QLabel("0%")
            lbl_pct.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 12px; font-weight: 600; "
                "border: none; background: transparent;"
            )
            top.addWidget(lbl_pct)
            gv.addLayout(top)

            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setFormat("0%")
            bar.setStyleSheet(idle_css)
            gv.addWidget(bar)

            lbl_state = QLabel(f"Esperando gesto ({gesture_label})" if gesture_label else "Esperando gesto…")
            lbl_state.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 11.5px; border: none; background: transparent;"
            )
            gv.addWidget(lbl_state)

            self._bars_grid.addWidget(gbox, idx // 3, idx % 3)
            self._bar_rows[btn_name] = (bar, lbl_state, gbox, lbl_pct)
            self._bar_title_labels[btn_name] = lbl_btn
            self._bar_active_flags[btn_name] = False

    def update_live_frame(
        self,
        frame_bgr: Optional[np.ndarray],
        landmarks: Optional[np.ndarray],
        face_detected: bool,
        *,
        fps: float = 0.0,
        latency_ms: float = 0.0,
    ) -> None:
        if not self._tester_running:
            return
        if frame_bgr is not None and frame_bgr.size > 0:
            pix = bgr_frame_to_qpixmap(
                frame_bgr,
                landmarks=landmarks if face_detected else None,
                target_size=(self.lbl_live_camera.width(), self.lbl_live_camera.height()),
            )
            self.lbl_live_camera.setPixmap(pix)

        if fps > 0.0:
            self.lbl_stat_fps.setText(f"{fps:.1f} fps")
            self._dot_tokens[self.dot_fps] = "success"
            self.dot_fps.setStyleSheet(
                f"color: {COLORS['success']}; font-size: 9px; border: none; background: transparent;"
            )
        if latency_ms > 0.0:
            self.lbl_stat_lat.setText(f"{latency_ms:.0f} ms")
            tok = "success" if latency_ms < 120 else "warning"
            self._dot_tokens[self.dot_lat] = tok
            self.dot_lat.setStyleSheet(
                f"color: {COLORS[tok]}; font-size: 9px; border: none; background: transparent;"
            )

        if face_detected:
            self.lbl_live_face_status.setText("● Rostro detectado — evaluando gestos en vivo")
            self._live_face_state = "ok"
            self._apply_live_face_status_style()
        else:
            self.lbl_live_face_status.setText("Sin rostro detectado frente a la cámara")
            self._live_face_state = "danger"
            self._apply_live_face_status_style()

    def update_live_scores(
        self,
        state: Optional[ActionState],
        threshold: Optional[float] = None,
    ) -> None:
        thr = self._threshold if threshold is None else float(threshold)
        scores = state.scores if state is not None else {}
        active_set = set(state.active_buttons) if state is not None else set()
        face_ok = bool(state.face_detected) if state is not None else False
        idle_css = _bar_style_idle()
        active_css = _bar_style_active()

        for btn_name, (bar, lbl_state, gbox, lbl_pct) in self._bar_rows.items():
            raw_score = float(scores.get(btn_name, 0.0)) if face_ok else 0.0
            pct = max(0, min(100, int(round(raw_score * 100.0))))
            bar.setValue(pct)
            bar.setFormat(f"{pct}%")
            lbl_pct.setText(f"{pct}%")

            triggered = face_ok and ((raw_score >= thr) or (btn_name in active_set))
            self._bar_active_flags[btn_name] = triggered
            obj = gbox.objectName()
            if triggered:
                bar.setStyleSheet(active_css)
                gbox.setStyleSheet(
                    f"QFrame#{obj} {{ background-color: {COLORS['success_bg']}; "
                    f"border: 1px solid {COLORS['success']}; border-radius: 12px; }}"
                )
                lbl_state.setText("✓ Reconocido")
                lbl_state.setStyleSheet(
                    f"color: {COLORS['success_text']}; font-size: 11.5px; font-weight: 700; "
                    "border: none; background: transparent;"
                )
            else:
                bar.setStyleSheet(idle_css)
                gbox.setStyleSheet(
                    f"QFrame#{obj} {{ background-color: {COLORS['bg_elevated']}; "
                    f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
                )
                lbl_state.setText("Esperando gesto…")
                lbl_state.setStyleSheet(
                    f"color: {COLORS['text_secondary']}; font-size: 11.5px; "
                    "border: none; background: transparent;"
                )

    # ------------------------------------------------------------------
    # Calidad de imagen, almacenamiento y reporte de entorno
    # ------------------------------------------------------------------

    def set_laptop_mode(self, enabled: bool, emit_signal: bool = False) -> None:
        self._laptop_mode = bool(enabled)
        if not emit_signal:
            self.chk_laptop_mode.blockSignals(True)
        self.chk_laptop_mode.setChecked(self._laptop_mode)
        if not emit_signal:
            self.chk_laptop_mode.blockSignals(False)
        self._refresh_threshold_label()

    def _on_laptop_toggled(self, checked: bool) -> None:
        self._laptop_mode = bool(checked)
        self._refresh_threshold_label()
        self.laptop_mode_toggled.emit(self._laptop_mode)

    def _refresh_threshold_label(self) -> None:
        cfg = make_quality_config(laptop_mode=self._laptop_mode)
        self._lbl_bright_title.setText(
            f"Brillo ({cfg.min_brightness:.0f}–{cfg.max_brightness:.0f})"
        )
        self._lbl_sharp_title.setText(f"Nitidez (≥ {cfg.min_sharpness:.1f})")
        self.chk_laptop_mode.setText(
            f"Modo portátil (webcam integrada, nitidez mín. {cfg.min_sharpness:.1f})"
            if self._laptop_mode
            else f"Modo portátil (desactivado: estricto HD, nitidez mín. {cfg.min_sharpness:.1f})"
        )

    def set_storage_summary(
        self,
        account_name: str,
        config_count: int,
        stats_enabled: bool = True,
        telemetry_enabled: bool = False,
    ) -> None:
        self.lbl_sum_account.setText(account_name)
        self.lbl_sum_cfgs.setText(str(config_count))
        self.lbl_sum_stats.setText("Activado" if stats_enabled else "Desactivado")
        self.lbl_sum_telem.setText("Activada" if telemetry_enabled else "Desactivada")
        tok = "warning" if telemetry_enabled else "success"
        self._dot_tokens[self.dot_telem] = tok
        self.dot_telem.setStyleSheet(
            f"color: {COLORS[tok]}; font-size: 9px; border: none; background: transparent;"
        )

    def set_report(self, report: EnvironmentReport) -> None:
        while self.checks_container.count():
            item = self.checks_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._check_rows.clear()

        has_error = not bool(report.gestures_ready)
        has_warning = False
        low_ram_warn = False

        for chk in report.items:
            free_ram_gb = _extract_free_ram_gb(chk.title, chk.summary, chk.detail or "")
            is_low_ram = free_ram_gb is not None and free_ram_gb < 0.5

            if is_low_ram:
                kind = "no"
                badge_text = "AVISO"
                has_warning = True
                low_ram_warn = True
            elif chk.status == CheckStatus.OK:
                kind = "ok"
                badge_text = "OK"
            elif chk.status == CheckStatus.WARNING:
                kind = "no"
                badge_text = "AVISO"
                has_warning = True
            else:
                kind = "in"
                badge_text = chk.status.value.upper()
                has_error = True

            row = QFrame(self._db_panel)
            row.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
                f"border: 1px solid {COLORS['warning'] if is_low_ram else COLORS['border']}; "
                "border-radius: 10px; }}"
            )
            h = QHBoxLayout(row)
            h.setContentsMargins(12, 8, 12, 8)
            h.setSpacing(10)

            badge = QLabel(badge_text)
            badge.setFixedWidth(76)
            badge.setAlignment(Qt.AlignCenter)
            badge.setStyleSheet(tag_stylesheet(kind))
            h.addWidget(badge)

            v = QVBoxLayout()
            v.setSpacing(2)
            lbl_t = QLabel(f"{chk.title}: {chk.summary}")
            lbl_t.setStyleSheet(
                f"font-weight: 600; font-size: 12.5px; color: {COLORS['text_primary']}; "
                "border: none; background: transparent;"
            )
            v.addWidget(lbl_t)

            detail_text = str(chk.detail or "").strip()
            if is_low_ram:
                ram_note = (
                    "Memoria RAM libre baja (< 0,5 GB): puede haber tirones. "
                    "Cierra otras aplicaciones antes de jugar."
                )
                detail_text = f"{detail_text} · {ram_note}" if detail_text else ram_note

            lbl_d: Optional[QLabel] = None
            if detail_text:
                lbl_d = QLabel(detail_text)
                d_color = COLORS["warning_text"] if is_low_ram else COLORS["text_secondary"]
                lbl_d.setStyleSheet(
                    f"color: {d_color}; font-size: 11.5px; "
                    f"font-weight: {'600' if is_low_ram else '400'}; "
                    "border: none; background: transparent;"
                )
                lbl_d.setWordWrap(True)
                v.addWidget(lbl_d)
            h.addLayout(v, stretch=1)
            self._check_rows.append((row, badge, kind, lbl_t, lbl_d, is_low_ram))
            self.checks_container.addWidget(row)

        base_summary = report.summary_banner()
        if has_error:
            self._summary_state = "error"
            self.lbl_summary_headline.setText("Se requiere atención antes de jugar con gestos")
            self.lbl_summary.setText(base_summary)
        elif has_warning:
            self._summary_state = "warning"
            self.lbl_summary_headline.setText("Sistema operativo con avisos")
            if low_ram_warn:
                self.lbl_summary.setText(
                    f"{base_summary} · Aviso: memoria RAM libre baja (< 0,5 GB), puede haber tirones."
                )
            else:
                self.lbl_summary.setText(base_summary)
        else:
            self._summary_state = "ok"
            self.lbl_summary_headline.setText("Sistema listo para jugar con gestos")
            self.lbl_summary.setText(base_summary)
        self._apply_summary_style()

    def update_quality(self, qres: ImageQualityResult) -> None:
        self.lbl_quality_info.setText(f"Última lectura de cámara — {qres.summary}")
        self.lbl_bright_bar_val.setText(f"{qres.brightness:.0f}")
        self.lbl_sharp_bar_val.setText(f"{qres.sharpness:.1f}")
        self.bar_brightness.setValue(max(0, min(255, int(round(qres.brightness)))))
        self.bar_sharpness.setValue(max(0, min(100, int(round((qres.sharpness / 25.0) * 100)))))
        self._bright_ok = bool(qres.lighting_ok)
        self._sharp_ok = bool(qres.sharpness_ok)
        self._apply_quality_value_styles()

    def set_database_status(self, status: DatabaseStatus) -> None:
        """Actualiza el indicador de almacenamiento local SQLite y sincronización de cuenta."""
        sqlite_name = status.sqlite_path.name if getattr(status, "sqlite_path", None) else "mova_local.db"
        if status.connected_postgres:
            self._db_tag_kind = "ok"
            self._sq_tag_kind = "ok"
            self._pg_tag_kind = "ok"
            self.lbl_db_status.setText("SQLite local + sincronización activa")
            self.lbl_db_status.setToolTip(f"Almacenamiento local {sqlite_name} con sincronización activa")
            self.lbl_db_status.setStyleSheet(tag_stylesheet("ok"))
            self.lbl_sq_sub.setText(f"{sqlite_name} · activo localmente")
            self.lbl_sq_tag.setText("Activo")
            self.lbl_sq_tag.setStyleSheet(tag_stylesheet("ok"))
            self.lbl_pg_sub.setText("Sincronización de cuenta activa")
            self.lbl_pg_tag.setText("Activa")
            self.lbl_pg_tag.setStyleSheet(tag_stylesheet("ok"))
        else:
            self._db_tag_kind = "ok"
            self._sq_tag_kind = "ok"
            self._pg_tag_kind = "ac"
            self.lbl_db_status.setText("Almacenamiento local SQLite")
            self.lbl_db_status.setToolTip(f"Base de datos local activa: {sqlite_name}")
            self.lbl_db_status.setStyleSheet(tag_stylesheet("ok"))
            self.lbl_sq_sub.setText(f"{sqlite_name} · activo localmente")
            self.lbl_sq_tag.setText("Activo")
            self.lbl_sq_tag.setStyleSheet(tag_stylesheet("ok"))
            self.lbl_pg_sub.setText("Guardado local automático en este equipo")
            self.lbl_pg_tag.setText("Local")
            self.lbl_pg_tag.setStyleSheet(tag_stylesheet("ac"))
