"""Barra lateral izquierda fija (230 px) fiel a design_reference.html."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from database.connection import DatabaseStatus
from ui.theme.layout import COLORS, LAYOUT

SIDEBAR_NAV_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("home", "⌂", "Inicio"),
    ("consoles", "◉", "Consolas"),
    ("library", "▦", "Biblioteca"),
    ("configs", "⚙", "Configuraciones"),
    ("favs", "♥", "Favoritos"),
    ("stats", "◔", "Estadísticas"),
    ("activations", "⚡", "Activaciones"),
    ("settings", "☰", "Ajustes"),
)


class SidebarNav(QFrame):
    """Navegación lateral izquierda fija de 230 px con perfil activo, estado BD y cerrar sesión."""

    nav_requested = Signal(str)          # "home" | "consoles" | "library" | "configs" | "favs" | "stats" | "activations" | "settings"
    profile_requested = Signal()         # Clic en «Mi perfil» / cambiar cuenta
    logout_requested = Signal()          # Clic en «Cerrar sesión»

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("movaSidebar")
        self.setFixedWidth(LAYOUT.sidebar_width)
        self.setStyleSheet(
            f"QFrame#movaSidebar {{ "
            f"background-color: {COLORS['bg_surface']}; "
            f"border: none; border-right: 1px solid {COLORS['border']}; border-radius: 0px; }}"
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 18, 8, 16)
        outer.setSpacing(4)

        # Logo MOVA (itálico, negrita, acento azul)
        self.lbl_brand = QLabel(
            f'<span style="color:{COLORS["text_primary"]};">M</span>'
            f'<span style="color:{COLORS["accent"]};">OVA</span>'
        )
        self.lbl_brand.setTextFormat(Qt.RichText)
        self.lbl_brand.setStyleSheet(
            "font-size: 24px; font-weight: 800; font-style: italic; "
            "padding: 2px 10px 16px 10px; background: transparent; border: none;"
        )
        outer.addWidget(self.lbl_brand)

        # Navegación vertical (8 secciones)
        nav_font = QFont("Segoe UI", 9)
        self._nav_buttons: dict[str, QPushButton] = {}
        self._active_key: str = "home"

        for key, icon_ch, label in SIDEBAR_NAV_ITEMS:
            btn = QPushButton(f"{icon_ch} {label}")
            btn.setFont(nav_font)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(38)
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.clicked.connect(lambda _checked, k=key: self.nav_requested.emit(k))
            self._nav_buttons[key] = btn
            outer.addWidget(btn)

        outer.addStretch(1)

        # Indicador discreto de base de datos (PostgreSQL mova_db vs SQLite local)
        self.db_pill = QFrame(self)
        self.db_pill.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_root']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 10px; }}"
        )
        db_row = QHBoxLayout(self.db_pill)
        db_row.setContentsMargins(10, 6, 10, 6)
        db_row.setSpacing(7)

        self.lbl_db_dot = QLabel("●", self.db_pill)
        self.lbl_db_dot.setStyleSheet(
            f"color: {COLORS['accent']}; font-size: 10px; border: none; background: transparent;"
        )
        db_row.addWidget(self.lbl_db_dot, stretch=0)

        self.lbl_db_indicator = QLabel("SQLite (mova_local.db)", self.db_pill)
        self.lbl_db_indicator.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 11px; font-weight: 600; "
            "border: none; background: transparent;"
        )
        db_row.addWidget(self.lbl_db_indicator, stretch=1)
        outer.addWidget(self.db_pill)

        # Tarjeta de usuario activo (.me)
        self.user_card = QFrame(self)
        self.user_card.setObjectName("sidebarUserCard")
        self.user_card.setStyleSheet(
            f"QFrame#sidebarUserCard {{ background-color: {COLORS['bg_elevated']}; "
            "border: none; border-radius: 12px; }"
        )
        uc_row = QHBoxLayout(self.user_card)
        uc_row.setContentsMargins(10, 10, 10, 10)
        uc_row.setSpacing(10)

        self.lbl_avatar = QLabel("J", self.user_card)
        self.lbl_avatar.setFixedSize(36, 36)
        self.lbl_avatar.setAlignment(Qt.AlignCenter)
        self.lbl_avatar.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, "
            "stop:0 #0a84ff, stop:1 #bf5af2); "
            "color: #ffffff; font-size: 15px; font-weight: 800; "
            "border-radius: 18px; border: none;"
        )
        uc_row.addWidget(self.lbl_avatar, stretch=0)

        user_meta = QVBoxLayout()
        user_meta.setContentsMargins(0, 0, 0, 0)
        user_meta.setSpacing(1)

        self.lbl_user_name = QLabel("Jugador principal")
        self.lbl_user_name.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 13px; font-weight: 700; "
            "border: none; background: transparent;"
        )
        self.lbl_user_name.setWordWrap(False)
        user_meta.addWidget(self.lbl_user_name)

        self.btn_profile = QPushButton("Mi perfil")
        self.btn_profile.setCursor(Qt.PointingHandCursor)
        self.btn_profile.setFlat(True)
        self.btn_profile.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {COLORS['accent']}; "
            "border: none; padding: 0px; text-align: left; font-size: 12px; font-weight: 600; "
            "min-height: 16px; } "
            "QPushButton:hover { color: #40a0ff; text-decoration: underline; }"
        )
        self.btn_profile.clicked.connect(self.profile_requested.emit)
        user_meta.addWidget(self.btn_profile, alignment=Qt.AlignLeft)
        uc_row.addLayout(user_meta, stretch=1)
        outer.addWidget(self.user_card)

        # Botón inferior: Cerrar sesión
        self.btn_logout = QPushButton("Cerrar sesión")
        self.btn_logout.setCursor(Qt.PointingHandCursor)
        self.btn_logout.setMinimumHeight(36)
        self.btn_logout.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {COLORS['danger']}; "
            "border: none; border-radius: 10px; padding: 8px 12px; text-align: left; "
            "font-size: 13px; font-weight: 600; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_elevated']}; }}"
        )
        self.btn_logout.clicked.connect(self.logout_requested.emit)
        outer.addWidget(self.btn_logout)

        self.set_active_nav("home")

    def nav_buttons(self) -> dict[str, QPushButton]:
        return dict(self._nav_buttons)

    @property
    def active_nav(self) -> str:
        return self._active_key

    def set_active_nav(self, key: str) -> None:
        # Mapear subvistas al ítem principal del sidebar (como en design_reference.html)
        mapped = {
            "games": "consoles",
            "retroarch": "consoles",
            "calibrate": "configs",
            "diagnostics": "settings",
            "profiles": "configs",
        }.get(key, key)
        if mapped not in self._nav_buttons:
            mapped = "home"
        self._active_key = mapped

        for k, btn in self._nav_buttons.items():
            active = k == mapped
            btn.setChecked(active)
            if active:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: rgba(10, 132, 255, 0.16); "
                    f"color: {COLORS['accent']}; border: none; border-radius: 10px; "
                    "padding: 8px 8px; text-align: left; "
                    "font-family: 'Segoe UI', Arial, sans-serif; font-size: 11px; font-weight: 700; }"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: transparent; "
                    f"color: {COLORS['text_muted']}; border: none; border-radius: 10px; "
                    "padding: 8px 8px; text-align: left; "
                    "font-family: 'Segoe UI', Arial, sans-serif; font-size: 11px; font-weight: 600; } "
                    f"QPushButton:hover {{ background-color: {COLORS['bg_elevated']}; "
                    f"color: {COLORS['text_primary']}; }}"
                )

    def set_active_user_display(self, display_name: str, is_guest: bool = False) -> None:
        name = display_name.strip() or "Jugador principal"
        initial = name[0].upper() if name else "J"
        self.lbl_avatar.setText(initial)
        if is_guest:
            self.lbl_avatar.setStyleSheet(
                "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, "
                "stop:0 #30d158, stop:1 #0a84ff); "
                "color: #ffffff; font-size: 15px; font-weight: 800; "
                "border-radius: 18px; border: none;"
            )
            self.btn_profile.setText("Cambiar cuenta")
        else:
            self.lbl_avatar.setStyleSheet(
                "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, "
                "stop:0 #0a84ff, stop:1 #bf5af2); "
                "color: #ffffff; font-size: 15px; font-weight: 800; "
                "border-radius: 18px; border: none;"
            )
            self.btn_profile.setText("Mi perfil")

        shown = name if len(name) <= 18 else (name[:17] + "…")
        self.lbl_user_name.setText(shown)
        self.lbl_user_name.setToolTip(
            f"{name} ({'Invitado' if is_guest else 'Cuenta registrada'})"
        )

    def set_database_status(self, status: DatabaseStatus) -> None:
        if status.connected_postgres:
            self.lbl_db_dot.setStyleSheet(
                f"color: {COLORS['success']}; font-size: 10px; border: none; background: transparent;"
            )
            self.lbl_db_indicator.setText("PostgreSQL (mova_db)")
        else:
            self.lbl_db_dot.setStyleSheet(
                f"color: {COLORS['warning']}; font-size: 10px; border: none; background: transparent;"
            )
            self.lbl_db_indicator.setText("SQLite local (respaldo)")
        self.db_pill.setToolTip(f"{status.label}\n{status.detail}")
