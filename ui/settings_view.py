"""Vista Ajustes fiel a design_reference.html con controles reales conectados al backend."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from database.repository import UserRecord
from ui.theme.layout import COLORS


class SettingsView(QWidget):
    """Ajustes de reconocimiento, privacidad, cuenta y acceso a Diagnóstico."""

    sensitivity_changed = Signal(float)
    laptop_mode_toggled = Signal(bool)
    no_gestures_toggled = Signal(bool)
    stats_setting_toggled = Signal(bool)
    telemetry_setting_toggled = Signal(bool)
    recommendations_setting_toggled = Signal(bool)
    open_diagnostics_requested = Signal()
    change_account_requested = Signal()
    logout_requested = Signal()
    delete_account_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
        root = QVBoxLayout(content)
        root.setContentsMargins(32, 28, 32, 32)
        root.setSpacing(14)

        lbl_h = QLabel("Ajustes", content)
        lbl_h.setProperty("role", "hero")
        root.addWidget(lbl_h)

        container = QWidget(content)
        self._container = container
        container.setMaximumWidth(680)
        cv = QVBoxLayout(container)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(16)

        # --- Reconocimiento ---
        cv.addWidget(self._section_label("Reconocimiento"))
        rec_panel = QFrame(container)
        rec_panel.setProperty("panel", True)
        rv = QVBoxLayout(rec_panel)
        rv.setContentsMargins(18, 8, 18, 8)
        rv.setSpacing(0)

        # Fila sensibilidad general
        sens_row = QHBoxLayout()
        sens_row.setContentsMargins(0, 10, 0, 10)
        s_txt = QVBoxLayout()
        s_txt.setSpacing(2)
        s_txt.addWidget(self._row_title("Sensibilidad general"))
        s_txt.addWidget(self._row_desc("Controla el umbral anti-falsos positivos de los gestos"))
        sens_row.addLayout(s_txt, stretch=1)

        self.slider_sens = QSlider(Qt.Horizontal)
        self.slider_sens.setRange(20, 90)
        self.slider_sens.setValue(55)
        self.slider_sens.setFixedWidth(160)
        self.slider_sens.valueChanged.connect(self._on_sens_changed)
        sens_row.addWidget(self.slider_sens)

        self.lbl_sens_val = QLabel("55%")
        self.lbl_sens_val.setFixedWidth(42)
        self.lbl_sens_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_sens_val.setStyleSheet(
            f"color: {COLORS['accent']}; font-weight: 700; font-size: 13px;"
        )
        sens_row.addWidget(self.lbl_sens_val)
        rv.addLayout(sens_row)
        rv.addWidget(self._divider())

        self.chk_laptop_mode = QCheckBox("")
        self.chk_laptop_mode.setChecked(True)
        self.chk_laptop_mode.setCursor(Qt.PointingHandCursor)
        self.chk_laptop_mode.toggled.connect(self.laptop_mode_toggled.emit)
        rv.addWidget(
            self._switch_row(
                "Modo cámara portátil",
                "Nitidez mínima 5,0 para webcams integradas (desmarcar = modo estricto HD 25,0)",
                self.chk_laptop_mode,
            )
        )
        rv.addWidget(self._divider())

        self.chk_no_gestures = QCheckBox("")
        self.chk_no_gestures.setChecked(False)
        self.chk_no_gestures.setCursor(Qt.PointingHandCursor)
        self.chk_no_gestures.toggled.connect(self.no_gestures_toggled.emit)
        rv.addWidget(
            self._switch_row(
                "Jugar sin gestos (teclado)",
                "Abre todos los juegos directamente con teclado sin cámara ni prueba previa",
                self.chk_no_gestures,
            )
        )
        cv.addWidget(rec_panel)

        # --- Privacidad ---
        cv.addWidget(self._section_label("Privacidad"))
        priv_panel = QFrame(container)
        priv_panel.setProperty("panel", True)
        pv = QVBoxLayout(priv_panel)
        pv.setContentsMargins(18, 8, 18, 8)
        pv.setSpacing(0)

        self.chk_stats = QCheckBox("")
        self.chk_stats.setChecked(True)
        self.chk_stats.setCursor(Qt.PointingHandCursor)
        self.chk_stats.toggled.connect(self.stats_setting_toggled.emit)
        pv.addWidget(
            self._switch_row(
                "Estadísticas de uso",
                "Se guardan solo en este equipo",
                self.chk_stats,
            )
        )
        pv.addWidget(self._divider())

        self.chk_telemetry = QCheckBox("")
        self.chk_telemetry.setChecked(False)
        self.chk_telemetry.setCursor(Qt.PointingHandCursor)
        self.chk_telemetry.toggled.connect(self.telemetry_setting_toggled.emit)
        pv.addWidget(
            self._switch_row(
                "Telemetría del proyecto",
                "Separada de tus estadísticas; desactivada por defecto",
                self.chk_telemetry,
            )
        )
        pv.addWidget(self._divider())

        self.chk_recommendations = QCheckBox("")
        self.chk_recommendations.setChecked(True)
        self.chk_recommendations.setCursor(Qt.PointingHandCursor)
        self.chk_recommendations.toggled.connect(self.recommendations_setting_toggled.emit)
        pv.addWidget(
            self._switch_row(
                "Compartir para recomendaciones",
                "Puedes retirar la autorización cuando quieras",
                self.chk_recommendations,
            )
        )
        cv.addWidget(priv_panel)

        # --- Cuenta ---
        cv.addWidget(self._section_label("Cuenta"))
        acc_panel = QFrame(container)
        acc_panel.setProperty("panel", True)
        av = QVBoxLayout(acc_panel)
        av.setContentsMargins(18, 10, 18, 10)
        av.setSpacing(10)

        acc_row = QHBoxLayout()
        acc_txt = QVBoxLayout()
        acc_txt.setSpacing(2)
        self.lbl_account_name = self._row_title("Jugador principal")
        acc_txt.addWidget(self.lbl_account_name)
        self.lbl_account_meta = self._row_desc("Modo invitado · datos locales en este equipo")
        acc_txt.addWidget(self.lbl_account_meta)
        acc_row.addLayout(acc_txt, stretch=1)

        btn_switch = QPushButton("Cambiar cuenta")
        btn_switch.setProperty("variant", "ghost")
        btn_switch.setCursor(Qt.PointingHandCursor)
        btn_switch.clicked.connect(self.change_account_requested.emit)
        acc_row.addWidget(btn_switch)

        self.btn_logout = QPushButton("Cerrar sesión")
        self.btn_logout.setProperty("variant", "danger")
        self.btn_logout.setCursor(Qt.PointingHandCursor)
        self.btn_logout.clicked.connect(self.logout_requested.emit)
        acc_row.addWidget(self.btn_logout)

        self.btn_delete_account = QPushButton("Eliminar cuenta")
        self.btn_delete_account.setProperty("variant", "danger")
        self.btn_delete_account.setCursor(Qt.PointingHandCursor)
        self.btn_delete_account.clicked.connect(self.delete_account_requested.emit)
        acc_row.addWidget(self.btn_delete_account)
        av.addLayout(acc_row)
        cv.addWidget(acc_panel)

        # --- Diagnóstico ---
        cv.addWidget(self._section_label("Diagnóstico"))
        diag_panel = QFrame(container)
        diag_panel.setProperty("panel", True)
        dv = QHBoxLayout(diag_panel)
        dv.setContentsMargins(18, 14, 18, 14)

        d_txt = QVBoxLayout()
        d_txt.setSpacing(2)
        d_txt.addWidget(self._row_title("Estado del sistema"))
        d_txt.addWidget(
            self._row_desc("Cámara, base de datos PostgreSQL/SQLite y probador de gestos en vivo")
        )
        dv.addLayout(d_txt, stretch=1)

        self.btn_open_diag = QPushButton("Abrir diagnóstico")
        self.btn_open_diag.setProperty("variant", "ghost")
        self.btn_open_diag.setCursor(Qt.PointingHandCursor)
        self.btn_open_diag.clicked.connect(self.open_diagnostics_requested.emit)
        dv.addWidget(self.btn_open_diag)
        cv.addWidget(diag_panel)

        root.addWidget(container)
        root.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll)

    def _section_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setProperty("role", "section")
        return lbl

    def _row_title(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 14px; font-weight: 600; border: none;"
        )
        return lbl

    def _row_desc(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12.5px; border: none;")
        return lbl

    def _divider(self) -> QFrame:
        line = QFrame(self._container)
        line.setFixedHeight(1)
        line.setStyleSheet(f"background-color: {COLORS['border']}; border: none;")
        return line

    def _switch_row(self, title: str, desc: str, chk: QCheckBox) -> QWidget:
        w = QWidget(self._container)
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 10, 0, 10)
        v = QVBoxLayout()
        v.setSpacing(2)
        v.addWidget(self._row_title(title))
        v.addWidget(self._row_desc(desc))
        h.addLayout(v, stretch=1)
        h.addWidget(chk)
        return w

    def _on_sens_changed(self, value: int) -> None:
        self.lbl_sens_val.setText(f"{value}%")
        self.sensitivity_changed.emit(round(value / 100.0, 2))

    def set_sensitivity_value(self, threshold: float) -> None:
        val = max(20, min(90, int(round(threshold * 100))))
        self.slider_sens.blockSignals(True)
        self.slider_sens.setValue(val)
        self.lbl_sens_val.setText(f"{val}%")
        self.slider_sens.blockSignals(False)

    def set_laptop_mode(self, enabled: bool) -> None:
        self.chk_laptop_mode.blockSignals(True)
        self.chk_laptop_mode.setChecked(bool(enabled))
        self.chk_laptop_mode.blockSignals(False)

    def set_no_gestures_mode(self, enabled: bool) -> None:
        self.chk_no_gestures.blockSignals(True)
        self.chk_no_gestures.setChecked(bool(enabled))
        self.chk_no_gestures.blockSignals(False)

    def set_active_user(self, user: UserRecord) -> None:
        self.lbl_account_name.setText(user.display_name)
        if user.is_guest:
            self.lbl_account_meta.setText(
                f"@{user.username} · Invitado (sin inicio de sesión automático al reiniciar)"
            )
            self.btn_delete_account.setVisible(False)
        else:
            self.lbl_account_meta.setText(
                f"@{user.username} · Cuenta registrada (sesión persistente activa)"
            )
            self.btn_delete_account.setVisible(True)
