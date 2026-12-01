"""Ventana principal de MOVA (PySide6 — Rediseño fiel a design_reference.html + backend real).

Coordina:
- Navegación lateral izquierda fija de 230 px (`SidebarNav`) con 8 vistas:
  Inicio, Consolas, Biblioteca, Configuraciones, Favoritos, Estadísticas, Activaciones y Ajustes
  (+ subvistas Juegos / Consolas Retro / Calibración / Diagnóstico).
- Persistencia de sesión para cuentas registradas vs. modo Invitado sin persistencia automática.
- Sesión única persistente de cámara (`VisionService`) sin reaperturas innecesarias.
- Botón único inteligente `▶ Jugar` en Juegos y Consolas Retro:
  con «Jugar sin gestos» lanza directo en teclado; sin marcar lanza directo `PreTestDialog`
  con la configuración elegida en el combo (sin diálogos intermedios).
- Señales reales de `VisionService` hacia `DiagnosticsView`, `ActivationsView`, `CalibrationView`,
  `PreTestDialog` y `FloatingCameraOverlay`.
"""

from __future__ import annotations

from datetime import datetime
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from catalog.catalogo import ALL_CONSOLE_IDS
from catalog.consolas import CONTROL_PROTOTIPO, get_controller_profile
from core.paths import get_app_root
from core.platform import EnvironmentReport, PlatformRequirements, run_environment_check
from database.connection import DatabaseManager
from database.repository import MovaRepository, UserRecord
from emulator.launcher import RetroArchLauncher
from emulator.retroarch import CONSOLE_EMULATOR_SPECS, RetroArchManager
from games import MINIGAME_CATALOG, ScoreStore
from games.base import (
    GAME_VARIANT_STANDARD,
    get_session_game_variant,
    reset_session_game_variant,
    set_session_game_variant,
)
from games.host_widget import GameHostWindow
from input.manager import ActionState, get_foreground_window_pid
from recognition.interfaces import FaceObservation
from recognition.library import AccountRegistry, ConfigurationLibrary
from recognition.storage import (
    DEFAULT_CALIBRATIONS_DIR,
    CalibrationProfile,
    is_profile_feature_compatible,
    list_calibrations,
    load_calibration,
    load_sensitivity_from_file,
    next_version_name,
    save_calibration,
    update_sensitivity_in_file,
)
from ui.activations_view import ActivationsView
from ui.auth.login_dialog import LoginDialog
from ui.calibration_view import CalibrationView
from ui.diagnostics_view import DiagnosticsView
from ui.favorites_view import FavoritesView
from ui.floating_overlay import FloatingCameraOverlay
from ui.games_view import GamesView
from ui.home_view import HomeView
from ui.library_view import GameLibraryCard, LibraryView
from ui.play_config_dialog import TemporaryConfigPostDialog
from ui.pretest.controller import AttemptCounterStore
from ui.pretest.dialog import PreTestDialog, PreTestView
from ui.profiles_view import ProfilesView
from ui.retroarch_view import RetroArchView
from ui.settings_view import SettingsView
from ui.stats_view import StatsView
from ui.theme.layout import (
    COLORS,
    LAYOUT,
    SVG_ICONS,
    apply_app_theme,
    apply_theme_to_widget_tree,
    apply_window_background_palette,
    get_active_stylesheet,
    get_theme_apply_seq,
    load_app_icon,
    render_svg_icon,
    resolve_theme_mode,
    style_scroll_area,
)
from ui.vision_service import VisionService
from ui.widgets.avatar_wireframe import AvatarWireframeWidget


class _SidebarToggleButton(QPushButton):
    """Botón `☰` que solo muestra anillo de foco al navegar con teclado (`TabFocus`), nunca tras clic."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("btnToggleCollapse")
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


class _CollapsibleSidebarNav(QFrame):
    """Barra lateral colapsable (`232 px` <-> `68 px`) con iconos SVG uniformes y menú de perfil."""

    nav_requested = Signal(str)
    profile_requested = Signal()
    logout_requested = Signal()
    collapsed_changed = Signal(bool)

    EXPANDED_WIDTH = LAYOUT.sidebar_width
    COLLAPSED_WIDTH = LAYOUT.sidebar_collapsed_width

    _NAV_GROUPS: tuple[tuple[str, tuple[tuple[str, str, str], ...]], ...] = (
        (
            "JUGAR",
            (
                ("home", "Inicio", "home"),
                ("library", "Biblioteca", "library"),
                ("favs", "Favoritos", "favorites"),
            ),
        ),
        (
            "CONTROL",
            (
                ("configs", "Configuraciones", "sliders"),
                ("activations", "Activaciones", "activity"),
                ("stats", "Estadísticas", "bar_chart"),
            ),
        ),
        (
            "SISTEMA",
            (
                ("settings", "Ajustes", "settings"),
            ),
        ),
    )

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._collapsed: bool = False
        self._active_key: str = "home"
        self._user_name: str = "Jugador principal"
        self._user_is_guest: bool = True
        self._db_error_msg: str = ""

        self.nav_buttons: dict[str, QPushButton] = {}
        self._btn_meta: dict[str, tuple[str, str]] = {}  # key -> (label, icon_key)
        self._group_headers: list[QLabel] = []
        self._dividers: list[QFrame] = []
        self._anim_group: Optional[QParallelAnimationGroup] = None

        self.setMinimumWidth(self.EXPANDED_WIDTH)
        self.setMaximumWidth(self.EXPANDED_WIDTH)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.setObjectName("_CollapsibleSidebarNav")
        self.setStyleSheet(
            f"QFrame#_CollapsibleSidebarNav {{ background-color: {COLORS['bg_surface']}; "
            f"border-right: 1px solid {COLORS['border']}; border-radius: 0px; }}"
        )

        self._build_ui()
        self.set_active_nav("home")

    @property
    def is_collapsed(self) -> bool:
        return self._collapsed

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 14, 10, 14)
        root.setSpacing(6)
        self._root_layout = root

        # Cabecera: logo MOVA + botón colapsar SVG (20x20)
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 2, 2, 8)
        brand_row.setSpacing(8)
        self._brand_row = brand_row

        self._brand_wrap = QWidget(self)
        bw_lay = QHBoxLayout(self._brand_wrap)
        bw_lay.setContentsMargins(0, 0, 0, 0)
        bw_lay.setSpacing(8)

        self._lbl_logo_icon = QLabel(self._brand_wrap)
        app_icon = load_app_icon()
        if not app_icon.isNull():
            self._lbl_logo_icon.setPixmap(app_icon.pixmap(26, 26))
        self._lbl_logo_icon.setFixedSize(26, 26)
        bw_lay.addWidget(self._lbl_logo_icon)

        self._lbl_brand = QLabel("MOVA", self._brand_wrap)
        self._lbl_brand.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 19px; font-weight: 800; "
            "letter-spacing: 0.8px; border: none; background: transparent;"
        )
        bw_lay.addWidget(self._lbl_brand)
        bw_lay.addStretch(1)
        brand_row.addWidget(self._brand_wrap, stretch=1)

        self.btn_toggle_collapse = _SidebarToggleButton("", self)
        self.btn_toggle_collapse.setProperty("navBtn", True)
        self.btn_toggle_collapse.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_toggle_collapse.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_collapse.setFixedSize(44, 44)
        self.btn_toggle_collapse.setIcon(
            render_svg_icon(SVG_ICONS["menu_toggle"], COLORS["text_muted"], 20)
        )
        self.btn_toggle_collapse.setIconSize(QSize(20, 20))
        self.btn_toggle_collapse.setToolTip("Colapsar menú")
        self.btn_toggle_collapse.setStyleSheet(self._toggle_collapse_stylesheet())
        self.btn_toggle_collapse.clicked.connect(self.toggle_collapsed)
        brand_row.addWidget(self.btn_toggle_collapse, alignment=Qt.AlignVCenter)
        root.addLayout(brand_row)

        # 3 bloques de navegación separados por líneas divisoras y micro-encabezados
        for g_idx, (group_title, items) in enumerate(self._NAV_GROUPS):
            if g_idx > 0:
                div = QFrame(self)
                div.setFixedHeight(1)
                div.setStyleSheet(f"background-color: {COLORS['border']}; border: none;")
                self._dividers.append(div)
                root.addSpacing(4)
                root.addWidget(div)
                root.addSpacing(4)

            hdr_lbl = QLabel(group_title, self)
            hdr_lbl.setStyleSheet(
                f"color: {COLORS['text_muted']}; font-size: 11px; font-weight: 700; "
                "letter-spacing: 1.0px; padding: 4px 10px 2px 10px; "
                "border: none; background: transparent;"
            )
            self._group_headers.append(hdr_lbl)
            root.addWidget(hdr_lbl)

            for key, label, icon_key in items:
                btn = QPushButton(label, self)
                btn.setProperty("navBtn", True)
                btn.setCheckable(True)
                btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setMinimumHeight(44)
                btn.setIconSize(QSize(20, 20))
                btn.setToolTip(label)
                btn.clicked.connect(lambda _chk=False, k=key: self.nav_requested.emit(k))
                self.nav_buttons[key] = btn
                self._btn_meta[key] = (label, icon_key)
                root.addWidget(btn)

        root.addStretch(1)

        # Separador inferior + bloque de usuario clicable (menú Cambiar cuenta / Cerrar sesión)
        bottom_div = QFrame(self)
        bottom_div.setFixedHeight(1)
        bottom_div.setStyleSheet(f"background-color: {COLORS['border']}; border: none;")
        self._dividers.append(bottom_div)
        root.addWidget(bottom_div)
        root.addSpacing(4)

        self.btn_user_menu = QPushButton(self)
        self.btn_user_menu.setProperty("navBtn", True)
        self.btn_user_menu.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_user_menu.setCursor(Qt.PointingHandCursor)
        self.btn_user_menu.setMinimumHeight(52)
        self.btn_user_menu.setStyleSheet(
            "QPushButton { background-color: transparent; border: 2px solid transparent; "
            "border-radius: 11px; padding: 6px 8px; text-align: left; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_elevated']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        self.btn_user_menu.clicked.connect(self._open_user_popup_menu)

        u_lay = QHBoxLayout(self.btn_user_menu)
        u_lay.setContentsMargins(2, 2, 2, 2)
        u_lay.setSpacing(10)
        self._user_layout = u_lay

        # Avatar circular + punto rojo discreto SOLO si falla la conexión a la BD
        self._avatar_wrap = QWidget(self.btn_user_menu)
        self._avatar_wrap.setFixedSize(36, 36)
        self._avatar_wrap.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._lbl_avatar = QLabel("J", self._avatar_wrap)
        self.lbl_avatar = self._lbl_avatar
        self._lbl_avatar.setGeometry(0, 0, 34, 34)
        self._lbl_avatar.setAlignment(Qt.AlignCenter)
        self._lbl_avatar.setStyleSheet(
            f"background-color: {COLORS['accent_soft']}; color: {COLORS['accent']}; "
            f"border: 1px solid {COLORS['accent']}; border-radius: 17px; "
            "font-size: 14px; font-weight: 800;"
        )
        self._lbl_db_error_dot = QLabel("", self._avatar_wrap)
        self._lbl_db_error_dot.setGeometry(25, 0, 10, 10)
        self._lbl_db_error_dot.setStyleSheet(
            f"background-color: {COLORS['danger']}; border: 2px solid {COLORS['bg_surface']}; "
            "border-radius: 5px;"
        )
        self._lbl_db_error_dot.hide()
        u_lay.addWidget(self._avatar_wrap, alignment=Qt.AlignVCenter)

        self._user_text_wrap = QWidget(self.btn_user_menu)
        self._user_text_wrap.setAttribute(Qt.WA_TransparentForMouseEvents)
        ut_lay = QVBoxLayout(self._user_text_wrap)
        ut_lay.setContentsMargins(0, 0, 0, 0)
        ut_lay.setSpacing(1)
        self._lbl_user_name = QLabel(self._user_name, self._user_text_wrap)
        self.lbl_user_name = self._lbl_user_name
        self._lbl_user_name.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 14px; font-weight: 700; "
            "border: none; background: transparent;"
        )
        self._lbl_user_role = QLabel("Invitado", self._user_text_wrap)
        self.lbl_user_role = self._lbl_user_role
        self._lbl_user_role.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 12px; "
            "border: none; background: transparent;"
        )
        ut_lay.addWidget(self._lbl_user_name)
        ut_lay.addWidget(self._lbl_user_role)
        u_lay.addWidget(self._user_text_wrap, stretch=1)

        root.addWidget(self.btn_user_menu)
        self._refresh_nav_styles()

    def _open_user_popup_menu(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(get_active_stylesheet())
        act_switch = QAction(
            render_svg_icon(SVG_ICONS["user"], COLORS["text_primary"], 18),
            "Cambiar cuenta",
            menu,
        )
        act_switch.triggered.connect(self.profile_requested.emit)
        menu.addAction(act_switch)

        menu.addSeparator()

        act_logout = QAction(
            render_svg_icon(SVG_ICONS["logout"], COLORS["danger"], 18),
            "Cerrar sesión",
            menu,
        )
        act_logout.triggered.connect(self.logout_requested.emit)
        menu.addAction(act_logout)

        menu_size = menu.sizeHint()
        if self._collapsed:
            pos = self.btn_user_menu.mapToGlobal(
                QPoint(self.btn_user_menu.width() + 6, self.btn_user_menu.height() - menu_size.height())
            )
        else:
            pos = self.btn_user_menu.mapToGlobal(QPoint(0, -menu_size.height() - 6))
        menu.exec(pos)

    @staticmethod
    def _toggle_collapse_stylesheet() -> str:
        return (
            "QPushButton#btnToggleCollapse { "
            "background-color: transparent; border: 2px solid transparent; "
            "border-radius: 10px; padding: 0px; outline: none; } "
            f"QPushButton#btnToggleCollapse:hover {{ "
            f"background-color: {COLORS['bg_elevated']}; border: 2px solid transparent; }} "
            f"QPushButton#btnToggleCollapse:pressed {{ "
            f"background-color: {COLORS['bg_card_hover']}; border: 2px solid transparent; }} "
            "QPushButton#btnToggleCollapse:focus { "
            "border: 2px solid transparent; outline: none; } "
            f"QPushButton#btnToggleCollapse[keyboardFocus=\"true\"]:focus {{ "
            f"border: 2px solid {COLORS['accent']}; outline: none; }}"
        )

    def apply_theme(self) -> None:
        self.setStyleSheet(
            f"QFrame#_CollapsibleSidebarNav {{ background-color: {COLORS['bg_surface']}; "
            f"border-right: 1px solid {COLORS['border']}; border-radius: 0px; }}"
        )
        self._lbl_brand.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 19px; font-weight: 800; "
            "letter-spacing: 0.8px; border: none; background: transparent;"
        )
        self.btn_toggle_collapse.setIcon(
            render_svg_icon(SVG_ICONS["menu_toggle"], COLORS["text_muted"], 20)
        )
        self.btn_toggle_collapse.setStyleSheet(self._toggle_collapse_stylesheet())
        for div in self._dividers:
            div.setStyleSheet(f"background-color: {COLORS['border']}; border: none;")
        for hdr_lbl in self._group_headers:
            hdr_lbl.setStyleSheet(
                f"color: {COLORS['text_muted']}; font-size: 11px; font-weight: 700; "
                "letter-spacing: 1.0px; padding: 4px 10px 2px 10px; "
                "border: none; background: transparent;"
            )
        self.btn_user_menu.setStyleSheet(
            "QPushButton { background-color: transparent; border: 2px solid transparent; "
            "border-radius: 11px; padding: 6px 8px; text-align: left; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_elevated']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        self._lbl_avatar.setStyleSheet(
            f"background-color: {COLORS['accent_soft']}; color: {COLORS['accent']}; "
            f"border: 1px solid {COLORS['accent']}; border-radius: 17px; "
            "font-size: 14px; font-weight: 800;"
        )
        self._lbl_db_error_dot.setStyleSheet(
            f"background-color: {COLORS['danger']}; border: 2px solid {COLORS['bg_surface']}; "
            "border-radius: 5px;"
        )
        self._lbl_user_name.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 14px; font-weight: 700; "
            "border: none; background: transparent;"
        )
        self._lbl_user_role.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 12px; "
            "border: none; background: transparent;"
        )
        self._refresh_nav_styles()

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed, animate=True)

    def set_collapsed(self, collapsed: bool, *, animate: bool = True) -> None:
        target_state = bool(collapsed)
        if target_state == self._collapsed:
            return
        self._collapsed = target_state
        target_w = self.COLLAPSED_WIDTH if self._collapsed else self.EXPANDED_WIDTH

        self._brand_wrap.setVisible(not self._collapsed)
        for hdr in self._group_headers:
            hdr.setVisible(not self._collapsed)
        self._user_text_wrap.setVisible(not self._collapsed)
        self.btn_toggle_collapse.setToolTip(
            "Expandir menú" if self._collapsed else "Colapsar menú"
        )
        self._refresh_nav_styles()
        self._update_user_tooltip()

        if self._anim_group is not None:
            self._anim_group.stop()

        if animate:
            anim_min = QPropertyAnimation(self, b"minimumWidth", self)
            anim_min.setDuration(180)
            anim_min.setStartValue(self.width())
            anim_min.setEndValue(target_w)
            anim_min.setEasingCurve(QEasingCurve.InOutCubic)

            anim_max = QPropertyAnimation(self, b"maximumWidth", self)
            anim_max.setDuration(180)
            anim_max.setStartValue(self.width())
            anim_max.setEndValue(target_w)
            anim_max.setEasingCurve(QEasingCurve.InOutCubic)

            group = QParallelAnimationGroup(self)
            group.addAnimation(anim_min)
            group.addAnimation(anim_max)
            self._anim_group = group
            group.start()
        else:
            self.setMinimumWidth(target_w)
            self.setMaximumWidth(target_w)

        self.collapsed_changed.emit(self._collapsed)

    def set_active_nav(self, key: str) -> None:
        alias_map = {
            "consoles": "home",
            "games": "home",
            "retroarch": "home",
            "profiles": "configs",
            "calibrate": "configs",
            "diagnostics": "settings",
        }
        resolved = alias_map.get(key, key)
        if resolved in self.nav_buttons:
            self._active_key = resolved
        self._refresh_nav_styles()

    def _refresh_nav_styles(self) -> None:
        for key, btn in self.nav_buttons.items():
            label, icon_key = self._btn_meta[key]
            active = key == self._active_key
            btn.setChecked(active)
            icon_color = COLORS["accent"] if active else COLORS["text_muted"]
            btn.setIcon(render_svg_icon(SVG_ICONS[icon_key], icon_color, 20))
            btn.setToolTip(label)

            if self._collapsed:
                btn.setText("")
                align_css = "text-align: center; padding: 0px;"
            else:
                btn.setText(f"  {label}")
                align_css = "text-align: left; padding: 0px 12px;"

            if active:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {COLORS['accent_soft']}; "
                    f"color: {COLORS['text_primary']}; border: 2px solid transparent; "
                    f"border-radius: 10px; font-size: 15px; font-weight: 700; "
                    f"min-height: 44px; {align_css} }} "
                    f"QPushButton:hover {{ background-color: {COLORS['accent_soft']}; }} "
                    f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background-color: transparent; "
                    f"color: {COLORS['text_secondary']}; border: 2px solid transparent; "
                    f"border-radius: 10px; font-size: 15px; font-weight: 600; "
                    f"min-height: 44px; {align_css} }} "
                    f"QPushButton:hover {{ background-color: {COLORS['bg_elevated']}; "
                    f"color: {COLORS['text_primary']}; }} "
                    f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
                )

    def set_active_user_display(self, display_name: str, *, is_guest: bool = False) -> None:
        self._user_name = (display_name or "Jugador").strip()
        self._user_is_guest = bool(is_guest)
        self._lbl_user_name.setText(self._user_name)
        self._lbl_user_role.setText("Invitado" if self._user_is_guest else "Cuenta activa")
        initial = self._user_name[0].upper() if self._user_name else "J"
        self._lbl_avatar.setText(initial)
        self._update_user_tooltip()

    def set_database_status(self, status: object) -> None:
        """Oculta el motor de BD en la vista normal; muestra punto rojo SOLO si falla la conexión."""
        failed = False
        err_msg = ""
        if status is not None:
            connected = getattr(status, "connected", True)
            ok_flag = getattr(status, "ok", True)
            raw_err = str(
                getattr(status, "error", "")
                or getattr(status, "error_message", "")
                or ""
            ).strip()
            if (connected is False) or (ok_flag is False) or bool(raw_err):
                failed = True
                err_msg = raw_err or "Error de conexión con la base de datos"
        self._db_error_msg = err_msg if failed else ""
        self._lbl_db_error_dot.setVisible(failed)
        self._update_user_tooltip()

    def _update_user_tooltip(self) -> None:
        role = "Invitado" if self._user_is_guest else "Cuenta registrada"
        tip = f"{self._user_name} ({role}) · Haz clic para cambiar cuenta o cerrar sesión"
        if self._db_error_msg:
            tip += f"\nAlerta de base de datos: {self._db_error_msg}"
        self.btn_user_menu.setToolTip(tip)


@dataclass(frozen=True)
class _PendingPlayContext:
    """Contexto temporal cuando el jugador elige crear una config nueva o temporal al pulsar Jugar."""

    console_id: str
    game_id: str
    game_title: str
    rom_path: Optional[Path] = None


class MainWindow(QMainWindow):
    """Ventana principal de escritorio de MOVA con sidebar izquierdo fijo y vistas integradas."""

    _PASSIVE_NAV_PAGES: frozenset[str] = frozenset(
        {"home", "library", "favs", "configs", "profiles", "stats", "settings"}
    )

    def __init__(
        self,
        calibrations_dir: Path = DEFAULT_CALIBRATIONS_DIR,
        camera_index: int = 0,
        fps: int = 20,
        run_startup_check: bool = True,
        probe_camera_on_startup: bool = True,
        vision_service: Optional[VisionService] = None,
        score_store: Optional[ScoreStore] = None,
        retroarch_manager: Optional[RetroArchManager] = None,
        db_manager: Optional[DatabaseManager] = None,
        repository: Optional[MovaRepository] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._base_calibrations_dir = Path(calibrations_dir)
        is_default_workspace = (
            self._base_calibrations_dir.resolve() == DEFAULT_CALIBRATIONS_DIR.resolve()
        )
        self._user_settings_path = (
            get_app_root() / "data" / "user_settings.json"
            if is_default_workspace
            else (self._base_calibrations_dir.parent / "user_settings.json")
        )
        self._owns_db_manager = db_manager is None and repository is None
        if repository is not None:
            self.repository = repository
            self.db_manager = repository.db
        else:
            default_sqlite = (
                get_app_root() / "data" / "mova_local.db"
                if is_default_workspace
                else (self._base_calibrations_dir.parent / "mova_local.db")
            )
            if db_manager is not None:
                self.db_manager = db_manager
            elif is_default_workspace:
                self.db_manager = DatabaseManager(sqlite_path=default_sqlite)
            else:
                self.db_manager = DatabaseManager(
                    database_url="",
                    sqlite_path=default_sqlite,
                    load_env=False,
                )
            self.repository = MovaRepository(self.db_manager)

        default_user = self.repository.ensure_default_guest()
        remembered_user = self.repository.get_remembered_user()
        self._active_user: UserRecord = remembered_user or default_user

        self.account_registry = AccountRegistry(self._base_calibrations_dir)
        if self._active_user.username != "default":
            self._ensure_local_account_entry(self._active_user)
            self._active_account = self.account_registry.set_active_account(
                self._active_user.username
            )
        else:
            self._active_account = self.account_registry.active_account()

        self.calibrations_dir = self.account_registry.get_account_dir(
            self._active_account.account_id
        )
        self.calibrations_dir.mkdir(parents=True, exist_ok=True)
        self.library = ConfigurationLibrary(
            self.calibrations_dir, account_id=self._active_account.account_id
        )
        self.repository.materialize_db_profiles_to_json(
            self._active_user.id, self.calibrations_dir
        )
        self.repository.sync_json_directory_to_db(
            self._active_user.id, self.calibrations_dir
        )

        self.camera_index = camera_index
        self.score_store = score_store or ScoreStore()
        self.vision = vision_service or VisionService(camera_index=camera_index, fps=fps)
        self.retroarch_manager = retroarch_manager or RetroArchManager()
        self.attempt_counters = AttemptCounterStore(
            storage_path=self.library.attempt_counters_path
        )

        # La variante de sesión SIEMPRE arranca en "standard" y no se persiste entre ejecuciones
        reset_session_game_variant()
        self._no_gestures_mode: bool = False
        self._stats_enabled: bool = self.repository.get_app_setting("stats_enabled", "1") != "0"
        self._telemetry_enabled: bool = self.repository.get_app_setting("telemetry_enabled", "0") == "1"
        self._theme_mode: str = self._load_theme_mode_setting()
        self._color_scheme_connected: bool = False
        self._active_profile: Optional[CalibrationProfile] = None
        self._active_profile_path: Optional[Path] = None
        self._active_path_by_console: dict[str, Path] = {}
        self._pretest_verified_for_next_launch: bool = False
        self._env_report: Optional[EnvironmentReport] = None
        self._camera_error_active: bool = False

        self._active_game_window: Optional[GameHostWindow] = None
        self._active_minigame_instance: Optional[object] = None
        self._minigame_with_gestures: bool = False
        self._active_minigame_id: str = ""
        self._active_minigame_title: str = ""
        self._active_minigame_variant: str = GAME_VARIANT_STANDARD
        self._diagnostics_tester_active: bool = False
        self._activations_monitor_active: bool = False
        self._retroarch_launcher: Optional[RetroArchLauncher] = None
        self._retroarch_session_with_gestures: bool = False
        self._retroarch_session_title: str = ""
        self._retroarch_session_console: str = ""
        self._retroarch_session_game_id: str = ""
        self._retroarch_session_started_mono: Optional[float] = None
        self._retroarch_session_gesture_counts: dict[str, int] = {}
        self._prev_session_active_buttons: set[str] = set()
        self._last_live_state: Optional[ActionState] = None

        self._pending_play: Optional[_PendingPlayContext] = None
        self._current_pretest_ctx: Optional[_PendingPlayContext] = None
        self._pretest_launch_game_id: Optional[str] = None
        self._pretest_keep_camera_on_approve: bool = False
        self._pretest_return_page: str = "home"
        self._pretest_profile: Optional[CalibrationProfile] = None
        self._pretest_profile_path: Optional[Path] = None
        self._pretest_suggested_version: str = ""
        self._pending_new_version_ctx: Optional[_PendingPlayContext] = None
        self._active_temp_session: Optional[tuple[CalibrationProfile, str, str, str]] = None
        self._sidebar_auto_collapsed: bool = False
        self._sidebar_state_before_auto_collapse: Optional[bool] = None
        self._suppress_sidebar_persist: bool = False
        self._was_maximized_before_game: bool = False
        self._minimized_for_game: bool = False
        self._launching_game: bool = False

        self._retroarch_poll_timer = QTimer(self)
        self._retroarch_poll_timer.setInterval(50)
        self._retroarch_poll_timer.timeout.connect(self._poll_retroarch_session)

        self._minigame_focus_timer = QTimer(self)
        self._minigame_focus_timer.setInterval(50)
        self._minigame_focus_timer.timeout.connect(self._poll_minigame_focus)

        self.setWindowTitle("MOVA — Control Facial Accesible")
        app_icon = load_app_icon()
        if not app_icon.isNull():
            self.setWindowIcon(app_icon)
        self.resize(LAYOUT.main_width, LAYOUT.main_height)
        self.setMinimumSize(LAYOUT.min_width, LAYOUT.min_height)
        self.setWindowState(self.windowState() | Qt.WindowMaximized)

        # Ventana flotante de cámara compartida entre prueba previa y partidas (R10.5)
        self.overlay = FloatingCameraOverlay(initial_sensitivity=0.55)
        self.overlay.sensitivity_changed.connect(self._on_sensitivity_changed)
        self.overlay.recalibrate_button_requested.connect(self._on_quick_recalibrate_button)
        self.overlay.no_gestures_requested.connect(self._on_overlay_no_gestures)

        # Layout raíz: Sidebar izquierdo colapsable (232 px <-> 68 px) + QStackedWidget derecho
        central = QWidget(self)
        self._central = central
        central.setObjectName("centralContainer")
        apply_window_background_palette(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = _CollapsibleSidebarNav(central)
        self.sidebar.nav_requested.connect(self._navigate)
        self.sidebar.profile_requested.connect(lambda: self.open_login_dialog(allow_cancel=True))
        self.sidebar.logout_requested.connect(lambda: self.logout_current_user(confirm=True, prompt_login=True))
        self.sidebar.collapsed_changed.connect(self._on_sidebar_collapsed_changed)
        saved_sidebar_collapsed = self._load_sidebar_collapsed_setting()
        if saved_sidebar_collapsed:
            self._suppress_sidebar_persist = True
            try:
                self.sidebar.set_collapsed(True, animate=False)
            finally:
                self._suppress_sidebar_persist = False
        root.addWidget(self.sidebar)

        self.stack = QStackedWidget(central)
        self.stack.setObjectName("mainStack")
        apply_window_background_palette(self.stack)
        self.home_view = HomeView(
            score_store=self.score_store,
            library=self.library,
            parent=self.stack,
        )
        self.library_view = LibraryView(
            library=self.library,
            score_store=self.score_store,
            parent=self.stack,
        )
        self.games_view = GamesView(
            score_store=self.score_store,
            library=self.library,
            parent=self.stack,
        )
        self.retroarch_view = RetroArchView(
            manager=self.retroarch_manager,
            calibrations_dir=self.calibrations_dir,
            library=self.library,
            parent=self.stack,
        )
        self.calibration_view = CalibrationView(
            vision=self.vision,
            calibrations_dir=self.calibrations_dir,
            parent=self.stack,
        )
        self.profiles_view = ProfilesView(
            calibrations_dir=self.calibrations_dir,
            library=self.library,
            parent=self.stack,
        )
        self.favorites_view = FavoritesView(
            library=self.library,
            score_store=self.score_store,
            parent=self.stack,
        )
        self.stats_view = StatsView(score_store=self.score_store, parent=self.stack)
        self.activations_view = ActivationsView(parent=self.stack, library=self.library)
        self.settings_view = SettingsView(parent=self.stack)
        self.diagnostics_view = DiagnosticsView(parent=self.stack)
        self.pretest_view = PreTestView(
            vision=self.vision,
            overlay=self.overlay,
            parent=self.stack,
        )

        idx_home = self.stack.addWidget(self.home_view)
        idx_profiles = self.stack.addWidget(self.profiles_view)
        self._page_indices = {
            "home": idx_home,
            "consoles": idx_home,  # Fusionado en Inicio (B3.2)
            "library": self.stack.addWidget(self.library_view),
            "games": self.stack.addWidget(self.games_view),
            "retroarch": self.stack.addWidget(self.retroarch_view),
            "configs": idx_profiles,
            "profiles": idx_profiles,  # Alias de compatibilidad
            "calibrate": self.stack.addWidget(self.calibration_view),
            "pretest": self.stack.addWidget(self.pretest_view),
            "favs": self.stack.addWidget(self.favorites_view),
            "stats": self.stack.addWidget(self.stats_view),
            "activations": self.stack.addWidget(self.activations_view),
            "settings": self.stack.addWidget(self.settings_view),
            "diagnostics": self.stack.addWidget(self.diagnostics_view),
        }
        root.addWidget(self.stack, stretch=1)
        self.setCentralWidget(central)

        for scroll_area in self.stack.findChildren(QScrollArea):
            style_scroll_area(scroll_area)

        self._wire_signals()
        try:
            hints = QGuiApplication.styleHints()
            if hints is not None and hasattr(hints, "colorSchemeChanged"):
                hints.colorSchemeChanged.connect(self._on_system_color_scheme_changed)
                self._color_scheme_connected = True
        except Exception:
            self._color_scheme_connected = False
        self.apply_theme_mode(self._theme_mode, persist=False)
        self.sidebar.set_database_status(self.db_manager.status)
        self.diagnostics_view.set_database_status(self.db_manager.status)
        self._refresh_user_displays()
        self._sync_db_scores_to_store(self._active_user)
        self._sync_all_views_library()
        self._refresh_retroarch_summaries()
        self._refresh_console_general_indicators()
        self._autoload_first_compatible_profile()
        self._navigate("home")

        if run_startup_check:
            self.run_startup_diagnostic(probe_camera=probe_camera_on_startup)

    # ------------------------------------------------------------------
    # Conexión de señales
    # ------------------------------------------------------------------

    def _wire_signals(self) -> None:
        self.stack.currentChanged.connect(self._on_stack_page_changed)
        # Inicio / Biblioteca / Favoritos
        self.home_view.open_console_requested.connect(self.open_console)
        self.home_view.open_game_requested.connect(self._open_game_in_console)
        self.home_view.favorite_toggled.connect(self._on_favorite_toggled)

        self.library_view.open_game_requested.connect(self._open_game_in_console)
        self.library_view.favorite_toggled.connect(self._on_favorite_toggled)

        self.favorites_view.open_game_requested.connect(self._open_game_in_console)
        self.favorites_view.favorite_toggled.connect(self._on_favorite_toggled)
        self.favorites_view.explore_library_requested.connect(lambda: self._navigate("library"))

        # Control cuadrado (Minijuegos)
        self.games_view.play_game_requested.connect(self._on_play_game_requested)
        self.games_view.smart_play_requested.connect(self._on_smart_minigame_play)
        self.games_view.open_console_requested.connect(self.open_console)
        self.games_view.back_to_consoles_requested.connect(lambda: self._navigate("home"))
        self.games_view.create_general_requested.connect(self._open_general_calibration)
        self.games_view.run_pretest_requested.connect(self._on_manual_pretest_requested)
        self.games_view.calibrate_new_requested.connect(
            lambda: self._open_full_calibration("", console_id="prototipo")
        )
        self.games_view.open_profiles_requested.connect(lambda: self._navigate("configs"))
        self.games_view.recalibrate_single_requested.connect(self._on_quick_recalibrate_button)
        self.games_view.sensitivity_changed.connect(
            lambda thr: self._on_sensitivity_changed(thr, source="games")
        )
        self.games_view.combo_config.currentIndexChanged.connect(self._on_games_combo_changed)
        self.games_view.no_gestures_toggled.connect(self.set_no_gestures_mode)
        self.games_view.config_selected_requested.connect(self._on_profile_activated)
        self.games_view.favorite_toggled.connect(self._on_favorite_toggled)
        self.games_view.variant_changed.connect(self.set_game_variant)

        # Consolas Retro
        self.retroarch_view.launch_rom_requested.connect(self._on_launch_rom_requested)
        self.retroarch_view.console_switch_requested.connect(self.open_console)
        self.retroarch_view.back_to_consoles_requested.connect(lambda: self._navigate("home"))
        self.retroarch_view.create_general_requested.connect(self._open_general_calibration)
        self.retroarch_view.calibrate_console_requested.connect(
            lambda cid: self._open_full_calibration("", console_id=cid)
        )
        self.retroarch_view.stop_retroarch_requested.connect(self._stop_retroarch_session)
        self.retroarch_view.status_updated.connect(self._on_retroarch_status_updated)
        self.retroarch_view.sensitivity_changed.connect(
            lambda thr: self._on_sensitivity_changed(thr, source="retroarch")
        )
        self.retroarch_view.no_gestures_toggled.connect(self.set_no_gestures_mode)
        self.retroarch_view.favorite_toggled.connect(self._on_favorite_toggled)

        # Calibración
        self.calibration_view.calibration_completed.connect(self._on_calibration_completed)
        self.calibration_view.temporary_calibration_completed.connect(
            self._on_temporary_calibration_completed
        )
        self.calibration_view.single_button_recalibrated.connect(
            self._on_single_button_recalibrated
        )
        self.calibration_view.single_button_new_version_created.connect(
            self._on_single_button_new_version_created
        )
        self.calibration_view.laptop_mode_toggled.connect(self.set_laptop_camera_mode)
        self.calibration_view.cancelled.connect(self._on_calibration_cancelled)

        # Configuraciones
        self.profiles_view.activate_profile_requested.connect(self._on_profile_activated_from_configs)
        self.profiles_view.recalibrate_single_requested.connect(
            self._on_recalibrate_single_button
        )
        self.profiles_view.recalibrate_full_requested.connect(
            self._on_profiles_recal_full_requested
        )
        self.profiles_view.profile_deleted.connect(self._on_profile_deleted)
        self.profiles_view.profile_renamed.connect(self._on_profile_renamed)

        # Activaciones
        self.activations_view.live_monitor_toggled.connect(self._on_activations_monitor_toggled)
        self.activations_view.console_selected.connect(self._on_activations_console_selected)
        self.activations_view.config_selected.connect(self._on_activations_config_selected)

        # Prueba previa integrada en QStackedWidget (Fase 2)
        self.pretest_view.approved_finished.connect(self._on_pretest_approved)
        self.pretest_view.cancelled_requested.connect(self._on_pretest_cancelled)
        self.pretest_view.no_gestures_requested.connect(self._on_pretest_no_gestures)
        self.pretest_view.sensitivity_changed.connect(
            lambda thr: self._on_sensitivity_changed(thr, source="pretest")
        )
        self.pretest_view.recalibrate_button_chosen.connect(self._on_pretest_recal_single)
        self.pretest_view.recalibrate_button_new_version_chosen.connect(
            self._on_pretest_recal_new_version
        )
        self.pretest_view.recalibrate_full_profile_requested.connect(self._on_pretest_recal_full)
        self.pretest_view.choose_other_profile_requested.connect(self._on_pretest_choose_other)
        self.pretest_view.recalibrate_new_profile_requested.connect(
            self._on_pretest_recal_new_profile
        )

        # Ajustes
        self.settings_view.theme_mode_changed.connect(self._on_theme_mode_changed)
        self.settings_view.sensitivity_changed.connect(self._on_sensitivity_changed)
        self.settings_view.laptop_mode_toggled.connect(self.set_laptop_camera_mode)
        self.settings_view.no_gestures_toggled.connect(self.set_no_gestures_mode)
        self.settings_view.stats_setting_toggled.connect(self._on_stats_setting_toggled)
        self.settings_view.telemetry_setting_toggled.connect(self._on_telemetry_setting_toggled)
        self.settings_view.open_diagnostics_requested.connect(lambda: self._navigate("diagnostics"))
        self.settings_view.change_account_requested.connect(
            lambda: self.open_login_dialog(allow_cancel=True)
        )
        self.settings_view.logout_requested.connect(
            lambda: self.logout_current_user(confirm=True, prompt_login=True)
        )
        self.settings_view.delete_account_requested.connect(self._on_delete_current_account)

        # Diagnóstico
        self.diagnostics_view.back_requested.connect(lambda: self._navigate("settings"))
        self.diagnostics_view.recheck_requested.connect(
            lambda: self.run_startup_diagnostic(probe_camera=True)
        )
        self.diagnostics_view.laptop_mode_toggled.connect(self.set_laptop_camera_mode)
        self.diagnostics_view.live_tester_toggled.connect(
            self._on_diagnostics_live_tester_toggled
        )
        self.diagnostics_view.sensitivity_changed.connect(self._on_sensitivity_changed)

        # VisionService (sesión única compartida)
        self.vision.quality_updated.connect(self.diagnostics_view.update_quality)
        self.vision.observation_ready.connect(self._on_live_observation)
        self.vision.action_state_updated.connect(self._on_live_action_state)
        self.vision.camera_ready.connect(self._on_camera_ready)
        self.vision.camera_error.connect(self._on_camera_error)

    # ------------------------------------------------------------------
    # Cuentas, sesiones persistentes vs. invitado y sincronización BD
    # ------------------------------------------------------------------

    @property
    def active_user(self) -> UserRecord:
        return self._active_user

    def _ensure_local_account_entry(self, user: UserRecord) -> None:
        if user.username == "default":
            return
        existing_ids = {a.account_id for a in self.account_registry.list_accounts()}
        if user.username not in existing_ids:
            data = self.account_registry._load_raw()
            data["accounts"][user.username] = user.display_name
            self.account_registry._save_raw(data)
            self.account_registry.get_account_dir(user.username).mkdir(
                parents=True, exist_ok=True
            )

    def _sync_db_scores_to_store(self, user: UserRecord) -> None:
        try:
            db_scores = self.repository.list_game_scores(user.id)
            if not db_scores:
                return
            for rec in db_scores:
                if int(rec.high_score) <= 0:
                    continue
                self.score_store.sync_high_score(
                    rec.game_id,
                    int(rec.high_score),
                    profile_name=user.username,
                    variant=getattr(rec, "variant", GAME_VARIANT_STANDARD),
                )
        except Exception:
            pass

    def get_game_variant(self) -> str:
        """Lee la variante de sesión activa desde el punto único de verdad."""
        return get_session_game_variant()

    def set_game_variant(self, variant: str) -> str:
        """Actualiza la variante de sesión (no persistida) y sincroniza las vistas."""
        normalized = set_session_game_variant(variant)
        self.games_view.set_game_variant(normalized, emit=False)
        self.games_view.refresh_scores()
        self.library_view.set_game_variant(normalized)
        for card in self.findChildren(GameLibraryCard):
            card.set_variant(normalized)
        return normalized

    def _sync_db_assignments_to_library(self, user: UserRecord) -> None:
        try:
            for assign in self.repository.list_game_assignments(user.id):
                if assign.profile_name:
                    self.library.assign_config_to_game(
                        assign.console,
                        assign.game_id,
                        assign.game_id,
                        assign.profile_name,
                        set_as_last=True,
                    )
        except Exception:
            pass

    def _sync_profile_to_db(self, profile: CalibrationProfile) -> None:
        if profile.is_temporary or not profile.buttons:
            return
        try:
            self.repository.upsert_calibration_profile(
                user_id=self._active_user.id,
                name=profile.name,
                console=profile.console,
                config_json=profile.to_dict(),
                is_general=profile.is_general,
            )
        except Exception:
            pass

    def _sync_assignment_to_db(
        self, console_id: str, game_id: str, config_name: str
    ) -> None:
        try:
            self.repository.assign_game_profile_by_name(
                self._active_user.id, console_id, game_id, config_name
            )
        except Exception:
            pass

    def _sync_all_views_library(self) -> None:
        aid = self._active_account.account_id
        self.home_view.set_library(self.library, account_id=aid)
        self.library_view.set_library(self.library, account_id=aid)
        self.games_view.set_library(self.library, account_id=aid)
        self.retroarch_view.set_library(self.library)
        self.calibration_view.set_calibrations_dir(self.calibrations_dir)
        self.profiles_view.set_library(self.library)
        self.favorites_view.set_library(self.library, account_id=aid)
        self.activations_view.set_library(self.library)
        self.stats_view.set_context(
            aid,
            repository=self.repository,
            user=self._active_user,
            stats_enabled=self._stats_enabled,
        )

    def _refresh_retroarch_summaries(self) -> None:
        st = self.retroarch_view.current_status
        roms = self.retroarch_view.roms_by_console
        self.home_view.update_retroarch_summary(st, roms)
        self.library_view.update_roms(roms)
        self.games_view.update_retroarch_summary(st, roms)
        self.favorites_view.update_roms(roms)

    def _on_retroarch_status_updated(self, status, roms_by_console) -> None:
        self.home_view.update_retroarch_summary(status, roms_by_console)
        self.library_view.update_roms(roms_by_console)
        self.games_view.update_retroarch_summary(status, roms_by_console)
        self.favorites_view.update_roms(roms_by_console)

    def _refresh_user_displays(self) -> None:
        self.sidebar.set_active_user_display(
            self._active_user.display_name,
            is_guest=self._active_user.is_guest,
        )
        self.settings_view.set_active_user(self._active_user)
        self._refresh_diagnostics_storage_summary()

    def _refresh_diagnostics_storage_summary(self) -> None:
        cfg_count = len(list_calibrations(self.calibrations_dir))
        self.diagnostics_view.set_storage_summary(
            account_name=self._active_user.display_name,
            config_count=cfg_count,
            stats_enabled=self._stats_enabled,
            telemetry_enabled=self._telemetry_enabled,
        )

    def open_login_dialog(
        self, allow_cancel: bool = True, *, detached: bool = False
    ) -> Optional[UserRecord]:
        """Abre el diálogo modal de Inicio de Sesión / Crear cuenta / Acceso Invitado.

        En el flujo de «Cambiar cuenta» (`detached=False`), oculta temporalmente la ventana
        principal mientras está abierto `LoginDialog` y la restaura maximizada al confirmar
        (o en su estado anterior al cancelar).
        """
        was_visible = self.isVisible()
        was_maximized = self.isMaximized()
        hide_temporarily = (not detached) and was_visible
        if hide_temporarily:
            self.hide()

        dlg = LoginDialog(
            repository=self.repository,
            current_user=None if detached else self._active_user,
            allow_cancel=allow_cancel,
            parent=None if (detached or hide_temporarily) else self,
        )
        dlg.setStyleSheet(get_active_stylesheet())
        accepted_user: Optional[UserRecord] = None
        try:
            if dlg.exec() == LoginDialog.Accepted and dlg.authenticated_user is not None:
                self.switch_to_user(dlg.authenticated_user)
                accepted_user = dlg.authenticated_user
        finally:
            if hide_temporarily:
                if accepted_user is not None or was_maximized:
                    self.showMaximized()
                else:
                    self.show()
                self.raise_()
                self.activateWindow()
        return accepted_user

    def _stop_all_active_sessions_for_logout(self) -> None:
        """Detiene monitores, calibración, partidas y emulador antes de cerrar sesión."""
        self._minigame_focus_timer.stop()
        self._minigame_with_gestures = False
        if self._diagnostics_tester_active or self.diagnostics_view.is_live_tester_running:
            self._stop_diagnostics_live_tester(stop_camera=False)
        if self._activations_monitor_active:
            self._stop_activations_monitor(stop_camera=False)
        self.calibration_view.deactivate()
        self.pretest_view.deactivate()
        self.overlay.force_close()
        if self._active_game_window is not None:
            self._active_game_window.close()
        if self._is_retroarch_running():
            self._stop_retroarch_session()
        self.vision.manager.set_foreground_guard(None)
        self.vision.set_game_paused(False)
        self.vision.release_all_inputs()
        self.vision.enter_standby()
        self._restore_sidebar_after_session(force=True)

    def logout_current_user(
        self, confirm: bool = True, prompt_login: bool = True
    ) -> bool:
        """Cierra la sesión persistida (borra `remembered_user_id`), conservando configuraciones."""
        if confirm:
            if self._active_game_window is not None or self._is_retroarch_running():
                r_game = QMessageBox.question(
                    self,
                    "Partida abierta",
                    "Hay una partida abierta. ¿Cerrarla para cerrar sesión?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if r_game != QMessageBox.Yes:
                    return False
            reply = QMessageBox.question(
                self,
                "Cerrar sesión",
                "¿Cerrar sesión? Tus configuraciones guardadas se conservan en este equipo.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return False

        self._stop_all_active_sessions_for_logout()
        self.repository.set_remembered_user(None)

        if not prompt_login:
            guest = self.repository.ensure_default_guest()
            self.switch_to_user(guest)
            return True

        # Ocultar MainWindow antes de mostrar LoginDialog para no dejar visible la sesión cerrada
        self.hide()
        user = self.open_login_dialog(allow_cancel=True, detached=True)
        if user is not None:
            self.show()
            self.raise_()
            self.activateWindow()
            return True

        # El usuario cerró LoginDialog sin autenticarse tras cerrar sesión -> cerrar la app limpiamente
        self.vision.stop_camera(wait_timeout_s=1.5)
        self.close()
        QApplication.quit()
        return True

    def _on_delete_current_account(self) -> None:
        if self._active_user.is_guest or self._active_user.username == "default":
            return
        reply = QMessageBox.warning(
            self,
            "Eliminar cuenta",
            f"Se eliminarán tu cuenta «{self._active_user.display_name}», sus perfiles y "
            "sus configuraciones guardadas. Esta acción no se puede deshacer.\n\n¿Continuar?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        self._stop_all_active_sessions_for_logout()
        uid = self._active_user.id
        uname = self._active_user.username
        self.repository.delete_user(uid)
        try:
            self.account_registry.delete_account(uname)
        except Exception:
            pass
        self.hide()
        user = self.open_login_dialog(allow_cancel=True, detached=True)
        if user is not None:
            self.show()
            self.raise_()
            self.activateWindow()
        else:
            self.vision.stop_camera(wait_timeout_s=1.5)
            self.close()
            QApplication.quit()

    def switch_to_user(self, user: UserRecord) -> None:
        """Cambia la cuenta activa recargando calibraciones, asignaciones y récords de `user.id`."""
        self._active_user = user
        self._ensure_local_account_entry(user)
        account_id = "default" if user.username == "default" else user.username
        self._active_account = self.account_registry.set_active_account(account_id)
        self.calibrations_dir = self.account_registry.get_account_dir(account_id)
        self.calibrations_dir.mkdir(parents=True, exist_ok=True)
        self.library = ConfigurationLibrary(
            self.calibrations_dir, account_id=account_id
        )
        self.attempt_counters.set_storage_path(self.library.attempt_counters_path)

        self.repository.materialize_db_profiles_to_json(user.id, self.calibrations_dir)
        self.repository.sync_json_directory_to_db(user.id, self.calibrations_dir)
        self._sync_db_assignments_to_library(user)
        self._sync_db_scores_to_store(user)

        self._active_profile = None
        self._active_profile_path = None
        self._active_path_by_console.clear()
        self.vision.clear_profile()
        self._pretest_verified_for_next_launch = False
        self._pending_play = None
        self._active_temp_session = None

        self._sync_all_views_library()
        self._refresh_user_displays()
        self._refresh_console_general_indicators()
        self._autoload_first_compatible_profile()

    def switch_account(self, account_id: str) -> None:
        """Cambia el perfil/cuenta local activo aislando configuraciones, contadores y récords."""
        if account_id == self._active_account.account_id and account_id == self._active_user.username:
            return
        local_acc = self.account_registry.set_active_account(account_id)
        db_user = self.repository.get_user_by_username(account_id)
        if db_user is None:
            db_user = self.repository.get_or_create_guest_user(
                username=account_id, display_name=local_acc.display_name
            )
        self.switch_to_user(db_user)

    def _on_favorite_toggled(self, console_id: str, game_id: str) -> None:
        self.library.toggle_favorite(console_id, game_id)
        self.home_view.refresh_favorites()
        self.games_view.refresh_favorites()
        self.library_view.refresh()
        self.favorites_view.refresh()

    def _on_stats_setting_toggled(self, enabled: bool) -> None:
        self._stats_enabled = bool(enabled)
        self.repository.set_app_setting("stats_enabled", "1" if self._stats_enabled else "0")
        self.stats_view.set_stats_enabled(self._stats_enabled)
        self._refresh_diagnostics_storage_summary()

    def _on_telemetry_setting_toggled(self, enabled: bool) -> None:
        self._telemetry_enabled = bool(enabled)
        self.repository.set_app_setting("telemetry_enabled", "1" if self._telemetry_enabled else "0")
        self._refresh_diagnostics_storage_summary()

    # ------------------------------------------------------------------
    # Diagnóstico automático al inicio y Modo Portátil (C4 #1, R6.11)
    # ------------------------------------------------------------------

    def set_laptop_camera_mode(self, enabled: bool) -> None:
        self.vision.set_laptop_camera_mode(bool(enabled))
        self.diagnostics_view.set_laptop_mode(bool(enabled), emit_signal=False)
        self.calibration_view.set_laptop_mode(bool(enabled), emit_signal=False)
        self.settings_view.set_laptop_mode(bool(enabled))

    def run_startup_diagnostic(self, probe_camera: bool = True) -> EnvironmentReport:
        active_cam_res: Optional[tuple[int, int]] = None
        if probe_camera and self.vision.is_running():
            active_cam_res = self.vision.last_frame_resolution

        report = run_environment_check(
            requirements=PlatformRequirements(camera_index=self.camera_index),
            probe_camera=probe_camera,
            active_camera_resolution=active_cam_res,
        )
        self._env_report = report
        self.diagnostics_view.set_report(report)

        if not report.gestures_ready:
            banner = report.summary_banner()
            self.home_view.set_environment_warning(banner)
            self.games_view.set_environment_warning(banner)
            self.set_no_gestures_mode(True)
        else:
            self.home_view.set_environment_warning(None)
            self.games_view.set_environment_warning(None)
        return report

    @staticmethod
    def _extract_gesture_labels(profile: Optional[CalibrationProfile]) -> dict[str, str]:
        if profile is None or not profile.buttons:
            return {}
        out: dict[str, str] = {}
        for btn_name, entry in profile.buttons.items():
            if isinstance(entry, dict):
                lbl = str(entry.get("label", "")).strip()
                if lbl:
                    out[btn_name] = lbl
        return out

    def _resolve_active_profile_for_console(
        self, console_id: str
    ) -> Optional[tuple[Optional[Path], CalibrationProfile]]:
        """Devuelve `(ruta, perfil)` activo y compatible para `console_id`, o `None` si no hay calibración."""
        cid = console_id.strip().lower()
        if (
            self._active_profile is not None
            and self._active_profile.console.strip().lower() == cid
            and self._active_profile.buttons
            and is_profile_feature_compatible(self._active_profile)
        ):
            return self._active_profile_path, self._active_profile

        remembered_path = self._active_path_by_console.get(cid)
        if remembered_path is not None and remembered_path.exists():
            try:
                prof = load_calibration(remembered_path)
                if (
                    prof.console.strip().lower() == cid
                    and prof.buttons
                    and is_profile_feature_compatible(prof)
                ):
                    return remembered_path, prof
            except Exception:
                self._active_path_by_console.pop(cid, None)

        for fpath, prof in self.library.list_console_configs(cid):
            if prof.buttons and is_profile_feature_compatible(prof):
                return fpath, prof
        return None

    def _refresh_console_general_indicators(self) -> dict[str, bool]:
        status_map = {
            cid: self.library.has_general_config(cid) for cid in ALL_CONSOLE_IDS
        }
        gesture_labels_by_console: dict[str, dict[str, str]] = {}
        for cid in ALL_CONSOLE_IDS:
            resolved = self._resolve_active_profile_for_console(cid)
            if resolved is not None:
                gesture_labels_by_console[cid] = self._extract_gesture_labels(resolved[1])
            else:
                gesture_labels_by_console[cid] = {}
        self.home_view.set_console_general_status(
            status_map, gesture_labels_by_console=gesture_labels_by_console
        )
        self.games_view.set_console_general_status(status_map)
        self.retroarch_view.set_console_general_status(status_map)
        self._refresh_diagnostics_storage_summary()
        return status_map

    def _autoload_first_compatible_profile(self) -> None:
        gen_proto = self.library.get_general_config("prototipo")
        if gen_proto is not None:
            self._set_active_profile(gen_proto[1], gen_proto[0], require_pretest=True)
            return
        for fpath in list_calibrations(self.calibrations_dir):
            try:
                prof = load_calibration(fpath)
                if is_profile_feature_compatible(prof) and prof.buttons:
                    self._set_active_profile(prof, fpath, require_pretest=True)
                    return
            except Exception:
                continue
        self.games_view.update_active_profile(None, pretest_passed_for_load=False)
        self.diagnostics_view.set_active_profile(None)
        self.activations_view.set_active_profile(None)

    # ------------------------------------------------------------------
    # Navegación lateral, consolas y modo «Jugar sin gestos»
    # ------------------------------------------------------------------

    def _open_game_in_console(self, console_id: str, game_id: str) -> None:
        cid = console_id.strip().lower()
        if cid == "prototipo":
            self.games_view.select_game(game_id)
            self._navigate("games")
        elif cid in CONSOLE_EMULATOR_SPECS:
            self.retroarch_view.select_console(cid)
            self.retroarch_view.select_game_by_id(game_id)
            self._navigate("retroarch")

    def open_console(self, console_id: str) -> None:
        """Cambia a la consola indicada exigiendo «Configuración General» si falta en modo gestos (B3.5, B4)."""
        cid = console_id.strip().lower()
        if cid not in ALL_CONSOLE_IDS:
            return

        if cid != "prototipo":
            self.retroarch_view.select_console(cid)

        if (not self._no_gestures_mode) and (not self.library.has_general_config(cid)):
            self._open_general_calibration(cid)
            return

        if cid == "prototipo":
            self._navigate("games")
        else:
            self._navigate("retroarch")

    def _open_general_calibration(self, console_id: str) -> None:
        if self._diagnostics_tester_active:
            self._stop_diagnostics_live_tester(stop_camera=False)
        if self._activations_monitor_active:
            self._stop_activations_monitor(stop_camera=False)
        if self._no_gestures_mode:
            self.set_no_gestures_mode(False)
        self.sidebar.set_active_nav("calibrate")
        self.stack.setCurrentIndex(self._page_indices["calibrate"])
        self._restore_sidebar_after_session()
        self.calibration_view.start_general_mode(console_id)

    def _is_in_game_or_pretest(self) -> bool:
        if self._launching_game:
            return True
        in_pretest = self.stack.currentIndex() == self._page_indices["pretest"]
        in_minigame = self._active_game_window is not None
        in_retroarch = self._is_retroarch_running()
        return in_pretest or in_minigame or in_retroarch

    def _collapse_sidebar_for_session(self) -> None:
        """Colapsa la barra lateral a 68 px recordando estado previo y maximizado para restaurar al salir."""
        if not self._sidebar_auto_collapsed:
            self._was_maximized_before_game = self.isMaximized()
            self._sidebar_state_before_auto_collapse = self.sidebar.is_collapsed
            self._sidebar_auto_collapsed = True
        if not self.sidebar.is_collapsed:
            self._suppress_sidebar_persist = True
            try:
                self.sidebar.set_collapsed(True, animate=False)
            finally:
                self._suppress_sidebar_persist = False

    def _minimize_for_gameplay(self) -> None:
        """Minimiza la ventana principal durante la partida para no estorbar detrás del juego."""
        if self.isVisible() and not self.isMinimized():
            self._minimized_for_game = True
            self.showMinimized()

    def _restore_window_maximized_if_needed(self) -> None:
        """Restaura el estado maximizado si la ventana estaba maximizada antes de iniciar."""
        was_minimized = self._minimized_for_game or self.isMinimized()
        self._minimized_for_game = False
        if not self.isVisible() and not was_minimized:
            if self._was_maximized_before_game:
                self.setWindowState(self.windowState() | Qt.WindowMaximized)
            return
        if self._was_maximized_before_game or self.isMaximized():
            self.showMaximized()
        elif was_minimized:
            self.showNormal()
        if was_minimized:
            self.raise_()
            self.activateWindow()

    def _restore_sidebar_after_session(self, *, force: bool = False) -> None:
        """Restaura el estado previo de la barra lateral y la ventana maximizada al salir."""
        if not self._sidebar_auto_collapsed:
            return
        if not force and self._is_in_game_or_pretest():
            return
        prev = self._sidebar_state_before_auto_collapse
        self._sidebar_auto_collapsed = False
        self._sidebar_state_before_auto_collapse = None
        if prev is not None:
            self._suppress_sidebar_persist = True
            try:
                self.sidebar.set_collapsed(prev, animate=False)
            finally:
                self._suppress_sidebar_persist = False
        if not force:
            self._restore_window_maximized_if_needed()

    def _navigate(
        self,
        key: str,
        *,
        keep_camera_active: bool = False,
        keep_sidebar_collapsed: bool = False,
    ) -> None:
        if key == "consoles":
            key = "home"
        if key not in self._page_indices:
            return
        cur_idx = self.stack.currentIndex()
        if cur_idx == self._page_indices["calibrate"] and key != "calibrate":
            self.calibration_view.deactivate()
            if (
                not keep_camera_active
                and self._active_game_window is None
                and not self._is_retroarch_running()
            ):
                self.vision.enter_standby()
        if cur_idx == self._page_indices["pretest"] and key != "pretest":
            self.pretest_view.deactivate()
            if (
                not keep_camera_active
                and self._active_game_window is None
                and not self._is_retroarch_running()
            ):
                self.vision.enter_standby()
        if (
            cur_idx == self._page_indices["diagnostics"]
            and key != "diagnostics"
            and (self._diagnostics_tester_active or self.diagnostics_view.is_live_tester_running)
        ):
            self._stop_diagnostics_live_tester(stop_camera=False)
        if (
            cur_idx == self._page_indices["activations"]
            and key != "activations"
            and self._activations_monitor_active
        ):
            self._stop_activations_monitor(stop_camera=False)

        self.sidebar.set_active_nav(key)
        self.stack.setCurrentIndex(self._page_indices[key])
        if key != "pretest" and not keep_sidebar_collapsed:
            self._restore_sidebar_after_session()

        if (
            key in self._PASSIVE_NAV_PAGES
            and not keep_camera_active
            and self._active_game_window is None
            and not self._is_retroarch_running()
        ):
            self.vision.release_for_passive_view()

        if key in ("configs", "profiles"):
            self.profiles_view.refresh()
        elif key == "home":
            self._refresh_console_general_indicators()
            self._refresh_retroarch_summaries()
            self.home_view.refresh_favorites()
            self.home_view.refresh_continue_playing()
        elif key == "library":
            self.library_view.refresh()
        elif key == "favs":
            self.favorites_view.refresh()
        elif key == "stats":
            self.stats_view.refresh()
        elif key == "activations":
            self._on_activations_console_selected(self.activations_view.selected_console)
        elif key == "games":
            self.games_view.console_bar.set_active_console("prototipo")
            self.games_view.refresh_console_configs()
            self._on_games_combo_changed()
            self.games_view.refresh_favorites()
            self.games_view.refresh_scores()
            self._refresh_console_general_indicators()
        elif key == "retroarch":
            self.retroarch_view.refresh_profiles()
            self._refresh_console_general_indicators()
        elif key == "diagnostics":
            self.diagnostics_view.set_active_profile(self._active_profile)
            self._refresh_diagnostics_storage_summary()
        elif key == "calibrate":
            if self._no_gestures_mode:
                self.set_no_gestures_mode(False)
            self.calibration_view.start_full_mode()

    def _on_diagnostics_live_tester_toggled(self, start: bool) -> None:
        if not start:
            self._stop_diagnostics_live_tester(stop_camera=False)
            return
        if self._activations_monitor_active:
            self._stop_activations_monitor(stop_camera=False)
        self.diagnostics_view.set_active_profile(self._active_profile)
        self.vision.manager.set_foreground_guard(None)
        self.vision.set_game_paused(False)
        ok = self.vision.start(
            sendinput_enabled=False,
            recognition_enabled=(self._active_profile is not None),
        )
        self._diagnostics_tester_active = bool(ok)
        self.diagnostics_view.set_live_tester_running(bool(ok))
        if ok:
            self._clear_camera_warning_if_healthy()

    def _stop_diagnostics_live_tester(self, stop_camera: bool = False) -> None:
        self._diagnostics_tester_active = False
        self.diagnostics_view.stop_probe(emit_signal=False)
        if (
            not self._activations_monitor_active
            and self._active_game_window is None
            and not self._is_retroarch_running()
        ):
            if stop_camera:
                self.vision.stop_camera(wait_timeout_s=1.5)
            else:
                self.vision.enter_standby()

    def _on_activations_console_selected(self, console_id: str) -> None:
        """Carga de inmediato en `VisionService` el perfil activo de la consola elegida en Activaciones."""
        cid = console_id.strip().lower()
        resolved = self._resolve_active_profile_for_console(cid)
        if resolved is None:
            if self._activations_monitor_active:
                self._stop_activations_monitor(stop_camera=False)
            self.vision.clear_profile()
            self.activations_view.set_console_profile(cid, None, active_path=None)
            return

        fpath, prof = resolved
        was_monitoring = self._activations_monitor_active
        self._set_active_profile(prof, fpath, require_pretest=True)
        self.activations_view.set_console_profile(cid, prof, active_path=fpath)
        if was_monitoring:
            self.vision.set_sendinput_enabled(False)
            self.vision.set_recognition_enabled(True)
            self.activations_view.set_monitor_running(True)

    def _on_activations_config_selected(
        self, profile: CalibrationProfile, path: Optional[Path]
    ) -> None:
        """Carga en `VisionService` la configuración elegida desde el combo de Activaciones."""
        if profile is None or not profile.buttons:
            return
        was_monitoring = self._activations_monitor_active
        self._set_active_profile(profile, path, require_pretest=True)
        self.activations_view.set_console_profile(
            profile.console, profile, active_path=path
        )
        if was_monitoring:
            self.vision.set_sendinput_enabled(False)
            self.vision.set_recognition_enabled(True)
            self.activations_view.set_monitor_running(True)

    def _on_activations_monitor_toggled(self, start: bool) -> None:
        if not start:
            self._stop_activations_monitor(stop_camera=False)
            return
        if self._diagnostics_tester_active:
            self._stop_diagnostics_live_tester(stop_camera=False)
        cid = self.activations_view.selected_console
        selected_pair = self.activations_view.selected_profile_pair()
        if (
            selected_pair is not None
            and selected_pair[1].console.strip().lower() == cid
            and selected_pair[1].buttons
            and is_profile_feature_compatible(selected_pair[1])
        ):
            resolved: Optional[tuple[Optional[Path], CalibrationProfile]] = selected_pair
        else:
            resolved = self._resolve_active_profile_for_console(cid)
        if resolved is None:
            self.vision.clear_profile()
            self.activations_view.set_console_profile(cid, None, active_path=None)
            return
        fpath, prof = resolved
        self._set_active_profile(prof, fpath, require_pretest=True)
        self.activations_view.set_console_profile(cid, prof, active_path=fpath)
        self.vision.manager.set_foreground_guard(None)
        self.vision.set_game_paused(False)
        ok = self.vision.start(
            sendinput_enabled=False,
            recognition_enabled=True,
        )
        self._activations_monitor_active = bool(ok)
        self.activations_view.set_monitor_running(bool(ok))
        if ok:
            self._clear_camera_warning_if_healthy()

    def _stop_activations_monitor(self, stop_camera: bool = False) -> None:
        self._activations_monitor_active = False
        self.activations_view.set_monitor_running(False)
        if (
            not self._diagnostics_tester_active
            and self._active_game_window is None
            and not self._is_retroarch_running()
        ):
            if stop_camera:
                self.vision.stop_camera(wait_timeout_s=1.5)
            else:
                self.vision.enter_standby()

    def set_no_gestures_mode(self, enabled: bool) -> None:
        """Sincroniza «Jugar sin gestos» entre Juegos, Consolas Retro y Ajustes (A15)."""
        self._no_gestures_mode = bool(enabled)
        self.games_view.set_no_gestures_mode(self._no_gestures_mode)
        self.retroarch_view.set_no_gestures_mode(self._no_gestures_mode)
        self.settings_view.set_no_gestures_mode(self._no_gestures_mode)

        if self._no_gestures_mode:
            self._minigame_focus_timer.stop()
            self._minigame_with_gestures = False
            self._stop_diagnostics_live_tester(stop_camera=False)
            self._stop_activations_monitor(stop_camera=False)
            self.vision.manager.set_foreground_guard(None)
            self.vision.set_game_paused(False)
            self.vision.release_all_inputs()
            self.calibration_view.deactivate()
            self.pretest_view.deactivate()
            self.vision.stop_camera(wait_timeout_s=1.5)
            self.overlay.force_close()
            if self._active_game_window is not None:
                self._active_game_window.set_keyboard_only_mode()
            if self._is_retroarch_running():
                self._retroarch_session_with_gestures = False
        else:
            # Al desmarcar «Jugar sin gestos», restaurar limpiamente el pipeline de gestos
            self.vision.manager.set_foreground_guard(None)
            self.vision.set_game_paused(False)
            self.vision.release_all_inputs()
            if self._active_profile is not None:
                self.vision.load_profile(self._active_profile, self._active_profile_path)
            if self.stack.currentIndex() == self._page_indices["pretest"]:
                self.vision.start(sendinput_enabled=False, recognition_enabled=True)
                self.vision.set_recognition_enabled(True)

    def _on_overlay_no_gestures(self) -> None:
        self.set_no_gestures_mode(True)

    # ------------------------------------------------------------------
    # Gestión de perfiles, calibración y sensibilidad
    # ------------------------------------------------------------------

    def _set_active_profile(
        self,
        profile: CalibrationProfile,
        path: Optional[Path],
        require_pretest: bool = True,
    ) -> None:
        if path is not None and not profile.is_temporary:
            profile.sensitivity = load_sensitivity_from_file(path, default=profile.sensitivity)
        self._active_profile = profile
        self._active_profile_path = path
        cid = profile.console.strip().lower()
        if path is not None:
            self._active_path_by_console[cid] = Path(path)
        self._pretest_verified_for_next_launch = not require_pretest
        self.vision.load_profile(profile, path)
        self.overlay.set_sensitivity_value(profile.sensitivity)
        self.settings_view.set_sensitivity_value(profile.sensitivity)
        self.diagnostics_view.set_active_profile(profile)
        self.activations_view.set_active_profile(profile, active_path=path)
        self.profiles_view.set_active_path(path)
        self.games_view.update_active_profile(
            profile, pretest_passed_for_load=self._pretest_verified_for_next_launch
        )
        if cid in CONSOLE_EMULATOR_SPECS and self.retroarch_view.selected_console == cid:
            self.retroarch_view.set_sensitivity_value(profile.sensitivity)
        self._refresh_console_general_indicators()

    def _on_profile_activated(self, profile: CalibrationProfile, path: Path) -> None:
        self._set_active_profile(profile, path, require_pretest=True)
        if profile.console in CONSOLE_EMULATOR_SPECS:
            self.retroarch_view.select_console(profile.console)
            self._navigate("retroarch")
        else:
            self._navigate("games")
        if not self._no_gestures_mode:
            self._run_pretest_dialog(launch_game_id=None)

    def _on_profile_activated_from_configs(self, profile: CalibrationProfile, path: Path) -> None:
        """Cambia la configuración activa desde el combo de Configuraciones sin sacar al usuario de la vista."""
        self._set_active_profile(profile, path, require_pretest=True)

    def _on_profile_deleted(
        self, path: Path, _console_id: str = "", _profile_name: str = ""
    ) -> None:
        if _console_id and _profile_name:
            try:
                self.repository.delete_calibration_profile(
                    self._active_user.id, _console_id, _profile_name
                )
            except Exception:
                pass
        del_resolved = Path(path).resolve()
        for k, v in list(self._active_path_by_console.items()):
            try:
                if v.resolve() == del_resolved:
                    self._active_path_by_console.pop(k, None)
            except Exception:
                pass
        self._refresh_console_general_indicators()
        self.retroarch_view.refresh_profiles()
        self.games_view.refresh_console_configs()
        self.activations_view.refresh_configs()
        if (
            self._active_profile_path is not None
            and self._active_profile_path.resolve() == del_resolved
        ):
            self._active_profile = None
            self._active_profile_path = None
            self.vision.clear_profile()
            self._pretest_verified_for_next_launch = False
            self.games_view.update_active_profile(None)
            self.diagnostics_view.set_active_profile(None)
            self.activations_view.set_console_profile(
                self.activations_view.selected_console, None
            )

    def _on_profile_renamed(
        self, _console_id: str, old_name: str, new_name: str
    ) -> None:
        if _console_id and old_name and new_name:
            try:
                self.repository.rename_calibration_profile(
                    self._active_user.id, _console_id, old_name, new_name
                )
            except Exception:
                pass
        if self._active_profile is not None and self._active_profile.name == old_name:
            self._active_profile.name = new_name
        self._refresh_console_general_indicators()
        self.retroarch_view.refresh_profiles()
        self.games_view.refresh_console_configs()
        self.activations_view.refresh_configs()

    def _on_profiles_recal_full_requested(
        self, preset_name: str, console_id: str, existing_path: object
    ) -> None:
        path = Path(str(existing_path)) if existing_path is not None else None
        is_gen = False
        if path is not None and path.exists():
            try:
                is_gen = load_calibration(path).is_general
            except Exception:
                is_gen = False
        self._open_full_calibration(
            preset_name=preset_name,
            console_id=console_id,
            existing_path=path,
            is_general=is_gen,
        )

    def _open_full_calibration(
        self,
        preset_name: str = "",
        console_id: str = "prototipo",
        existing_path: Optional[Path] = None,
        is_general: bool = False,
    ) -> None:
        if self._diagnostics_tester_active or self.diagnostics_view.is_live_tester_running:
            self._stop_diagnostics_live_tester(stop_camera=False)
        if self._activations_monitor_active:
            self._stop_activations_monitor(stop_camera=False)
        if self._no_gestures_mode:
            self.set_no_gestures_mode(False)
        self.sidebar.set_active_nav("calibrate")
        self.stack.setCurrentIndex(self._page_indices["calibrate"])
        self._restore_sidebar_after_session()
        self.calibration_view.start_full_mode(
            preset_name=preset_name,
            console_id=console_id,
            existing_path=existing_path,
            is_general=is_general,
        )

    def _open_temporary_calibration(self, console_id: str) -> None:
        if self._diagnostics_tester_active or self.diagnostics_view.is_live_tester_running:
            self._stop_diagnostics_live_tester(stop_camera=False)
        if self._activations_monitor_active:
            self._stop_activations_monitor(stop_camera=False)
        if self._no_gestures_mode:
            self.set_no_gestures_mode(False)
        self.sidebar.set_active_nav("calibrate")
        self.stack.setCurrentIndex(self._page_indices["calibrate"])
        self._restore_sidebar_after_session()
        self.calibration_view.start_temporary_mode(console_id=console_id)

    def _on_calibration_cancelled(self) -> None:
        pending = self._pending_play
        self._pending_play = None
        if pending is not None and pending.console_id in CONSOLE_EMULATOR_SPECS:
            self.retroarch_view.select_console(pending.console_id)
            self._navigate("retroarch")
        else:
            self._navigate("configs")

    def _on_recalibrate_single_button(
        self,
        profile: CalibrationProfile,
        path: Optional[Path],
        button_name: str,
        save_as_new_version: bool = False,
        new_version_name: Optional[str] = None,
    ) -> None:
        if self._diagnostics_tester_active or self.diagnostics_view.is_live_tester_running:
            self._stop_diagnostics_live_tester(stop_camera=False)
        if self._activations_monitor_active:
            self._stop_activations_monitor(stop_camera=False)
        if self._active_game_window is not None:
            self._active_game_window.close()
        if self._is_retroarch_running():
            self._stop_retroarch_session()
        if self._no_gestures_mode:
            self.set_no_gestures_mode(False)
        self.sidebar.set_active_nav("calibrate")
        self.stack.setCurrentIndex(self._page_indices["calibrate"])
        self._restore_sidebar_after_session()
        self.calibration_view.start_single_button_mode(
            profile,
            path,
            button_name,
            save_as_new_version=save_as_new_version,
            new_version_name=new_version_name,
        )

    def _on_quick_recalibrate_button(self) -> None:
        if self._active_profile is None:
            QMessageBox.information(
                self, "Sin configuración activa", "Selecciona o crea una configuración primero."
            )
            return
        try:
            ctrl = get_controller_profile(self._active_profile.console)
            names = list(ctrl.button_names)
        except KeyError:
            names = list(CONTROL_PROTOTIPO.button_names)
        btn, ok = QInputDialog.getItem(
            self,
            "Recalibrar 1 botón",
            "Elige el botón que deseas recalibrar (los demás quedarán intactos):",
            names,
            0,
            False,
        )
        if ok and btn:
            self._on_recalibrate_single_button(
                self._active_profile, self._active_profile_path, btn
            )

    def _on_calibration_completed(
        self, profile: CalibrationProfile, path: Path
    ) -> None:
        if profile.is_general:
            profile = self.library.set_general_config(profile.console, path, profile)
        self._sync_profile_to_db(profile)

        self.attempt_counters.clear_profile(profile.name)
        self._set_active_profile(profile, path, require_pretest=True)
        self.profiles_view.refresh()
        self.retroarch_view.refresh_profiles()
        self.games_view.refresh_console_configs()
        self._refresh_console_general_indicators()

        pending = self._pending_play
        self._pending_play = None

        target_page = "retroarch" if profile.console in CONSOLE_EMULATOR_SPECS else "games"
        if target_page == "retroarch":
            self.retroarch_view.select_console(profile.console)
        # Mantener viva la sesión activa de VisionService al pasar directo a PreTestDialog (sin 0/8)
        self._navigate(target_page, keep_camera_active=True)

        if pending is not None and pending.console_id == profile.console:
            self.library.assign_config_to_game(
                pending.console_id, pending.game_id, pending.game_title, profile.name
            )
            self._sync_assignment_to_db(pending.console_id, pending.game_id, profile.name)
            self.games_view.refresh_console_configs()
            self.retroarch_view.refresh_profiles()
            self._run_pretest_and_launch(pending, profile, path)
            return

        QMessageBox.information(
            self,
            "Calibración completada",
            f"La configuración «{profile.name}» se guardó correctamente.\n"
            "Ahora realizaremos la prueba previa obligatoria antes de liberar los juegos.",
        )
        self._run_pretest_dialog(launch_game_id=None)

    def _on_temporary_calibration_completed(
        self, temp_profile: CalibrationProfile
    ) -> None:
        temp_profile.is_temporary = True
        self.attempt_counters.clear_profile(temp_profile.name)
        self._set_active_profile(temp_profile, None, require_pretest=True)

        pending = self._pending_play
        self._pending_play = None

        target_page = "retroarch" if temp_profile.console in CONSOLE_EMULATOR_SPECS else "games"
        if target_page == "retroarch":
            self.retroarch_view.select_console(temp_profile.console)
        self._navigate(target_page, keep_camera_active=True)

        if pending is not None:
            self._run_pretest_and_launch(pending, temp_profile, None)

    def _on_single_button_recalibrated(
        self,
        profile: CalibrationProfile,
        path: Optional[Path],
        button_name: str,
        reload_ms: float,
    ) -> None:
        self._sync_profile_to_db(profile)
        self.attempt_counters.clear_button(profile.name, button_name)
        self._set_active_profile(profile, path, require_pretest=True)
        self.profiles_view.refresh()
        self.retroarch_view.refresh_profiles()
        self.games_view.refresh_console_configs()
        self._navigate("configs")
        QMessageBox.information(
            self,
            "Botón recalibrado",
            f"El botón «{button_name}» fue actualizado en la configuración existente (sin duplicados).\n"
            f"Recarga inmediata del clasificador: {reload_ms:.2f} ms.",
        )

    def _on_single_button_new_version_created(
        self,
        new_profile: CalibrationProfile,
        new_path: Path,
        button_name: str,
        reload_ms: float,
    ) -> None:
        version_ctx = self._pending_new_version_ctx
        self._pending_new_version_ctx = None

        self._sync_profile_to_db(new_profile)
        if version_ctx is not None:
            self.library.assign_config_to_game(
                version_ctx.console_id,
                version_ctx.game_id,
                version_ctx.game_title,
                new_profile.name,
            )
            self._sync_assignment_to_db(
                version_ctx.console_id, version_ctx.game_id, new_profile.name
            )

        self.attempt_counters.clear_profile(new_profile.name)
        self._set_active_profile(new_profile, new_path, require_pretest=True)
        self.profiles_view.refresh()
        self.retroarch_view.refresh_profiles()
        self.games_view.refresh_console_configs()
        self._refresh_console_general_indicators()

        target_page = "retroarch" if new_profile.console in CONSOLE_EMULATOR_SPECS else "games"
        if target_page == "retroarch":
            self.retroarch_view.select_console(new_profile.console)
        self._navigate(target_page)

        game_note = (
            f"\nAsignada únicamente a «{version_ctx.game_title}» sin alterar los demás juegos."
            if version_ctx is not None
            else ""
        )
        QMessageBox.information(
            self,
            "Nueva versión guardada",
            f"Se creó «{new_profile.name}» recalibrando el botón «{button_name}» "
            f"(recarga: {reload_ms:.2f} ms).{game_note}",
        )

    @staticmethod
    def _same_profile_path(a: Optional[Path], b: Optional[Path]) -> bool:
        if a is None or b is None:
            return False
        try:
            return Path(a).resolve() == Path(b).resolve()
        except Exception:
            return str(a) == str(b)

    def _selected_games_profile_pair(self) -> Optional[tuple[Path, CalibrationProfile]]:
        choice = self.games_view.combo_config.currentData()
        if (
            isinstance(choice, tuple)
            and len(choice) == 2
            and isinstance(choice[1], CalibrationProfile)
        ):
            return Path(choice[0]), choice[1]
        return None

    def _on_games_combo_changed(self, _index: int = -1) -> None:
        pair = self._selected_games_profile_pair()
        if pair is None:
            return
        fpath, prof = pair
        sens = load_sensitivity_from_file(fpath, default=prof.sensitivity)
        prof.sensitivity = sens
        self.games_view.set_sensitivity_value(sens)

    def _resolve_sensitivity_target(
        self, source: Optional[str]
    ) -> tuple[Optional[Path], Optional[CalibrationProfile]]:
        if source == "games":
            pair = self._selected_games_profile_pair()
            if pair is not None:
                return pair
        elif source == "retroarch":
            pair = self.retroarch_view.selected_profile_pair()
            if pair is not None:
                return pair
        elif source == "pretest":
            if self._pretest_profile is not None:
                return self._pretest_profile_path, self._pretest_profile
        return self._active_profile_path, self._active_profile

    def _on_sensitivity_changed(
        self, threshold: float, source: Optional[str] = None
    ) -> None:
        target_path, target_prof = self._resolve_sensitivity_target(source)
        persisted_val = float(threshold)

        if (
            target_prof is not None
            and not target_prof.is_temporary
            and target_path is not None
            and Path(target_path).exists()
        ):
            try:
                updated_prof = update_sensitivity_in_file(Path(target_path), threshold)
                persisted_val = updated_prof.sensitivity
                target_prof.sensitivity = persisted_val
                self._sync_profile_to_db(updated_prof)
            except Exception:
                target_prof.sensitivity = persisted_val
        elif target_prof is not None:
            target_prof.sensitivity = persisted_val

        # Mantener en sincronía las copias en memoria cuando apuntan al mismo archivo
        if self._active_profile is not None and (
            target_prof is self._active_profile
            or self._same_profile_path(target_path, self._active_profile_path)
            or source is None
        ):
            self._active_profile.sensitivity = persisted_val
            self.vision.set_sensitivity(persisted_val)
            self.overlay.set_sensitivity_value(persisted_val)
            self.diagnostics_view.set_sensitivity_value(persisted_val)
            self.settings_view.set_sensitivity_value(persisted_val)
        elif source in (None, "pretest"):
            self.vision.set_sensitivity(persisted_val)
            self.overlay.set_sensitivity_value(persisted_val)
            self.diagnostics_view.set_sensitivity_value(persisted_val)
            self.settings_view.set_sensitivity_value(persisted_val)

        if self._pretest_profile is not None and (
            target_prof is self._pretest_profile
            or self._same_profile_path(target_path, self._pretest_profile_path)
        ):
            self._pretest_profile.sensitivity = persisted_val
            self.pretest_view.set_sensitivity_value(persisted_val)
        elif source is None:
            self.pretest_view.set_sensitivity_value(persisted_val)

        games_pair = self._selected_games_profile_pair()
        if games_pair is not None and (
            target_prof is games_pair[1]
            or self._same_profile_path(target_path, games_pair[0])
        ):
            games_pair[1].sensitivity = persisted_val
            self.games_view.set_sensitivity_value(persisted_val)
        elif source is None:
            self.games_view.set_sensitivity_value(persisted_val)

        ra_pair = self.retroarch_view.selected_profile_pair()
        if ra_pair is not None and (
            target_prof is ra_pair[1]
            or self._same_profile_path(target_path, ra_pair[0])
        ):
            ra_pair[1].sensitivity = persisted_val
            self.retroarch_view.set_sensitivity_value(persisted_val)
        elif source is None:
            self.retroarch_view.set_sensitivity_value(persisted_val)

    # ------------------------------------------------------------------
    # Botón único inteligente ▶ Jugar (sin diálogos intermedios)
    # ------------------------------------------------------------------

    def _handle_smart_play(
        self,
        ctx: _PendingPlayContext,
        config_choice: object,
        without_gestures: bool,
    ) -> None:
        """Flujo directo al pulsar el botón único `▶ Jugar` en Juegos o Consolas Retro."""
        # 1) Si «Jugar sin gestos» está marcado -> abre directo con teclado (cero diálogos, cero cámara)
        if without_gestures or self._no_gestures_mode:
            self._launch_context(ctx, with_gestures=False)
            return

        # 2) Opciones especiales del combo del panel lateral
        if config_choice == "__new__":
            self._pending_play = ctx
            self._open_full_calibration("", console_id=ctx.console_id)
            return
        if config_choice == "__temp__":
            self._pending_play = ctx
            self._open_temporary_calibration(ctx.console_id)
            return

        # 3) Configuración concreta elegida en el combo -> directo a Prueba Previa (sin diálogo intermedio)
        chosen_pair: Optional[tuple[Path, CalibrationProfile]] = None
        if (
            isinstance(config_choice, tuple)
            and len(config_choice) == 2
            and isinstance(config_choice[1], CalibrationProfile)
        ):
            chosen_pair = (Path(config_choice[0]), config_choice[1])
        else:
            # Fallback si se invocó sin combo (p. ej. señal directa): última usada o General
            configs = self.library.list_console_configs(ctx.console_id)
            if configs:
                last_name = (
                    self.library.get_last_config_for_game(ctx.console_id, ctx.game_id) or ""
                ).lower()
                chosen_pair = next(
                    ((fp, pr) for fp, pr in configs if pr.name.strip().lower() == last_name),
                    configs[0],
                )

        if chosen_pair is None:
            # Sin configuración todavía -> crear la Configuración General de esa consola
            self._pending_play = ctx
            self._open_general_calibration(ctx.console_id)
            return

        fpath, prof = chosen_pair
        if not prof.is_temporary and fpath.exists():
            prof.sensitivity = load_sensitivity_from_file(fpath, default=prof.sensitivity)
        self.library.assign_config_to_game(
            ctx.console_id, ctx.game_id, ctx.game_title, prof.name
        )
        self._sync_profile_to_db(prof)
        self._sync_assignment_to_db(ctx.console_id, ctx.game_id, prof.name)
        self.games_view.refresh_console_configs()
        self.retroarch_view.refresh_profiles()
        self._run_pretest_and_launch(ctx, prof, fpath)

    def _run_pretest_and_launch(
        self,
        ctx: _PendingPlayContext,
        profile: CalibrationProfile,
        path: Optional[Path],
    ) -> None:
        self._set_active_profile(profile, path, require_pretest=True)
        self._current_pretest_ctx = ctx
        self._run_pretest_dialog(
            launch_game_id=None, play_ctx=ctx, keep_camera_on_approve=True
        )

    def _launch_context(self, ctx: _PendingPlayContext, with_gestures: bool) -> None:
        if ctx.console_id == "prototipo" or ctx.rom_path is None:
            self._launch_minigame(ctx.game_id, with_gestures=with_gestures)
        else:
            self._launch_retroarch_rom(
                ctx.console_id, ctx.rom_path, with_gestures=with_gestures
            )

    # ------------------------------------------------------------------
    # Prueba previa obligatoria integrada en QStackedWidget (B7, Fase 2)
    # ------------------------------------------------------------------

    def _on_manual_pretest_requested(self) -> None:
        self._run_pretest_dialog(launch_game_id=None)

    def _current_page_key(self) -> str:
        cur = self.stack.currentIndex()
        for k, idx in self._page_indices.items():
            if idx == cur and k not in ("consoles", "profiles"):
                return k
        return "home"

    def _run_pretest_dialog(
        self,
        launch_game_id: Optional[str],
        play_ctx: Optional[_PendingPlayContext] = None,
        keep_camera_on_approve: bool = False,
    ) -> bool:
        if self._active_profile is None:
            QMessageBox.warning(
                self,
                "Configuración requerida",
                "Necesitas calibrar o activar una configuración antes de jugar con gestos "
                "(o marcar «Jugar sin gestos»).",
            )
            return False

        if self._diagnostics_tester_active or self.diagnostics_view.is_live_tester_running:
            self._stop_diagnostics_live_tester(stop_camera=False)
        if self._activations_monitor_active:
            self._stop_activations_monitor(stop_camera=False)

        active_prof = self._active_profile
        active_path = self._active_profile_path
        profile_console = active_prof.console
        assigned_games = self.library.get_games_for_config(profile_console, active_prof.name)
        suggested_ver = next_version_name(
            active_prof.name, directory=self.calibrations_dir, console=profile_console
        )
        ctx = play_ctx or self._current_pretest_ctx

        cur_key = self._current_page_key()
        if cur_key not in ("pretest", "calibrate"):
            self._pretest_return_page = cur_key
        elif ctx is not None:
            self._pretest_return_page = (
                "retroarch" if ctx.console_id in CONSOLE_EMULATOR_SPECS else "games"
            )
        else:
            self._pretest_return_page = (
                "retroarch" if profile_console in CONSOLE_EMULATOR_SPECS else "games"
            )

        self._current_pretest_ctx = ctx
        self._pretest_launch_game_id = launch_game_id
        self._pretest_keep_camera_on_approve = bool(keep_camera_on_approve or ctx is not None)
        self._pretest_profile = active_prof
        self._pretest_profile_path = active_path
        self._pretest_suggested_version = suggested_ver

        # Mostrar Prueba Previa integrada dentro de MainWindow sin ventana modal flotante doble
        self.overlay.force_close()
        self.vision.manager.set_foreground_guard(None)
        self.vision.set_game_paused(False)
        self.vision.release_all_inputs()
        self.vision.load_profile(active_prof, active_path)
        self._collapse_sidebar_for_session()
        self.stack.setCurrentIndex(self._page_indices["pretest"])
        try:
            self.pretest_view.start_session(
                profile=active_prof,
                vision=self.vision,
                counter_store=self.attempt_counters,
                assigned_games=assigned_games,
                game_title=ctx.game_title if ctx is not None else "",
                suggested_version_name=suggested_ver,
                overlay=self.overlay,
            )
        except Exception:
            self._navigate(self._pretest_return_page, keep_camera_active=False)
            self._restore_sidebar_after_session(force=True)
            raise
        return True

    def _on_pretest_approved(self) -> None:
        self._pretest_verified_for_next_launch = True
        self.games_view.update_active_profile(
            self._active_profile, pretest_passed_for_load=True
        )
        ctx = self._current_pretest_ctx
        launch_game_id = self._pretest_launch_game_id
        keep_cam = self._pretest_keep_camera_on_approve
        prof = self._pretest_profile or self._active_profile
        return_page = self._pretest_return_page

        self._current_pretest_ctx = None
        self._pretest_launch_game_id = None
        self._pretest_keep_camera_on_approve = False

        if ctx is not None:
            target_page = "retroarch" if ctx.console_id in CONSOLE_EMULATOR_SPECS else "games"
            self._navigate(target_page, keep_camera_active=True, keep_sidebar_collapsed=True)
            if prof is not None and prof.is_temporary:
                self._active_temp_session = (
                    prof,
                    ctx.console_id,
                    ctx.game_id,
                    ctx.game_title,
                )
            else:
                self._active_temp_session = None
            self._launch_context(ctx, with_gestures=True)
            return

        if launch_game_id is not None:
            self._navigate("games", keep_camera_active=True, keep_sidebar_collapsed=True)
            self._launch_minigame(launch_game_id, with_gestures=True)
            return

        self._navigate(return_page, keep_camera_active=keep_cam)
        if not keep_cam:
            self.vision.enter_standby()
            self.overlay.force_close()

    def _on_pretest_cancelled(self) -> None:
        keep_alive = self.pretest_view.keep_camera_alive
        return_page = self._pretest_return_page
        self._current_pretest_ctx = None
        self._pretest_launch_game_id = None
        self._pretest_keep_camera_on_approve = False
        if self.stack.currentIndex() == self._page_indices["pretest"]:
            self._navigate(return_page, keep_camera_active=keep_alive)
        self._restore_sidebar_after_session()
        if not keep_alive and self.stack.currentIndex() != self._page_indices["calibrate"]:
            self.vision.enter_standby()
            self.overlay.force_close()

    def _on_pretest_no_gestures(self) -> None:
        ctx = self._current_pretest_ctx
        launch_game_id = self._pretest_launch_game_id
        return_page = self._pretest_return_page
        self._current_pretest_ctx = None
        self._pretest_launch_game_id = None
        self._pretest_keep_camera_on_approve = False
        self.set_no_gestures_mode(True)
        if ctx is not None:
            target_page = "retroarch" if ctx.console_id in CONSOLE_EMULATOR_SPECS else "games"
            self._navigate(target_page, keep_camera_active=False, keep_sidebar_collapsed=True)
            self._launch_context(ctx, with_gestures=False)
        elif launch_game_id is not None:
            self._navigate("games", keep_camera_active=False, keep_sidebar_collapsed=True)
            self._launch_minigame(launch_game_id, with_gestures=False)
        else:
            self._navigate(return_page, keep_camera_active=False)

    def _on_pretest_recal_single(self, btn: str) -> None:
        prof = self._pretest_profile or self._active_profile
        path = self._pretest_profile_path if self._pretest_profile is not None else self._active_profile_path
        if prof is not None:
            self._on_recalibrate_single_button(prof, path, btn, save_as_new_version=False)
        else:
            self._navigate(self._pretest_return_page)

    def _on_pretest_recal_new_version(self, btn: str) -> None:
        prof = self._pretest_profile or self._active_profile
        path = self._pretest_profile_path if self._pretest_profile is not None else self._active_profile_path
        self._pending_new_version_ctx = self._current_pretest_ctx
        self._current_pretest_ctx = None
        if prof is not None:
            self._on_recalibrate_single_button(
                prof,
                path,
                btn,
                save_as_new_version=True,
                new_version_name=self._pretest_suggested_version,
            )
        else:
            self._navigate(self._pretest_return_page)

    def _on_pretest_recal_full(self) -> None:
        prof = self._pretest_profile or self._active_profile
        path = self._pretest_profile_path if self._pretest_profile is not None else self._active_profile_path
        if prof is not None:
            self._open_full_calibration(
                preset_name=prof.name,
                console_id=prof.console,
                existing_path=path,
                is_general=prof.is_general,
            )
        else:
            self._navigate(self._pretest_return_page)

    def _on_pretest_choose_other(self) -> None:
        self._current_pretest_ctx = None
        self._navigate("configs")

    def _on_pretest_recal_new_profile(self) -> None:
        prof = self._pretest_profile or self._active_profile
        cid = prof.console if prof is not None else "prototipo"
        self._open_full_calibration("", console_id=cid)

    def _on_play_game_requested(self, game_id: str) -> None:
        choice = self.games_view.combo_config.currentData()
        self._on_smart_minigame_play(game_id, choice, self._no_gestures_mode)

    def _on_smart_minigame_play(
        self, game_id: str, config_choice: object, without_gestures: bool
    ) -> None:
        desc = next((d for d in MINIGAME_CATALOG if d.id == game_id), None)
        if desc is None:
            return
        ctx = _PendingPlayContext(
            console_id="prototipo",
            game_id=desc.id,
            game_title=desc.title,
            rom_path=None,
        )
        self._handle_smart_play(ctx, config_choice, without_gestures)

    def _launch_minigame(self, game_id: str, with_gestures: bool) -> None:
        desc = next((d for d in MINIGAME_CATALOG if d.id == game_id), None)
        if desc is None:
            self._restore_sidebar_after_session()
            return

        self._launching_game = True
        self._collapse_sidebar_for_session()
        try:
            if self._active_game_window is not None:
                self._active_game_window.close()

            self._active_minigame_id = desc.id
            self._active_minigame_title = desc.title
            self._prev_session_active_buttons.clear()
            prof_name = (
                self._active_profile.name
                if with_gestures and self._active_profile is not None
                else (self.library.get_last_config_for_game("prototipo", desc.id) or "Sin gestos")
            )
            self.home_view.record_recent_game(
                "prototipo", desc.id, desc.title, profile_name=prof_name
            )

            hold_ms = (
                self._active_profile.hold_confirm_ms
                if self._active_profile is not None
                else 600
            )
            active_variant = self.get_game_variant()
            self._active_minigame_variant = active_variant
            game = (
                desc.factory(hold_confirm_ms=hold_ms, variant=active_variant)
                if desc.id == "tictactoe"
                else desc.factory(variant=active_variant)
            )
            if hasattr(game, "hold_confirm_ms"):
                game.hold_confirm_ms = hold_ms
            self._active_minigame_instance = game

            mode = "gestos" if with_gestures else "sin_gestos"
            score_profile_key = self._active_account.account_id
            gesture_labels = (
                self._extract_gesture_labels(self._active_profile)
                if with_gestures and self._active_profile is not None
                else None
            )

            host = GameHostWindow(
                game=game,
                mode=mode,
                profile_name=score_profile_key,
                score_store=self.score_store,
                hold_confirm_ms=hold_ms,
                on_pause_changed=self.vision.set_game_paused,
                gesture_labels=gesture_labels,
                variant=active_variant,
                parent=None,
            )
            host.game_closed.connect(self._on_game_closed)
            host.switch_to_no_gestures_requested.connect(lambda: self.set_no_gestures_mode(True))
            self._active_game_window = host

            if with_gestures and self._active_profile is not None:
                if self._diagnostics_tester_active or self.diagnostics_view.is_live_tester_running:
                    self._stop_diagnostics_live_tester(stop_camera=False)
                if self._activations_monitor_active:
                    self._stop_activations_monitor(stop_camera=False)
                self._minigame_with_gestures = True
                self.overlay.set_allowed_external_pids(set())
                self.overlay.reset_position()
                self.overlay.set_pause_button(CONTROL_PROTOTIPO.pause_button)
                self.overlay.set_pretest_badge("", recognized=False)
                self.overlay.set_sensitivity_value(self._active_profile.sensitivity)
                self.overlay.set_focus_paused(False)
                self.overlay.locked_for_game = True
                self.overlay.show()
                self.vision.set_console_key_map("prototipo")
                self.vision.manager.set_foreground_guard({os.getpid()})
                self.vision.set_game_paused(False)
                self.vision.start(sendinput_enabled=True, recognition_enabled=True)
                self._minigame_focus_timer.start()
            else:
                self._minigame_with_gestures = False
                self._minigame_focus_timer.stop()
                self.vision.manager.set_foreground_guard(None)
                self.overlay.force_close()
                if self._no_gestures_mode:
                    self.vision.stop_camera(wait_timeout_s=1.5)
                else:
                    self.vision.enter_standby()

            self._minimize_for_gameplay()
            host.showMaximized()
            host.raise_()
            host.activateWindow()
            if self._minigame_with_gestures and self.overlay.isVisible():
                self.overlay.raise_()
        except Exception:
            self._active_game_window = None
            self._launching_game = False
            self._restore_sidebar_after_session()
            raise
        finally:
            self._launching_game = False

    def _poll_minigame_focus(self) -> None:
        host = self._active_game_window
        if host is None or not self._minigame_with_gestures:
            self._minigame_focus_timer.stop()
            return

        host_minimized = host.isMinimized() or (not host.isVisible())
        fg_pid = get_foreground_window_pid()
        other_app_focused = (fg_pid is not None) and (fg_pid != os.getpid())

        if host_minimized:
            self.vision.set_sendinput_enabled(False)
            self.vision.release_all_inputs()
            self.overlay.set_focus_paused(True)
            self.overlay.set_hidden_for_minimize(True)
        elif other_app_focused:
            self.vision.set_sendinput_enabled(False)
            self.vision.release_all_inputs()
            self.overlay.set_focus_paused(True)
            self.overlay.set_hidden_for_background(True)
        else:
            self.overlay.set_hidden_for_minimize(False)
            self.overlay.set_hidden_for_background(False)
            self.overlay.set_focus_paused(False)
            self.vision.set_sendinput_enabled(True)

    def _on_live_observation(self, obs: FaceObservation) -> None:
        if (
            obs.frame_bgr is not None
            and obs.frame_bgr.size > 0
            and not obs.camera_error
        ):
            self._clear_camera_warning_if_healthy()
        if (
            self._active_game_window is not None or self._is_retroarch_running()
        ) and self.overlay.isVisible():
            self.overlay.update_view(
                obs.frame_bgr,
                obs.landmarks,
                self._last_live_state,
                hold_target_ms=self.vision.manager.config.hold_confirm_ms,
            )
        if (
            self._diagnostics_tester_active
            and self.stack.currentIndex() == self._page_indices["diagnostics"]
        ):
            self.diagnostics_view.update_live_frame(
                obs.frame_bgr,
                obs.landmarks,
                obs.face_detected,
                fps=obs.capture_fps,
                latency_ms=obs.inference_latency_ms,
            )
        if (
            self._activations_monitor_active
            and self.stack.currentIndex() == self._page_indices["activations"]
        ):
            self.activations_view.update_camera_frame(
                obs.frame_bgr,
                obs.landmarks,
                obs.face_detected,
                fps=obs.capture_fps,
            )

    @staticmethod
    def _extract_active_buttons_from_state(state: object) -> set[str]:
        if state is None:
            return set()
        if getattr(state, "paused", False) or getattr(state, "game_paused", False):
            return set()

        def _is_valid_btn(name: object) -> bool:
            s = str(name or "").strip()
            return bool(s) and s.lower() not in ("none", "neutro", "neutral")

        found_explicit_attr = False
        for attr in (
            "pressed_buttons",
            "active_buttons",
            "held_buttons",
            "active_actions",
            "pressed_actions",
            "buttons_down",
        ):
            if hasattr(state, attr):
                found_explicit_attr = True
                val = getattr(state, attr)
                if isinstance(val, (set, frozenset, list, tuple)):
                    btns = {str(b).strip() for b in val if _is_valid_btn(b)}
                    if btns:
                        return btns
                elif isinstance(val, dict):
                    btns = {str(k).strip() for k, v in val.items() if v and _is_valid_btn(k)}
                    if btns:
                        return btns

        for attr in (
            "active_button",
            "confirmed_button",
            "triggered_button",
            "current_button",
            "button",
            "matched_button",
        ):
            if hasattr(state, attr):
                found_explicit_attr = True
                val = getattr(state, attr)
                if isinstance(val, str) and _is_valid_btn(val):
                    return {val.strip()}

        if found_explicit_attr:
            return set()

        for attr in ("active_gesture", "gesture_label", "active_label"):
            if hasattr(state, attr):
                val = getattr(state, attr)
                if isinstance(val, str) and _is_valid_btn(val):
                    return {val.strip()}
        return set()

    def _track_session_gesture_state(self, state: ActionState) -> None:
        in_minigame = self._active_game_window is not None and self._minigame_with_gestures
        in_retroarch = self._is_retroarch_running() and self._retroarch_session_with_gestures
        if not in_minigame and not in_retroarch:
            if self._prev_session_active_buttons:
                self._prev_session_active_buttons.clear()
            return

        active_btns = self._extract_active_buttons_from_state(state)
        newly_activated = active_btns - self._prev_session_active_buttons
        self._prev_session_active_buttons = set(active_btns)
        if not newly_activated:
            return

        labels_map = self._extract_gesture_labels(self._active_profile)
        state_label = str(
            getattr(state, "active_label", "")
            or getattr(state, "gesture_label", "")
            or ""
        ).strip()
        for btn in newly_activated:
            lbl = (
                labels_map.get(btn)
                or (state_label if len(newly_activated) == 1 else "")
                or btn
            ).strip()
            if not lbl:
                continue
            if in_minigame and self._active_game_window is not None:
                self._active_game_window.record_gesture_activation(lbl)
            if in_retroarch:
                self._retroarch_session_gesture_counts[lbl] = (
                    self._retroarch_session_gesture_counts.get(lbl, 0) + 1
                )

    def _on_live_action_state(self, state: ActionState) -> None:
        self._last_live_state = state
        thr = self.vision.manager.config.sensitivity_threshold
        # Alimentar siempre Activaciones con la señal real de VisionService (historial cronológico local)
        self.activations_view.on_action_state(state, threshold=thr)
        self._track_session_gesture_state(state)
        if (
            self._diagnostics_tester_active
            and self.stack.currentIndex() == self._page_indices["diagnostics"]
        ):
            self.diagnostics_view.update_live_scores(state, threshold=thr)

    # ------------------------------------------------------------------
    # Lanzamiento de Consolas Retro en RetroArch + Vigilancia de Foco
    # ------------------------------------------------------------------

    def _is_retroarch_running(self) -> bool:
        return (
            self._retroarch_launcher is not None
            and self._retroarch_launcher.is_running()
        )

    def _on_launch_rom_requested(
        self,
        console_id: str,
        rom_path_obj: object,
        config_choice: object,
        without_gestures: bool,
    ) -> None:
        rom_path = Path(str(rom_path_obj))
        status = self.retroarch_manager.get_status()
        if not status.found or status.exe_path is None:
            QMessageBox.warning(
                self,
                "RetroArch no encontrado",
                "No se detectó retroarch.exe. Selecciona la ruta manualmente en la vista de la consola.",
            )
            return
        core_path = status.get_core_path(console_id)
        if core_path is None:
            spec = CONSOLE_EMULATOR_SPECS[console_id]
            QMessageBox.warning(
                self,
                "Núcleo no instalado",
                f"No se encontró el núcleo {spec.core_filename} en {status.cores_dir}.",
            )
            return

        ctx = _PendingPlayContext(
            console_id=console_id,
            game_id=f"rom:{rom_path.stem.lower()}",
            game_title=rom_path.stem,
            rom_path=rom_path,
        )
        self._handle_smart_play(ctx, config_choice, without_gestures)

    def _launch_retroarch_rom(
        self, console_id: str, rom_path: Path, with_gestures: bool
    ) -> None:
        status = self.retroarch_manager.get_status()
        core_path = status.get_core_path(console_id)
        if not status.found or status.exe_path is None or core_path is None:
            self._restore_sidebar_after_session()
            return

        self._launching_game = True
        self._collapse_sidebar_for_session()
        try:
            if self._active_game_window is not None:
                self._active_game_window.close()
            if self._is_retroarch_running():
                self._stop_retroarch_session()

            self._retroarch_session_with_gestures = bool(
                with_gestures and self._active_profile is not None
            )
            self._retroarch_session_title = rom_path.stem
            self._retroarch_session_console = console_id
            self._retroarch_session_game_id = f"rom:{rom_path.stem.lower()}"
            self._retroarch_session_started_mono = time.monotonic()
            self._retroarch_session_gesture_counts = {}
            self._prev_session_active_buttons.clear()
            prof_name = (
                self._active_profile.name
                if self._retroarch_session_with_gestures and self._active_profile is not None
                else (
                    self.library.get_last_config_for_game(
                        console_id, self._retroarch_session_game_id
                    )
                    or "Sin gestos"
                )
            )
            self.home_view.record_recent_game(
                console_id,
                self._retroarch_session_game_id,
                rom_path.stem,
                profile_name=prof_name,
            )

            launcher = RetroArchLauncher(
                sink=self.vision.sink,
                on_release_all=self.vision.release_all_inputs,
                on_focus_changed=self._on_retroarch_focus_changed,
                on_exit=self._on_retroarch_exited,
            )
            self._retroarch_launcher = launcher

            try:
                launch_st = launcher.launch(
                    retroarch_exe=status.exe_path,
                    core_path=core_path,
                    rom_path=rom_path,
                    console_id=console_id,
                    sync_config=True,
                )
            except Exception as exc:
                self._retroarch_launcher = None
                self._retroarch_session_started_mono = None
                self._retroarch_session_gesture_counts.clear()
                self._launching_game = False
                self._restore_sidebar_after_session()
                QMessageBox.critical(self, "Error al iniciar RetroArch", str(exc))
                return

            if self._retroarch_session_with_gestures and self._active_profile is not None:
                if self._diagnostics_tester_active or self.diagnostics_view.is_live_tester_running:
                    self._stop_diagnostics_live_tester(stop_camera=False)
                if self._activations_monitor_active:
                    self._stop_activations_monitor(stop_camera=False)
                ctrl = get_controller_profile(console_id)
                self.vision.set_console_key_map(console_id)
                if launcher.pid is not None:
                    self.vision.manager.set_foreground_guard({launcher.pid})
                    self.overlay.set_allowed_external_pids({launcher.pid})
                else:
                    self.overlay.set_allowed_external_pids(set())
                self.vision.set_game_paused(False)

                self.overlay.reset_position()
                self.overlay.set_pause_button(ctrl.pause_button)
                self.overlay.set_pretest_badge("", recognized=False)
                self.overlay.set_sensitivity_value(self._active_profile.sensitivity)
                self.overlay.set_focus_paused(not launch_st.has_focus)
                self.overlay.locked_for_game = True
                self.overlay.show()
                self.overlay.raise_()
                self.vision.start(
                    sendinput_enabled=launch_st.has_focus,
                    recognition_enabled=True,
                )
            else:
                self.overlay.force_close()
                if self._no_gestures_mode:
                    self.vision.stop_camera(wait_timeout_s=1.5)
                else:
                    self.vision.enter_standby()

            self.retroarch_view.set_session_state(
                True, has_focus=launch_st.has_focus, title=self._retroarch_session_title
            )
            self._retroarch_poll_timer.start()
            self._minimize_for_gameplay()
            if self._retroarch_session_with_gestures and self.overlay.isVisible():
                self.overlay.raise_()
        finally:
            self._launching_game = False

    def _sync_retroarch_overlay_visibility(self, has_focus: bool) -> None:
        if not self._retroarch_session_with_gestures:
            return
        ra_pid = self._retroarch_launcher.pid if self._retroarch_launcher is not None else None
        fg_pid = get_foreground_window_pid()
        in_retroarch = has_focus or (ra_pid is not None and fg_pid == ra_pid)
        in_mova = (fg_pid == os.getpid()) and (not self.isMinimized())

        if in_retroarch:
            self.overlay.set_hidden_for_minimize(False)
            self.overlay.set_hidden_for_background(False)
            self.overlay.set_focus_paused(False)
            if self.overlay.isVisible():
                self.overlay.raise_()
            self.vision.set_sendinput_enabled(True)
        elif in_mova:
            self.overlay.set_hidden_for_minimize(False)
            self.overlay.set_hidden_for_background(False)
            self.vision.set_sendinput_enabled(False)
            self.vision.release_all_inputs()
            self.overlay.set_focus_paused(True)
        elif fg_pid is not None:
            # El foco pertenece a otra app externa distinta de RetroArch y MOVA (p. ej. navegador)
            self.vision.set_sendinput_enabled(False)
            self.vision.release_all_inputs()
            self.overlay.set_focus_paused(True)
            self.overlay.set_hidden_for_background(True)
        else:
            self.vision.set_sendinput_enabled(False)
            self.vision.release_all_inputs()
            self.overlay.set_focus_paused(True)

    def _poll_retroarch_session(self) -> None:
        if self._retroarch_launcher is None:
            self._retroarch_poll_timer.stop()
            return
        self._retroarch_launcher.poll()
        if self._retroarch_launcher is not None and self._retroarch_session_with_gestures:
            ra_pid = self._retroarch_launcher.pid
            fg_pid = get_foreground_window_pid()
            has_focus = (ra_pid is not None) and (fg_pid == ra_pid)
            self._sync_retroarch_overlay_visibility(has_focus)

    def _on_retroarch_focus_changed(self, has_focus: bool) -> None:
        self.retroarch_view.set_session_state(
            True, has_focus=has_focus, title=self._retroarch_session_title
        )
        self._sync_retroarch_overlay_visibility(has_focus)

    def _stop_retroarch_session(self) -> None:
        self._retroarch_poll_timer.stop()
        if self._retroarch_launcher is not None:
            self._retroarch_launcher.stop()
        if not self._is_retroarch_running():
            self._restore_sidebar_after_session()

    def _on_retroarch_exited(self, _return_code: Optional[int]) -> None:
        self._retroarch_poll_timer.stop()
        with_gestures = self._retroarch_session_with_gestures
        console_id = self._retroarch_session_console
        title = self._retroarch_session_title
        elapsed_s: Optional[float] = (
            round(max(0.0, time.monotonic() - self._retroarch_session_started_mono), 2)
            if self._retroarch_session_started_mono is not None
            else None
        )
        gesture_counts = dict(self._retroarch_session_gesture_counts)

        self._retroarch_launcher = None
        self._retroarch_session_with_gestures = False
        self._retroarch_session_started_mono = None
        self._retroarch_session_gesture_counts = {}
        self._prev_session_active_buttons.clear()
        self._last_live_state = None
        self._pretest_verified_for_next_launch = False

        self.vision.manager.set_foreground_guard(None)
        self.vision.set_game_paused(False)
        self.vision.release_all_inputs()
        self.vision.enter_standby(
            release_camera=(self._current_page_key() in self._PASSIVE_NAV_PAGES)
        )
        self.overlay.force_close()
        self._restore_sidebar_after_session()

        if console_id and title:
            self.score_store.record_session(
                f"retroarch_{console_id}_{title}",
                score=0,
                mode="gestos" if with_gestures else "sin_gestos",
                profile_name=self._active_account.account_id,
                duration_s=elapsed_s,
                gesture_counts=gesture_counts,
                played_at=datetime.now().astimezone().isoformat(),
            )
            try:
                self.repository.record_game_score(
                    self._active_user.id, console_id, f"rom:{title.lower()}", 0
                )
            except Exception:
                pass

        self.retroarch_view.set_session_state(False)
        self.games_view.update_active_profile(
            self._active_profile, pretest_passed_for_load=False
        )
        self.stats_view.refresh()
        if console_id and title:
            prof_name = (
                self._active_profile.name
                if with_gestures and self._active_profile is not None
                else (
                    self.library.get_last_config_for_game(
                        console_id, f"rom:{title.lower()}"
                    )
                    or "Sin gestos"
                )
            )
            self.home_view.record_recent_game(
                console_id, f"rom:{title.lower()}", title, profile_name=prof_name
            )
        self.home_view.refresh_continue_playing()
        if self._was_maximized_before_game or self.isMaximized():
            self.showMaximized()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()

        if with_gestures and self._active_temp_session is not None:
            self._finalize_temporary_session()

    def _on_game_closed(self, _score_key: str, _score: int, mode: str) -> None:
        self._minigame_focus_timer.stop()
        self._minigame_with_gestures = False
        self._active_game_window = None
        finished_game = self._active_minigame_instance
        self._active_minigame_instance = None
        self._prev_session_active_buttons.clear()
        self._last_live_state = None
        self._pretest_verified_for_next_launch = False
        self.vision.manager.set_foreground_guard(None)
        self.vision.set_game_paused(False)
        self.vision.release_all_inputs()
        self.vision.enter_standby(
            release_camera=(self._current_page_key() in self._PASSIVE_NAV_PAGES)
        )
        self.overlay.force_close()
        self._restore_sidebar_after_session()
        if _score_key:
            game_meta = (
                finished_game.get_session_metadata()
                if finished_game is not None
                and callable(getattr(finished_game, "get_session_metadata", None))
                else getattr(finished_game, "session_metadata", None)
            )
            if (
                isinstance(game_meta, dict)
                and game_meta
                and hasattr(self.score_store, "_load_raw")
                and hasattr(self.score_store, "_save_raw")
            ):
                try:
                    raw = self.score_store._load_raw()
                    hist = raw.get("history")
                    if isinstance(hist, list):
                        for item in reversed(hist):
                            if (
                                isinstance(item, dict)
                                and str(item.get("game_key", "")) == str(_score_key)
                                and str(item.get("profile_name", ""))
                                == str(self._active_account.account_id)
                            ):
                                if game_meta.get("board_size"):
                                    item["board_size"] = str(game_meta["board_size"])
                                if game_meta.get("mode"):
                                    item["game_mode"] = str(game_meta["mode"])
                                item["metadata"] = dict(game_meta)
                                self.score_store._save_raw(raw)
                                break
                except Exception:
                    pass
            try:
                self.repository.record_game_score(
                    self._active_user.id,
                    "prototipo",
                    _score_key,
                    int(_score),
                    variant=self._active_minigame_variant,
                )
            except Exception:
                pass
        self.games_view.update_active_profile(
            self._active_profile, pretest_passed_for_load=False
        )
        self.games_view.refresh_scores()
        self.stats_view.refresh()
        if self._active_minigame_id:
            prof_name = (
                self._active_profile.name
                if mode == "gestos" and self._active_profile is not None
                else (
                    self.library.get_last_config_for_game(
                        "prototipo", self._active_minigame_id
                    )
                    or "Sin gestos"
                )
            )
            self.home_view.record_recent_game(
                "prototipo",
                self._active_minigame_id,
                self._active_minigame_title,
                profile_name=prof_name,
            )
        self.home_view.refresh_continue_playing()
        if self.isVisible() or self.isMinimized():
            if self._was_maximized_before_game or self.isMaximized():
                self.showMaximized()
            else:
                self.showNormal()
            self.raise_()
            self.activateWindow()

        if mode == "gestos" and self._active_temp_session is not None:
            self._finalize_temporary_session()
        else:
            self._active_temp_session = None

    def _available_games_for_console(self, console_id: str) -> list[tuple[str, str]]:
        if console_id == "prototipo":
            return [(d.id, d.title) for d in MINIGAME_CATALOG]
        roms = self.retroarch_view.roms_by_console.get(console_id, [])
        return [(f"rom:{r.title.lower()}", r.title) for r in roms]

    def _finalize_temporary_session(self) -> None:
        if self._active_temp_session is None:
            return
        temp_profile, console_id, game_id, game_title = self._active_temp_session
        self._active_temp_session = None

        dlg = TemporaryConfigPostDialog(
            console_id=console_id,
            current_game_id=game_id,
            current_game_title=game_title,
            available_games=self._available_games_for_console(console_id),
            library=self.library,
            parent=self,
        )
        if dlg.exec() != TemporaryConfigPostDialog.Accepted:
            self._autoload_first_compatible_profile()
            return

        dec = dlg.decision
        if dec.action == "discard":
            self._autoload_first_compatible_profile()
            return

        if dec.action == "replace_general":
            gen = self.library.get_general_config(console_id)
            target_path = gen[0] if gen is not None else None
            gen_name = gen[1].name if gen is not None else "Configuración General"
            saved_prof = temp_profile.clone(
                name=gen_name, is_general=True, is_temporary=False
            )
            saved_path = save_calibration(
                saved_prof,
                path=target_path,
                directory=self.calibrations_dir,
                overwrite=True,
            )
            saved_prof = self.library.set_general_config(console_id, saved_path, saved_prof)
            self._sync_profile_to_db(saved_prof)
            self._set_active_profile(saved_prof, saved_path, require_pretest=True)
        elif dec.action in ("save_current", "save_multiple"):
            saved_prof = temp_profile.clone(
                name=dec.config_name, is_general=False, is_temporary=False
            )
            saved_path = save_calibration(
                saved_prof, directory=self.calibrations_dir, overwrite=False
            )
            self._sync_profile_to_db(saved_prof)
            for gid, gtitle in dec.selected_games:
                self.library.assign_config_to_game(
                    console_id, gid, gtitle, saved_prof.name
                )
                self._sync_assignment_to_db(console_id, gid, saved_prof.name)
            self._set_active_profile(saved_prof, saved_path, require_pretest=True)

        self._refresh_console_general_indicators()
        self.profiles_view.refresh()
        self.games_view.refresh_console_configs()
        self.retroarch_view.refresh_profiles()

    def _clear_camera_warning_if_healthy(self) -> None:
        """Limpia el estado de error de cámara y oculta el banner amarillo cuando llegan frames reales."""
        self._camera_error_active = False
        if self._env_report is None or (
            self._env_report.os_supported and self._env_report.model_available
        ):
            self.home_view.set_environment_warning(None)
            self.games_view.set_environment_warning(None)

    def _on_camera_ready(self) -> None:
        self._clear_camera_warning_if_healthy()

    def _on_camera_error(self, message: str) -> None:
        self._camera_error_active = True
        msg = f"Problema de cámara: {message}. Modo «Jugar sin gestos» disponible."
        self.home_view.set_environment_warning(msg)
        self.games_view.set_environment_warning(msg)

    # ------------------------------------------------------------------
    # Tema de la aplicación (Claro / Oscuro / Automático del SO)
    # ------------------------------------------------------------------

    def _load_sidebar_collapsed_setting(self) -> bool:
        """Lee `sidebar_collapsed` desde `user_settings.json` con respaldo en la BD local.

        Por defecto devuelve `False` (barra lateral expandida a 232 px).
        """
        try:
            if self._user_settings_path.exists():
                raw = json.loads(self._user_settings_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and "sidebar_collapsed" in raw:
                    val = raw.get("sidebar_collapsed")
                    if isinstance(val, bool):
                        return val
                    if isinstance(val, (int, float)):
                        return bool(val)
                    if isinstance(val, str):
                        low = val.strip().lower()
                        if low in ("1", "true", "yes"):
                            return True
                        if low in ("0", "false", "no"):
                            return False
        except Exception:
            pass
        try:
            db_val = str(self.repository.get_app_setting("sidebar_collapsed", "") or "").strip().lower()
            if db_val in ("1", "true"):
                return True
            if db_val in ("0", "false"):
                return False
        except Exception:
            pass
        return False

    def _save_sidebar_collapsed_setting(self, collapsed: bool) -> None:
        state = bool(collapsed)
        try:
            self._user_settings_path.parent.mkdir(parents=True, exist_ok=True)
            data: dict[str, object] = {}
            if self._user_settings_path.exists():
                loaded = json.loads(self._user_settings_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            data["sidebar_collapsed"] = state
            self._user_settings_path.write_text(
                json.dumps(data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass
        try:
            self.repository.set_app_setting("sidebar_collapsed", "1" if state else "0")
        except Exception:
            pass

    def _on_sidebar_collapsed_changed(self, collapsed: bool) -> None:
        if self._suppress_sidebar_persist:
            return
        if self._sidebar_auto_collapsed:
            self._sidebar_state_before_auto_collapse = bool(collapsed)
        self._save_sidebar_collapsed_setting(bool(collapsed))

    def _load_theme_mode_setting(self) -> str:
        """Lee `theme_mode` desde `user_settings.json` con respaldo en la BD local."""
        try:
            if self._user_settings_path.exists():
                raw = json.loads(self._user_settings_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    mode = str(raw.get("theme_mode", "")).strip().lower()
                    if mode in ("system", "dark", "light"):
                        return mode
        except Exception:
            pass
        try:
            db_mode = str(self.repository.get_app_setting("theme_mode", "system") or "system").strip().lower()
            if db_mode in ("system", "dark", "light"):
                return db_mode
        except Exception:
            pass
        return "system"

    def _save_theme_mode_setting(self, theme_mode: str) -> None:
        mode = str(theme_mode or "system").strip().lower()
        if mode not in ("system", "dark", "light"):
            mode = "system"
        try:
            self._user_settings_path.parent.mkdir(parents=True, exist_ok=True)
            data: dict[str, object] = {}
            if self._user_settings_path.exists():
                loaded = json.loads(self._user_settings_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            data["theme_mode"] = mode
            self._user_settings_path.write_text(
                json.dumps(data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass
        try:
            self.repository.set_app_setting("theme_mode", mode)
        except Exception:
            pass

    def _on_theme_mode_changed(self, theme_mode: str) -> None:
        self.apply_theme_mode(theme_mode, persist=True)

    def _on_system_color_scheme_changed(self, _scheme: object = None) -> None:
        if self._theme_mode == "system":
            self.apply_theme_mode("system", persist=False)

    def _apply_theme_to_page(self, page: Optional[QWidget]) -> None:
        """Aplica la hoja de estilos y el tema activo únicamente a `page` y limpia `_theme_dirty`."""
        if page is None:
            return
        apply_theme_to_widget_tree(
            page,
            defer_hidden_stack_pages=False,
            apply_stylesheet=True,
        )
        if page is self.profiles_view:
            try:
                self.profiles_view.refresh()
            except Exception:
                pass
        for avatar in page.findChildren(AvatarWireframeWidget):
            avatar.update()
        setattr(page, "_theme_dirty", False)

    def _on_stack_page_changed(self, index: int) -> None:
        """Aplica diferidamente el tema al entrar en una vista marcada con `_theme_dirty`."""
        page = self.stack.widget(index)
        if page is not None and getattr(page, "_theme_dirty", False):
            self._apply_theme_to_page(page)

    def apply_theme_mode(self, theme_mode: str, *, persist: bool = True) -> str:
        """Aplica el tema `'system' | 'dark' | 'light'` inmediatamente a la vista visible (< 200 ms)
        y marca el resto de vistas en segundo plano con `_theme_dirty = True`."""
        mode = str(theme_mode or "system").strip().lower()
        if mode not in ("system", "dark", "light"):
            mode = "system"
        self._theme_mode = mode
        if persist:
            self._save_theme_mode_setting(mode)

        resolved = apply_app_theme(
            QApplication.instance(),
            mode,
            target_window=self,
        )
        apply_window_background_palette(self)
        apply_window_background_palette(self._central)
        apply_window_background_palette(self.stack)
        self.settings_view.set_theme_mode(mode)

        current_page = self.stack.currentWidget()
        for i in range(self.stack.count()):
            page = self.stack.widget(i)
            if page is not None and page is not current_page:
                setattr(page, "_theme_dirty", True)

        already_applied = getattr(self, "_theme_applied_seq", -1) == get_theme_apply_seq()
        if not already_applied:
            self.sidebar.apply_theme()
            if current_page is not None:
                self._apply_theme_to_page(current_page)
        elif current_page is not None:
            if current_page is self.profiles_view:
                try:
                    self.profiles_view.refresh()
                except Exception:
                    pass
            for avatar in current_page.findChildren(AvatarWireframeWidget):
                avatar.update()
            setattr(current_page, "_theme_dirty", False)

        return resolved

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.WindowStateChange:
            overlay = getattr(self, "overlay", None)
            if not self.isMinimized():
                self._minimized_for_game = False
                if (
                    overlay is not None
                    and getattr(self, "_active_game_window", None) is None
                    and not self._is_retroarch_running()
                ):
                    overlay.set_hidden_for_minimize(False)
            elif not getattr(self, "_minimized_for_game", False):
                if (
                    overlay is not None
                    and getattr(self, "_active_game_window", None) is None
                    and not self._is_retroarch_running()
                ):
                    overlay.set_hidden_for_minimize(True)
        super().changeEvent(event)

    def closeEvent(self, event) -> None:
        self._is_closed = True
        if self._color_scheme_connected:
            try:
                hints = QGuiApplication.styleHints()
                if hints is not None and hasattr(hints, "colorSchemeChanged"):
                    hints.colorSchemeChanged.disconnect(self._on_system_color_scheme_changed)
            except Exception:
                pass
            self._color_scheme_connected = False
        self._retroarch_poll_timer.stop()
        self._minigame_focus_timer.stop()
        self._diagnostics_tester_active = False
        self._activations_monitor_active = False
        self.vision.manager.set_foreground_guard(None)
        if self._retroarch_launcher is not None:
            self._retroarch_launcher.stop()
        if self._active_game_window is not None:
            self._active_game_window.close()
        self.calibration_view.deactivate()
        self.pretest_view.deactivate()
        self._restore_sidebar_after_session(force=True)
        self.vision.stop_camera(wait_timeout_s=1.5)
        self.overlay.force_close()
        if self._owns_db_manager:
            self.db_manager.close()
        super().closeEvent(event)
