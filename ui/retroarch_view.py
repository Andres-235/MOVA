"""Vista PySide6 de Consolas Retro y Juegos Externos vía RetroArch (design_reference.html).

Panel lateral derecho con un ÚNICO botón inteligente `▶ Jugar`:
- Si `Jugar sin gestos` está marcado: deshabilita el selector de configuración y abre directo con teclado.
- Si no está marcado: lanza directo la `Prueba Previa` con la configuración elegida en el combo
  (o inicia calibración nueva/temporal si se eligió en el combo), sin diálogos intermedios.
"""

from __future__ import annotations

from pathlib import Path
from typing import Mapping, Optional

from PySide6.QtCore import Qt, Signal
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
)
from ui.theme.layout import (
    COLORS,
    CONSOLE_DISPLAY_TITLES,
    CONSOLE_GRADIENTS,
    tag_stylesheet,
)
from ui.widgets.avatar_wireframe import AvatarWireframeWidget
from ui.widgets.console_bar import ConsoleQuickBar
from ui.widgets.controller_diagram import ControllerDiagramWidget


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
        self._avatar_preview_btn: str = ""
        self._avatar_pill_buttons: dict[str, QPushButton] = {}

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
        content = QWidget(scroll)
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 20, 28, 28)
        root.setSpacing(14)

        # 1. Barra compacta superior de cambio rápido de consola
        self.console_bar = ConsoleQuickBar(active_console=self._selected_console, parent=content)
        self.console_bar.console_selected.connect(self._on_console_pill_clicked)
        root.addWidget(self.console_bar)

        # Cabecera estilo design_reference.html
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

        self.lbl_core_badge = QLabel("Núcleo: --")
        self.lbl_core_badge.setStyleSheet(tag_stylesheet("mu"))
        top_hdr.addWidget(self.lbl_core_badge)

        self.lbl_ra_badge = QLabel("Verificando RetroArch...")
        self.lbl_ra_badge.setStyleSheet(tag_stylesheet("mu"))
        top_hdr.addWidget(self.lbl_ra_badge)
        root.addLayout(top_hdr)

        # Banner de Configuración General obligatoria (B3.5, B4.3)
        self.general_banner = QFrame(content)
        self.general_banner.setStyleSheet(
            "QFrame { background-color: rgba(10, 132, 255, 0.14); "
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
        root.addWidget(self.general_banner)

        # Banner de sesión activa de RetroArch y foco Win32
        self.session_banner = QFrame(content)
        self.session_banner.setStyleSheet(
            "QFrame { background-color: rgba(10, 132, 255, 0.16); "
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
        root.addWidget(self.session_banner)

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
        root.addLayout(tools)

        # 2. Panel dividido 2fr (juegos separados por estado) + 1fr (panel lateral derecho con ▶ Jugar)
        split = QHBoxLayout()
        split.setSpacing(18)

        roms_card = QFrame(content)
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
        self.rom_list.setMinimumHeight(290)
        self.rom_list.currentRowChanged.connect(self._on_rom_selected)
        rv.addWidget(self.rom_list, stretch=1)

        lbl_drop = QLabel(
            "Escaneo automático: external/RetroArch-Win64/downloads/ y roms/. "
            "Arrastra aquí cualquier ROM (.a26, .nes, .sfc, .md, .bin) para añadirla."
        )
        lbl_drop.setWordWrap(True)
        lbl_drop.setProperty("role", "muted")
        rv.addWidget(lbl_drop)
        split.addWidget(roms_card, stretch=2)

        # Columna derecha: panel lateral fiel a design_reference.html con único botón ▶ Jugar
        launch_card = QFrame(content)
        launch_card.setProperty("panel", True)
        launch_card.setMinimumWidth(310)
        launch_card.setMaximumWidth(370)
        lv = QVBoxLayout(launch_card)
        lv.setContentsMargins(20, 20, 20, 20)
        lv.setSpacing(10)

        self.side_cover = QFrame(launch_card)
        self.side_cover.setObjectName("retroSideCover")
        self.side_cover.setFixedHeight(130)
        sc_v = QVBoxLayout(self.side_cover)
        sc_v.setContentsMargins(14, 12, 14, 12)
        sc_v.addStretch()
        self.lbl_cover_title = QLabel("")
        self.lbl_cover_title.setWordWrap(True)
        self.lbl_cover_title.setStyleSheet(
            "color: #ffffff; font-size: 16px; font-weight: 800; background: transparent; border: none;"
        )
        sc_v.addWidget(self.lbl_cover_title)
        lv.addWidget(self.side_cover)

        self.lbl_selected_rom = QLabel("Selecciona un juego")
        self.lbl_selected_rom.setWordWrap(True)
        self.lbl_selected_rom.setProperty("role", "title")
        lv.addWidget(self.lbl_selected_rom)

        self.lbl_status_tag = QLabel("Sin selección")
        self.lbl_status_tag.setStyleSheet(tag_stylesheet("mu"))
        lv.addWidget(self.lbl_status_tag, alignment=Qt.AlignLeft)

        self.lbl_rom_meta = QLabel("")
        self.lbl_rom_meta.setWordWrap(True)
        self.lbl_rom_meta.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px;")
        lv.addWidget(self.lbl_rom_meta)

        # Controles de gestos (se deshabilitan al marcar «Jugar sin gestos»)
        self.gesture_panel = QWidget(launch_card)
        gp_v = QVBoxLayout(self.gesture_panel)
        gp_v.setContentsMargins(0, 4, 0, 0)
        gp_v.setSpacing(6)

        lbl_prof = QLabel("Configuración")
        lbl_prof.setStyleSheet(f"font-weight: 600; color: {COLORS['text_muted']}; font-size: 12.5px;")
        gp_v.addWidget(lbl_prof)

        self.combo_profile = QComboBox()
        self.combo_profile.setMinimumHeight(38)
        self.combo_profile.currentIndexChanged.connect(self._on_profile_combo_changed)
        gp_v.addWidget(self.combo_profile)
        lv.addWidget(self.gesture_panel)

        # Checkbox real «Jugar sin gestos (teclado)»
        self.chk_no_gestures = QCheckBox("Jugar sin gestos (teclado)")
        self.chk_no_gestures.setCursor(Qt.PointingHandCursor)
        self.chk_no_gestures.setStyleSheet(
            f"QCheckBox {{ color: {COLORS['text_primary']}; font-weight: 600; padding: 4px 0; }}"
        )
        self.chk_no_gestures.toggled.connect(self._on_chk_no_gestures_toggled)
        lv.addWidget(self.chk_no_gestures)

        # Confirmación ligera en línea de «Jugar sin gestos» (R15.3)
        self.lbl_no_gestures_inline = QLabel(
            "Se iniciará sin reconocimiento de gestos (teclado estándar)."
        )
        self.lbl_no_gestures_inline.setWordWrap(True)
        self.lbl_no_gestures_inline.setStyleSheet(
            f"color: {COLORS['success']}; font-weight: 600; font-size: 12.5px;"
        )
        self.lbl_no_gestures_inline.hide()
        lv.addWidget(self.lbl_no_gestures_inline)

        # ÚNICO BOTÓN INTELIGENTE ▶ Jugar
        self.btn_play = QPushButton("▶ Jugar")
        self.btn_play.setProperty("variant", "primary")
        self.btn_play.setMinimumHeight(44)
        self.btn_play.setCursor(Qt.PointingHandCursor)
        self.btn_play.clicked.connect(self._on_play_clicked)
        lv.addWidget(self.btn_play)

        self.btn_toggle_fav = QPushButton("♡ Añadir a favoritos")
        self.btn_toggle_fav.setProperty("variant", "ghost")
        self.btn_toggle_fav.setMinimumHeight(38)
        self.btn_toggle_fav.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_fav.clicked.connect(self._on_toggle_selected_favorite)
        lv.addWidget(self.btn_toggle_fav)

        # Tarjeta compacta «Guía visual del gesto» con AvatarWireframeWidget (Fase 4)
        self.avatar_guide_card = QFrame(launch_card)
        self.avatar_guide_card.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
        )
        ag_v = QVBoxLayout(self.avatar_guide_card)
        ag_v.setContentsMargins(12, 10, 12, 12)
        ag_v.setSpacing(8)

        lbl_ag = QLabel("Guía visual del gesto", self.avatar_guide_card)
        lbl_ag.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 13px; font-weight: 700; border: none;"
        )
        ag_v.addWidget(lbl_ag)

        self.avatar_preview = AvatarWireframeWidget(self.avatar_guide_card, compact=True)
        self.avatar_preview.setMinimumHeight(185)
        self.avatar_preview.setMaximumHeight(205)
        ag_v.addWidget(self.avatar_preview)

        self._avatar_pills_host = QWidget(self.avatar_guide_card)
        self._avatar_pills_grid = QGridLayout(self._avatar_pills_host)
        self._avatar_pills_grid.setContentsMargins(0, 0, 0, 0)
        self._avatar_pills_grid.setSpacing(5)
        ag_v.addWidget(self._avatar_pills_host)
        lv.addWidget(self.avatar_guide_card)

        lv.addStretch()
        split.addWidget(launch_card, stretch=1, alignment=Qt.AlignTop)
        root.addLayout(split)

        # 3. Panel compacto de RetroArch + Diagrama del control + Configuraciones
        ra_card = QFrame(content)
        ra_card.setProperty("panel", True)
        ra_v = QHBoxLayout(ra_card)
        ra_v.setContentsMargins(14, 10, 14, 10)
        ra_v.setSpacing(8)

        self.lbl_ra_path = QLabel("Ruta: --")
        self.lbl_ra_path.setProperty("role", "muted")
        ra_v.addWidget(self.lbl_ra_path, stretch=1)

        self.lbl_cfg_badge = QLabel("retroarch.cfg: --")
        self.lbl_cfg_badge.setStyleSheet(tag_stylesheet("mu"))
        ra_v.addWidget(self.lbl_cfg_badge)

        self.btn_pick_exe = QPushButton("Seleccionar retroarch.exe…")
        self.btn_pick_exe.setProperty("variant", "ghost")
        self.btn_pick_exe.clicked.connect(self._on_pick_retroarch_exe)
        ra_v.addWidget(self.btn_pick_exe)

        self.btn_sync_cfg = QPushButton("Sincronizar controles")
        self.btn_sync_cfg.setProperty("variant", "ghost")
        self.btn_sync_cfg.clicked.connect(self._on_sync_config_clicked)
        ra_v.addWidget(self.btn_sync_cfg)

        self.btn_rescan = QPushButton("Re-escanear ROMs")
        self.btn_rescan.setProperty("variant", "ghost")
        self.btn_rescan.clicked.connect(self.refresh_all)
        ra_v.addWidget(self.btn_rescan)
        root.addWidget(ra_card)

        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)
        self.controller_diagram = ControllerDiagramWidget(
            console_id=self._selected_console, parent=content
        )
        mid_row.addWidget(self.controller_diagram, stretch=3)

        cfg_list_card = QFrame(content)
        cfg_list_card.setProperty("panel", True)
        cl_v = QVBoxLayout(cfg_list_card)
        cl_v.setContentsMargins(14, 12, 14, 12)
        cl_v.setSpacing(6)
        self.lbl_configs_title = QLabel("Configuraciones de NES")
        self.lbl_configs_title.setStyleSheet(
            f"font-size: 13.5px; font-weight: 700; color: {COLORS['text_primary']};"
        )
        cl_v.addWidget(self.lbl_configs_title)
        self.config_list = QListWidget()
        self.config_list.setMaximumHeight(140)
        cl_v.addWidget(self.config_list)
        mid_row.addWidget(cfg_list_card, stretch=2)
        root.addLayout(mid_row)

        scroll.setWidget(content)
        outer.addWidget(scroll)

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    def set_console_general_status(self, status_map: Mapping[str, bool]) -> None:
        self.console_bar.set_general_status(status_map)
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
        self.config_list.clear()

        configs = self._library.list_console_configs(self._selected_console)
        target_total = len(get_controller_profile(self._selected_console).buttons)

        for fpath, prof in configs:
            gen_tag = " [GENERAL]" if prof.is_general else ""
            games = self._library.get_games_for_config(self._selected_console, prof.name)
            g_note = f" ({len(games)} juego{'s' if len(games) != 1 else ''})" if games else ""
            tag = f"{prof.name}{gen_tag} [{len(prof.buttons)}/{target_total}]"
            tip = self._library.format_config_tooltip(self._selected_console, prof)
            self._compatible_profiles.append((fpath, prof, tag))
            self.combo_profile.addItem(tag, (fpath, prof))
            self.combo_profile.setItemData(
                self.combo_profile.count() - 1, tip, Qt.ToolTipRole
            )

            it = QListWidgetItem(f"{prof.name}{gen_tag}{g_note}")
            it.setData(Qt.UserRole, (fpath, prof))
            it.setToolTip(tip)
            self.config_list.addItem(it)

        if not self._compatible_profiles:
            empty_it = QListWidgetItem("(Sin configuraciones — crea la Configuración General)")
            empty_it.setData(Qt.UserRole, None)
            self.config_list.addItem(empty_it)

        self.combo_profile.addItem("+ Nueva configuración…", "__new__")
        self.combo_profile.addItem("⚡ Configuración temporal", "__temp__")
        self.combo_profile.blockSignals(False)
        self._refresh_general_banner()
        self._update_launch_buttons()
        self._refresh_avatar_guide()

    def _on_profile_combo_changed(self, _index: int = -1) -> None:
        self._update_launch_buttons()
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

        spec = CONSOLE_EMULATOR_SPECS[cid]
        title = CONSOLE_DISPLAY_TITLES.get(cid, spec.display_name)
        self.lbl_console_title.setText(title)
        self.lbl_configs_title.setText(f"Configuraciones de {title}")
        g0, g1 = CONSOLE_GRADIENTS.get(cid, ("#1f2430", "#0d0f14"))
        self.side_cover.setStyleSheet(
            f"QFrame#retroSideCover {{ "
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {g0}, stop:1 {g1}); "
            "border-radius: 12px; border: none; }"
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
        self.config_list.setEnabled(not self._no_gestures_mode)
        self._refresh_general_banner()
        self._update_launch_buttons()

    def set_session_state(
        self, running: bool, has_focus: bool = False, title: str = ""
    ) -> None:
        self._session_running = running
        if not running:
            self.session_banner.hide()
        else:
            if has_focus:
                self.session_banner.setStyleSheet(
                    "QFrame { background-color: rgba(48, 209, 88, 0.14); "
                    f"border: 1.5px solid {COLORS['success']}; border-radius: 12px; }}"
                )
                self.lbl_session_state.setText(
                    f"RetroArch activo y en foco: {title} — Envío de gestos habilitado."
                )
            else:
                self.session_banner.setStyleSheet(
                    "QFrame { background-color: rgba(255, 159, 10, 0.14); "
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
        local_count = 0

        # 1) ROMs locales detectadas (jugables)
        if flt in ("todos", "local", "no", "fav"):
            for entry in local_roms:
                if query and query not in entry.title.lower() and query not in entry.path.name.lower():
                    continue
                gid = f"rom:{entry.title.lower()}"
                is_fav = self._library.is_favorite(self._selected_console, gid)
                if flt == "fav" and not is_fav:
                    continue
                star = "♥ " if is_fav else ""
                item = QListWidgetItem(
                    f"{star}{entry.title} ({entry.extension}) — [{entry.verification_status}] · ROM local"
                )
                item.setData(Qt.UserRole, entry)
                self.rom_list.addItem(item)
                local_count += 1

        # 2) Catálogo de referencia en solo lectura separado por estado (Probados -> Sin probar -> Incompatibles)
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
                star = "♥ " if is_fav else ""
                item = QListWidgetItem(
                    f"{star}{cat_entry.title} — [{cat_entry.status.value}] · Solo lectura"
                )
                item.setData(Qt.UserRole, cat_entry)
                item.setToolTip(
                    f"{cat_entry.title}\nLicencia: {cat_entry.license_info}\n"
                    f"Entradas: {cat_entry.inputs_required}\n"
                    f"Fuente: {cat_entry.download_url or 'Repositorio oficial autorizado'}"
                )
                self.rom_list.addItem(item)

        self.lbl_roms_title.setText(
            f"Juegos — {title} ({local_count} ROM{'s' if local_count != 1 else ''} local{'es' if local_count != 1 else ''} · {len(ref_catalog)} catálogo)"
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
        spec = CONSOLE_EMULATOR_SPECS[self._selected_console]
        core_st = self._status.cores.get(self._selected_console)
        core_name = (
            core_st.core_path.name
            if (core_st and core_st.installed and core_st.core_path)
            else f"{spec.core_filename} (no instalado)"
        )

        if data is None:
            self.lbl_cover_title.setText(CONSOLE_DISPLAY_TITLES.get(self._selected_console, spec.display_name))
            self.lbl_selected_rom.setText("Elige un juego")
            self.lbl_status_tag.setText("Sin selección")
            self.lbl_status_tag.setStyleSheet(tag_stylesheet("mu"))
            self.lbl_rom_meta.setText(f"Núcleo: {core_name}")
            self.btn_toggle_fav.setEnabled(False)
        elif isinstance(data, RomEntry):
            kb = max(1, data.size_bytes // 1024)
            gid = f"rom:{data.title.lower()}"
            fav = self._library.is_favorite(self._selected_console, gid)
            self.btn_toggle_fav.setEnabled(True)
            self.btn_toggle_fav.setText("♥ Quitar de favoritos" if fav else "♡ Añadir a favoritos")
            self.lbl_cover_title.setText(data.title)
            self.lbl_selected_rom.setText(data.title)
            self.lbl_status_tag.setText(f"ROM local · {data.verification_status}")
            self.lbl_status_tag.setStyleSheet(tag_stylesheet("no"))
            self.lbl_rom_meta.setText(
                f"Núcleo: {core_name}  ·  {kb} KB\nArchivo: {data.path.name}"
            )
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
        else:
            fav = self._library.is_favorite(self._selected_console, data.id)
            self.btn_toggle_fav.setEnabled(True)
            self.btn_toggle_fav.setText("♥ Quitar de favoritos" if fav else "♡ Añadir a favoritos")
            self.lbl_cover_title.setText(data.title)
            self.lbl_selected_rom.setText(data.title)
            kind = (
                "ok"
                if data.status == VerificationStatus.PROBADO_Y_APROBADO
                else ("in" if data.status == VerificationStatus.INCOMPATIBLE else "no")
            )
            self.lbl_status_tag.setText(data.status.value)
            self.lbl_status_tag.setStyleSheet(tag_stylesheet(kind))
            extra = (
                "Requiere entradas fuera de este control. No es jugable."
                if data.status == VerificationStatus.INCOMPATIBLE
                else f"Solo lectura (sin ROM local).\nLicencia: {data.license_info}\nEntradas: {data.inputs_required}"
            )
            self.lbl_rom_meta.setText(extra)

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
        can_run_base = (
            self._status.found
            and core_path is not None
            and entry is not None
            and not self._session_running
        )
        self.btn_play.setEnabled(can_run_base)
        self.btn_play.setText("▶ Jugar")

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
