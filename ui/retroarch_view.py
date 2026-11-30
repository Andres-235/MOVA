"""Vista PySide6 de Consolas Retro y Juegos Externos vía RetroArch (design_reference.html).

Panel lateral derecho con un ÚNICO botón inteligente `▶ Jugar`:
- Si `Jugar sin gestos` está marcado: deshabilita el selector de configuración y abre directo con teclado.
- Si no está marcado: lanza directo la `Prueba Previa` con la configuración elegida en el combo
  (o inicia calibración nueva/temporal si se eligió en el combo), sin diálogos intermedios.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Mapping, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from catalog.catalogo import CatalogGameEntry, VerificationStatus, get_console_catalog
from catalog.consolas import get_controller_profile
from emulator.retroarch import (
    CONSOLE_EMULATOR_SPECS,
    EXTENSION_TO_CONSOLE,
    RETRO_CONSOLE_IDS,
    RetroArchManager,
    RetroArchStatus,
    RomEntry,
)
from recognition.library import ConfigurationLibrary
from recognition.storage import (
    DEFAULT_CALIBRATIONS_DIR,
    CalibrationProfile,
    load_sensitivity_from_file,
)
from ui.library_view import _rom_status_badge, hex_to_rgba
from ui.theme.layout import (
    COLORS,
    CONSOLE_DISPLAY_TITLES,
    CONSOLE_GRADIENTS,
    LAYOUT,
    SVG_ICONS,
    console_accent_color,
    format_rom_title,
    render_console_silhouette_pixmap,
    render_svg_icon,
    style_scroll_area,
    tag_stylesheet,
)
from ui.widgets.avatar_wireframe import AvatarWireframeWidget
from ui.widgets.console_bar import ConsoleQuickBar
from ui.widgets.controller_diagram import ControllerDiagramWidget

_RULE_CODE_RE = re.compile(
    r"\(\s*[A-Z]{1,2}\d+(?:\.\d+)?(?:\s*[,;/–-]\s*[A-Z]{0,2}\d+(?:\.\d+)?)*\s*\)"
)
_META_BRACKET_RE = re.compile(
    r"\[(?:PAUSA|PAUSE|HOLD|MANTENER|OPCIONAL|OBLIGATORIO|REQUERIDO|"
    r"CONFIRMAR|CONFIRMACI[ÓO]N|MENU|MEN[ÚU]|MODO|NOTA|INFO|AUTO|PROTOTIPO)[^\]]*\]",
    re.IGNORECASE,
)
_KEY_BRACKET_RE = re.compile(r"\[[^\]]+\]")
_TECLA_BACKTICK_RE = re.compile(r"tecla\s+`([^`]+)`", re.IGNORECASE)
_ENTRIES_FRACTION_RE = re.compile(r"\b(\d+)\s*/\s*\d+(\s+entradas)\b", re.IGNORECASE)


class _RetroGameRowWidget(QFrame):
    """Fila limpia de juego para la lista de consola RetroArch (sin corchetes ni extensiones crudas)."""

    def __init__(
        self,
        *,
        console_id: str,
        title: str,
        subtitle: str,
        status_label: str,
        status_kind: str,
        is_favorite: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._console_id = console_id
        self._status_kind = status_kind
        self._is_favorite = bool(is_favorite)
        self.setStyleSheet("QFrame { background: transparent; border: none; }")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 6, 8, 6)
        lay.setSpacing(10)

        self._bar = QFrame(self)
        self._bar.setFixedSize(4, 38)
        lay.addWidget(self._bar, alignment=Qt.AlignVCenter)

        txt = QVBoxLayout()
        txt.setContentsMargins(0, 0, 0, 0)
        txt.setSpacing(2)

        self._lbl_title = QLabel(title, self)
        self._lbl_title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        txt.addWidget(self._lbl_title)

        self._lbl_sub = QLabel(subtitle, self)
        self._lbl_sub.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        txt.addWidget(self._lbl_sub)
        lay.addLayout(txt, stretch=1)

        self._lbl_fav = QLabel("♥" if self._is_favorite else "", self)
        self._lbl_fav.setFixedWidth(20)
        self._lbl_fav.setAlignment(Qt.AlignCenter)
        lay.addWidget(self._lbl_fav, alignment=Qt.AlignVCenter)

        self._lbl_status = QLabel(status_label, self)
        self._lbl_status.setFixedHeight(25)
        self._lbl_status.setAlignment(Qt.AlignCenter)
        self._lbl_status.setFocusPolicy(Qt.NoFocus)
        lay.addWidget(self._lbl_status, alignment=Qt.AlignVCenter)

        self.apply_theme()

    def apply_theme(self) -> None:
        accent_hex = console_accent_color(self._console_id)
        self._bar.setStyleSheet(
            f"background-color: {accent_hex}; border-radius: 2px; border: none;"
        )
        self._lbl_title.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 14px; font-weight: 700; "
            "background: transparent; border: none;"
        )
        self._lbl_sub.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 500; "
            "background: transparent; border: none;"
        )
        self._lbl_fav.setStyleSheet(
            f"color: {COLORS['danger']}; font-size: 15px; font-weight: 700; "
            "background: transparent; border: none;"
        )
        self._lbl_status.setStyleSheet(tag_stylesheet(self._status_kind))


class RetroArchView(QWidget):
    """Pantalla unificada de las 4 Consolas Retro con panel lateral y único botón `▶ Jugar`."""

    # (console_id, rom_path, config_choice_or_none, without_gestures)
    launch_rom_requested = Signal(str, object, object, bool)
    console_switch_requested = Signal(str)
    back_to_consoles_requested = Signal()
    create_general_requested = Signal(str)
    calibrate_console_requested = Signal(str)
    stop_retroarch_requested = Signal()
    status_updated = Signal(object, object)    # (RetroArchStatus, dict[str, list[RomEntry]])
    sensitivity_changed = Signal(float)
    no_gestures_toggled = Signal(bool)
    favorite_toggled = Signal(str, str)        # (console_id, game_id)

    def __init__(
        self,
        manager: Optional[RetroArchManager] = None,
        calibrations_dir: Path = DEFAULT_CALIBRATIONS_DIR,
        library: Optional[ConfigurationLibrary] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.manager = manager or RetroArchManager()
        self.calibrations_dir = calibrations_dir
        self._library: ConfigurationLibrary = library or ConfigurationLibrary(calibrations_dir)
        self.setAcceptDrops(True)

        self._selected_console: str = "nes"
        self._status: RetroArchStatus = self.manager.get_status()
        self._roms_by_console: dict[str, list[RomEntry]] = {
            cid: [] for cid in RETRO_CONSOLE_IDS
        }
        self._compatible_profiles: list[tuple[Path, CalibrationProfile, str]] = []
        self._no_gestures_mode: bool = False
        self._session_running: bool = False
        self._session_has_focus: bool = False
        self._avatar_preview_btn: str = ""
        self._avatar_pill_buttons: dict[str, QPushButton] = {}
        self._avatar_guide_expanded: bool = False
        self._ra_settings_expanded: bool = False
        self._console_general_status: dict[str, bool] = {}
        self._selected_is_favorite: bool = False
        self._row_widgets: list[_RetroGameRowWidget] = []

        self._build_ui()
        self.refresh_all()

    def set_library(self, library: ConfigurationLibrary) -> None:
        """Actualiza la biblioteca aislada al cambiar de cuenta/perfil local (R4.21)."""
        self._library = library
        self.calibrations_dir = library.calibrations_dir
        self.refresh_profiles()
        self._populate_rom_list()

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
        cv.setSpacing(14)

        # 1. Barra compacta superior de cambio rápido de consola
        self.console_bar = ConsoleQuickBar(active_console=self._selected_console, parent=container)
        self.console_bar.console_selected.connect(self._on_console_pill_clicked)
        self._style_console_bar()
        cv.addWidget(self.console_bar)

        # Cabecera estilo unificado (limpia: los chips técnicos viven en «Ajustes de RetroArch»)
        top_hdr = QHBoxLayout()
        top_hdr.setSpacing(10)
        self.btn_back = QPushButton("‹ Volver")
        self.btn_back.setCursor(Qt.PointingHandCursor)
        self.btn_back.clicked.connect(self.back_to_consoles_requested.emit)
        top_hdr.addWidget(self.btn_back)

        self.lbl_console_title = QLabel("NES")
        self.lbl_console_title.setProperty("role", "hero")
        top_hdr.addWidget(self.lbl_console_title)
        top_hdr.addStretch()
        cv.addLayout(top_hdr)

        # Banner de Configuración General obligatoria
        self.general_banner = QFrame(container)
        self.general_banner.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['accent_soft']}; "
            f"border: 1px solid {COLORS['accent']}; border-radius: 12px; }}"
        )
        gb_l = QHBoxLayout(self.general_banner)
        gb_l.setContentsMargins(14, 10, 14, 10)
        self.lbl_general_banner = QLabel("")
        self.lbl_general_banner.setWordWrap(True)
        self.lbl_general_banner.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-weight: 600; font-size: 12.5px; border: none;"
        )
        gb_l.addWidget(self.lbl_general_banner, stretch=1)
        self.btn_create_general = QPushButton("Crear Configuración General")
        self.btn_create_general.setProperty("variant", "primary")
        self.btn_create_general.clicked.connect(
            lambda: self.create_general_requested.emit(self._selected_console)
        )
        gb_l.addWidget(self.btn_create_general)
        self.general_banner.hide()
        cv.addWidget(self.general_banner)

        # Banner de sesión activa de RetroArch y foco Win32
        self.session_banner = QFrame(container)
        self.session_banner.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['accent_soft']}; "
            f"border: 1.5px solid {COLORS['accent']}; border-radius: 12px; }}"
        )
        sb_l = QHBoxLayout(self.session_banner)
        sb_l.setContentsMargins(14, 10, 14, 10)
        self.lbl_session_state = QLabel("RetroArch en ejecución...")
        self.lbl_session_state.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-weight: 700; font-size: 13px; border: none;"
        )
        sb_l.addWidget(self.lbl_session_state, stretch=1)
        self.btn_stop_ra = QPushButton("Detener RetroArch")
        self.btn_stop_ra.setProperty("variant", "dangerSolid")
        self.btn_stop_ra.clicked.connect(self.stop_retroarch_requested.emit)
        sb_l.addWidget(self.btn_stop_ra)
        self.session_banner.hide()
        cv.addWidget(self.session_banner)

        # Barra de herramientas: buscar + filtro por estado + Nueva config + ROM local
        tools = QHBoxLayout()
        tools.setSpacing(8)
        self.search_rom = QLineEdit()
        self.search_rom.setPlaceholderText("Buscar juegos…")
        self.search_rom.setMaximumWidth(280)
        self.search_rom.textChanged.connect(self._populate_rom_list)
        tools.addWidget(self.search_rom)

        self.combo_status_filter = QComboBox()
        self.combo_status_filter.addItem("Todos", "todos")
        self.combo_status_filter.addItem("ROMs locales", "local")
        self.combo_status_filter.addItem("Sin probar", "no")
        self.combo_status_filter.addItem("Incompatibles", "in")
        self.combo_status_filter.addItem("Favoritos", "fav")
        self.combo_status_filter.setFixedWidth(145)
        self.combo_status_filter.currentIndexChanged.connect(lambda _: self._populate_rom_list())
        tools.addWidget(self.combo_status_filter)

        self.btn_calibrate_console = QPushButton("+ Nueva configuración")
        self.btn_calibrate_console.setProperty("variant", "ghost")
        self.btn_calibrate_console.setCursor(Qt.PointingHandCursor)
        self.btn_calibrate_console.clicked.connect(
            lambda: self.calibrate_console_requested.emit(self._selected_console)
        )
        tools.addWidget(self.btn_calibrate_console)

        self.btn_add_rom = QPushButton("+ ROM local…")
        self.btn_add_rom.setProperty("variant", "ghost")
        self.btn_add_rom.setCursor(Qt.PointingHandCursor)
        self.btn_add_rom.clicked.connect(self._on_pick_local_rom)
        tools.addWidget(self.btn_add_rom)
        tools.addStretch()
        cv.addLayout(tools)

        # 2. Panel dividido 2fr (juegos + diagrama del mando) + 1fr (panel lateral derecho con ▶ Jugar)
        split = QHBoxLayout()
        split.setSpacing(18)

        left_col = QVBoxLayout()
        left_col.setSpacing(14)

        roms_card = QFrame(container)
        roms_card.setProperty("panel", True)
        rv = QVBoxLayout(roms_card)
        rv.setContentsMargins(16, 14, 16, 14)
        rv.setSpacing(8)

        roms_hdr = QHBoxLayout()
        self.lbl_roms_title = QLabel("Juegos — NES")
        self.lbl_roms_title.setProperty("role", "section")
        roms_hdr.addWidget(self.lbl_roms_title)
        roms_hdr.addStretch()
        rv.addLayout(roms_hdr)

        self.rom_list = QListWidget()
        self.rom_list.setMinimumHeight(230)
        self.rom_list.currentRowChanged.connect(self._on_rom_selected)
        rv.addWidget(self.rom_list, stretch=1)

        lbl_drop = QLabel(
            "Escaneo automático: external/RetroArch-Win64/downloads/ y roms/. "
            "Arrastra aquí cualquier ROM (.a26, .nes, .sfc, .md, .bin) para añadirla."
        )
        lbl_drop.setWordWrap(True)
        lbl_drop.setProperty("role", "muted")
        rv.addWidget(lbl_drop)
        left_col.addWidget(roms_card)

        self.controller_diagram = ControllerDiagramWidget(
            console_id=self._selected_console, parent=container
        )
        self._sanitize_controller_diagram_labels(refresh_raw=True)
        self._style_controller_diagram()
        left_col.addWidget(self.controller_diagram)
        left_col.addStretch(1)
        split.addLayout(left_col, stretch=2)

        # Columna derecha: panel lateral limpio con silueta SVG + único botón ▶ Jugar + guía plegable
        launch_card = QFrame(container)
        launch_card.setProperty("panel", True)
        launch_card.setMinimumWidth(310)
        launch_card.setMaximumWidth(370)
        lv = QVBoxLayout(launch_card)
        lv.setContentsMargins(20, 18, 20, 18)
        lv.setSpacing(10)

        self.side_cover = QFrame(launch_card)
        self.side_cover.setObjectName("retroSideCover")
        self.side_cover.setFixedHeight(104)
        sc_v = QVBoxLayout(self.side_cover)
        sc_v.setContentsMargins(14, 10, 14, 10)
        sc_v.setAlignment(Qt.AlignCenter)
        self._lbl_side_cover_icon = QLabel(self.side_cover)
        self._lbl_side_cover_icon.setAlignment(Qt.AlignCenter)
        self._lbl_side_cover_icon.setPixmap(
            render_console_silhouette_pixmap(
                self._selected_console, width=68, height=42, color="#FFFFFF"
            )
        )
        self._lbl_side_cover_icon.setStyleSheet("background: transparent; border: none;")
        sc_v.addWidget(self._lbl_side_cover_icon)
        lv.addWidget(self.side_cover)

        title_fav_row = QHBoxLayout()
        title_fav_row.setContentsMargins(0, 0, 0, 0)
        title_fav_row.setSpacing(8)
        self.lbl_selected_rom = QLabel("Selecciona un juego")
        self.lbl_selected_rom.setWordWrap(True)
        self.lbl_selected_rom.setProperty("role", "title")
        title_fav_row.addWidget(self.lbl_selected_rom, stretch=1, alignment=Qt.AlignVCenter)

        self.btn_toggle_fav = QPushButton("♡")
        self.btn_toggle_fav.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_fav.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_toggle_fav.setMinimumSize(44, 44)
        self.btn_toggle_fav.setFixedSize(44, 44)
        self.btn_toggle_fav.setToolTip("Añadir a favoritos")
        self.btn_toggle_fav.clicked.connect(self._on_toggle_selected_favorite)
        self._apply_fav_button_style()
        title_fav_row.addWidget(self.btn_toggle_fav, alignment=Qt.AlignTop | Qt.AlignRight)
        lv.addLayout(title_fav_row)

        self.lbl_status_tag = QLabel("Sin selección")
        self.lbl_status_tag.setFixedHeight(26)
        self.lbl_status_tag.setAlignment(Qt.AlignCenter)
        self.lbl_status_tag.setFocusPolicy(Qt.NoFocus)
        self.lbl_status_tag.setStyleSheet(tag_stylesheet("mu"))
        lv.addWidget(self.lbl_status_tag, alignment=Qt.AlignLeft)

        self.lbl_rom_meta = QLabel("")
        self.lbl_rom_meta.setWordWrap(True)
        self.lbl_rom_meta.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        lv.addWidget(self.lbl_rom_meta)

        # Controles de gestos (se deshabilitan al marcar «Jugar sin gestos»)
        self.gesture_panel = QWidget(launch_card)
        gp_v = QVBoxLayout(self.gesture_panel)
        gp_v.setContentsMargins(0, 4, 0, 0)
        gp_v.setSpacing(6)

        lbl_prof = QLabel("Configuración")
        self._lbl_prof_label = lbl_prof
        lbl_prof.setStyleSheet(f"font-weight: 600; color: {COLORS['text_secondary']}; font-size: 12.5px;")
        gp_v.addWidget(lbl_prof)

        self.combo_profile = QComboBox()
        self.combo_profile.setMinimumHeight(38)
        self.combo_profile.currentIndexChanged.connect(self._on_profile_combo_changed)
        gp_v.addWidget(self.combo_profile)

        # Sensibilidad sincronizada con la configuración seleccionada
        sens_row = QHBoxLayout()
        sens_row.setSpacing(8)
        lbl_s = QLabel("Sensibilidad")
        self._lbl_sens_label = lbl_s
        lbl_s.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        sens_row.addWidget(lbl_s)

        self.slider_sens = QSlider(Qt.Horizontal)
        self.slider_sens.setRange(20, 90)
        self.slider_sens.setValue(55)
        self.slider_sens.valueChanged.connect(self._on_sens_changed)
        sens_row.addWidget(self.slider_sens, stretch=1)

        self.lbl_sens_val = QLabel("55%")
        self.lbl_sens_val.setFixedWidth(36)
        self.lbl_sens_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_sens_val.setStyleSheet(
            f"color: {COLORS['accent']}; font-weight: 700; font-size: 12px;"
        )
        sens_row.addWidget(self.lbl_sens_val)
        gp_v.addLayout(sens_row)

        lv.addWidget(self.gesture_panel)

        # Checkbox real «Jugar sin gestos (teclado)»
        self.chk_no_gestures = QCheckBox("Jugar sin gestos (teclado)")
        self.chk_no_gestures.setCursor(Qt.PointingHandCursor)
        self.chk_no_gestures.setStyleSheet(
            f"QCheckBox {{ color: {COLORS['text_primary']}; font-weight: 600; padding: 4px 0; }}"
        )
        self.chk_no_gestures.toggled.connect(self._on_chk_no_gestures_toggled)
        lv.addWidget(self.chk_no_gestures)

        # Confirmación ligera en línea de «Jugar sin gestos»
        self.lbl_no_gestures_inline = QLabel(
            "Se iniciará sin reconocimiento de gestos (teclado estándar)."
        )
        self.lbl_no_gestures_inline.setWordWrap(True)
        self.lbl_no_gestures_inline.setStyleSheet(
            f"color: {COLORS['success_text']}; font-weight: 600; font-size: 12.5px;"
        )
        self.lbl_no_gestures_inline.hide()
        lv.addWidget(self.lbl_no_gestures_inline)

        # ÚNICO BOTÓN INTELIGENTE ▶ Jugar (siempre visible)
        self.btn_play = QPushButton("▶ Jugar")
        self.btn_play.setProperty("variant", "primary")
        self.btn_play.setMinimumHeight(44)
        self.btn_play.setCursor(Qt.PointingHandCursor)
        self.btn_play.setAttribute(Qt.WA_AlwaysShowToolTips, True)
        self.btn_play.clicked.connect(self._on_play_clicked)
        lv.addWidget(self.btn_play)

        # Sección plegable «Guía visual del gesto» con AvatarWireframeWidget
        self.avatar_guide_card = QFrame(launch_card)
        self.avatar_guide_card.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
        )
        ag_v = QVBoxLayout(self.avatar_guide_card)
        ag_v.setContentsMargins(10, 8, 10, 8)
        ag_v.setSpacing(6)

        self.btn_toggle_avatar_guide = QPushButton("  Guía visual del gesto", self.avatar_guide_card)
        self.btn_toggle_avatar_guide.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_avatar_guide.setCheckable(True)
        self.btn_toggle_avatar_guide.setChecked(False)
        self.btn_toggle_avatar_guide.setMinimumHeight(34)
        self.btn_toggle_avatar_guide.setIcon(
            render_svg_icon(SVG_ICONS["chevron_right"], COLORS["text_muted"], 16)
        )
        self.btn_toggle_avatar_guide.setIconSize(QSize(16, 16))
        self.btn_toggle_avatar_guide.setStyleSheet(
            "QPushButton { background-color: transparent; "
            f"color: {COLORS['text_primary']}; border: 2px solid transparent; "
            "border-radius: 8px; padding: 4px 6px; font-size: 13px; font-weight: 700; "
            "text-align: left; min-height: 30px; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_surface']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        self.btn_toggle_avatar_guide.clicked.connect(self._toggle_avatar_guide)
        ag_v.addWidget(self.btn_toggle_avatar_guide)

        self.avatar_guide_body = QWidget(self.avatar_guide_card)
        agb_v = QVBoxLayout(self.avatar_guide_body)
        agb_v.setContentsMargins(2, 4, 2, 2)
        agb_v.setSpacing(8)

        self.avatar_preview = AvatarWireframeWidget(self.avatar_guide_body, compact=True)
        self.avatar_preview.setMinimumHeight(185)
        self.avatar_preview.setMaximumHeight(205)
        agb_v.addWidget(self.avatar_preview)

        self._avatar_pills_host = QWidget(self.avatar_guide_body)
        self._avatar_pills_grid = QGridLayout(self._avatar_pills_host)
        self._avatar_pills_grid.setContentsMargins(0, 0, 0, 0)
        self._avatar_pills_grid.setSpacing(5)
        agb_v.addWidget(self._avatar_pills_host)
        self.avatar_guide_body.setVisible(False)
        self.avatar_preview.stop_animation()
        ag_v.addWidget(self.avatar_guide_body)
        lv.addWidget(self.avatar_guide_card)

        lv.addStretch()
        split.addWidget(launch_card, stretch=1, alignment=Qt.AlignTop)
        cv.addLayout(split)

        if hasattr(self.controller_diagram, "button_clicked"):
            self.controller_diagram.button_clicked.connect(self._preview_gesture_button)
        elif hasattr(self.controller_diagram, "button_selected"):
            self.controller_diagram.button_selected.connect(self._preview_gesture_button)

        # 3. Bloque colapsable «Ajustes de RetroArch» (cerrado por defecto para no saturar al jugador)
        self.ra_settings_card = QFrame(container)
        self.ra_settings_card.setProperty("panel", True)
        ra_outer = QVBoxLayout(self.ra_settings_card)
        ra_outer.setContentsMargins(14, 10, 14, 10)
        ra_outer.setSpacing(10)

        self.btn_toggle_ra_settings = QPushButton("  Ajustes de RetroArch", self.ra_settings_card)
        self.btn_toggle_ra_settings.setCheckable(True)
        self.btn_toggle_ra_settings.setChecked(False)
        self.btn_toggle_ra_settings.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_ra_settings.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_toggle_ra_settings.setMinimumHeight(44)
        self.btn_toggle_ra_settings.setIcon(
            render_svg_icon(SVG_ICONS["chevron_right"], COLORS["text_muted"], 16)
        )
        self.btn_toggle_ra_settings.setIconSize(QSize(16, 16))
        self.btn_toggle_ra_settings.clicked.connect(self._toggle_ra_settings)
        ra_outer.addWidget(self.btn_toggle_ra_settings)

        self.ra_settings_body = QWidget(self.ra_settings_card)
        ra_body_v = QVBoxLayout(self.ra_settings_body)
        ra_body_v.setContentsMargins(4, 2, 4, 4)
        ra_body_v.setSpacing(10)

        chips_row = QHBoxLayout()
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(8)

        self.lbl_ra_badge = QLabel("Verificando RetroArch...", self.ra_settings_body)
        self.lbl_ra_badge.setFixedHeight(26)
        self.lbl_ra_badge.setAlignment(Qt.AlignCenter)
        self.lbl_ra_badge.setFocusPolicy(Qt.NoFocus)
        self.lbl_ra_badge.setStyleSheet(tag_stylesheet("mu"))
        chips_row.addWidget(self.lbl_ra_badge)

        self.lbl_core_badge = QLabel("Núcleo: --", self.ra_settings_body)
        self.lbl_core_badge.setFixedHeight(26)
        self.lbl_core_badge.setAlignment(Qt.AlignCenter)
        self.lbl_core_badge.setFocusPolicy(Qt.NoFocus)
        self.lbl_core_badge.setStyleSheet(tag_stylesheet("mu"))
        chips_row.addWidget(self.lbl_core_badge)

        self.lbl_cfg_badge = QLabel("retroarch.cfg: --", self.ra_settings_body)
        self.lbl_cfg_badge.setFixedHeight(26)
        self.lbl_cfg_badge.setAlignment(Qt.AlignCenter)
        self.lbl_cfg_badge.setFocusPolicy(Qt.NoFocus)
        self.lbl_cfg_badge.setStyleSheet(tag_stylesheet("mu"))
        chips_row.addWidget(self.lbl_cfg_badge)
        chips_row.addStretch(1)
        ra_body_v.addLayout(chips_row)

        self.lbl_ra_path = QLabel("Ruta: --", self.ra_settings_body)
        self.lbl_ra_path.setProperty("role", "muted")
        self.lbl_ra_path.setWordWrap(True)
        ra_body_v.addWidget(self.lbl_ra_path)

        ra_actions = QHBoxLayout()
        ra_actions.setContentsMargins(0, 0, 0, 0)
        ra_actions.setSpacing(8)

        self.btn_pick_exe = QPushButton("Seleccionar retroarch.exe…", self.ra_settings_body)
        self.btn_pick_exe.setProperty("variant", "ghost")
        self.btn_pick_exe.setCursor(Qt.PointingHandCursor)
        self.btn_pick_exe.clicked.connect(self._on_pick_retroarch_exe)
        ra_actions.addWidget(self.btn_pick_exe)

        self.btn_sync_cfg = QPushButton("Sincronizar controles", self.ra_settings_body)
        self.btn_sync_cfg.setProperty("variant", "ghost")
        self.btn_sync_cfg.setCursor(Qt.PointingHandCursor)
        self.btn_sync_cfg.clicked.connect(self._on_sync_config_clicked)
        ra_actions.addWidget(self.btn_sync_cfg)

        self.btn_rescan = QPushButton("Re-escanear ROMs", self.ra_settings_body)
        self.btn_rescan.setProperty("variant", "ghost")
        self.btn_rescan.setCursor(Qt.PointingHandCursor)
        self.btn_rescan.clicked.connect(self.refresh_all)
        ra_actions.addWidget(self.btn_rescan)
        ra_actions.addStretch(1)
        ra_body_v.addLayout(ra_actions)

        self.ra_settings_body.setVisible(False)
        ra_outer.addWidget(self.ra_settings_body)
        self._style_ra_settings_toggle()
        cv.addWidget(self.ra_settings_card)

        center_row.addWidget(container, stretch=1000)
        center_row.addStretch(1)
        root.addLayout(center_row)
        root.addStretch(1)

        scroll.setWidget(content)
        style_scroll_area(scroll, content)
        outer.addWidget(scroll)

    @staticmethod
    def _infer_console_id_from_pill(btn: QPushButton) -> Optional[str]:
        cached = btn.property("_mova_console_id")
        if isinstance(cached, str) and cached in CONSOLE_DISPLAY_TITLES:
            return cached
        blob = f"{btn.objectName()} {btn.text()} {btn.toolTip()}".lower()
        if "atari" in blob:
            cid = "atari2600"
        elif "super nintendo" in blob or "snes" in blob:
            cid = "snes"
        elif "genesis" in blob or "sega" in blob or "mega drive" in blob:
            cid = "genesis"
        elif "prototipo" in blob or "cuadrado" in blob or "minijuego" in blob:
            cid = "prototipo"
        elif "nes" in blob:
            cid = "nes"
        else:
            return None
        btn.setProperty("_mova_console_id", cid)
        return cid

    def _style_console_bar(self) -> None:
        obj_name = self.console_bar.objectName() or "movaConsoleQuickBar"
        self.console_bar.setObjectName(obj_name)
        self.console_bar.setStyleSheet(
            f"QFrame#{obj_name}, QWidget#{obj_name} {{ "
            f"background-color: {COLORS['bg_surface']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 14px; }}"
        )
        for frame in self.console_bar.findChildren(QFrame):
            if isinstance(frame, QLabel):
                continue
            frame.setStyleSheet("background: transparent; border: none;")
        for lbl in self.console_bar.findChildren(QLabel):
            lbl.setStyleSheet(
                f"color: {COLORS['text_secondary']}; background: transparent; border: none;"
            )
        accent_bg_soft = hex_to_rgba(COLORS["accent"], 0.15)
        accent_bg_hover = hex_to_rgba(COLORS["accent"], 0.22)
        accent_border_soft = hex_to_rgba(COLORS["accent"], 0.45)
        active_css = (
            f"QPushButton {{ background-color: {accent_bg_soft}; "
            f"color: {COLORS['accent']}; border: 1px solid {accent_border_soft}; "
            "border-radius: 10px; padding: 6px 14px; font-size: 13px; font-weight: 700; min-height: 22px; } "
            f"QPushButton:hover {{ background-color: {accent_bg_hover}; "
            f"border-color: {COLORS['accent']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        idle_css = (
            f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
            f"color: {COLORS['text_primary']}; border: 1px solid {COLORS['border']}; "
            "border-radius: 10px; padding: 6px 14px; font-size: 13px; font-weight: 600; min-height: 22px; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_card_hover']}; "
            f"border-color: {COLORS['border_strong']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        for btn in self.console_bar.findChildren(QPushButton):
            cid = self._infer_console_id_from_pill(btn)
            is_active = (cid == self._selected_console) if cid is not None else btn.isChecked()
            if cid is not None and cid in CONSOLE_DISPLAY_TITLES:
                dot = "●" if is_active else "○"
                btn.setText(f"{dot}  {CONSOLE_DISPLAY_TITLES[cid]}")
                if cid in self._console_general_status:
                    cfg_txt = "Configurada" if self._console_general_status[cid] else "Sin configurar"
                    btn.setToolTip(f"{CONSOLE_DISPLAY_TITLES[cid]} · {cfg_txt}")
            btn.setStyleSheet(active_css if is_active else idle_css)

    def _style_controller_diagram(self) -> None:
        obj_name = self.controller_diagram.objectName() or "controllerDiagramHost"
        self.controller_diagram.setObjectName(obj_name)
        self.controller_diagram.setStyleSheet(
            f"QFrame#{obj_name}, QWidget#{obj_name} {{ "
            f"background-color: {COLORS['bg_surface']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 14px; }}"
        )
        box_frame_css = (
            f"QFrame[ctrlBox='true'] {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 10px; }}"
        )
        box_btn_css = (
            f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
            f"color: {COLORS['text_primary']}; border: 1px solid {COLORS['border']}; "
            "border-radius: 10px; padding: 6px 10px; font-weight: 600; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_card_hover']}; "
            f"border-color: {COLORS['accent']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        for w in self.controller_diagram.findChildren(QWidget):
            if type(w) is QWidget and w.styleSheet():
                low = w.styleSheet().lower()
                if "#" in low or "rgb" in low:
                    w.setStyleSheet("background: transparent; border: none;")
        for frame in self.controller_diagram.findChildren(QFrame):
            if isinstance(frame, QLabel):
                continue
            if frame.frameShape() in (QFrame.HLine, QFrame.VLine) or frame.maximumHeight() <= 3:
                frame.setStyleSheet(f"background-color: {COLORS['border']}; border: none;")
                continue
            frame.setProperty("ctrlBox", True)
            frame.setStyleSheet(box_frame_css)
        for btn in self.controller_diagram.findChildren(QPushButton):
            btn.setStyleSheet(box_btn_css)
        for lbl in self.controller_diagram.findChildren(QLabel):
            txt_low = lbl.text().strip().lower()
            diag_role = lbl.property("_mova_diag_role")
            if "distribución del control" in txt_low or diag_role == "title":
                diag_role = "title"
            elif diag_role is None:
                prop_role = str(lbl.property("role") or "").lower()
                css_low = lbl.styleSheet().lower()
                if prop_role in ("section", "title", "hero"):
                    diag_role = "title"
                elif prop_role in ("muted", "subtitle"):
                    diag_role = "muted"
                elif any(k in css_low for k in ("font-weight: 700", "font-weight: 800", "font-weight: bold")):
                    diag_role = "bold"
                elif lbl.parentWidget() is self.controller_diagram:
                    diag_role = "muted"
                else:
                    diag_role = "body"
            lbl.setProperty("_mova_diag_role", diag_role)
            if diag_role == "title":
                lbl.setStyleSheet(
                    f"color: {COLORS['text_primary']}; font-size: 15px; font-weight: 700; "
                    "background: transparent; border: none;"
                )
            elif diag_role == "bold":
                lbl.setStyleSheet(
                    f"color: {COLORS['text_primary']}; font-size: 13px; font-weight: 700; "
                    "background: transparent; border: none;"
                )
            elif diag_role == "muted":
                lbl.setStyleSheet(
                    f"color: {COLORS['text_secondary']}; font-size: 12px; font-weight: 500; "
                    "background: transparent; border: none;"
                )
            else:
                lbl.setStyleSheet(
                    f"color: {COLORS['text_primary']}; font-size: 12.5px; font-weight: 600; "
                    "background: transparent; border: none;"
                )

    def apply_theme(self) -> None:
        style_scroll_area(self._scroll, self._content)
        self._style_console_bar()
        self._style_controller_diagram()
        self.general_banner.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['accent_soft']}; "
            f"border: 1px solid {COLORS['accent']}; border-radius: 12px; }}"
        )
        self.lbl_general_banner.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-weight: 600; font-size: 12.5px; border: none;"
        )
        self.lbl_session_state.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-weight: 700; font-size: 13px; border: none;"
        )
        if not self._session_running:
            self.session_banner.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['accent_soft']}; "
                f"border: 1.5px solid {COLORS['accent']}; border-radius: 12px; }}"
            )
        elif self._session_has_focus:
            self.session_banner.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['success_bg']}; "
                f"border: 1.5px solid {COLORS['success']}; border-radius: 12px; }}"
            )
        else:
            self.session_banner.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['warning_bg']}; "
                f"border: 1.5px solid {COLORS['warning']}; border-radius: 12px; }}"
            )
        self.lbl_rom_meta.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        self._lbl_prof_label.setStyleSheet(
            f"font-weight: 600; color: {COLORS['text_secondary']}; font-size: 12.5px;"
        )
        self._lbl_sens_label.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        self.lbl_sens_val.setStyleSheet(
            f"color: {COLORS['accent']}; font-weight: 700; font-size: 12px;"
        )
        self.chk_no_gestures.setStyleSheet(
            f"QCheckBox {{ color: {COLORS['text_primary']}; font-weight: 600; padding: 4px 0; }}"
        )
        self.lbl_no_gestures_inline.setStyleSheet(
            f"color: {COLORS['success_text']}; font-weight: 600; font-size: 12.5px;"
        )
        self.avatar_guide_card.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
        )
        self.btn_toggle_avatar_guide.setStyleSheet(
            "QPushButton { background-color: transparent; "
            f"color: {COLORS['text_primary']}; border: 2px solid transparent; "
            "border-radius: 8px; padding: 4px 6px; font-size: 13px; font-weight: 700; "
            "text-align: left; min-height: 30px; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_surface']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        self.btn_toggle_avatar_guide.setIcon(
            render_svg_icon(
                SVG_ICONS["chevron_down"] if self._avatar_guide_expanded else SVG_ICONS["chevron_right"],
                COLORS["text_primary"] if self._avatar_guide_expanded else COLORS["text_muted"],
                16,
            )
        )
        pill_css = (
            f"QPushButton {{ background-color: {COLORS['bg_surface']}; "
            f"color: {COLORS['text_secondary']}; border: 1px solid {COLORS['border']}; "
            "border-radius: 7px; padding: 4px 5px; font-size: 11px; font-weight: 600; min-height: 24px; } "
            f"QPushButton:checked {{ background-color: {COLORS['accent_soft']}; "
            f"color: {COLORS['accent']}; border-color: {COLORS['accent']}; }} "
            f"QPushButton:hover {{ border-color: {COLORS['accent']}; }}"
        )
        for pb in self._avatar_pill_buttons.values():
            pb.setStyleSheet(pill_css)
        self._apply_fav_button_style()
        self._style_ra_settings_toggle()
        for rw in self._row_widgets:
            rw.apply_theme()
        self._render_status()
        core_st = self._status.cores.get(self._selected_console)
        if core_st is not None and core_st.installed and core_st.core_path is not None:
            self.lbl_core_badge.setStyleSheet(tag_stylesheet("ok"))
        else:
            self.lbl_core_badge.setStyleSheet(tag_stylesheet("in"))
        self._on_rom_selected(self.rom_list.currentRow())
        self.avatar_preview.update()

    def _apply_fav_button_style(self) -> None:
        icon_color = COLORS["danger"] if self._selected_is_favorite else COLORS["text_muted"]
        hover_color = COLORS["danger"] if self._selected_is_favorite else COLORS["text_primary"]
        hover_border = COLORS["danger"] if self._selected_is_favorite else COLORS["border_strong"]
        self.btn_toggle_fav.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
            f"color: {icon_color}; border: 1px solid {COLORS['border']}; "
            "border-radius: 10px; font-size: 18px; font-weight: 700; padding: 0px; "
            "min-width: 44px; min-height: 44px; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_card_hover']}; "
            f"color: {hover_color}; border-color: {hover_border}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }} "
            f"QPushButton:disabled {{ background-color: {COLORS['disabled_bg']}; "
            f"color: {COLORS['disabled_text']}; border-color: {COLORS['disabled_border']}; }}"
        )

    def _style_ra_settings_toggle(self) -> None:
        self.btn_toggle_ra_settings.setStyleSheet(
            "QPushButton { background-color: transparent; "
            f"color: {COLORS['text_primary']}; border: 2px solid transparent; "
            "border-radius: 8px; padding: 6px 8px; font-size: 13.5px; font-weight: 700; "
            "text-align: left; min-height: 44px; outline: none; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_elevated']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        self.btn_toggle_ra_settings.setIcon(
            render_svg_icon(
                SVG_ICONS["chevron_down"] if self._ra_settings_expanded else SVG_ICONS["chevron_right"],
                COLORS["text_primary"] if self._ra_settings_expanded else COLORS["text_muted"],
                16,
            )
        )

    def _toggle_ra_settings(self, checked: Optional[bool] = None) -> None:
        now_open = (not self._ra_settings_expanded) if checked is None else bool(checked)
        self._ra_settings_expanded = now_open
        self.btn_toggle_ra_settings.setChecked(now_open)
        self.ra_settings_body.setVisible(now_open)
        self._style_ra_settings_toggle()

    def _toggle_avatar_guide(self, checked: Optional[bool] = None) -> None:
        now_open = (not self._avatar_guide_expanded) if checked is None else bool(checked)
        self._avatar_guide_expanded = now_open
        self.btn_toggle_avatar_guide.setChecked(now_open)
        self.avatar_guide_body.setVisible(now_open)
        self.btn_toggle_avatar_guide.setIcon(
            render_svg_icon(
                SVG_ICONS["chevron_down"] if now_open else SVG_ICONS["chevron_right"],
                COLORS["text_primary"] if now_open else COLORS["text_muted"],
                16,
            )
        )
        if now_open:
            self.avatar_preview.resume_animation()
        else:
            self.avatar_preview.stop_animation()

    @classmethod
    def _format_diagram_line(cls, line: str, *, show_keys: bool) -> str:
        out = _RULE_CODE_RE.sub("", line)
        out = _META_BRACKET_RE.sub("", out)
        out = _ENTRIES_FRACTION_RE.sub(r"\1\2", out)
        if show_keys:
            out = _TECLA_BACKTICK_RE.sub(r"[\1]", out)
        else:
            out = _TECLA_BACKTICK_RE.sub("Sin gesto asignado", out)
            out = _KEY_BRACKET_RE.sub("", out)
        out = re.sub(r"\(\s*\)", "", out)
        out = re.sub(r"[ \t]{2,}", " ", out)
        return out.strip()

    def _sanitize_controller_diagram_labels(self, *, refresh_raw: bool = False) -> None:
        """Limpia `(A3.1)`/`[PAUSA]` del diagrama y muestra teclas solo en modo sin gestos."""
        for lbl in self.controller_diagram.findChildren(QLabel):
            raw = lbl.property("_raw_diagram_text")
            if refresh_raw or raw is None:
                raw = lbl.text()
                lbl.setProperty("_raw_diagram_text", raw)
            raw_str = str(raw or "")
            cleaned_lines = [
                self._format_diagram_line(ln, show_keys=self._no_gestures_mode)
                for ln in raw_str.splitlines()
            ]
            lbl.setText("\n".join(cleaned_lines))

    def set_sensitivity_value(self, threshold: float) -> None:
        val = max(20, min(90, int(round(float(threshold) * 100))))
        self.slider_sens.blockSignals(True)
        self.slider_sens.setValue(val)
        self.lbl_sens_val.setText(f"{val}%")
        self.slider_sens.blockSignals(False)

    def _on_sens_changed(self, val: int) -> None:
        self.lbl_sens_val.setText(f"{val}%")
        thr = round(val / 100.0, 2)
        choice = self.combo_profile.currentData()
        if (
            isinstance(choice, tuple)
            and len(choice) == 2
            and isinstance(choice[1], CalibrationProfile)
        ):
            choice[1].sensitivity = thr
        self.sensitivity_changed.emit(thr)

    def selected_profile_pair(self) -> Optional[tuple[Path, CalibrationProfile]]:
        choice = self.combo_profile.currentData()
        if (
            isinstance(choice, tuple)
            and len(choice) == 2
            and isinstance(choice[1], CalibrationProfile)
        ):
            return Path(choice[0]), choice[1]
        return None

    def _sync_slider_from_selected_profile(self) -> None:
        pair = self.selected_profile_pair()
        if pair is not None:
            fpath, prof = pair
            sens = load_sensitivity_from_file(fpath, default=prof.sensitivity)
            prof.sensitivity = sens
            self.set_sensitivity_value(sens)
        elif self._compatible_profiles:
            fpath, prof, _tag = self._compatible_profiles[0]
            sens = load_sensitivity_from_file(fpath, default=prof.sensitivity)
            prof.sensitivity = sens
            self.set_sensitivity_value(sens)

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    def set_console_general_status(self, status_map: Mapping[str, bool]) -> None:
        self._console_general_status = {str(k): bool(v) for k, v in status_map.items()}
        self.console_bar.set_general_status(status_map)
        self._style_console_bar()
        self._refresh_general_banner()

    def _refresh_general_banner(self) -> None:
        spec = CONSOLE_EMULATOR_SPECS[self._selected_console]
        has_gen = self._library.has_general_config(self._selected_console)
        self.lbl_general_banner.setText(
            f"Primera configuración pendiente: crea la «Configuración General» de "
            f"{spec.display_name} antes de habilitar partidas con gestos."
        )
        self.general_banner.setVisible((not has_gen) and (not self._no_gestures_mode))

    def refresh_all(self) -> None:
        self._status = self.manager.get_status()
        self._roms_by_console = self.manager.scan_all_roms()
        self._render_status()
        self.select_console(self._selected_console)
        self.status_updated.emit(self._status, self._roms_by_console)

    def refresh_profiles(self) -> None:
        """Recarga el combo de configuraciones (General primero + Nueva + Temporal)."""
        self._compatible_profiles.clear()
        self.combo_profile.blockSignals(True)
        self.combo_profile.clear()

        configs = self._library.list_console_configs(self._selected_console)
        target_total = len(get_controller_profile(self._selected_console).buttons)

        for fpath, prof in configs:
            gen_tag = " · General" if prof.is_general else ""
            n_entries = len(prof.buttons)
            tag = f"{prof.name}{gen_tag} ({n_entries} entrada{'s' if n_entries != 1 else ''})"
            tip = self._library.format_config_tooltip(self._selected_console, prof)
            self._compatible_profiles.append((fpath, prof, tag))
            self.combo_profile.addItem(tag, (fpath, prof))
            self.combo_profile.setItemData(
                self.combo_profile.count() - 1, tip, Qt.ToolTipRole
            )

        self.combo_profile.addItem("+ Nueva configuración…", "__new__")
        self.combo_profile.addItem("⚡ Configuración temporal", "__temp__")
        self.combo_profile.blockSignals(False)
        self._refresh_general_banner()
        self._update_launch_buttons()
        self._sync_slider_from_selected_profile()
        self._refresh_avatar_guide()

    def _on_profile_combo_changed(self, _index: int = -1) -> None:
        self._update_launch_buttons()
        self._sync_slider_from_selected_profile()
        self._refresh_avatar_guide()

    def _current_preview_profile(self) -> Optional[CalibrationProfile]:
        choice = self.combo_profile.currentData()
        if (
            isinstance(choice, tuple)
            and len(choice) == 2
            and isinstance(choice[1], CalibrationProfile)
        ):
            return choice[1]
        if self._compatible_profiles:
            return self._compatible_profiles[0][1]
        gen = self._library.get_general_config(self._selected_console)
        return gen[1] if gen is not None else None

    def _rebuild_avatar_pills(self) -> None:
        while self._avatar_pills_grid.count():
            item = self._avatar_pills_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._avatar_pill_buttons.clear()

        ctrl = get_controller_profile(self._selected_console)
        cols = 4 if len(ctrl.buttons) >= 8 else 3
        for idx, btn_spec in enumerate(ctrl.buttons):
            pb = QPushButton(btn_spec.name, self._avatar_pills_host)
            pb.setCheckable(True)
            pb.setCursor(Qt.PointingHandCursor)
            pb.setStyleSheet(
                f"QPushButton {{ background-color: {COLORS['bg_surface']}; "
                f"color: {COLORS['text_secondary']}; border: 1px solid {COLORS['border']}; "
                "border-radius: 7px; padding: 4px 5px; font-size: 11px; font-weight: 600; min-height: 24px; } "
                f"QPushButton:checked {{ background-color: {COLORS['accent_soft']}; "
                f"color: {COLORS['accent']}; border-color: {COLORS['accent']}; }} "
                f"QPushButton:hover {{ border-color: {COLORS['accent']}; }}"
            )
            pb.clicked.connect(lambda _chk=False, bn=btn_spec.name: self._preview_gesture_button(bn))
            self._avatar_pill_buttons[btn_spec.name] = pb
            self._avatar_pills_grid.addWidget(pb, idx // cols, idx % cols)

    def _refresh_avatar_guide(self) -> None:
        prof = self._current_preview_profile()
        ctrl = get_controller_profile(self._selected_console)
        if not self._avatar_pill_buttons or set(self._avatar_pill_buttons.keys()) != {
            b.name for b in ctrl.buttons
        }:
            self._rebuild_avatar_pills()

        if prof is not None and prof.buttons:
            labels_map = {
                b: str(entry.get("label", ""))
                for b, entry in prof.buttons.items()
                if isinstance(entry, dict)
            }
            self.controller_diagram.set_console(self._selected_console, gesture_labels=labels_map)
            self._sanitize_controller_diagram_labels(refresh_raw=True)
            self._style_controller_diagram()
            target = self._avatar_preview_btn
            if not target or target not in prof.buttons:
                target = next(
                    (b.name for b in ctrl.buttons if b.name in prof.buttons),
                    ctrl.buttons[0].name,
                )
            self._preview_gesture_button(target)
        else:
            self._avatar_preview_btn = ""
            for pb in self._avatar_pill_buttons.values():
                pb.setChecked(False)
            self.avatar_preview.set_neutral("Sin perfil calibrado")

    def _preview_gesture_button(self, button_name: str) -> None:
        self._avatar_preview_btn = button_name
        for name, pb in self._avatar_pill_buttons.items():
            pb.setChecked(name == button_name)
        prof = self._current_preview_profile()
        if prof is not None and button_name in prof.buttons:
            entry = prof.buttons[button_name]
            lbl = str(entry.get("label", button_name)) if isinstance(entry, dict) else button_name
            self.avatar_preview.set_profile_button_gesture(prof, button_name, fallback_label=lbl)
        else:
            self.avatar_preview.set_neutral(f"{button_name}: sin calibrar")

    def select_console(self, console_id: str) -> None:
        cid = console_id.strip().lower()
        if cid not in CONSOLE_EMULATOR_SPECS:
            return
        self._selected_console = cid
        self.console_bar.set_active_console(cid)
        self._style_console_bar()

        spec = CONSOLE_EMULATOR_SPECS[cid]
        title = CONSOLE_DISPLAY_TITLES.get(cid, spec.display_name)
        self.lbl_console_title.setText(title)
        g0, g1 = CONSOLE_GRADIENTS.get(cid, (COLORS["bg_elevated"], COLORS["bg_app"]))
        self.side_cover.setStyleSheet(
            f"QFrame#retroSideCover {{ "
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {g0}, stop:1 {g1}); "
            "border-radius: 12px; border: none; }"
        )
        self._lbl_side_cover_icon.setPixmap(
            render_console_silhouette_pixmap(cid, width=68, height=42, color="#FFFFFF")
        )

        gen = self._library.get_general_config(cid)
        labels_map = (
            {
                b: str(entry.get("label", ""))
                for b, entry in gen[1].buttons.items()
                if isinstance(entry, dict)
            }
            if gen is not None
            else None
        )
        self.controller_diagram.set_console(cid, gesture_labels=labels_map)
        self._sanitize_controller_diagram_labels(refresh_raw=True)
        self._style_controller_diagram()

        core_st = self._status.cores.get(cid)
        if core_st is not None and core_st.installed and core_st.core_path is not None:
            self.lbl_core_badge.setText(f"Núcleo ✓ {core_st.core_path.name}")
            self.lbl_core_badge.setStyleSheet(tag_stylesheet("ok"))
        else:
            self.lbl_core_badge.setText(f"Falta núcleo: {spec.core_filename}")
            self.lbl_core_badge.setStyleSheet(tag_stylesheet("in"))

        self._populate_rom_list()
        self._rebuild_avatar_pills()
        self.refresh_profiles()

    def select_game_by_id(self, game_id: str) -> None:
        target = game_id.strip().lower()
        for row in range(self.rom_list.count()):
            item = self.rom_list.item(row)
            data = item.data(Qt.UserRole)
            if isinstance(data, RomEntry) and f"rom:{data.title.lower()}" == target:
                self.rom_list.setCurrentRow(row)
                return
            if isinstance(data, CatalogGameEntry) and data.id.lower() == target:
                self.rom_list.setCurrentRow(row)
                return

    def set_no_gestures_mode(self, enabled: bool) -> None:
        self._no_gestures_mode = bool(enabled)
        self.chk_no_gestures.blockSignals(True)
        self.chk_no_gestures.setChecked(self._no_gestures_mode)
        self.chk_no_gestures.blockSignals(False)

        self.lbl_no_gestures_inline.setVisible(self._no_gestures_mode)
        self.gesture_panel.setEnabled(not self._no_gestures_mode)
        self.combo_profile.setEnabled(not self._no_gestures_mode)
        self._sanitize_controller_diagram_labels(refresh_raw=False)
        self._refresh_general_banner()
        self._update_launch_buttons()

    def set_session_state(
        self, running: bool, has_focus: bool = False, title: str = ""
    ) -> None:
        self._session_running = running
        self._session_has_focus = bool(has_focus)
        if not running:
            self.session_banner.hide()
        else:
            if has_focus:
                self.session_banner.setStyleSheet(
                    f"QFrame {{ background-color: {COLORS['success_bg']}; "
                    f"border: 1.5px solid {COLORS['success']}; border-radius: 12px; }}"
                )
                self.lbl_session_state.setText(
                    f"RetroArch activo y en foco: {title} — Envío de gestos habilitado."
                )
            else:
                self.session_banner.setStyleSheet(
                    f"QFrame {{ background-color: {COLORS['warning_bg']}; "
                    f"border: 1.5px solid {COLORS['warning']}; border-radius: 12px; }}"
                )
                self.lbl_session_state.setText(
                    f"RetroArch sin foco ({title}) — Teclas liberadas y gestos en pausa hasta volver al emulador."
                )
            self.session_banner.show()
        self._update_launch_buttons()

    @property
    def selected_console(self) -> str:
        return self._selected_console

    @property
    def current_status(self) -> RetroArchStatus:
        return self._status

    @property
    def roms_by_console(self) -> dict[str, list[RomEntry]]:
        return self._roms_by_console

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _on_console_pill_clicked(self, console_id: str) -> None:
        self.console_switch_requested.emit(console_id)

    def _on_chk_no_gestures_toggled(self, checked: bool) -> None:
        self.no_gestures_toggled.emit(bool(checked))

    def _render_status(self) -> None:
        st = self._status
        if st.found and st.exe_path is not None:
            self.lbl_ra_badge.setText(
                f"RetroArch listo ({st.installed_core_count}/4 núcleos)"
            )
            self.lbl_ra_badge.setStyleSheet(
                tag_stylesheet("ok" if st.all_cores_installed else "no")
            )
            self.lbl_ra_path.setText(f"Ejecutable: {st.exe_path}")
            self.btn_sync_cfg.setEnabled(True)
        else:
            self.lbl_ra_badge.setText("RetroArch no detectado")
            self.lbl_ra_badge.setStyleSheet(tag_stylesheet("in"))
            self.lbl_ra_path.setText(
                "No se encontró retroarch.exe. Usa «Seleccionar retroarch.exe…»."
            )
            self.btn_sync_cfg.setEnabled(False)

        if st.config_exists:
            self.lbl_cfg_badge.setText("retroarch.cfg ✓")
            self.lbl_cfg_badge.setStyleSheet(tag_stylesheet("ok"))
        else:
            self.lbl_cfg_badge.setText("retroarch.cfg pendiente")
            self.lbl_cfg_badge.setStyleSheet(tag_stylesheet("no"))

    def _populate_rom_list(self, _query: str = "") -> None:
        query = self.search_rom.text().strip().lower()
        flt = str(self.combo_status_filter.currentData() or "todos")
        local_roms = self._roms_by_console.get(self._selected_console, [])
        ref_catalog = get_console_catalog(self._selected_console)
        title = CONSOLE_DISPLAY_TITLES.get(self._selected_console, self._selected_console)

        self.rom_list.clear()
        self._row_widgets.clear()
        local_count = 0

        # 1) ROMs locales detectadas (jugables) con filas limpias y píldora de estado
        if flt in ("todos", "local", "no", "fav"):
            for entry in local_roms:
                disp_title = format_rom_title(entry.title)
                if (
                    query
                    and query not in entry.title.lower()
                    and query not in disp_title.lower()
                    and query not in entry.path.name.lower()
                ):
                    continue
                gid = f"rom:{entry.title.lower()}"
                is_fav = self._library.is_favorite(self._selected_console, gid)
                if flt == "fav" and not is_fav:
                    continue
                slabel, skind = _rom_status_badge(entry.verification_status)
                if flt == "no" and skind != "no":
                    continue
                kb = max(1, entry.size_bytes // 1024)
                item = QListWidgetItem()
                item.setData(Qt.UserRole, entry)
                item.setSizeHint(QSize(0, 62))
                row_w = _RetroGameRowWidget(
                    console_id=self._selected_console,
                    title=disp_title,
                    subtitle=f"Listo para jugar · {kb} KB",
                    status_label=slabel,
                    status_kind=skind,
                    is_favorite=is_fav,
                    parent=self.rom_list,
                )
                self.rom_list.addItem(item)
                self.rom_list.setItemWidget(item, row_w)
                self._row_widgets.append(row_w)
                local_count += 1

        # 2) Catálogo de referencia sin archivo local (filas limpias con píldora de estado)
        if flt != "local":
            for cat_entry in ref_catalog:
                if query and query not in cat_entry.title.lower() and query not in cat_entry.notes.lower():
                    continue
                is_fav = self._library.is_favorite(self._selected_console, cat_entry.id)
                if flt == "fav" and not is_fav:
                    continue
                if flt == "no" and cat_entry.status != VerificationStatus.NO_VERIFICADO:
                    continue
                if flt == "in" and cat_entry.status != VerificationStatus.INCOMPATIBLE:
                    continue
                if cat_entry.status == VerificationStatus.PROBADO_Y_APROBADO:
                    slabel, skind = "Probado y aprobado", "ok"
                    sub_txt = "Sin archivo local"
                elif cat_entry.status == VerificationStatus.INCOMPATIBLE:
                    slabel, skind = "Incompatible", "in"
                    sub_txt = "No compatible con este control"
                else:
                    slabel, skind = "Sin probar", "no"
                    sub_txt = "Sin archivo local"
                item = QListWidgetItem()
                item.setData(Qt.UserRole, cat_entry)
                item.setSizeHint(QSize(0, 62))
                item.setToolTip(
                    f"{cat_entry.title}\nLicencia: {cat_entry.license_info}\n"
                    f"Entradas: {cat_entry.inputs_required}\n"
                    f"Fuente: {cat_entry.download_url or 'Repositorio oficial autorizado'}"
                )
                row_w = _RetroGameRowWidget(
                    console_id=self._selected_console,
                    title=cat_entry.title,
                    subtitle=sub_txt,
                    status_label=slabel,
                    status_kind=skind,
                    is_favorite=is_fav,
                    parent=self.rom_list,
                )
                self.rom_list.addItem(item)
                self.rom_list.setItemWidget(item, row_w)
                self._row_widgets.append(row_w)

        self.lbl_roms_title.setText(
            f"Juegos — {title} ({local_count} listo{'s' if local_count != 1 else ''} · {len(ref_catalog)} catálogo)"
        )

        if self.rom_list.count() > 0:
            self.rom_list.setCurrentRow(0)
        else:
            self._on_rom_selected(-1)

    def _selected_item_data(self) -> Optional[RomEntry | CatalogGameEntry]:
        item = self.rom_list.currentItem()
        if item is None:
            return None
        data = item.data(Qt.UserRole)
        if isinstance(data, (RomEntry, CatalogGameEntry)):
            return data
        return None

    def _selected_rom_entry(self) -> Optional[RomEntry]:
        data = self._selected_item_data()
        return data if isinstance(data, RomEntry) else None

    def _on_rom_selected(self, _row: int) -> None:
        data = self._selected_item_data()

        if data is None:
            self._selected_is_favorite = False
            self.lbl_selected_rom.setText("Elige un juego")
            self.lbl_status_tag.setText("Sin selección")
            self.lbl_status_tag.setStyleSheet(tag_stylesheet("mu"))
            self.lbl_rom_meta.setText("Selecciona un título de la lista para ver sus detalles.")
            self.btn_toggle_fav.setEnabled(False)
            self.btn_toggle_fav.setText("♡")
            self.btn_toggle_fav.setToolTip("Añadir a favoritos")
        elif isinstance(data, RomEntry):
            kb = max(1, data.size_bytes // 1024)
            gid = f"rom:{data.title.lower()}"
            disp_title = format_rom_title(data.title)
            fav = self._library.is_favorite(self._selected_console, gid)
            self._selected_is_favorite = fav
            self.btn_toggle_fav.setEnabled(True)
            self.btn_toggle_fav.setText("♥" if fav else "♡")
            self.btn_toggle_fav.setToolTip("Quitar de favoritos" if fav else "Añadir a favoritos")
            self.lbl_selected_rom.setText(disp_title)
            slabel, skind = _rom_status_badge(data.verification_status)
            self.lbl_status_tag.setText(slabel)
            self.lbl_status_tag.setStyleSheet(tag_stylesheet(skind))
            self.lbl_rom_meta.setText(f"Archivo listo en tu equipo · {kb} KB")
            # Preseleccionar última configuración usada por esta ROM
            last_name = (
                self._library.get_last_config_for_game(self._selected_console, gid) or ""
            ).lower()
            if last_name:
                for idx, (_fp, prof, _tag) in enumerate(self._compatible_profiles):
                    if prof.name.strip().lower() == last_name:
                        self.combo_profile.blockSignals(True)
                        self.combo_profile.setCurrentIndex(idx)
                        self.combo_profile.blockSignals(False)
                        break
            self._sync_slider_from_selected_profile()
        else:
            fav = self._library.is_favorite(self._selected_console, data.id)
            self._selected_is_favorite = fav
            self.btn_toggle_fav.setEnabled(True)
            self.btn_toggle_fav.setText("♥" if fav else "♡")
            self.btn_toggle_fav.setToolTip("Quitar de favoritos" if fav else "Añadir a favoritos")
            self.lbl_selected_rom.setText(data.title)
            kind = (
                "ok"
                if data.status == VerificationStatus.PROBADO_Y_APROBADO
                else ("in" if data.status == VerificationStatus.INCOMPATIBLE else "no")
            )
            status_text = (
                "Probado y aprobado"
                if kind == "ok"
                else ("Incompatible" if kind == "in" else "Sin probar")
            )
            self.lbl_status_tag.setText(status_text)
            self.lbl_status_tag.setStyleSheet(tag_stylesheet(kind))
            extra = (
                "Requiere entradas fuera de este control. No es jugable."
                if data.status == VerificationStatus.INCOMPATIBLE
                else f"Falta el archivo del juego en tu equipo.\nLicencia: {data.license_info}\nEntradas: {data.inputs_required}"
            )
            self.lbl_rom_meta.setText(extra)

        self._apply_fav_button_style()
        self._update_launch_buttons()

    def _on_toggle_selected_favorite(self) -> None:
        data = self._selected_item_data()
        if data is None:
            return
        gid = f"rom:{data.title.lower()}" if isinstance(data, RomEntry) else data.id
        self.favorite_toggled.emit(self._selected_console, gid)
        cur_row = self.rom_list.currentRow()
        self._populate_rom_list()
        if 0 <= cur_row < self.rom_list.count():
            self.rom_list.setCurrentRow(cur_row)

    def _update_launch_buttons(self) -> None:
        entry = self._selected_rom_entry()
        core_path = self._status.get_core_path(self._selected_console)
        if entry is None:
            self.btn_play.setEnabled(False)
            self.btn_play.setText("Sin archivo")
            self.btn_play.setToolTip("Falta el archivo del juego")
            return
        can_run_base = (
            self._status.found
            and core_path is not None
            and not self._session_running
        )
        self.btn_play.setEnabled(can_run_base)
        self.btn_play.setText("▶ Jugar")
        if can_run_base:
            self.btn_play.setToolTip("")
        elif not self._status.found:
            self.btn_play.setToolTip("RetroArch no detectado (abre Ajustes de RetroArch)")
        elif core_path is None:
            self.btn_play.setToolTip("Núcleo de la consola no instalado")
        else:
            self.btn_play.setToolTip("Ya hay una partida en ejecución")

    # ------------------------------------------------------------------
    # Acciones de usuario y Drag & Drop
    # ------------------------------------------------------------------

    def _on_play_clicked(self) -> None:
        self._emit_launch(without_gestures=self._no_gestures_mode)

    def _emit_launch(self, without_gestures: bool) -> None:
        entry = self._selected_rom_entry()
        if entry is None:
            return
        choice = None if without_gestures else self.combo_profile.currentData()
        self.launch_rom_requested.emit(
            self._selected_console,
            entry.path,
            choice,
            bool(without_gestures),
        )

    def _on_pick_retroarch_exe(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Seleccionar ejecutable de RetroArch",
            str(self.manager.base_dir),
            "Ejecutable RetroArch (retroarch.exe);;Todos los ejecutables (*.exe)",
        )
        if not file_path:
            return
        self.manager.set_manual_exe_path(file_path)
        self.refresh_all()

    def _on_sync_config_clicked(self) -> None:
        try:
            report = self.manager.sync_controls(console_id=self._selected_console)
            bak_note = (
                f"Respaldo creado en: {report.backup_path}"
                if report.backup_created
                else f"Respaldo existente conservado en: {report.backup_path}"
            )
            disabled_str = (
                ", ".join(report.disabled_conflicting_hotkeys)
                if report.disabled_conflicting_hotkeys
                else "ninguno en conflicto"
            )
            QMessageBox.information(
                self,
                "Controles sincronizados en retroarch.cfg",
                f"Se mapearon {len(report.player1_bindings)} teclas de Jugador 1 para "
                f"{CONSOLE_EMULATOR_SPECS[self._selected_console].display_name}.\n"
                f"Hotkey habilitador: {report.hotkey_updates.get('input_enable_hotkey')}\n"
                f"Hotkeys desactivados por conflicto: {disabled_str}\n\n{bak_note}",
            )
            self.refresh_all()
        except Exception as exc:
            QMessageBox.warning(self, "Error al sincronizar retroarch.cfg", str(exc))

    def _on_pick_local_rom(self) -> None:
        exts = " ".join(f"*{ext}" for ext in sorted(EXTENSION_TO_CONSOLE.keys()))
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Seleccionar ROM local",
            str(self.manager.base_dir),
            f"ROMs compatibles ({exts});;Todos los archivos (*.*)",
        )
        if not file_path:
            return
        self._import_and_select_rom(Path(file_path))

    def _import_and_select_rom(self, path: Path) -> None:
        try:
            entry = self.manager.register_local_rom(path)
        except Exception as exc:
            QMessageBox.warning(self, "ROM no compatible", str(exc))
            return
        self._roms_by_console = self.manager.scan_all_roms()
        self._render_status()
        self.select_console(entry.console_id)
        for i in range(self.rom_list.count()):
            item = self.rom_list.item(i)
            data = item.data(Qt.UserRole)
            if isinstance(data, RomEntry) and data.path == entry.path:
                self.rom_list.setCurrentRow(i)
                break

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    p = Path(url.toLocalFile())
                    if p.suffix.lower() in EXTENSION_TO_CONSOLE:
                        event.acceptProposedAction()
                        return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if not event.mimeData().hasUrls():
            return
        for url in event.mimeData().urls():
            if url.isLocalFile():
                p = Path(url.toLocalFile())
                if p.suffix.lower() in EXTENSION_TO_CONSOLE:
                    self._import_and_select_rom(p)
                    event.acceptProposedAction()
                    return
