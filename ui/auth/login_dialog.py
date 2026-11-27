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

from PySide6.QtCore import Qt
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
from ui.theme.layout import COLORS, load_app_icon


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

        # Cabecera centrada estilo design_reference.html
        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        top_row.addStretch()
        if self.allow_cancel:
            self.btn_close_x = QPushButton("✕", card)
            self.btn_close_x.setCursor(Qt.PointingHandCursor)
            self.btn_close_x.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            self.btn_close_x.setStyleSheet(
                f"QPushButton {{ background: transparent; color: {COLORS['text_muted']}; "
                "border: none; border-radius: 8px; font-size: 14px; padding: 4px 9px; } "
                f"QPushButton:hover {{ background-color: {COLORS['bg_elevated']}; color: {COLORS['text_primary']}; }}"
            )
            self.btn_close_x.clicked.connect(self.reject)
            top_row.addWidget(self.btn_close_x)
        root.addLayout(top_row)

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
        self.btn_guest_enter.setProperty("variant", "success")
        self.btn_guest_enter.setCursor(Qt.PointingHandCursor)
        self.btn_guest_enter.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.btn_guest_enter.setStyleSheet("padding: 11px 16px; font-size: 13px; font-weight: 700;")
        self.btn_guest_enter.clicked.connect(self._on_guest_clicked)
        gv.addWidget(self.btn_guest_enter)
        root.addWidget(guest_box)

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
        login_tab = QWidget(self.tabs)
        lv = QVBoxLayout(login_tab)
        lv.setContentsMargins(2, 10, 2, 6)
        lv.setSpacing(10)

        u_group = QVBoxLayout()
        u_group.setSpacing(5)
        lbl_u = QLabel("Usuario", login_tab)
        lbl_u.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600;")
        u_group.addWidget(lbl_u)
        self.input_login_user = QLineEdit(login_tab)
        self.input_login_user.setPlaceholderText("Ej: ana_mova")
        self.input_login_user.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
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
        self.input_login_pass.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.input_login_pass.returnPressed.connect(self._on_login_clicked)
        p_group.addWidget(self.input_login_pass)
        lv.addLayout(p_group)

        self.chk_remember_login = QCheckBox("Mantener sesión iniciada en este equipo", login_tab)
        self.chk_remember_login.setChecked(True)
        self.chk_remember_login.setCursor(Qt.PointingHandCursor)
        self.chk_remember_login.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        lv.addWidget(self.chk_remember_login)

        self.btn_login = QPushButton("Iniciar sesión", login_tab)
        self.btn_login.setProperty("variant", "primary")
        self.btn_login.setCursor(Qt.PointingHandCursor)
        self.btn_login.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.btn_login.setStyleSheet("padding: 11px 16px; font-size: 13px; font-weight: 700;")
        self.btn_login.clicked.connect(self._on_login_clicked)
        lv.addWidget(self.btn_login)
        lv.addStretch(1)

        self.tabs.addTab(login_tab, "Iniciar sesión")

        # --- Pestaña 2: Crear cuenta ---
        reg_tab = QWidget(self.tabs)
        rv = QVBoxLayout(reg_tab)
        rv.setContentsMargins(2, 10, 2, 6)
        rv.setSpacing(10)

        rd_group = QVBoxLayout()
        rd_group.setSpacing(5)
        lbl_rd = QLabel("Nombre visible", reg_tab)
        lbl_rd.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600;")
        rd_group.addWidget(lbl_rd)
        self.input_reg_display = QLineEdit(reg_tab)
        self.input_reg_display.setPlaceholderText("Ej: Ana Pérez")
        self.input_reg_display.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        rd_group.addWidget(self.input_reg_display)
        rv.addLayout(rd_group)

        ru_group = QVBoxLayout()
        ru_group.setSpacing(5)
        lbl_ru = QLabel("Nombre de usuario", reg_tab)
        lbl_ru.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600;")
        ru_group.addWidget(lbl_ru)
        self.input_reg_user = QLineEdit(reg_tab)
        self.input_reg_user.setPlaceholderText("Ej: ana_mova (único, sin espacios)")
        self.input_reg_user.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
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
        self.input_reg_pass.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        p1_col.addWidget(self.input_reg_pass)
        pass_row.addLayout(p1_col)

        p2_col = QVBoxLayout()
        p2_col.setSpacing(5)
        lbl_rp2 = QLabel("Confirmar", reg_tab)
        lbl_rp2.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600;")
        p2_col.addWidget(lbl_rp2)
        self.input_reg_confirm = QLineEdit(reg_tab)
        self.input_reg_confirm.setEchoMode(QLineEdit.Password)
        self.input_reg_confirm.setPlaceholderText("Repite la clave")
        self.input_reg_confirm.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.input_reg_confirm.returnPressed.connect(self._on_register_clicked)
        p2_col.addWidget(self.input_reg_confirm)
        pass_row.addLayout(p2_col)
        rv.addLayout(pass_row)

        self.chk_remember_reg = QCheckBox("Mantener sesión iniciada en este equipo", reg_tab)
        self.chk_remember_reg.setChecked(True)
        self.chk_remember_reg.setCursor(Qt.PointingHandCursor)
        self.chk_remember_reg.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        rv.addWidget(self.chk_remember_reg)

        self.btn_register = QPushButton("Crear cuenta", reg_tab)
        self.btn_register.setProperty("variant", "primary")
        self.btn_register.setCursor(Qt.PointingHandCursor)
        self.btn_register.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.btn_register.setStyleSheet("padding: 11px 16px; font-size: 13px; font-weight: 700;")
        self.btn_register.clicked.connect(self._on_register_clicked)
        rv.addWidget(self.btn_register)
        rv.addStretch(1)

        self.tabs.addTab(reg_tab, "Crear cuenta")
        self.tabs.currentChanged.connect(lambda _idx: self.adjustSize())
        root.addWidget(self.tabs, stretch=1)

        # Error inline
        self.lbl_error = QLabel("", card)
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setStyleSheet(
            f"color: {COLORS['danger']}; background-color: rgba(255, 69, 58, 0.14); "
            f"border: 1px solid {COLORS['danger']}; border-radius: 10px; "
            "padding: 8px 12px; font-weight: 600; font-size: 12px;"
        )
        self.lbl_error.hide()
        root.addWidget(self.lbl_error)

        # Pie con estado de BD + Cancelar
        db_status = self.repository.status
        self.lbl_db_badge = QLabel(db_status.label, card)
        self.lbl_db_badge.setAlignment(Qt.AlignCenter)
        badge_color = COLORS["success"] if db_status.connected_postgres else COLORS["text_muted"]
        self.lbl_db_badge.setStyleSheet(
            f"color: {badge_color}; font-size: 12px; font-weight: 600; border: none;"
        )
        self.lbl_db_badge.setToolTip(db_status.detail)
        root.addWidget(self.lbl_db_badge)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        if self.current_user is not None:
            cur_lbl = QLabel(f"Activa: {self.current_user.display_name}", card)
            cur_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; border: none;")
            footer.addWidget(cur_lbl)
        footer.addStretch()

        self.btn_cancel = QPushButton("Cerrar" if self.current_user else "Salir", card)
        self.btn_cancel.setProperty("variant", "ghost")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_cancel.setVisible(self.allow_cancel)
        footer.addWidget(self.btn_cancel)
        root.addLayout(footer)

        outer.addWidget(card)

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
