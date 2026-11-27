"""Cabecera de navegación principal responsive de 2 niveles con «Cuenta: ...» y «Jugar sin gestos»."""

from __future__ import annotations

from typing import Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from recognition.library import LocalAccountInfo


class MainHeaderBar(QFrame):
    """Barra superior persistente responsive en 2 filas (cero recortes en 1280×800 y 1366×768).

    - Fila 1: Marca MOVA + botón clicable «Cuenta: ...» + checkbox real «Jugar sin gestos».
    - Fila 2: Navegación principal (Juegos, Consolas Retro, Calibración, Configuraciones, Diagnóstico).
    """

    nav_requested = Signal(str)          # "games" | "retroarch" | "calibrate" | "profiles" | "diagnostics"
    no_gestures_toggled = Signal(bool)   # True = modo teclado directo activo
    account_dialog_requested = Signal()  # Abre LoginDialog al pulsar «Cuenta: ...»
    account_switched = Signal(str)       # Compatibilidad con flujos de cambio rápido
    add_account_requested = Signal()
    delete_account_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setProperty("panel", True)
        self.setStyleSheet(
            "QFrame[panel='true'] { background-color: #0F172A; "
            "border: none; border-bottom: 1px solid #334155; border-radius: 0px; }"
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 8, 18, 8)
        outer.setSpacing(6)

        nav_font = QFont("Segoe UI", 9)

        # --- Fila 1: Marca MOVA + Cuenta + Jugar sin gestos ---
        row_top = QHBoxLayout()
        row_top.setContentsMargins(0, 0, 0, 0)
        row_top.setSpacing(10)

        brand = QLabel("MOVA")
        brand.setStyleSheet(
            "font-size: 20px; font-weight: 800; color: #38BDF8; letter-spacing: 2px;"
        )
        brand.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        row_top.addWidget(brand)

        subtitle = QLabel("Control Facial Accesible")
        subtitle.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600;")
        subtitle.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        row_top.addWidget(subtitle)

        row_top.addStretch(1)

        # Botón clicable «Cuenta: ...» que abre LoginDialog (inicio de sesión, registro o invitado)
        self.btn_account = QPushButton("Cuenta: Jugador principal")
        self.btn_account.setFont(nav_font)
        self.btn_account.setCursor(Qt.PointingHandCursor)
        self.btn_account.setMinimumHeight(34)
        self.btn_account.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_account.setToolTip(
            "Haz clic para iniciar sesión, crear cuenta nueva o cambiar de jugador."
        )
        self.btn_account.setStyleSheet(
            "QPushButton { background-color: #172235; color: #F8FAFC; border: 1px solid #475569; "
            "border-radius: 8px; padding: 6px 14px; font-family: 'Segoe UI', Arial, sans-serif; "
            "font-size: 12px; font-weight: 700; } "
            "QPushButton:hover { background-color: #22324B; border-color: #38BDF8; color: #FFFFFF; }"
        )
        self.btn_account.clicked.connect(self.account_dialog_requested.emit)
        row_top.addWidget(self.btn_account)

        # Checkbox REAL «Jugar sin gestos» (A15, R15.1–R15.3)
        self.chk_no_gestures = QCheckBox("Jugar sin gestos")
        self.chk_no_gestures.setFont(nav_font)
        self.chk_no_gestures.setCursor(Qt.PointingHandCursor)
        self.chk_no_gestures.setMinimumHeight(34)
        self.chk_no_gestures.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.chk_no_gestures.setToolTip(
            "Al marcarse, deshabilita opciones de gestos y lanza juegos/ROMs directamente con teclado sin cámara ni prueba previa (A15)."
        )
        self.chk_no_gestures.toggled.connect(self._on_no_gestures_toggled)
        # Alias compatible para referencias previas (`QCheckBox` hereda de `QAbstractButton`)
        self.btn_no_gestures = self.chk_no_gestures
        row_top.addWidget(self.chk_no_gestures)

        outer.addLayout(row_top)

        # --- Fila 2: Navegación principal con textos completos y holgados ---
        row_nav = QHBoxLayout()
        row_nav.setContentsMargins(0, 0, 0, 0)
        row_nav.setSpacing(8)

        self._nav_buttons: dict[str, QPushButton] = {}
        nav_items = (
            ("games", "Juegos"),
            ("retroarch", "Consolas Retro"),
            ("calibrate", "Calibración"),
            ("profiles", "Configuraciones"),
            ("diagnostics", "Diagnóstico"),
        )
        for key, label in nav_items:
            btn = QPushButton(label)
            btn.setFont(nav_font)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(34)
            btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            btn.clicked.connect(lambda _checked, k=key: self.nav_requested.emit(k))
            self._nav_buttons[key] = btn
            row_nav.addWidget(btn)

        row_nav.addStretch(1)

        # Insignia discreta de configuración activa en la fila de navegación
        self.lbl_profile = QLabel("Sin config. activa")
        self.lbl_profile.setStyleSheet(
            "background-color: #172235; color: #CBD5E1; border: 1px solid #334155; "
            "border-radius: 12px; padding: 5px 12px; font-size: 11px; font-weight: 600;"
        )
        self.lbl_profile.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        row_nav.addWidget(self.lbl_profile)

        outer.addLayout(row_nav)

        self.set_active_nav("games")
        self._apply_no_gestures_style(False)

    def nav_buttons(self) -> dict[str, QPushButton]:
        return dict(self._nav_buttons)

    def set_active_user_display(self, display_name: str, is_guest: bool = False) -> None:
        """Actualiza el botón «Cuenta: ...» con el nombre del usuario autenticado."""
        name = display_name.strip() or "Jugador principal"
        suffix = (
            " (Invitado)"
            if is_guest
            and "invitado" not in name.lower()
            and name.lower() != "jugador principal"
            else ""
        )
        self.btn_account.setText(f"Cuenta: {name}{suffix}")
        self.btn_account.updateGeometry()
        if self.layout() is not None:
            self.layout().activate()

    def set_accounts(
        self, accounts: Sequence[LocalAccountInfo], active_account_id: str
    ) -> None:
        """Actualiza el texto del botón de cuenta a partir de la cuenta local activa."""
        active_name = "Jugador principal"
        for acc in accounts:
            if acc.account_id == active_account_id:
                active_name = acc.display_name
                break
        self.set_active_user_display(active_name, is_guest=(active_account_id == "default"))

    def set_active_nav(self, key: str) -> None:
        for k, btn in self._nav_buttons.items():
            active = k == key
            btn.setChecked(active)
            if active:
                btn.setStyleSheet(
                    "QPushButton { background-color: #0284C7; color: #FFFFFF; "
                    "border: 1px solid #38BDF8; border-radius: 8px; padding: 6px 14px; "
                    "font-family: 'Segoe UI', Arial, sans-serif; font-size: 12px; font-weight: 700; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background-color: #172235; color: #CBD5E1; "
                    "border: 1px solid #334155; border-radius: 8px; padding: 6px 14px; "
                    "font-family: 'Segoe UI', Arial, sans-serif; font-size: 12px; font-weight: 600; } "
                    "QPushButton:hover { background-color: #22324B; color: #FFFFFF; border-color: #475569; }"
                )
            btn.updateGeometry()

    def set_active_profile_text(self, text: str, verified: bool = False) -> None:
        self.lbl_profile.setText(text)
        border = "#22C55E" if verified else "#334155"
        fg = "#86EFAC" if verified else "#CBD5E1"
        self.lbl_profile.setStyleSheet(
            f"background-color: #172235; color: {fg}; border: 1px solid {border}; "
            "border-radius: 12px; padding: 5px 12px; font-size: 11px; font-weight: 600;"
        )

    def set_no_gestures_mode(self, enabled: bool, emit_signal: bool = False) -> None:
        if not emit_signal:
            self.chk_no_gestures.blockSignals(True)
        self.chk_no_gestures.setChecked(enabled)
        self._apply_no_gestures_style(enabled)
        if not emit_signal:
            self.chk_no_gestures.blockSignals(False)

    def _on_no_gestures_toggled(self, checked: bool) -> None:
        self._apply_no_gestures_style(checked)
        self.no_gestures_toggled.emit(checked)

    def _apply_no_gestures_style(self, enabled: bool) -> None:
        if enabled:
            self.chk_no_gestures.setText("Jugar sin gestos (Teclado)")
            self.chk_no_gestures.setStyleSheet(
                "QCheckBox { background-color: #B45309; color: #FFFFFF; "
                "border: 2px solid #FBBF24; border-radius: 8px; padding: 6px 12px; "
                "font-family: 'Segoe UI', Arial, sans-serif; font-size: 12px; font-weight: 700; } "
                "QCheckBox::indicator { width: 15px; height: 15px; }"
            )
        else:
            self.chk_no_gestures.setText("Jugar sin gestos")
            self.chk_no_gestures.setStyleSheet(
                "QCheckBox { background-color: #172235; color: #FDE68A; "
                "border: 1px solid #F59E0B; border-radius: 8px; padding: 6px 12px; "
                "font-family: 'Segoe UI', Arial, sans-serif; font-size: 12px; font-weight: 700; } "
                "QCheckBox:hover { background-color: #78350F; color: #FFFFFF; } "
                "QCheckBox::indicator { width: 15px; height: 15px; }"
            )
        self.chk_no_gestures.updateGeometry()
