"""Vista Activaciones: nivel en vivo por entrada + historial cronológico local (cero simulación).

Conecta directamente a las señales reales de `VisionService.action_state_updated`.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from catalog.consolas import CONTROL_PROTOTIPO, get_controller_profile
from input.manager import ActionState
from recognition.library import ConfigurationLibrary
from recognition.storage import CalibrationProfile
from ui.theme.layout import (
    COLORS,
    CONSOLE_DISPLAY_TITLES,
    bgr_frame_to_qpixmap,
    style_scroll_area,
)

_CAMERA_PLACEHOLDER_TEXT = "Presiona 'Iniciar monitor en vivo' para ver tu cámara"


def _act_bar_idle_style() -> str:
    return (
        f"QProgressBar {{ background-color: {COLORS['bg_elevated']}; "
        f"border: 1px solid {COLORS['border']}; "
        "border-radius: 5px; max-height: 10px; min-height: 10px; } "
        f"QProgressBar::chunk {{ background-color: {COLORS['accent']}; border-radius: 4px; }}"
    )


def _act_bar_on_style() -> str:
    return (
        f"QProgressBar {{ background-color: {COLORS['bg_elevated']}; "
        f"border: 1px solid {COLORS['success']}; "
        "border-radius: 5px; max-height: 10px; min-height: 10px; } "
        f"QProgressBar::chunk {{ background-color: {COLORS['success']}; border-radius: 4px; }}"
    )


@dataclass(frozen=True)
class ActivationEvent:
    """Registro cronológico local de una activación real de entrada."""

    timestamp: float
    hhmmss: str
    console_id: str
    button: str
    label: str
    score: float


def _format_ago(ts: float, now: Optional[float] = None) -> str:
    cur = time.time() if now is None else now
    secs = max(0, int(round(cur - ts)))
    if secs < 60:
        return f"hace {secs} s"
    mins = secs // 60
    if mins < 60:
        return f"hace {mins} min"
    return f"hace {mins // 60} h"


class ActivationsView(QWidget):
    """Barras de nivel en tiempo real por entrada + cámara en vivo + historial cronológico real."""

    live_monitor_toggled = Signal(bool)
    console_selected = Signal(str)
    config_selected = Signal(object, object)  # (CalibrationProfile, Optional[Path])

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        library: Optional[ConfigurationLibrary] = None,
    ) -> None:
        super().__init__(parent)
        self._library: Optional[ConfigurationLibrary] = library
        self._selected_console: str = "prototipo"
        self._filter_button: str = "todos"
        self._active_profile: Optional[CalibrationProfile] = None
        self._active_profile_path: Optional[Path] = None
        self._console_configs: list[tuple[Path, CalibrationProfile]] = []
        self._threshold: float = 0.55
        self._monitor_running: bool = False

        self._row_widgets: dict[str, tuple[QProgressBar, QLabel, QLabel]] = {}
        self._row_meta: dict[str, tuple[QFrame, bool, QLabel, QLabel]] = {}
        self._row_gesture_labels: dict[str, QLabel] = {}
        self._prev_active: dict[str, bool] = {}
        self._last_activated_ts: dict[str, float] = {}
        self._history: list[ActivationEvent] = []
        self._console_btns: dict[str, QPushButton] = {}
        self._filter_btns: dict[str, QPushButton] = {}
        self._camera_status_kind: str = "idle"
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
        root.setContentsMargins(32, 28, 32, 32)
        root.setSpacing(14)

        # Cabecera + botón de monitor en vivo
        hdr = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        lbl_h = QLabel("Activaciones", content)
        lbl_h.setProperty("role", "hero")
        title_col.addWidget(lbl_h)
        lbl_sub = QLabel(
            "Qué tanto activa cada entrada y el momento exacto en que lo hace. Se registra solo en este equipo.",
            content,
        )
        lbl_sub.setProperty("role", "subtitle")
        lbl_sub.setWordWrap(True)
        title_col.addWidget(lbl_sub)
        hdr.addLayout(title_col, stretch=1)

        self.btn_toggle_monitor = QPushButton("Iniciar monitor en vivo", content)
        self.btn_toggle_monitor.setProperty("variant", "primary")
        self.btn_toggle_monitor.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_monitor.clicked.connect(
            lambda: self.live_monitor_toggled.emit(not self._monitor_running)
        )
        hdr.addWidget(self.btn_toggle_monitor, alignment=Qt.AlignTop)
        root.addLayout(hdr)

        # Selector segmentado de consola (.seg) + selector de configuración
        seg_row = QHBoxLayout()
        seg_row.setSpacing(8)
        for cid in ("prototipo", "atari2600", "nes", "snes", "genesis"):
            btn = QPushButton(CONSOLE_DISPLAY_TITLES[cid], content)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _chk, c=cid: self.select_console(c, emit_signal=True))
            self._console_btns[cid] = btn
            seg_row.addWidget(btn)
        seg_row.addStretch()

        lbl_cfg = QLabel("Configuración:", content)
        self._lbl_cfg = lbl_cfg
        lbl_cfg.setProperty("role", "muted")
        lbl_cfg.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; font-weight: 600;"
        )
        seg_row.addWidget(lbl_cfg)

        self.combo_config = QComboBox(content)
        self.combo_config.setMinimumWidth(220)
        self.combo_config.setCursor(Qt.PointingHandCursor)
        self.combo_config.currentIndexChanged.connect(self._on_config_combo_changed)
        seg_row.addWidget(self.combo_config)
        root.addLayout(seg_row)

        # Fila principal: Vista previa de cámara en vivo + Nivel de activación en vivo
        live_row = QHBoxLayout()
        live_row.setSpacing(14)

        # Tarjeta 0: Vista previa de cámara en vivo
        cam_panel = QFrame(content)
        cam_panel.setProperty("panel", True)
        cv_box = QVBoxLayout(cam_panel)
        cv_box.setContentsMargins(18, 16, 18, 16)
        cv_box.setSpacing(10)

        chdr = QHBoxLayout()
        lbl_ct = QLabel("Vista previa de cámara en vivo", cam_panel)
        lbl_ct.setProperty("role", "section")
        chdr.addWidget(lbl_ct)
        chdr.addStretch()
        self.lbl_camera_status = QLabel("Detenida", cam_panel)
        self.lbl_camera_status.setProperty("role", "muted")
        chdr.addWidget(self.lbl_camera_status)
        cv_box.addLayout(chdr)

        self.lbl_camera_preview = QLabel(_CAMERA_PLACEHOLDER_TEXT, cam_panel)
        self.lbl_camera_preview.setAlignment(Qt.AlignCenter)
        self.lbl_camera_preview.setWordWrap(True)
        self.lbl_camera_preview.setMinimumSize(320, 240)
        self.lbl_camera_preview.setStyleSheet(
            f"background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 10px; "
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; font-weight: 600; padding: 14px;"
        )
        cv_box.addWidget(self.lbl_camera_preview, stretch=1)
        live_row.addWidget(cam_panel, stretch=2)

        # Tarjeta 1: Nivel de activación en vivo
        live_panel = QFrame(content)
        live_panel.setProperty("panel", True)
        lv = QVBoxLayout(live_panel)
        lv.setContentsMargins(20, 16, 20, 16)
        lv.setSpacing(8)

        lhdr = QHBoxLayout()
        lbl_lt = QLabel("Nivel de activación en vivo", live_panel)
        lbl_lt.setProperty("role", "section")
        lhdr.addWidget(lbl_lt)
        lhdr.addStretch()
        self.lbl_console_meta = QLabel("Control cuadrado · 6 entradas", live_panel)
        self.lbl_console_meta.setProperty("role", "muted")
        lhdr.addWidget(self.lbl_console_meta)
        lv.addLayout(lhdr)

        self.lbl_no_profile_warning = QLabel("", live_panel)
        self.lbl_no_profile_warning.setWordWrap(True)
        self.lbl_no_profile_warning.setStyleSheet(
            f"background-color: {COLORS['warning_bg']}; "
            f"border: 1px solid {COLORS['warning']}; border-radius: 10px; "
            f"padding: 10px 14px; color: {COLORS['warning_text']}; font-size: 12.5px; font-weight: 600;"
        )
        self.lbl_no_profile_warning.hide()
        lv.addWidget(self.lbl_no_profile_warning)

        self._rows_host = QWidget(live_panel)
        self._rows_layout = QVBoxLayout(self._rows_host)
        self._rows_layout.setContentsMargins(0, 6, 0, 0)
        self._rows_layout.setSpacing(0)
        lv.addWidget(self._rows_host)
        live_row.addWidget(live_panel, stretch=3)
        root.addLayout(live_row)

        # Tarjeta 2: Momento de activación (historial cronológico local)
        hist_panel = QFrame(content)
        hist_panel.setProperty("panel", True)
        self._hist_panel = hist_panel
        hv = QVBoxLayout(hist_panel)
        hv.setContentsMargins(20, 16, 20, 16)
        hv.setSpacing(10)

        hhdr = QHBoxLayout()
        lbl_ht = QLabel("Momento de activación", hist_panel)
        lbl_ht.setProperty("role", "section")
        hhdr.addWidget(lbl_ht)
        hhdr.addStretch()
        self.lbl_event_count = QLabel("0 eventos", hist_panel)
        self.lbl_event_count.setProperty("role", "muted")
        hhdr.addWidget(self.lbl_event_count)

        self.btn_clear_history = QPushButton("Limpiar", hist_panel)
        self.btn_clear_history.setProperty("variant", "ghost")
        self.btn_clear_history.setCursor(Qt.PointingHandCursor)
        self.btn_clear_history.clicked.connect(self.clear_history)
        hhdr.addWidget(self.btn_clear_history)
        hv.addLayout(hhdr)

        # Filtro segmentado por botón
        self._filter_row = QHBoxLayout()
        self._filter_row.setSpacing(6)
        hv.addLayout(self._filter_row)

        self._timeline_host = QWidget(hist_panel)
        self._timeline_layout = QVBoxLayout(self._timeline_host)
        self._timeline_layout.setContentsMargins(0, 4, 0, 0)
        self._timeline_layout.setSpacing(4)
        hv.addWidget(self._timeline_host)

        root.addWidget(hist_panel)
        root.addStretch(1)

        scroll.setWidget(content)
        style_scroll_area(scroll, content)
        outer.addWidget(scroll)

        self._apply_seg_styles()
        self._refresh_config_combo()
        self._rebuild_rows()
        self._rebuild_filter_pills()
        self._rebuild_timeline()
        self._update_calibration_banner()

    def _apply_camera_status_style(self) -> None:
        if self._camera_status_kind == "starting":
            color = COLORS["accent"]
            weight = 600
        elif self._camera_status_kind == "ok":
            color = COLORS["success_text"]
            weight = 700
        elif self._camera_status_kind == "warn":
            color = COLORS["warning_text"]
            weight = 600
        else:
            color = COLORS["text_secondary"]
            weight = 600
        self.lbl_camera_status.setStyleSheet(
            f"color: {color}; font-size: 12px; font-weight: {weight};"
        )

    def apply_theme(self) -> None:
        style_scroll_area(self._scroll, self._content)
        self._lbl_cfg.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; font-weight: 600;"
        )
        self.lbl_camera_preview.setStyleSheet(
            f"background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 10px; "
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; font-weight: 600; padding: 14px;"
        )
        self._apply_camera_status_style()
        self.lbl_no_profile_warning.setStyleSheet(
            f"background-color: {COLORS['warning_bg']}; "
            f"border: 1px solid {COLORS['warning']}; border-radius: 10px; "
            f"padding: 10px 14px; color: {COLORS['warning_text']}; font-size: 12.5px; font-weight: 600;"
        )
        self._apply_seg_styles()
        self._apply_filter_styles()

        idle_css = _act_bar_idle_style()
        on_css = _act_bar_on_style()
        for btn_name, (bar, lbl_p, lbl_s) in self._row_widgets.items():
            is_on = bool(self._prev_active.get(btn_name, False))
            bar.setStyleSheet(on_css if is_on else idle_css)
            lbl_p.setStyleSheet(
                f"color: {COLORS['success_text'] if is_on else COLORS['text_primary']}; "
                "font-size: 13px; font-weight: 700; border: none; background: transparent;"
            )
            lbl_s.setStyleSheet(
                f"color: {COLORS['success_text'] if is_on else COLORS['text_secondary']}; "
                f"font-size: 12px; font-weight: {700 if is_on else 600}; border: none; background: transparent;"
            )
            meta = self._row_meta.get(btn_name)
            if meta is not None:
                row, has_border, lbl_n, lbl_g = meta
                border_bot = (
                    f"border-bottom: 1px solid {COLORS['border']};"
                    if has_border
                    else "border: none;"
                )
                row.setStyleSheet(f"QFrame {{ background: transparent; {border_bot} }}")
                lbl_n.setStyleSheet(
                    f"color: {COLORS['text_primary']}; font-size: 14px; font-weight: 700; "
                    "border: none; background: transparent;"
                )
                lbl_g.setStyleSheet(
                    f"color: {COLORS['text_secondary']}; font-size: 12px; border: none; background: transparent;"
                )
        self._rebuild_timeline()

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    @property
    def is_monitor_running(self) -> bool:
        return self._monitor_running

    @property
    def selected_console(self) -> str:
        return self._selected_console

    @property
    def history(self) -> list[ActivationEvent]:
        return list(self._history)

    @property
    def level_bars(self) -> dict[str, QProgressBar]:
        return {k: v[0] for k, v in self._row_widgets.items()}

    @property
    def row_gesture_labels(self) -> dict[str, str]:
        return {k: lbl.text() for k, lbl in self._row_gesture_labels.items()}

    def set_library(self, library: Optional[ConfigurationLibrary]) -> None:
        """Asocia la biblioteca de configuraciones para poblar el selector por consola."""
        self._library = library
        self._refresh_config_combo()

    def refresh_configs(self, *, selected_path: Optional[Path] = None) -> None:
        """Recarga el combo de configuraciones para la consola actual."""
        if selected_path is not None:
            self._active_profile_path = Path(selected_path)
        self._refresh_config_combo()

    def selected_profile_pair(self) -> Optional[tuple[Path, CalibrationProfile]]:
        """Devuelve `(ruta, perfil)` actualmente seleccionado en el combo de Activaciones."""
        data = self.combo_config.currentData()
        if (
            isinstance(data, tuple)
            and len(data) == 2
            and data[0] is not None
            and isinstance(data[1], CalibrationProfile)
        ):
            return Path(data[0]), data[1]
        return None

    def set_monitor_running(self, running: bool) -> None:
        self._monitor_running = bool(running)
        if self._monitor_running:
            self.btn_toggle_monitor.setText("Detener monitor")
            self.btn_toggle_monitor.setProperty("variant", "dangerSolid")
            self.lbl_camera_status.setText("Iniciando cámara...")
            self._camera_status_kind = "starting"
            self._apply_camera_status_style()
        else:
            self.btn_toggle_monitor.setText("Iniciar monitor en vivo")
            self.btn_toggle_monitor.setProperty("variant", "primary")
            self._reset_camera_preview()
        self.btn_toggle_monitor.style().unpolish(self.btn_toggle_monitor)
        self.btn_toggle_monitor.style().polish(self.btn_toggle_monitor)

    def _reset_camera_preview(self) -> None:
        self.lbl_camera_preview.setPixmap(QPixmap())
        self.lbl_camera_preview.setText(_CAMERA_PLACEHOLDER_TEXT)
        self.lbl_camera_status.setText("Detenida")
        self._camera_status_kind = "idle"
        self._apply_camera_status_style()

    def update_camera_frame(
        self,
        frame_bgr: Optional[np.ndarray],
        landmarks: Optional[np.ndarray] = None,
        face_detected: bool = False,
        fps: float = 0.0,
    ) -> None:
        """Renderiza la vista previa de cámara en vivo con landmarks faciales dibujados."""
        if not self._monitor_running:
            return
        if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
            self.lbl_camera_status.setText("Esperando señal de cámara...")
            return

        target_size_q = self.lbl_camera_preview.size()
        target_tuple: Optional[tuple[int, int]] = (
            (max(120, target_size_q.width() - 8), max(90, target_size_q.height() - 8))
            if target_size_q.width() > 20 and target_size_q.height() > 20
            else None
        )
        pixmap = bgr_frame_to_qpixmap(
            frame_bgr, landmarks=landmarks, target_size=target_tuple
        )
        if not pixmap.isNull():
            self.lbl_camera_preview.setText("")
            self.lbl_camera_preview.setPixmap(pixmap)

        fps_note = f" · {fps:.0f} FPS" if fps > 0.5 else ""
        if face_detected:
            self.lbl_camera_status.setText(f"Rostro detectado{fps_note}")
            self._camera_status_kind = "ok"
            self._apply_camera_status_style()
        else:
            self.lbl_camera_status.setText(f"Buscando rostro...{fps_note}")
            self._camera_status_kind = "warn"
            self._apply_camera_status_style()

    def _list_library_configs_for_console(
        self, console_id: str
    ) -> list[tuple[Path, CalibrationProfile]]:
        if self._library is None:
            return []
        raw_items = []
        if hasattr(self._library, "list_for_console"):
            raw_items = self._library.list_for_console(console_id)
        elif hasattr(self._library, "list_console_configs"):
            raw_items = self._library.list_console_configs(console_id)
        out: list[tuple[Path, CalibrationProfile]] = []
        for item in raw_items or ():
            if (
                isinstance(item, tuple)
                and len(item) == 2
                and isinstance(item[1], CalibrationProfile)
            ):
                out.append((Path(item[0]), item[1]))
        return out

    def _refresh_config_combo(self) -> None:
        configs = self._list_library_configs_for_console(self._selected_console)
        self._console_configs = configs

        self.combo_config.blockSignals(True)
        self.combo_config.clear()

        if not configs:
            if (
                self._active_profile is not None
                and self._active_profile.buttons
                and self._active_profile.console.strip().lower() == self._selected_console
            ):
                label = (
                    f"{self._active_profile.name} (General)"
                    if self._active_profile.is_general
                    else self._active_profile.name
                )
                self.combo_config.addItem(label, (self._active_profile_path, self._active_profile))
                self.combo_config.setEnabled(True)
            else:
                self.combo_config.addItem("Sin configuraciones guardadas", None)
                self.combo_config.setEnabled(False)
            self.combo_config.blockSignals(False)
            return

        selected_idx = 0
        target_path_res = None
        if self._active_profile_path is not None:
            try:
                target_path_res = self._active_profile_path.resolve()
            except Exception:
                target_path_res = self._active_profile_path
        target_name = (
            self._active_profile.name.strip().lower()
            if self._active_profile is not None
            and self._active_profile.console.strip().lower() == self._selected_console
            else ""
        )

        for idx, (fpath, prof) in enumerate(configs):
            display = f"{prof.name} (General)" if prof.is_general else prof.name
            self.combo_config.addItem(display, (fpath, prof))
            matched = False
            if target_path_res is not None:
                try:
                    matched = fpath.resolve() == target_path_res
                except Exception:
                    matched = fpath == target_path_res
            if not matched and target_name and prof.name.strip().lower() == target_name:
                matched = True
            if matched:
                selected_idx = idx

        self.combo_config.setEnabled(True)
        self.combo_config.setCurrentIndex(selected_idx)
        self.combo_config.blockSignals(False)

    def _on_config_combo_changed(self, index: int) -> None:
        if index < 0:
            return
        data = self.combo_config.itemData(index)
        if not (isinstance(data, tuple) and len(data) == 2):
            return
        fpath_obj, prof = data
        if not isinstance(prof, CalibrationProfile):
            return
        fpath = Path(fpath_obj) if fpath_obj is not None else None
        self._active_profile = prof
        self._active_profile_path = fpath
        self._threshold = float(prof.sensitivity)
        self._prev_active.clear()
        self._rebuild_rows()
        self._rebuild_timeline()
        self._update_calibration_banner()
        self.config_selected.emit(prof, fpath)

    def _has_matching_calibration(self) -> bool:
        return (
            self._active_profile is not None
            and bool(self._active_profile.buttons)
            and self._active_profile.console.strip().lower() == self._selected_console
        )

    def _update_calibration_banner(self) -> None:
        if self._has_matching_calibration():
            self.lbl_no_profile_warning.hide()
            self.btn_toggle_monitor.setEnabled(True)
            self.btn_toggle_monitor.setToolTip("")
        else:
            cname = CONSOLE_DISPLAY_TITLES.get(self._selected_console, self._selected_console)
            self.lbl_no_profile_warning.setText(
                f"Sin calibración guardada para {cname}. Calibra esta consola o selecciona "
                "una consola calibrada para iniciar el monitor en vivo."
            )
            self.lbl_no_profile_warning.show()
            if self._monitor_running:
                self.set_monitor_running(False)
            self.btn_toggle_monitor.setEnabled(False)
            self.btn_toggle_monitor.setToolTip(
                f"No hay calibración guardada para {cname}."
            )

    def set_console_profile(
        self,
        console_id: str,
        profile: Optional[CalibrationProfile],
        *,
        active_path: Optional[Path] = None,
    ) -> None:
        """Sincroniza la consola seleccionada y su perfil activo real (o estado sin calibrar)."""
        cid = console_id.strip().lower()
        if cid in self._console_btns:
            self._selected_console = cid
        if profile is not None and profile.buttons and profile.console.strip().lower() == self._selected_console:
            self._active_profile = profile
            self._active_profile_path = Path(active_path) if active_path is not None else self._active_profile_path
            self._threshold = float(profile.sensitivity)
        else:
            self._active_profile = None
            self._active_profile_path = None
        self._filter_button = "todos"
        self._prev_active.clear()
        self._apply_seg_styles()
        self._refresh_config_combo()
        self._rebuild_rows()
        self._rebuild_filter_pills()
        self._rebuild_timeline()
        self._update_calibration_banner()

    def set_active_profile(
        self,
        profile: Optional[CalibrationProfile],
        *,
        active_path: Optional[Path] = None,
    ) -> None:
        target_console = (
            profile.console.strip().lower()
            if profile is not None and profile.console.strip().lower() in self._console_btns
            else self._selected_console
        )
        self.set_console_profile(target_console, profile, active_path=active_path)

    def select_console(self, console_id: str, *, emit_signal: bool = True) -> None:
        cid = console_id.strip().lower()
        if cid not in self._console_btns:
            return
        self._selected_console = cid
        self._filter_button = "todos"
        self._prev_active.clear()
        if (
            self._active_profile is not None
            and self._active_profile.console.strip().lower() != cid
        ):
            self._active_profile = None
            self._active_profile_path = None
        self._apply_seg_styles()
        self._refresh_config_combo()
        self._rebuild_rows()
        self._rebuild_filter_pills()
        self._rebuild_timeline()
        self._update_calibration_banner()
        if emit_signal:
            self.console_selected.emit(cid)

    def set_filter_button(self, button_name: str) -> None:
        self._filter_button = button_name
        self._apply_filter_styles()
        self._rebuild_timeline()

    def clear_history(self) -> None:
        self._history.clear()
        self._last_activated_ts.clear()
        self._rebuild_timeline()
        for btn_name, (_bar, _lbl_p, lbl_s) in self._row_widgets.items():
            if not self._prev_active.get(btn_name, False):
                lbl_s.setText("En reposo")

    def on_action_state(
        self, state: Optional[ActionState], threshold: Optional[float] = None
    ) -> None:
        """Consume el `ActionState` real emitido por `VisionService.action_state_updated`."""
        idle_css = _act_bar_idle_style()
        on_css = _act_bar_on_style()
        if not self._has_matching_calibration():
            for btn_name, (bar, lbl_p, lbl_s) in self._row_widgets.items():
                bar.setValue(0)
                bar.setStyleSheet(idle_css)
                lbl_p.setText("0%")
                lbl_p.setStyleSheet(
                    f"color: {COLORS['text_primary']}; font-size: 13px; font-weight: 700; "
                    "border: none; background: transparent;"
                )
                lbl_s.setText("Sin calibrar")
                lbl_s.setStyleSheet(
                    f"color: {COLORS['text_secondary']}; font-size: 12px; font-weight: 600; "
                    "border: none; background: transparent;"
                )
                self._prev_active[btn_name] = False
            return
        thr = self._threshold if threshold is None else float(threshold)
        scores = state.scores if state is not None else {}
        active_set = set(state.active_buttons) if state is not None else set()
        face_ok = bool(state.face_detected) if state is not None else False
        now = time.time()
        timeline_changed = False

        labels = self._current_labels()
        for btn_name, (bar, lbl_p, lbl_s) in self._row_widgets.items():
            raw = float(scores.get(btn_name, 0.0)) if face_ok else 0.0
            pct = max(0, min(100, int(round(raw * 100.0))))
            # R7.12: máximo 3 acciones simultáneas -> ACTIVO ✓ y el historial dependen
            # estrictamente de que el botón esté dentro de `state.active_buttons`.
            is_on = face_ok and (btn_name in active_set)

            bar.setValue(pct)
            bar.setStyleSheet(on_css if is_on else idle_css)
            lbl_p.setText(f"{pct}%")
            lbl_p.setStyleSheet(
                f"color: {COLORS['success_text'] if is_on else COLORS['text_primary']}; "
                "font-size: 13px; font-weight: 700; border: none; background: transparent;"
            )

            was_on = self._prev_active.get(btn_name, False)
            if is_on and not was_on:
                self._last_activated_ts[btn_name] = now
                ev = ActivationEvent(
                    timestamp=now,
                    hhmmss=datetime.fromtimestamp(now).strftime("%H:%M:%S"),
                    console_id=self._selected_console,
                    button=btn_name,
                    label=labels.get(btn_name, ""),
                    score=raw,
                )
                self._history.insert(0, ev)
                if len(self._history) > 100:
                    del self._history[100:]
                timeline_changed = True
            self._prev_active[btn_name] = is_on

            if is_on:
                lbl_s.setText("ACTIVO ✓")
                lbl_s.setStyleSheet(
                    f"color: {COLORS['success_text']}; font-size: 12px; font-weight: 700; "
                    "border: none; background: transparent;"
                )
            else:
                last_ts = self._last_activated_ts.get(btn_name)
                lbl_s.setText(_format_ago(last_ts, now) if last_ts is not None else "En reposo")
                lbl_s.setStyleSheet(
                    f"color: {COLORS['text_secondary']}; font-size: 12px; font-weight: 600; "
                    "border: none; background: transparent;"
                )

        if timeline_changed:
            self._rebuild_timeline()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _current_button_names(self) -> tuple[str, ...]:
        try:
            return get_controller_profile(self._selected_console).button_names
        except KeyError:
            return CONTROL_PROTOTIPO.button_names

    def _current_labels(self) -> dict[str, str]:
        out: dict[str, str] = {}
        prof = self._active_profile
        for b in self._current_button_names():
            lbl = ""
            if prof is not None and prof.console.strip().lower() == self._selected_console:
                entry = prof.buttons.get(b)
                if isinstance(entry, dict):
                    lbl = str(entry.get("label", "")).strip()
            out[b] = lbl or "Sin calibrar"
        return out

    def _apply_seg_styles(self) -> None:
        for cid, btn in self._console_btns.items():
            on = cid == self._selected_console
            btn.setChecked(on)
            if on:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {COLORS['accent']}; color: {COLORS['text_on_accent']}; "
                    f"border: 1px solid {COLORS['accent']}; border-radius: 9px; "
                    "padding: 6px 12px; font-size: 12.5px; font-weight: 700; }"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {COLORS['bg_elevated']}; color: {COLORS['text_primary']}; "
                    f"border: 1px solid {COLORS['border']}; border-radius: 9px; "
                    "padding: 6px 12px; font-size: 12.5px; font-weight: 600; } "
                    f"QPushButton:hover {{ border-color: {COLORS['accent']}; }}"
                )

    def _apply_filter_styles(self) -> None:
        for key, btn in self._filter_btns.items():
            on = key == self._filter_button
            btn.setChecked(on)
            if on:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {COLORS['accent']}; color: {COLORS['text_on_accent']}; "
                    f"border: 1px solid {COLORS['accent']}; border-radius: 9px; "
                    "padding: 5px 11px; font-size: 12px; font-weight: 700; }"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {COLORS['bg_elevated']}; color: {COLORS['text_primary']}; "
                    f"border: 1px solid {COLORS['border']}; border-radius: 9px; "
                    "padding: 5px 11px; font-size: 12px; font-weight: 600; } "
                    f"QPushButton:hover {{ border-color: {COLORS['accent']}; }}"
                )

    def _rebuild_rows(self) -> None:
        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._row_widgets.clear()
        self._row_meta.clear()
        self._row_gesture_labels.clear()

        buttons = self._current_button_names()
        labels = self._current_labels()
        prof_note = (
            f" · {self._active_profile.name}"
            if self._active_profile is not None
            and self._active_profile.console.strip().lower() == self._selected_console
            else " · Sin calibrar"
        )
        self.lbl_console_meta.setText(
            f"{CONSOLE_DISPLAY_TITLES.get(self._selected_console, self._selected_console)} · "
            f"{len(buttons)} entradas{prof_note}"
        )

        idle_css = _act_bar_idle_style()
        for idx, bname in enumerate(buttons):
            row = QFrame(self._rows_host)
            has_border = idx < len(buttons) - 1
            border_bot = (
                f"border-bottom: 1px solid {COLORS['border']};"
                if has_border
                else "border: none;"
            )
            row.setStyleSheet(f"QFrame {{ background: transparent; {border_bot} }}")
            rh = QHBoxLayout(row)
            rh.setContentsMargins(0, 10, 0, 10)
            rh.setSpacing(12)

            name_box = QHBoxLayout()
            name_box.setSpacing(8)
            lbl_n = QLabel(bname, row)
            lbl_n.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 14px; font-weight: 700; "
                "border: none; background: transparent;"
            )
            lbl_n.setMinimumWidth(86)
            name_box.addWidget(lbl_n)

            lbl_g = QLabel(labels[bname], row)
            lbl_g.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 12px; border: none; background: transparent;"
            )
            lbl_g.setMinimumWidth(120)
            name_box.addWidget(lbl_g)
            rh.addLayout(name_box)

            bar = QProgressBar(row)
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setTextVisible(False)
            bar.setStyleSheet(idle_css)
            rh.addWidget(bar, stretch=1)

            lbl_p = QLabel("0%", row)
            lbl_p.setFixedWidth(48)
            lbl_p.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lbl_p.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 13px; font-weight: 700; "
                "border: none; background: transparent;"
            )
            rh.addWidget(lbl_p)

            lbl_s = QLabel("En reposo" if self._has_matching_calibration() else "Sin calibrar", row)
            lbl_s.setFixedWidth(96)
            lbl_s.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lbl_s.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 12px; font-weight: 600; "
                "border: none; background: transparent;"
            )
            rh.addWidget(lbl_s)

            self._rows_layout.addWidget(row)
            self._row_widgets[bname] = (bar, lbl_p, lbl_s)
            self._row_meta[bname] = (row, has_border, lbl_n, lbl_g)
            self._row_gesture_labels[bname] = lbl_g

    def _rebuild_filter_pills(self) -> None:
        while self._filter_row.count():
            item = self._filter_row.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._filter_btns.clear()

        options = [("todos", "Todas")] + [(b, b) for b in self._current_button_names()]
        for key, label in options:
            btn = QPushButton(label, self._hist_panel)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _chk, k=key: self.set_filter_button(k))
            self._filter_btns[key] = btn
            self._filter_row.addWidget(btn)
        self._filter_row.addStretch()
        self._apply_filter_styles()

    def _rebuild_timeline(self) -> None:
        while self._timeline_layout.count():
            item = self._timeline_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

        keys = set(self._current_button_names())
        filtered = [
            ev
            for ev in self._history
            if ev.console_id == self._selected_console
            and ev.button in keys
            and (self._filter_button == "todos" or ev.button == self._filter_button)
        ]
        n = len(filtered)
        self.lbl_event_count.setText(f"{n} evento{'' if n == 1 else 's'}")

        if not filtered:
            empty = QLabel(
                "Todavía no hay activaciones registradas. Inicia el monitor en vivo o juega con gestos para verlas aquí.",
                self._timeline_host,
            )
            empty.setWordWrap(True)
            empty.setProperty("role", "subtitle")
            empty.setContentsMargins(0, 8, 0, 8)
            self._timeline_layout.addWidget(empty)
            return

        now = time.time()
        for idx, ev in enumerate(filtered[:40]):
            row = QFrame(self._timeline_host)
            bg = COLORS["success_bg"] if idx == 0 else "transparent"
            row.setStyleSheet(
                f"QFrame {{ background-color: {bg}; border-radius: 9px; border: none; }}"
            )
            rh = QHBoxLayout(row)
            rh.setContentsMargins(10, 7, 10, 7)
            rh.setSpacing(10)

            dot = QLabel("●")
            dot.setStyleSheet(
                f"color: {COLORS['success']}; font-size: 9px; border: none; background: transparent;"
            )
            rh.addWidget(dot)

            lbl_t = QLabel(ev.hhmmss)
            lbl_t.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-family: Consolas, monospace; "
                "font-size: 12px; border: none; background: transparent;"
            )
            lbl_t.setFixedWidth(68)
            rh.addWidget(lbl_t)

            lbl_b = QLabel(
                f"<b>{ev.button}</b>  <span style='color:{COLORS['text_secondary']};'>{ev.label}</span>"
            )
            lbl_b.setTextFormat(Qt.RichText)
            lbl_b.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 13px; border: none; background: transparent;"
            )
            rh.addWidget(lbl_b, stretch=1)

            lbl_ago = QLabel(_format_ago(ev.timestamp, now))
            lbl_ago.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 11.5px; border: none; background: transparent;"
            )
            rh.addWidget(lbl_ago)

            lbl_p = QLabel(f"{int(round(ev.score * 100))}%")
            lbl_p.setFixedWidth(48)
            lbl_p.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lbl_p.setStyleSheet(
                f"color: {COLORS['success_text']}; font-size: 12.5px; font-weight: 700; "
                "border: none; background: transparent;"
            )
            rh.addWidget(lbl_p)

            self._timeline_layout.addWidget(row)
