"""Vista Ajustes fiel a design_reference.html con controles reales conectados al backend."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from database.repository import UserRecord
from ui.theme.layout import COLORS, LAYOUT, style_scroll_area


class _TabFocusToggleButton(QPushButton):
    """Cabecera plegable que muestra foco únicamente al navegar con teclado (`TabFocus`)."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAutoDefault(False)
        self.setDefault(False)
        self.setProperty("keyboardFocus", False)

    def _set_keyboard_focus(self, active: bool) -> None:
        val = bool(active)
        if bool(self.property("keyboardFocus")) != val:
            self.setProperty("keyboardFocus", val)
            st = self.style()
            if st is not None:
                st.unpolish(self)
                st.polish(self)
            self.update()

    def focusInEvent(self, event) -> None:
        is_kb = event.reason() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
        )
        self._set_keyboard_focus(is_kb)
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        self._set_keyboard_focus(False)
        super().focusOutEvent(event)

    def mousePressEvent(self, event) -> None:
        self._set_keyboard_focus(False)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self._set_keyboard_focus(False)
        if self.hasFocus():
            self.clearFocus()


class SettingsView(QWidget):
    """Ajustes de apariencia, reconocimiento, privacidad, cuenta y acceso a Diagnóstico."""

    theme_mode_changed = Signal(str)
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
        self._row_titles: list[QLabel] = []
        self._row_descs: list[QLabel] = []
        self._dividers: list[QFrame] = []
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
        root.setContentsMargins(
            LAYOUT.page_margin_x,
            LAYOUT.page_margin_y,
            LAYOUT.page_margin_x,
            LAYOUT.page_margin_x,
        )
        root.setSpacing(14)

        center_row = QHBoxLayout()
        center_row.setContentsMargins(0, 0, 0, 0)
        center_row.setSpacing(0)
        center_row.addStretch(1)

        container = QWidget(content)
        self._container = container
        container.setMaximumWidth(LAYOUT.page_max_width)
        container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        cv = QVBoxLayout(container)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(16)

        lbl_h = QLabel("Ajustes", container)
        lbl_h.setProperty("role", "hero")
        cv.addWidget(lbl_h)

        # --- Apariencia / Sistema ---
        cv.addWidget(self._section_label("Apariencia"))
        theme_panel = QFrame(container)
        theme_panel.setProperty("panel", True)
        tv = QVBoxLayout(theme_panel)
        tv.setContentsMargins(20, 10, 20, 10)
        tv.setSpacing(0)

        theme_widget = QWidget(theme_panel)
        theme_widget.setProperty("optionRow", True)
        theme_widget.setMinimumHeight(44)
        theme_row = QHBoxLayout(theme_widget)
        theme_row.setContentsMargins(0, 10, 0, 10)
        t_txt = QVBoxLayout()
        t_txt.setSpacing(2)
        t_txt.addWidget(self._row_title("Tema de la aplicación"))
        t_txt.addWidget(
            self._row_desc(
                "Adapta automáticamente los colores al tema claro u oscuro de Windows, o elige uno fijo"
            )
        )
        theme_row.addLayout(t_txt, stretch=1)

        self.combo_theme = QComboBox(theme_widget)
        self.combo_theme.setCursor(Qt.PointingHandCursor)
        self.combo_theme.setMinimumWidth(230)
        self.combo_theme.addItem("Seguir tema del sistema", "system")
        self.combo_theme.addItem("Modo oscuro", "dark")
        self.combo_theme.addItem("Modo claro", "light")
        self.combo_theme.currentIndexChanged.connect(self._on_theme_changed)
        theme_row.addWidget(self.combo_theme, alignment=Qt.AlignVCenter)
        tv.addWidget(theme_widget)
        cv.addWidget(theme_panel)

        # --- Reconocimiento ---
        cv.addWidget(self._section_label("Reconocimiento"))
        rec_panel = QFrame(container)
        rec_panel.setProperty("panel", True)
        rv = QVBoxLayout(rec_panel)
        rv.setContentsMargins(20, 10, 20, 12)
        rv.setSpacing(0)

        # Fila sensibilidad general
        sens_widget = QWidget(rec_panel)
        sens_widget.setProperty("optionRow", True)
        sens_widget.setMinimumHeight(44)
        sens_row = QHBoxLayout(sens_widget)
        sens_row.setContentsMargins(0, 10, 0, 10)
        s_txt = QVBoxLayout()
        s_txt.setSpacing(2)
        s_txt.addWidget(self._row_title("Sensibilidad general"))
        s_txt.addWidget(self._row_desc("Controla el umbral anti-falsos positivos de los gestos"))
        sens_row.addLayout(s_txt, stretch=1)

        self.slider_sens = QSlider(Qt.Horizontal)
        self.slider_sens.setRange(20, 90)
        self.slider_sens.setValue(55)
        self.slider_sens.setFixedWidth(180)
        self.slider_sens.valueChanged.connect(self._on_sens_changed)
        sens_row.addWidget(self.slider_sens)

        self.lbl_sens_val = QLabel("55%")
        self.lbl_sens_val.setFixedWidth(46)
        self.lbl_sens_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_sens_val.setStyleSheet(
            f"color: {COLORS['accent']}; font-weight: 700; font-size: 14px;"
        )
        sens_row.addWidget(self.lbl_sens_val)
        rv.addWidget(sens_widget)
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
        rv.addWidget(self._divider())

        # Subbloque plegable: Opciones avanzadas de cámara
        self.btn_toggle_advanced = _TabFocusToggleButton("▸  Opciones avanzadas", rec_panel)
        self.btn_toggle_advanced.setObjectName("btnToggleAdvanced")
        self.btn_toggle_advanced.setProperty("actionBtn", True)
        self.btn_toggle_advanced.setCheckable(True)
        self.btn_toggle_advanced.setChecked(False)
        self.btn_toggle_advanced.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_toggle_advanced.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_advanced.setStyleSheet(self._advanced_toggle_stylesheet())
        self.btn_toggle_advanced.toggled.connect(self._on_advanced_toggled)
        rv.addWidget(self.btn_toggle_advanced)

        self._advanced_box = QFrame(rec_panel)
        self._advanced_box.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 10px; }}"
        )
        adv_lay = QVBoxLayout(self._advanced_box)
        adv_lay.setContentsMargins(16, 12, 16, 12)
        adv_lay.setSpacing(6)

        adv_explain = self._row_desc(
            "Ajusta qué tan estricta es la comprobación de nitidez de tu cámara. "
            "Déjalo activado si usas la cámara integrada de tu portátil; desactívalo solo "
            "si usas una webcam externa HD bien iluminada."
        )
        adv_lay.addWidget(adv_explain)

        self.chk_laptop_mode = QCheckBox("")
        self.chk_laptop_mode.setChecked(True)
        self.chk_laptop_mode.setCursor(Qt.PointingHandCursor)
        self.chk_laptop_mode.toggled.connect(self.laptop_mode_toggled.emit)
        adv_lay.addWidget(
            self._switch_row(
                "Modo cámara portátil",
                "Nitidez mínima 5,0 para webcams integradas (desmarcar = modo estricto HD 25,0)",
                self.chk_laptop_mode,
            )
        )
        self._advanced_box.hide()
        rv.addWidget(self._advanced_box)
        cv.addWidget(rec_panel)

        # --- Privacidad ---
        cv.addWidget(self._section_label("Privacidad"))
        priv_panel = QFrame(container)
        priv_panel.setProperty("panel", True)
        pv = QVBoxLayout(priv_panel)
        pv.setContentsMargins(20, 10, 20, 10)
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

        # --- Cuenta (sin botones duplicados de Cambiar cuenta / Cerrar sesión, que viven en el menú lateral) ---
        cv.addWidget(self._section_label("Cuenta"))
        acc_panel = QFrame(container)
        acc_panel.setProperty("panel", True)
        av = QVBoxLayout(acc_panel)
        av.setContentsMargins(20, 14, 20, 14)
        av.setSpacing(8)

        acc_row_w = QWidget(acc_panel)
        acc_row_w.setProperty("optionRow", True)
        acc_row_w.setMinimumHeight(44)
        acc_row = QHBoxLayout(acc_row_w)
        acc_row.setContentsMargins(0, 0, 0, 0)
        acc_txt = QVBoxLayout()
        acc_txt.setSpacing(3)
        self.lbl_account_name = self._row_title("Jugador principal")
        acc_txt.addWidget(self.lbl_account_name)
        self.lbl_account_meta = self._row_desc("Modo invitado · datos locales en este equipo")
        acc_txt.addWidget(self.lbl_account_meta)
        acc_txt.addWidget(
            self._row_desc(
                "Para cambiar de cuenta o cerrar sesión, haz clic en tu perfil en la parte inferior del menú lateral."
            )
        )
        acc_row.addLayout(acc_txt, stretch=1)

        self.btn_delete_account = QPushButton("Eliminar cuenta")
        self.btn_delete_account.setProperty("variant", "danger")
        self.btn_delete_account.setProperty("actionBtn", True)
        self.btn_delete_account.setCursor(Qt.PointingHandCursor)
        self.btn_delete_account.clicked.connect(self.delete_account_requested.emit)
        acc_row.addWidget(self.btn_delete_account, alignment=Qt.AlignVCenter)
        av.addWidget(acc_row_w)
        cv.addWidget(acc_panel)

        # --- Diagnóstico ---
        cv.addWidget(self._section_label("Diagnóstico"))
        diag_panel = QFrame(container)
        diag_panel.setProperty("panel", True)
        dv = QHBoxLayout(diag_panel)
        dv.setContentsMargins(20, 14, 20, 14)

        d_txt = QVBoxLayout()
        d_txt.setSpacing(2)
        d_txt.addWidget(self._row_title("Estado del sistema"))
        d_txt.addWidget(
            self._row_desc("Cámara, almacenamiento local SQLite, entorno del equipo y probador de gestos en vivo")
        )
        dv.addLayout(d_txt, stretch=1)

        self.btn_open_diag = QPushButton("Abrir diagnóstico")
        self.btn_open_diag.setProperty("variant", "ghost")
        self.btn_open_diag.setProperty("actionBtn", True)
        self.btn_open_diag.setCursor(Qt.PointingHandCursor)
        self.btn_open_diag.clicked.connect(self.open_diagnostics_requested.emit)
        dv.addWidget(self.btn_open_diag, alignment=Qt.AlignVCenter)
        cv.addWidget(diag_panel)

        center_row.addWidget(container, stretch=1000)
        center_row.addStretch(1)
        root.addLayout(center_row)
        root.addStretch(1)

        scroll.setWidget(content)
        style_scroll_area(scroll, content)
        outer.addWidget(scroll)
        self.apply_theme()

    def _on_theme_changed(self, _index: int) -> None:
        mode = str(self.combo_theme.currentData() or "system")
        self.theme_mode_changed.emit(mode)

    def set_theme_mode(self, theme_mode: str) -> None:
        target = str(theme_mode or "system").strip().lower()
        if target not in ("system", "dark", "light"):
            target = "system"
        self.combo_theme.blockSignals(True)
        for i in range(self.combo_theme.count()):
            if str(self.combo_theme.itemData(i)) == target:
                self.combo_theme.setCurrentIndex(i)
                break
        self.combo_theme.blockSignals(False)

    @staticmethod
    def _advanced_toggle_stylesheet() -> str:
        return (
            "QPushButton#btnToggleAdvanced { background-color: transparent; "
            f"color: {COLORS['text_secondary']}; border: 2px solid transparent; "
            "border-radius: 8px; text-align: left; padding: 8px 4px; "
            "font-size: 14px; font-weight: 700; min-height: 44px; outline: none; } "
            f"QPushButton#btnToggleAdvanced:hover {{ color: {COLORS['text_primary']}; "
            "border: 2px solid transparent; } "
            "QPushButton#btnToggleAdvanced:focus { border: 2px solid transparent; outline: none; } "
            f"QPushButton#btnToggleAdvanced[keyboardFocus=\"true\"]:focus {{ "
            f"border: 2px solid {COLORS['accent']}; outline: none; }}"
        )

    def apply_theme(self) -> None:
        style_scroll_area(self._scroll, self._content)
        self.lbl_sens_val.setStyleSheet(
            f"color: {COLORS['accent']}; font-weight: 700; font-size: 14px;"
        )
        self.btn_toggle_advanced.setStyleSheet(self._advanced_toggle_stylesheet())
        self._advanced_box.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 10px; }}"
        )
        for lbl in self._row_titles:
            lbl.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 15px; font-weight: 600; border: none;"
            )
        for lbl in self._row_descs:
            lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 13px; border: none;")
        for line in self._dividers:
            line.setStyleSheet(f"background-color: {COLORS['border']}; border: none;")

    def _on_advanced_toggled(self, expanded: bool) -> None:
        self._advanced_box.setVisible(bool(expanded))
        self.btn_toggle_advanced.setText(
            "▾  Opciones avanzadas" if expanded else "▸  Opciones avanzadas"
        )

    def _section_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setProperty("role", "section")
        return lbl

    def _row_title(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 15px; font-weight: 600; border: none;"
        )
        self._row_titles.append(lbl)
        return lbl

    def _row_desc(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 13px; border: none;")
        self._row_descs.append(lbl)
        return lbl

    def _divider(self) -> QFrame:
        line = QFrame(self._container)
        line.setFixedHeight(1)
        line.setStyleSheet(f"background-color: {COLORS['border']}; border: none;")
        self._dividers.append(line)
        return line

    def _switch_row(self, title: str, desc: str, chk: QCheckBox) -> QWidget:
        w = QWidget(self._container)
        w.setProperty("optionRow", True)
        w.setMinimumHeight(44)
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 10, 0, 10)
        v = QVBoxLayout()
        v.setSpacing(2)
        v.addWidget(self._row_title(title))
        v.addWidget(self._row_desc(desc))
        h.addLayout(v, stretch=1)
        h.addWidget(chk, alignment=Qt.AlignVCenter)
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
