"""Vista Diagnóstico fiel a design_reference.html conectada a VisionService y DatabaseManager reales."""

from __future__ import annotations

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
from ui.theme.layout import COLORS, CONSOLE_DISPLAY_TITLES, bgr_frame_to_qpixmap, tag_stylesheet

_BAR_STYLE_IDLE = (
    f"QProgressBar {{ background-color: {COLORS['bg_elevated']}; border: none; "
    "border-radius: 5px; text-align: center; color: #eef0f5; font-weight: 700; min-height: 16px; } "
    f"QProgressBar::chunk {{ background-color: {COLORS['accent']}; border-radius: 5px; }}"
)

_BAR_STYLE_ACTIVE = (
    f"QProgressBar {{ background-color: rgba(48, 209, 88, 0.16); border: 1px solid {COLORS['success']}; "
    "border-radius: 5px; text-align: center; color: #ffffff; font-weight: 800; min-height: 16px; } "
    f"QProgressBar::chunk {{ background-color: {COLORS['success']}; border-radius: 5px; }}"
)


class DiagnosticsView(QWidget):
    """Diagnóstico en tiempo real: cámara, fps, latencia, brillo, nitidez, PostgreSQL y probador de gestos."""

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
        self._bar_active_flags: dict[str, bool] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
        root = QVBoxLayout(content)
        root.setContentsMargins(32, 24, 32, 32)
        root.setSpacing(16)

        # Cabecera: ‹ Volver + Diagnóstico + Volver a comprobar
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

        self.lbl_db_status = QLabel("Modo local SQLite (respaldo)")
        self.lbl_db_status.setStyleSheet(tag_stylesheet("ac"))
        hdr.addWidget(self.lbl_db_status)

        btn_recheck = QPushButton("Volver a comprobar")
        btn_recheck.setProperty("variant", "ghost")
        btn_recheck.setCursor(Qt.PointingHandCursor)
        btn_recheck.clicked.connect(self.recheck_requested.emit)
        hdr.addWidget(btn_recheck)
        root.addLayout(hdr)

        self.lbl_summary = QLabel("Ejecutando diagnóstico local...")
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setStyleSheet(
            f"background-color: {COLORS['bg_surface']}; border: 1px solid {COLORS['border']}; "
            "border-radius: 12px; padding: 12px 16px; font-weight: 600; font-size: 13px;"
        )
        root.addWidget(self.lbl_summary)

        # --- Dos columnas principales (.two): Cámara (izq) + Almacenamiento (der) ---
        two = QHBoxLayout()
        two.setSpacing(16)

        # Columna izquierda: Cámara real, FPS, latencia, brillo, nitidez
        cam_panel = QFrame(content)
        cam_panel.setProperty("panel", True)
        cv = QVBoxLayout(cam_panel)
        cv.setContentsMargins(20, 18, 20, 18)
        cv.setSpacing(10)

        cam_hdr = QHBoxLayout()
        lbl_ct = QLabel("Cámara")
        lbl_ct.setProperty("role", "section")
        cam_hdr.addWidget(lbl_ct)
        cam_hdr.addStretch()
        self.lbl_cam_mode_badge = QLabel("Modo portátil")
        self.lbl_cam_mode_badge.setStyleSheet(tag_stylesheet("ac"))
        cam_hdr.addWidget(self.lbl_cam_mode_badge)
        cv.addLayout(cam_hdr)

        self.lbl_live_camera = QLabel("Pulsa «Iniciar probador en vivo» para ver la cámara real")
        self.lbl_live_camera.setAlignment(Qt.AlignCenter)
        self.lbl_live_camera.setFixedSize(380, 260)
        self.lbl_live_camera.setWordWrap(True)
        self.lbl_live_camera.setStyleSheet(
            f"background-color: {COLORS['bg_root']}; border: 1px solid {COLORS['border']}; "
            f"border-radius: 14px; color: {COLORS['text_muted']}; font-size: 12.5px;"
        )
        cv.addWidget(self.lbl_live_camera, alignment=Qt.AlignCenter)

        self.lbl_live_face_status = QLabel("Estado: probador detenido")
        self.lbl_live_face_status.setAlignment(Qt.AlignCenter)
        self.lbl_live_face_status.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600;"
        )
        cv.addWidget(self.lbl_live_face_status)

        # Filas de métricas reales (.dstat)
        self.lbl_stat_fps, self.dot_fps = self._add_stat_row(cv, "Cámara integrada", "-- fps")
        self.lbl_stat_lat, self.dot_lat = self._add_stat_row(cv, "Latencia gestos → tecla", "-- ms")
        self.lbl_stat_sharp, self.dot_sharp = self._add_stat_row(cv, "Nitidez de imagen", "--")
        self.lbl_stat_bright, self.dot_bright = self._add_stat_row(cv, "Brillo", "--")

        # Barras de brillo y nitidez (.qrow)
        self.lbl_bright_bar_val = QLabel("--")
        self.bar_brightness = QProgressBar()
        self.bar_brightness.setRange(0, 255)
        self.bar_brightness.setTextVisible(False)
        self.bar_brightness.setFixedHeight(7)
        cv.addLayout(self._make_qrow("Brillo (35–235 portátil)", self.lbl_bright_bar_val, self.bar_brightness))

        self.lbl_sharp_bar_val = QLabel("--")
        self.bar_sharpness = QProgressBar()
        self.bar_sharpness.setRange(0, 100)
        self.bar_sharpness.setTextVisible(False)
        self.bar_sharpness.setFixedHeight(7)
        cv.addLayout(self._make_qrow("Nitidez (≥ 5,0 portátil)", self.lbl_sharp_bar_val, self.bar_sharpness))

        self.chk_laptop_mode = QCheckBox("Modo portátil (webcam integrada, nitidez mín. 5,0)")
        self.chk_laptop_mode.setChecked(True)
        self.chk_laptop_mode.setCursor(Qt.PointingHandCursor)
        self.chk_laptop_mode.toggled.connect(self._on_laptop_toggled)
        cv.addWidget(self.chk_laptop_mode)

        self.lbl_thresholds = QLabel("")
        self.lbl_thresholds.setWordWrap(True)
        self.lbl_thresholds.setProperty("role", "muted")
        cv.addWidget(self.lbl_thresholds)

        self.lbl_quality_info = QLabel("Esperando lectura en vivo de cámara...")
        self.lbl_quality_info.setWordWrap(True)
        self.lbl_quality_info.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        cv.addWidget(self.lbl_quality_info)

        two.addWidget(cam_panel, stretch=1)

        # Columna derecha: Almacenamiento (PostgreSQL mova_db + SQLite respaldo) + chequeos hardware
        db_panel = QFrame(content)
        db_panel.setProperty("panel", True)
        self._db_panel = db_panel
        dv = QVBoxLayout(db_panel)
        dv.setContentsMargins(20, 18, 20, 18)
        dv.setSpacing(10)

        lbl_dt = QLabel("Almacenamiento")
        lbl_dt.setProperty("role", "section")
        dv.addWidget(lbl_dt)

        lbl_dsub = QLabel("La cuenta y las configuraciones viven en tu equipo. Sin nube.")
        lbl_dsub.setProperty("role", "subtitle")
        lbl_dsub.setWordWrap(True)
        dv.addWidget(lbl_dsub)

        # Tarjetas reales PostgreSQL y SQLite (.dbcard)
        self.pg_card, self.lbl_pg_sub, self.lbl_pg_tag = self._make_db_card(
            "🐘", "PostgreSQL (mova_db)", "Verificando conexión…", "Sin conexión", "no"
        )
        self.sq_card, self.lbl_sq_sub, self.lbl_sq_tag = self._make_db_card(
            "💾", "Respaldo SQLite local", "data/mova_local.db", "Listo", "ok"
        )
        dv.addWidget(self.pg_card)
        dv.addWidget(self.sq_card)

        self.lbl_sum_account, _ = self._add_stat_row(dv, "Cuenta activa", "Jugador principal")
        self.lbl_sum_cfgs, _ = self._add_stat_row(dv, "Configuraciones guardadas", "0")
        self.lbl_sum_stats, _ = self._add_stat_row(dv, "Conteo local de partidas", "Activado")
        self.lbl_sum_telem, self.dot_telem = self._add_stat_row(dv, "Telemetría externa", "Desactivada")

        lbl_hw = QLabel("Comprobación de entorno local")
        lbl_hw.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 700; padding-top: 6px;"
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
        lbl_sens_title.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12.5px; font-weight: 600;")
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
        outer.addWidget(scroll)

    # ------------------------------------------------------------------
    # Helpers de construcción visual
    # ------------------------------------------------------------------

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
        dot.setStyleSheet(f"color: {COLORS['success']}; font-size: 9px; border: none;")
        rh.addWidget(dot)

        lbl_k = QLabel(label)
        lbl_k.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 13px; border: none;")
        rh.addWidget(lbl_k, stretch=1)

        lbl_v = QLabel(value)
        lbl_v.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 13.5px; font-weight: 600; border: none;"
        )
        rh.addWidget(lbl_v)
        parent_layout.addWidget(row)
        return lbl_v, dot

    def _make_qrow(
        self, title: str, val_label: QLabel, bar: QProgressBar
    ) -> QVBoxLayout:
        v = QVBoxLayout()
        v.setSpacing(4)
        top = QHBoxLayout()
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px;")
        top.addWidget(lbl_t)
        top.addStretch()
        val_label.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 12px; font-weight: 700;")
        top.addWidget(val_label)
        v.addLayout(top)
        v.addWidget(bar)
        return v

    def _make_db_card(
        self, icon: str, title: str, subtitle: str, tag_text: str, tag_kind: str
    ) -> tuple[QFrame, QLabel, QLabel]:
        card = QFrame(self._db_panel)
        card.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; border: none; border-radius: 12px; }}"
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
            f"color: {COLORS['text_primary']}; font-size: 13.5px; font-weight: 700; border: none;"
        )
        col.addWidget(lbl_t)
        lbl_s = QLabel(subtitle)
        lbl_s.setWordWrap(True)
        lbl_s.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; border: none;")
        col.addWidget(lbl_s)
        h.addLayout(col, stretch=1)

        tag = QLabel(tag_text)
        tag.setStyleSheet(tag_stylesheet(tag_kind))
        h.addWidget(tag)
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
            self.lbl_live_face_status.setStyleSheet(
                f"color: {COLORS['accent']}; font-size: 12px; font-weight: 700;"
            )
        else:
            self.btn_toggle_tester.setText("Iniciar probador en vivo")
            self.btn_toggle_tester.setProperty("variant", "primary")
            self.lbl_live_camera.clear()
            self.lbl_live_camera.setText("Pulsa «Iniciar probador en vivo» para ver la cámara real")
            self.lbl_live_face_status.setText("Estado: probador detenido")
            self.lbl_live_face_status.setStyleSheet(
                f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600;"
            )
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

        for idx, btn_name in enumerate(ordered_buttons):
            entry = profile.buttons.get(btn_name, {})
            gesture_label = str(entry.get("label", "")).strip()

            gbox = QFrame(self._bars_grid_host)
            gbox.setObjectName(f"gbox_{idx}")
            gbox.setStyleSheet(
                f"QFrame#gbox_{idx} {{ background-color: {COLORS['bg_elevated']}; "
                "border: 1px solid transparent; border-radius: 12px; }"
            )
            gv = QVBoxLayout(gbox)
            gv.setContentsMargins(14, 12, 14, 12)
            gv.setSpacing(7)

            top = QHBoxLayout()
            lbl_btn = QLabel(btn_name)
            lbl_btn.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 14px; font-weight: 700; border: none;"
            )
            top.addWidget(lbl_btn)
            top.addStretch()
            lbl_pct = QLabel("0%")
            lbl_pct.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600; border: none;")
            top.addWidget(lbl_pct)
            gv.addLayout(top)

            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setFormat("0%")
            bar.setStyleSheet(_BAR_STYLE_IDLE)
            gv.addWidget(bar)

            lbl_state = QLabel(f"Esperando gesto ({gesture_label})" if gesture_label else "Esperando gesto…")
            lbl_state.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 11.5px; border: none;")
            gv.addWidget(lbl_state)

            self._bars_grid.addWidget(gbox, idx // 3, idx % 3)
            self._bar_rows[btn_name] = (bar, lbl_state, gbox, lbl_pct)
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
            self.dot_fps.setStyleSheet(f"color: {COLORS['success']}; font-size: 9px; border: none;")
        if latency_ms > 0.0:
            self.lbl_stat_lat.setText(f"{latency_ms:.0f} ms")
            c = COLORS["success"] if latency_ms < 120 else COLORS["warning"]
            self.dot_lat.setStyleSheet(f"color: {c}; font-size: 9px; border: none;")

        if face_detected:
            self.lbl_live_face_status.setText("● Rostro detectado — evaluando gestos en vivo")
            self.lbl_live_face_status.setStyleSheet(
                f"color: {COLORS['success']}; font-size: 12px; font-weight: 700;"
            )
        else:
            self.lbl_live_face_status.setText("Sin rostro detectado frente a la cámara")
            self.lbl_live_face_status.setStyleSheet(
                f"color: {COLORS['danger']}; font-size: 12px; font-weight: 700;"
            )

    def update_live_scores(
        self,
        state: Optional[ActionState],
        threshold: Optional[float] = None,
    ) -> None:
        thr = self._threshold if threshold is None else float(threshold)
        scores = state.scores if state is not None else {}
        active_set = set(state.active_buttons) if state is not None else set()
        face_ok = bool(state.face_detected) if state is not None else False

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
                bar.setStyleSheet(_BAR_STYLE_ACTIVE)
                gbox.setStyleSheet(
                    f"QFrame#{obj} {{ background-color: rgba(48, 209, 88, 0.10); "
                    f"border: 1px solid {COLORS['success']}; border-radius: 12px; }}"
                )
                lbl_state.setText("✓ Reconocido")
                lbl_state.setStyleSheet(
                    f"color: {COLORS['success']}; font-size: 11.5px; font-weight: 700; border: none;"
                )
            else:
                bar.setStyleSheet(_BAR_STYLE_IDLE)
                gbox.setStyleSheet(
                    f"QFrame#{obj} {{ background-color: {COLORS['bg_elevated']}; "
                    "border: 1px solid transparent; border-radius: 12px; }"
                )
                lbl_state.setText("Esperando gesto…")
                lbl_state.setStyleSheet(
                    f"color: {COLORS['text_muted']}; font-size: 11.5px; border: none;"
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
        self.lbl_cam_mode_badge.setText("Modo portátil" if self._laptop_mode else "Modo estricto")
        self._refresh_threshold_label()

    def _on_laptop_toggled(self, checked: bool) -> None:
        self._laptop_mode = bool(checked)
        self.lbl_cam_mode_badge.setText("Modo portátil" if self._laptop_mode else "Modo estricto")
        self._refresh_threshold_label()
        self.laptop_mode_toggled.emit(self._laptop_mode)

    def _refresh_threshold_label(self) -> None:
        cfg = make_quality_config(laptop_mode=self._laptop_mode)
        mode_tag = "Modo Portátil" if self._laptop_mode else "Modo Estricto (HD)"
        self.lbl_thresholds.setText(
            f"{mode_tag} · Brillo: {cfg.min_brightness:.0f}–{cfg.max_brightness:.0f} · "
            f"Nitidez mín.: {cfg.min_sharpness:.1f}"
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
        c = COLORS["warning"] if telemetry_enabled else COLORS["success"]
        self.dot_telem.setStyleSheet(f"color: {c}; font-size: 9px; border: none;")

    def set_report(self, report: EnvironmentReport) -> None:
        self.lbl_summary.setText(report.summary_banner())
        if report.gestures_ready:
            self.lbl_summary.setStyleSheet(
                "background-color: rgba(48, 209, 88, 0.12); "
                f"border: 1px solid {COLORS['success']}; border-radius: 12px; "
                f"padding: 12px 16px; color: {COLORS['success']}; font-weight: 700;"
            )
        else:
            self.lbl_summary.setStyleSheet(
                "background-color: rgba(255, 159, 10, 0.14); "
                f"border: 1px solid {COLORS['warning']}; border-radius: 12px; "
                f"padding: 12px 16px; color: {COLORS['warning']}; font-weight: 700;"
            )

        while self.checks_container.count():
            item = self.checks_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

        for chk in report.items:
            row = QFrame(self._db_panel)
            row.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['bg_elevated']}; border: none; border-radius: 10px; }}"
            )
            h = QHBoxLayout(row)
            h.setContentsMargins(12, 8, 12, 8)
            h.setSpacing(10)

            kind = (
                "ok"
                if chk.status == CheckStatus.OK
                else ("no" if chk.status == CheckStatus.WARNING else "in")
            )
            badge = QLabel(chk.status.value.upper())
            badge.setFixedWidth(76)
            badge.setAlignment(Qt.AlignCenter)
            badge.setStyleSheet(tag_stylesheet(kind))
            h.addWidget(badge)

            v = QVBoxLayout()
            v.setSpacing(1)
            lbl_t = QLabel(f"{chk.title}: {chk.summary}")
            lbl_t.setStyleSheet(
                f"font-weight: 600; font-size: 12.5px; color: {COLORS['text_primary']}; border: none;"
            )
            v.addWidget(lbl_t)
            if chk.detail:
                lbl_d = QLabel(chk.detail)
                lbl_d.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 11.5px; border: none;")
                lbl_d.setWordWrap(True)
                v.addWidget(lbl_d)
            h.addLayout(v, stretch=1)
            self.checks_container.addWidget(row)

    def update_quality(self, qres: ImageQualityResult) -> None:
        self.lbl_quality_info.setText(f"Última lectura de cámara — {qres.summary}")
        self.lbl_stat_bright.setText(f"{qres.brightness:.0f}")
        self.lbl_stat_sharp.setText(f"{qres.sharpness:.1f}")
        self.lbl_bright_bar_val.setText(f"{qres.brightness:.0f}")
        self.lbl_sharp_bar_val.setText(f"{qres.sharpness:.1f}")
        self.bar_brightness.setValue(max(0, min(255, int(round(qres.brightness)))))
        self.bar_sharpness.setValue(max(0, min(100, int(round((qres.sharpness / 25.0) * 100)))))

        b_c = COLORS["success"] if qres.lighting_ok else COLORS["warning"]
        s_c = COLORS["success"] if qres.sharpness_ok else COLORS["warning"]
        self.dot_bright.setStyleSheet(f"color: {b_c}; font-size: 9px; border: none;")
        self.dot_sharp.setStyleSheet(f"color: {s_c}; font-size: 9px; border: none;")

    def set_database_status(self, status: DatabaseStatus) -> None:
        """Actualiza el indicador de persistencia real (`PostgreSQL mova_db` vs `SQLite`)."""
        self.lbl_db_status.setText(status.label)
        self.lbl_db_status.setToolTip(status.detail)
        if status.connected_postgres:
            self.lbl_db_status.setStyleSheet(tag_stylesheet("ok"))
            self.lbl_pg_sub.setText("Conexión activa · mova_db")
            self.lbl_pg_tag.setText("Conectado")
            self.lbl_pg_tag.setStyleSheet(tag_stylesheet("ok"))
            self.lbl_sq_sub.setText(f"{status.sqlite_path.name} · respaldo automático")
            self.lbl_sq_tag.setText("Listo")
            self.lbl_sq_tag.setStyleSheet(tag_stylesheet("ok"))
        else:
            self.lbl_db_status.setStyleSheet(tag_stylesheet("ac"))
            self.lbl_pg_sub.setText("No disponible · define DATABASE_URL en .env")
            self.lbl_pg_tag.setText("Sin conexión")
            self.lbl_pg_tag.setStyleSheet(tag_stylesheet("no"))
            self.lbl_sq_sub.setText(f"{status.sqlite_path.name} · activo localmente")
            self.lbl_sq_tag.setText("En uso")
            self.lbl_sq_tag.setStyleSheet(tag_stylesheet("ok"))
