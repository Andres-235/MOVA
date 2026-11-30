"""Diálogo modal de acceso (Inicio de sesión / Crear cuenta / Acceso invitado 1 clic).

Estética fiel a `.mcard` de `design_reference.html`:
- Logo itálico MOVA + subtítulo accesible.
- Botón siempre visible de un clic «Entrar sin contraseña (Jugador invitado)» que NO persiste
  el inicio de sesión automático al reiniciar la app (sus configuraciones sí se conservan en BD).
- Pestañas limpias «Iniciar sesión» y «Crear cuenta»: las cuentas registradas SÍ guardan su
  sesión activa en el equipo hasta que el usuario pulse explícitamente «Cerrar sesión».
- Layouts flexibles (cero alturas fijas) con `spacing=10` y `adjustSize()` para evitar cualquier
  solapamiento entre campos, checkbox y botones.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from database.repository import MovaRepository, UserRecord
from ui.theme.layout import COLORS, SVG_ICONS, load_app_icon, render_svg_icon


class LoginDialog(QDialog):
    """Modal de acceso con estética oscura de design_reference.html y layouts flexibles sin solapamientos."""

    def __init__(
        self,
        repository: MovaRepository,
        current_user: Optional[UserRecord] = None,
        allow_cancel: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.repository = repository
        self.current_user = current_user
        self.allow_cancel = allow_cancel
        self.authenticated_user: Optional[UserRecord] = None
        self.remember_session: bool = False

        self.setWindowTitle("MOVA — Acceso")
        app_icon = load_app_icon()
        if not app_icon.isNull():
            self.setWindowIcon(app_icon)
        self.setModal(True)
        self.setMinimumWidth(480)
        self.setStyleSheet(
            f"QDialog {{ background-color: {COLORS['bg_root']}; color: {COLORS['text_primary']}; }}"
        )
        self._build_ui()
        self.adjustSize()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 20, 20, 20)
        outer.setSpacing(10)

        # Tarjeta modal principal (.mcard, radio 20px)
        card = QFrame(self)
        card.setProperty("modalCard", True)
        root = QVBoxLayout(card)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        # Cabecera centrada (solo la X nativa de la barra de título de Windows)
        lbl_brand = QLabel(
            f'<span style="color:{COLORS["text_primary"]};">M</span>'
            f'<span style="color:{COLORS["accent"]};">OVA</span>',
            card,
        )
        lbl_brand.setTextFormat(Qt.RichText)
        lbl_brand.setAlignment(Qt.AlignCenter)
        lbl_brand.setStyleSheet(
            "font-size: 34px; font-weight: 800; font-style: italic; background: transparent; border: none;"
        )
        root.addWidget(lbl_brand)

        lbl_sub = QLabel("Juega sin límites, con tu rostro.", card)
        lbl_sub.setAlignment(Qt.AlignCenter)
        lbl_sub.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 13px; border: none;")
        root.addWidget(lbl_sub)

        # Botón siempre visible de 1 clic: Entrar sin contraseña (Jugador invitado)
        guest_box = QFrame(card)
        guest_box.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 14px; }}"
        )
        gv = QVBoxLayout(guest_box)
        gv.setContentsMargins(14, 12, 14, 12)
        gv.setSpacing(8)

        lbl_g_hint = QLabel(
            "Acceso accesible de un clic (no guarda inicio automático al reiniciar)",
            guest_box,
        )
        lbl_g_hint.setWordWrap(True)
        lbl_g_hint.setAlignment(Qt.AlignCenter)
        lbl_g_hint.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; border: none;")
        gv.addWidget(lbl_g_hint)

        self.btn_guest_enter = QPushButton("Entrar sin contraseña (Jugador invitado)", guest_box)
        self.btn_guest_enter.setProperty("variant", "primary")
        self.btn_guest_enter.setCursor(Qt.PointingHandCursor)
        self.btn_guest_enter.setMinimumHeight(44)
        self.btn_guest_enter.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_guest_enter.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['accent']}; color: #FFFFFF; "
            f"border: 2px solid {COLORS['accent']}; border-radius: 10px; "
            "padding: 10px 16px; font-size: 13.5px; font-weight: 700; min-height: 22px; } "
            f"QPushButton:hover {{ background-color: {COLORS['accent_hover']}; "
            f"border-color: {COLORS['accent_hover']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['primary_focus_border']}; }}"
        )
        self.btn_guest_enter.clicked.connect(self._on_guest_clicked)
        gv.addWidget(self.btn_guest_enter)
        root.addWidget(guest_box)

        secondary_btn_css = (
            f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
            f"color: {COLORS['text_primary']}; border: 2px solid {COLORS['border_strong']}; "
            "border-radius: 10px; padding: 10px 16px; font-size: 13.5px; font-weight: 700; "
            "min-height: 22px; } "
            f"QPushButton:hover {{ background-color: {COLORS['btn_hover_bg']}; "
            f"border-color: {COLORS['accent']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )

        # Pestañas limpias estilo .mtabs (Iniciar sesión / Crear cuenta)
        self.tabs = QTabWidget(card)
        self.tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.tabs.setStyleSheet(
            f"QTabWidget::pane {{ background: transparent; border: none; padding-top: 8px; }} "
            f"QTabBar::tab {{ background-color: {COLORS['bg_elevated']}; color: {COLORS['text_muted']}; "
            "border: none; border-radius: 9px; padding: 9px 18px; margin-right: 6px; "
            "font-size: 13px; font-weight: 700; } "
            f"QTabBar::tab:hover {{ color: {COLORS['text_primary']}; }} "
            f"QTabBar::tab:selected {{ background-color: {COLORS['accent']}; color: #ffffff; }}"
        )

        # --- Pestaña 1: Iniciar sesión ---
        self._login_tab = QWidget(self.tabs)
        login_tab = self._login_tab
        lv = QVBoxLayout(login_tab)
        lv.setContentsMargins(2, 8, 2, 2)
        lv.setSpacing(10)

        u_group = QVBoxLayout()
        u_group.setSpacing(5)
        lbl_u = QLabel("Usuario", login_tab)
        lbl_u.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600;")
        u_group.addWidget(lbl_u)
        self.input_login_user = QLineEdit(login_tab)
        self.input_login_user.setPlaceholderText("Ej: ana_mova")
        self.input_login_user.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        u_group.addWidget(self.input_login_user)
        lv.addLayout(u_group)

        p_group = QVBoxLayout()
        p_group.setSpacing(5)
        lbl_p = QLabel("Contraseña", login_tab)
        lbl_p.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600;")
        p_group.addWidget(lbl_p)
        self.input_login_pass = QLineEdit(login_tab)
        self.input_login_pass.setEchoMode(QLineEdit.Password)
        self.input_login_pass.setPlaceholderText("Tu contraseña")
        self.input_login_pass.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.input_login_pass.returnPressed.connect(self._on_login_clicked)
        login_pass_row, self.btn_toggle_login_pass = self._create_password_row(
            self.input_login_pass, login_tab
        )
        p_group.addLayout(login_pass_row)
        lv.addLayout(p_group)

        self.chk_remember_login = QCheckBox("Mantener sesión iniciada en este equipo", login_tab)
        self.chk_remember_login.setChecked(True)
        self.chk_remember_login.setCursor(Qt.PointingHandCursor)
        self.chk_remember_login.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lv.addWidget(self.chk_remember_login)

        self.btn_login = QPushButton("Entrar", login_tab)
        self.btn_login.setProperty("variant", "ghost")
        self.btn_login.setCursor(Qt.PointingHandCursor)
        self.btn_login.setMinimumHeight(44)
        self.btn_login.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_login.setStyleSheet(secondary_btn_css)
        self.btn_login.clicked.connect(self._on_login_clicked)
        lv.addWidget(self.btn_login)

        self.tabs.addTab(login_tab, "Iniciar sesión")

        # --- Pestaña 2: Crear cuenta ---
        self._reg_tab = QWidget(self.tabs)
        reg_tab = self._reg_tab
        rv = QVBoxLayout(reg_tab)
        rv.setContentsMargins(2, 8, 2, 2)
        rv.setSpacing(10)

        rd_group = QVBoxLayout()
        rd_group.setSpacing(5)
        lbl_rd = QLabel("Nombre visible", reg_tab)
        lbl_rd.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600;")
        rd_group.addWidget(lbl_rd)
        self.input_reg_display = QLineEdit(reg_tab)
        self.input_reg_display.setPlaceholderText("Ej: Ana Pérez")
        self.input_reg_display.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        rd_group.addWidget(self.input_reg_display)
        rv.addLayout(rd_group)

        ru_group = QVBoxLayout()
        ru_group.setSpacing(5)
        lbl_ru = QLabel("Nombre de usuario", reg_tab)
        lbl_ru.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600;")
        ru_group.addWidget(lbl_ru)
        self.input_reg_user = QLineEdit(reg_tab)
        self.input_reg_user.setPlaceholderText("Ej: ana_mova (único, sin espacios)")
        self.input_reg_user.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        ru_group.addWidget(self.input_reg_user)
        rv.addLayout(ru_group)

        pass_row = QHBoxLayout()
        pass_row.setSpacing(10)
        p1_col = QVBoxLayout()
        p1_col.setSpacing(5)
        lbl_rp1 = QLabel("Contraseña", reg_tab)
        lbl_rp1.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600;")
        p1_col.addWidget(lbl_rp1)
        self.input_reg_pass = QLineEdit(reg_tab)
        self.input_reg_pass.setEchoMode(QLineEdit.Password)
        self.input_reg_pass.setPlaceholderText("Mín. 4 caracteres")
        self.input_reg_pass.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        reg_p1_row, self.btn_toggle_reg_pass = self._create_password_row(
            self.input_reg_pass, reg_tab, compact=True
        )
        p1_col.addLayout(reg_p1_row)
        pass_row.addLayout(p1_col)

        p2_col = QVBoxLayout()
        p2_col.setSpacing(5)
        lbl_rp2 = QLabel("Confirmar", reg_tab)
        lbl_rp2.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600;")
        p2_col.addWidget(lbl_rp2)
        self.input_reg_confirm = QLineEdit(reg_tab)
        self.input_reg_confirm.setEchoMode(QLineEdit.Password)
        self.input_reg_confirm.setPlaceholderText("Repite la clave")
        self.input_reg_confirm.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.input_reg_confirm.returnPressed.connect(self._on_register_clicked)
        reg_p2_row, self.btn_toggle_reg_confirm = self._create_password_row(
            self.input_reg_confirm, reg_tab, compact=True
        )
        p2_col.addLayout(reg_p2_row)
        pass_row.addLayout(p2_col)
        rv.addLayout(pass_row)

        self.chk_remember_reg = QCheckBox("Mantener sesión iniciada en este equipo", reg_tab)
        self.chk_remember_reg.setChecked(True)
        self.chk_remember_reg.setCursor(Qt.PointingHandCursor)
        self.chk_remember_reg.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        rv.addWidget(self.chk_remember_reg)

        self.btn_register = QPushButton("Crear cuenta", reg_tab)
        self.btn_register.setProperty("variant", "ghost")
        self.btn_register.setCursor(Qt.PointingHandCursor)
        self.btn_register.setMinimumHeight(44)
        self.btn_register.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_register.setStyleSheet(secondary_btn_css)
        self.btn_register.clicked.connect(self._on_register_clicked)
        rv.addWidget(self.btn_register)

        self.tabs.addTab(reg_tab, "Crear cuenta")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self.tabs)

        # Error inline
        self.lbl_error = QLabel("", card)
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setStyleSheet(
            f"color: {COLORS['danger_text']}; background-color: {COLORS['danger_bg']}; "
            f"border: 1px solid {COLORS['danger']}; border-radius: 10px; "
            "padding: 8px 12px; font-weight: 600; font-size: 12px;"
        )
        self.lbl_error.hide()
        root.addWidget(self.lbl_error)

        # Estado de BD: oculto cuando está conectada correctamente; en rojo únicamente si falla
        db_status = self.repository.status
        db_failed = self._is_db_status_failed(db_status)
        self.lbl_db_badge = QLabel(db_status.label, card)
        self.lbl_db_badge.setAlignment(Qt.AlignCenter)
        self.lbl_db_badge.setWordWrap(True)
        self.lbl_db_badge.setStyleSheet(
            f"color: {COLORS['danger_text']}; font-size: 12px; font-weight: 600; border: none;"
        )
        self.lbl_db_badge.setToolTip(db_status.detail)
        self.lbl_db_badge.setVisible(db_failed)
        root.addWidget(self.lbl_db_badge)

        # Pie compacto (solo visible si hay cuenta activa o botón Cerrar/Salir)
        self._footer_wrap = QWidget(card)
        footer = QHBoxLayout(self._footer_wrap)
        footer.setContentsMargins(0, 2, 0, 0)
        footer.setSpacing(10)
        if self.current_user is not None:
            cur_lbl = QLabel(f"Activa: {self.current_user.display_name}", self._footer_wrap)
            cur_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; border: none;")
            footer.addWidget(cur_lbl)
        footer.addStretch()

        self.btn_cancel = QPushButton("Cerrar" if self.current_user else "Salir", self._footer_wrap)
        self.btn_cancel.setProperty("variant", "ghost")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_cancel.setVisible(self.allow_cancel)
        footer.addWidget(self.btn_cancel)
        self._footer_wrap.setVisible(self.current_user is not None or self.allow_cancel)
        root.addWidget(self._footer_wrap)

        outer.addWidget(card)
        self._on_tab_changed(self.tabs.currentIndex())

    @staticmethod
    def _is_db_status_failed(db_status: object) -> bool:
        if db_status is None:
            return False
        connected = getattr(db_status, "connected", True)
        ok_flag = getattr(db_status, "ok", True)
        raw_err = str(
            getattr(db_status, "error", "")
            or getattr(db_status, "error_message", "")
            or ""
        ).strip()
        lbl_low = str(getattr(db_status, "label", "") or "").lower()
        if (
            (connected is False)
            or (ok_flag is False)
            or bool(raw_err)
            or ("error" in lbl_low)
            or ("fall" in lbl_low)
            or ("desconect" in lbl_low)
        ):
            return True
        return False

    def _create_password_row(
        self, line_edit: QLineEdit, parent: QWidget, *, compact: bool = False
    ) -> tuple[QHBoxLayout, QPushButton]:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(line_edit, stretch=1)

        btn_eye = QPushButton("", parent)
        btn_eye.setCheckable(True)
        btn_eye.setCursor(Qt.PointingHandCursor)
        btn_eye.setFixedSize(36 if compact else 40, 38 if compact else 40)
        btn_eye.setIconSize(QSize(18, 18))
        btn_eye.setToolTip("Mostrar / Ocultar contraseña")
        btn_eye.setAccessibleName("Mostrar / Ocultar contraseña")
        btn_eye.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 2px solid {COLORS['border']}; border-radius: 10px; padding: 0px; }} "
            f"QPushButton:hover {{ border-color: {COLORS['accent']}; "
            f"background-color: {COLORS['btn_hover_bg']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )

        def _sync_eye(visible: bool) -> None:
            line_edit.setEchoMode(QLineEdit.Normal if visible else QLineEdit.Password)
            icon_key = "eye_off" if visible else "eye"
            icon_color = COLORS["accent"] if visible else COLORS["text_muted"]
            btn_eye.setIcon(render_svg_icon(SVG_ICONS[icon_key], icon_color, 18))
            btn_eye.setToolTip("Ocultar contraseña" if visible else "Mostrar contraseña")

        btn_eye.toggled.connect(_sync_eye)
        _sync_eye(False)
        row.addWidget(btn_eye)
        return row, btn_eye

    def _on_tab_changed(self, index: int) -> None:
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if w is None:
                continue
            if i == index:
                w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            else:
                w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.tabs.updateGeometry()
        self.adjustSize()

    def _show_error(self, msg: str) -> None:
        self.lbl_error.setText(msg)
        self.lbl_error.show()
        self.adjustSize()

    def _clear_error(self) -> None:
        self.lbl_error.setText("")
        self.lbl_error.hide()

    def _on_guest_clicked(self) -> None:
        """Modo invitado: entra sin contraseña y NO persiste inicio automático al reiniciar."""
        self._clear_error()
        user = self.repository.ensure_default_guest()
        self.authenticated_user = user
        self.remember_session = False
        self.repository.set_remembered_user(None)
        self.accept()

    def _on_login_clicked(self) -> None:
        self._clear_error()
        username = self.input_login_user.text().strip()
        password = self.input_login_pass.text()
        if not username or not password:
            self._show_error("Ingresa tu usuario y contraseña para iniciar sesión.")
            return
        user = self.repository.authenticate_user(username, password)
        if user is None:
            self._show_error("Usuario o contraseña incorrectos. Verifica tus datos.")
            return
        self.authenticated_user = user
        self.remember_session = self.chk_remember_login.isChecked()
        self.repository.set_remembered_user(user.id if self.remember_session else None)
        self.accept()

    def _on_register_clicked(self) -> None:
        self._clear_error()
        display_name = self.input_reg_display.text().strip()
        username = self.input_reg_user.text().strip()
        password = self.input_reg_pass.text()
        confirm = self.input_reg_confirm.text()

        if not display_name:
            self._show_error("El nombre visible es obligatorio.")
            return
        if password != confirm:
            self._show_error("Las contraseñas no coinciden.")
            return
        try:
            user = self.repository.create_user(
                username=username,
                display_name=display_name,
                password=password,
                is_guest=False,
            )
        except ValueError as exc:
            self._show_error(str(exc))
            return

        self.authenticated_user = user
        self.remember_session = self.chk_remember_reg.isChecked()
        self.repository.set_remembered_user(user.id if self.remember_session else None)
        self.accept()
