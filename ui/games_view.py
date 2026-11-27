"""Vista de Juegos de Control Cuadrado / Minijuegos (design_reference.html + backend real).

Panel lateral derecho con un ÚNICO botón inteligente `▶ Jugar`:
- Si `Jugar sin gestos` está marcado: deshabilita el selector de configuración y abre directo con teclado.
- Si no está marcado: lanza directo la `Prueba Previa` con la configuración elegida en el combo
  (o abre calibración nueva/temporal si así se eligió en el combo), sin diálogos intermedios.
"""

from __future__ import annotations

from pathlib import Path
from typing import Mapping, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from catalog.consolas import get_controller_profile
from emulator.retroarch import RetroArchStatus, RomEntry
from games import MINIGAME_CATALOG, MiniGameDescriptor, ScoreStore
from recognition.library import ConfigurationLibrary
from recognition.storage import CalibrationProfile
from ui.theme.layout import COLORS, cover_gradient, tag_stylesheet
from ui.widgets.avatar_wireframe import AvatarWireframeWidget
from ui.widgets.console_bar import ConsoleQuickBar
from ui.widgets.console_card import GameCoverCard
from ui.widgets.controller_diagram import ControllerDiagramWidget


class GamesView(QWidget):
    """Pantalla de Control Cuadrado (6 entradas) y sus 5 minijuegos con panel lateral `▶ Jugar`."""

    play_game_requested = Signal(str)                         # minigame id (compatibilidad directa)
    smart_play_requested = Signal(str, object, bool)          # (game_id, config_choice, without_gestures)
    open_console_requested = Signal(str)                      # console id
    back_to_consoles_requested = Signal()
    create_general_requested = Signal(str)                    # console id
    run_pretest_requested = Signal()
    calibrate_new_requested = Signal()
    open_profiles_requested = Signal()
    recalibrate_single_requested = Signal()
    sensitivity_changed = Signal(float)
    no_gestures_toggled = Signal(bool)
    config_selected_requested = Signal(object, object)        # (CalibrationProfile, Path)
    favorite_toggled = Signal(str, str)                       # (console_id, game_id)

    def __init__(
        self,
        score_store: Optional[ScoreStore] = None,
        library: Optional[ConfigurationLibrary] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.score_store = score_store or ScoreStore()
        self._library: Optional[ConfigurationLibrary] = library
        self._game_cards: dict[str, GameCoverCard] = {}
        self._no_gestures: bool = False
        self._active_profile_name: str = "default"
        self._active_account_id: str = "default"
        self._has_active_profile: bool = False
        self._selected_game_id: str = MINIGAME_CATALOG[0].id
        self._saved_configs: list[tuple[Path, CalibrationProfile]] = []
        self._active_profile_obj: Optional[CalibrationProfile] = None
        self._avatar_preview_btn: str = ""
        self._avatar_pill_buttons: dict[str, QPushButton] = {}
        self._build_ui()
        self._select_game(self._selected_game_id)

    def set_library(
        self, library: ConfigurationLibrary, account_id: str = "default"
    ) -> None:
        self._library = library
        self._active_account_id = account_id
        self.refresh_console_configs()
        self.refresh_favorites()
        self.refresh_scores()
        self._render_side_panel()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 20, 28, 28)
        root.setSpacing(14)

        # 1. Barra compacta superior de cambio rápido de consola (5 píldoras)
        self.console_bar = ConsoleQuickBar(active_console="prototipo", parent=content)
        self.console_bar.console_selected.connect(self._on_console_pill_clicked)
        root.addWidget(self.console_bar)

        # Cabecera con botón Volver + título
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self.btn_back = QPushButton("‹ Volver")
        self.btn_back.setCursor(Qt.PointingHandCursor)
        self.btn_back.clicked.connect(self.back_to_consoles_requested.emit)
        hdr.addWidget(self.btn_back)

        lbl_title = QLabel("Control cuadrado")
        lbl_title.setProperty("role", "hero")
        hdr.addWidget(lbl_title)
        hdr.addStretch()

        self.lbl_pretest_badge = QLabel("Prueba previa obligatoria")
        self.lbl_pretest_badge.setStyleSheet(tag_stylesheet("no"))
        hdr.addWidget(self.lbl_pretest_badge)
        root.addLayout(hdr)

        # Banner de diagnóstico de entorno (oculto si todo OK)
        self.env_banner = QFrame(content)
        self.env_banner.setStyleSheet(
            "QFrame { background-color: rgba(255, 159, 10, 0.14); "
            f"border: 1px solid {COLORS['warning']}; border-radius: 12px; }}"
        )
        eb_l = QHBoxLayout(self.env_banner)
        eb_l.setContentsMargins(14, 10, 14, 10)
        self.lbl_env_banner = QLabel("")
        self.lbl_env_banner.setWordWrap(True)
        self.lbl_env_banner.setStyleSheet(
            f"color: {COLORS['warning']}; font-weight: 600; font-size: 13px; border: none;"
        )
        eb_l.addWidget(self.lbl_env_banner)
        self.env_banner.hide()
        root.addWidget(self.env_banner)

        # Banner de Configuración General obligatoria (B3.5, B4.3)
        self.general_banner = QFrame(content)
        self.general_banner.setStyleSheet(
            "QFrame { background-color: rgba(10, 132, 255, 0.14); "
            f"border: 1px solid {COLORS['accent']}; border-radius: 12px; }}"
        )
        gb_l = QHBoxLayout(self.general_banner)
        gb_l.setContentsMargins(14, 10, 14, 10)
        self.lbl_general_banner = QLabel(
            "Primera configuración pendiente: crea la «Configuración General» de "
            "Control cuadrado antes de habilitar partidas con gestos."
        )
        self.lbl_general_banner.setWordWrap(True)
        self.lbl_general_banner.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-weight: 600; font-size: 12.5px; border: none;"
        )
        gb_l.addWidget(self.lbl_general_banner, stretch=1)
        self.btn_create_general = QPushButton("Crear Configuración General")
        self.btn_create_general.setProperty("variant", "primary")
        self.btn_create_general.clicked.connect(
            lambda: self.create_general_requested.emit("prototipo")
        )
        gb_l.addWidget(self.btn_create_general)
        self.general_banner.hide()
        root.addWidget(self.general_banner)

        # Barra de búsqueda, filtro y + Nueva configuración (design_reference.html)
        filter_row = QHBoxLayout()
        filter_row.setSpacing(10)

        self.search_minigame = QLineEdit()
        self.search_minigame.setPlaceholderText("Buscar juegos…")
        self.search_minigame.setMaximumWidth(320)
        self.search_minigame.textChanged.connect(self._filter_minigames)
        filter_row.addWidget(self.search_minigame)

        self.combo_filter = QComboBox()
        self.combo_filter.addItem("Todos", "todos")
        self.combo_filter.addItem("Aprobados", "ok")
        self.combo_filter.addItem("Favoritos", "fav")
        self.combo_filter.setFixedWidth(140)
        self.combo_filter.currentIndexChanged.connect(lambda _: self._filter_minigames())
        filter_row.addWidget(self.combo_filter)

        self.btn_new = QPushButton("+ Nueva configuración")
        self.btn_new.setProperty("variant", "ghost")
        self.btn_new.setCursor(Qt.PointingHandCursor)
        self.btn_new.clicked.connect(self.calibrate_new_requested.emit)
        filter_row.addWidget(self.btn_new)
        filter_row.addStretch()
        root.addLayout(filter_row)

        # 2. Cuerpo en 2 columnas: 2fr (cuadrícula de juegos) + 1fr (panel lateral derecho con ▶ Jugar)
        two_col = QHBoxLayout()
        two_col.setSpacing(18)

        # Columna izquierda: cuadrícula de los 5 minijuegos propios
        left_col = QVBoxLayout()
        left_col.setSpacing(14)

        self._games_grid = QGridLayout()
        self._games_grid.setSpacing(14)
        for idx, desc in enumerate(MINIGAME_CATALOG):
            card = GameCoverCard(
                console_id="prototipo",
                game_id=desc.id,
                title=desc.title,
                status_label="Probado y aprobado",
                status_kind="ok",
                color_index=idx,
                is_favorite=False,
                selected=(idx == 0),
                parent=content,
            )
            card.clicked.connect(self._on_card_clicked)
            card.favorite_clicked.connect(self._on_fav_clicked)
            self._game_cards[desc.id] = card
            self._games_grid.addWidget(card, idx // 3, idx % 3)
        left_col.addLayout(self._games_grid)

        # Fila de información de control + configuraciones de esta consola
        bottom_info = QHBoxLayout()
        bottom_info.setSpacing(12)

        self.controller_diagram = ControllerDiagramWidget(console_id="prototipo", parent=content)
        bottom_info.addWidget(self.controller_diagram, stretch=3)

        cfg_list_card = QFrame(content)
        cfg_list_card.setProperty("card", True)
        cl_v = QVBoxLayout(cfg_list_card)
        cl_v.setContentsMargins(14, 12, 14, 12)
        cl_v.setSpacing(6)

        lbl_cl = QLabel("Configuraciones guardadas")
        lbl_cl.setStyleSheet(
            f"font-size: 13.5px; font-weight: 700; color: {COLORS['text_primary']};"
        )
        cl_v.addWidget(lbl_cl)

        self.config_list = QListWidget()
        self.config_list.setMaximumHeight(150)
        self.config_list.itemDoubleClicked.connect(self._on_config_item_activated)
        cl_v.addWidget(self.config_list)
        self.config_list_card = cfg_list_card
        bottom_info.addWidget(cfg_list_card, stretch=2)

        left_col.addLayout(bottom_info)
        left_col.addStretch(1)
        two_col.addLayout(left_col, stretch=2)

        # Columna derecha: panel lateral con detalles + selector de config + checkbox + ▶ Jugar único
        side_panel = QFrame(content)
        side_panel.setProperty("panel", True)
        side_panel.setMinimumWidth(310)
        side_panel.setMaximumWidth(370)
        sv = QVBoxLayout(side_panel)
        sv.setContentsMargins(20, 20, 20, 20)
        sv.setSpacing(10)

        self.side_cover = QFrame(side_panel)
        self.side_cover.setObjectName("sideCoverPreview")
        self.side_cover.setFixedHeight(140)
        sc_v = QVBoxLayout(self.side_cover)
        sc_v.setContentsMargins(14, 12, 14, 12)
        sc_v.addStretch()
        self.lbl_side_cover_title = QLabel("")
        self.lbl_side_cover_title.setWordWrap(True)
        self.lbl_side_cover_title.setStyleSheet(
            "color: #ffffff; font-size: 17px; font-weight: 800; background: transparent; border: none;"
        )
        sc_v.addWidget(self.lbl_side_cover_title)
        sv.addWidget(self.side_cover)

        self.lbl_side_title = QLabel("")
        self.lbl_side_title.setProperty("role", "title")
        self.lbl_side_title.setWordWrap(True)
        sv.addWidget(self.lbl_side_title)

        tag_row = QHBoxLayout()
        self.lbl_side_status = QLabel("Probado y aprobado")
        self.lbl_side_status.setStyleSheet(tag_stylesheet("ok"))
        tag_row.addWidget(self.lbl_side_status)
        self.lbl_side_score = QLabel("Récord: 0")
        self.lbl_side_score.setStyleSheet(tag_stylesheet("mu"))
        tag_row.addWidget(self.lbl_side_score)
        tag_row.addStretch()
        sv.addLayout(tag_row)

        self.lbl_side_desc = QLabel("")
        self.lbl_side_desc.setWordWrap(True)
        self.lbl_side_desc.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12.5px;")
        sv.addWidget(self.lbl_side_desc)

        self.lbl_side_inputs = QLabel("")
        self.lbl_side_inputs.setWordWrap(True)
        self.lbl_side_inputs.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12px; font-weight: 600;"
        )
        sv.addWidget(self.lbl_side_inputs)

        # Bloque de controles de gestos (se deshabilita al marcar «Jugar sin gestos»)
        self.gesture_controls_box = QWidget(side_panel)
        gc_v = QVBoxLayout(self.gesture_controls_box)
        gc_v.setContentsMargins(0, 6, 0, 0)
        gc_v.setSpacing(6)

        lbl_cfg = QLabel("Configuración")
        lbl_cfg.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12.5px; font-weight: 600;")
        gc_v.addWidget(lbl_cfg)

        self.combo_config = QComboBox()
        self.combo_config.setMinimumHeight(38)
        self.combo_config.currentIndexChanged.connect(lambda _: self._refresh_avatar_guide())
        gc_v.addWidget(self.combo_config)

        # Sensibilidad rápida
        sens_row = QHBoxLayout()
        sens_row.setSpacing(8)
        lbl_s = QLabel("Sensibilidad")
        lbl_s.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px;")
        sens_row.addWidget(lbl_s)

        self.slider_sens = QSlider(Qt.Horizontal)
        self.slider_sens.setRange(20, 90)
        self.slider_sens.setValue(55)
        self.slider_sens.valueChanged.connect(self._on_sens_changed)
        sens_row.addWidget(self.slider_sens, stretch=1)

        self.lbl_sens_val = QLabel("55%")
        self.lbl_sens_val.setFixedWidth(36)
        self.lbl_sens_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_sens_val.setStyleSheet(f"color: {COLORS['accent']}; font-weight: 700; font-size: 12px;")
        sens_row.addWidget(self.lbl_sens_val)
        gc_v.addLayout(sens_row)

        # Accesos compactos secundarios
        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        self.btn_pretest = QPushButton("Prueba previa")
        self.btn_pretest.setProperty("variant", "ghost")
        self.btn_pretest.setCursor(Qt.PointingHandCursor)
        self.btn_pretest.clicked.connect(self.run_pretest_requested.emit)
        quick_row.addWidget(self.btn_pretest)

        self.btn_recal_one = QPushButton("Recalibrar 1 botón")
        self.btn_recal_one.setProperty("variant", "ghost")
        self.btn_recal_one.setCursor(Qt.PointingHandCursor)
        self.btn_recal_one.clicked.connect(self.recalibrate_single_requested.emit)
        quick_row.addWidget(self.btn_recal_one)
        gc_v.addLayout(quick_row)

        sv.addWidget(self.gesture_controls_box)

        # Checkbox real «Jugar sin gestos (teclado)»
        self.chk_no_gestures = QCheckBox("Jugar sin gestos (teclado)")
        self.chk_no_gestures.setCursor(Qt.PointingHandCursor)
        self.chk_no_gestures.setStyleSheet(
            f"QCheckBox {{ color: {COLORS['text_primary']}; font-weight: 600; padding: 6px 0 2px 0; }}"
        )
        self.chk_no_gestures.toggled.connect(self._on_chk_no_gestures_toggled)
        sv.addWidget(self.chk_no_gestures)

        # Confirmación ligera en línea del modo «Jugar sin gestos» (R15.3)
        self.lbl_no_gestures_inline = QLabel(
            "Se iniciará sin reconocimiento de gestos (teclado estándar)."
        )
        self.lbl_no_gestures_inline.setWordWrap(True)
        self.lbl_no_gestures_inline.setStyleSheet(
            f"color: {COLORS['success']}; font-size: 12.5px; font-weight: 600;"
        )
        self.lbl_no_gestures_inline.hide()
        sv.addWidget(self.lbl_no_gestures_inline)

        # ÚNICO BOTÓN INTELIGENTE ▶ Jugar
        self.btn_play = QPushButton("▶ Jugar")
        self.btn_play.setProperty("variant", "primary")
        self.btn_play.setMinimumHeight(44)
        self.btn_play.setCursor(Qt.PointingHandCursor)
        self.btn_play.clicked.connect(self._on_smart_play_clicked)
        sv.addWidget(self.btn_play)

        self.btn_side_fav = QPushButton("♡ Añadir a favoritos")
        self.btn_side_fav.setProperty("variant", "ghost")
        self.btn_side_fav.setMinimumHeight(38)
        self.btn_side_fav.setCursor(Qt.PointingHandCursor)
        self.btn_side_fav.clicked.connect(self._on_side_fav_clicked)
        sv.addWidget(self.btn_side_fav)

        self.lbl_cfg_title = QLabel("Configuración activa: Ninguna")
        self.lbl_cfg_title.setWordWrap(True)
        self.lbl_cfg_title.setProperty("role", "muted")
        sv.addWidget(self.lbl_cfg_title)

        # Tarjeta compacta «Guía visual del gesto» con AvatarWireframeWidget (Fase 4)
        self.avatar_guide_card = QFrame(side_panel)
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

        self._avatar_pills_grid = QGridLayout()
        self._avatar_pills_grid.setSpacing(5)
        ctrl_proto = get_controller_profile("prototipo")
        for idx, btn_spec in enumerate(ctrl_proto.buttons):
            pb = QPushButton(btn_spec.name, self.avatar_guide_card)
            pb.setCheckable(True)
            pb.setCursor(Qt.PointingHandCursor)
            pb.setStyleSheet(
                f"QPushButton {{ background-color: {COLORS['bg_surface']}; "
                f"color: {COLORS['text_secondary']}; border: 1px solid {COLORS['border']}; "
                "border-radius: 7px; padding: 4px 6px; font-size: 11.5px; font-weight: 600; min-height: 24px; } "
                f"QPushButton:checked {{ background-color: {COLORS['accent_soft']}; "
                f"color: {COLORS['accent']}; border-color: {COLORS['accent']}; }} "
                f"QPushButton:hover {{ border-color: {COLORS['accent']}; }}"
            )
            pb.clicked.connect(lambda _chk=False, bn=btn_spec.name: self._preview_gesture_button(bn))
            self._avatar_pill_buttons[btn_spec.name] = pb
            self._avatar_pills_grid.addWidget(pb, idx // 3, idx % 3)
        ag_v.addLayout(self._avatar_pills_grid)
        sv.addWidget(self.avatar_guide_card)

        sv.addStretch(1)
        two_col.addWidget(side_panel, stretch=1, alignment=Qt.AlignTop)

        if hasattr(self.controller_diagram, "button_clicked"):
            self.controller_diagram.button_clicked.connect(self._preview_gesture_button)
        elif hasattr(self.controller_diagram, "button_selected"):
            self.controller_diagram.button_selected.connect(self._preview_gesture_button)

        root.addLayout(two_col)
        scroll.setWidget(content)
        outer.addWidget(scroll)

    # ------------------------------------------------------------------
    # Selección de juego y botón único ▶ Jugar
    # ------------------------------------------------------------------

    @property
    def selected_game_id(self) -> str:
        return self._selected_game_id

    def select_game(self, game_id: str) -> None:
        self._select_game(game_id)

    def _select_game(self, game_id: str) -> None:
        if not any(d.id == game_id for d in MINIGAME_CATALOG):
            return
        self._selected_game_id = game_id
        for gid, card in self._game_cards.items():
            card.set_selected(gid == game_id)
        self._preselect_last_config_for_game(game_id)
        self._render_side_panel()

    def _on_card_clicked(self, _console_id: str, game_id: str) -> None:
        self._select_game(game_id)

    def _render_side_panel(self) -> None:
        desc = next(
            (d for d in MINIGAME_CATALOG if d.id == self._selected_game_id),
            MINIGAME_CATALOG[0],
        )
        idx = next(
            (i for i, d in enumerate(MINIGAME_CATALOG) if d.id == desc.id), 0
        )
        c0, c1 = cover_gradient(idx)
        self.side_cover.setStyleSheet(
            f"QFrame#sideCoverPreview {{ "
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {c0}, stop:1 {c1}); "
            "border-radius: 12px; border: none; }"
        )
        self.lbl_side_cover_title.setText(desc.title)
        self.lbl_side_title.setText(desc.title)
        self.lbl_side_desc.setText(desc.description)
        self.lbl_side_inputs.setText(f"Entradas: {desc.inputs_used}")

        best = self.score_store.get_high_score(
            desc.score_key, profile_name=self._active_account_id or "default"
        )
        self.lbl_side_score.setText(f"Récord: {best}")

        is_fav = (
            self._library.is_favorite("prototipo", desc.id)
            if self._library is not None
            else False
        )
        self.btn_side_fav.setText("♥ Quitar de favoritos" if is_fav else "♡ Añadir a favoritos")

    def _on_smart_play_clicked(self) -> None:
        choice = self.combo_config.currentData()
        self.smart_play_requested.emit(self._selected_game_id, choice, self._no_gestures)

    def _on_side_fav_clicked(self) -> None:
        self._on_fav_clicked("prototipo", self._selected_game_id)

    # ------------------------------------------------------------------
    # Sincronización y actualización de estado
    # ------------------------------------------------------------------

    def _on_console_pill_clicked(self, console_id: str) -> None:
        self.open_console_requested.emit(console_id)

    def _on_chk_no_gestures_toggled(self, checked: bool) -> None:
        self.no_gestures_toggled.emit(bool(checked))

    def _on_fav_clicked(self, _console_id: str, game_id: str) -> None:
        self.favorite_toggled.emit("prototipo", game_id)
        self.refresh_favorites()
        self._render_side_panel()

    def _on_config_item_activated(self, item: QListWidgetItem) -> None:
        if self._no_gestures:
            return
        data = item.data(Qt.UserRole)
        if data is not None:
            fpath, prof = data
            self.config_selected_requested.emit(prof, fpath)

    def _filter_minigames(self, _text: str = "") -> None:
        q = self.search_minigame.text().strip().lower()
        flt = str(self.combo_filter.currentData() or "todos")
        for desc in MINIGAME_CATALOG:
            card = self._game_cards.get(desc.id)
            if card is None:
                continue
            matches_q = (not q) or (q in desc.title.lower()) or (q in desc.description.lower())
            if flt == "fav":
                matches_f = (
                    self._library.is_favorite("prototipo", desc.id)
                    if self._library is not None
                    else False
                )
            else:
                matches_f = True
            card.setVisible(matches_q and matches_f)

    def set_console_general_status(self, status_map: Mapping[str, bool]) -> None:
        self.console_bar.set_general_status(status_map)
        has_proto_gen = bool(status_map.get("prototipo", False))
        self.general_banner.setVisible((not has_proto_gen) and (not self._no_gestures))

    def refresh_console_configs(self) -> None:
        """Lista las configuraciones de `prototipo` en el combo del panel lateral y la lista."""
        self.config_list.clear()
        self.combo_config.blockSignals(True)
        self.combo_config.clear()
        self._saved_configs.clear()

        if self._library is not None:
            configs = self._library.list_console_configs("prototipo")
            self._saved_configs = list(configs)
            for fpath, prof in configs:
                tag = " [GENERAL]" if prof.is_general else ""
                games = self._library.get_games_for_config("prototipo", prof.name)
                g_note = f"  ({len(games)} juego{'s' if len(games) != 1 else ''})" if games else ""
                tip = self._library.format_config_tooltip("prototipo", prof)

                it = QListWidgetItem(f"{prof.name}{tag}{g_note}")
                it.setData(Qt.UserRole, (fpath, prof))
                it.setToolTip(tip)
                self.config_list.addItem(it)

                self.combo_config.addItem(f"{prof.name}{tag}", (fpath, prof))
                self.combo_config.setItemData(
                    self.combo_config.count() - 1, tip, Qt.ToolTipRole
                )

        if not self._saved_configs:
            it = QListWidgetItem("(Sin configuraciones — crea la Configuración General)")
            it.setData(Qt.UserRole, None)
            self.config_list.addItem(it)

        self.combo_config.addItem("+ Nueva configuración…", "__new__")
        self.combo_config.addItem("⚡ Configuración temporal", "__temp__")
        self.combo_config.blockSignals(False)
        self._preselect_last_config_for_game(self._selected_game_id)
        self._refresh_avatar_guide()

    def _current_preview_profile(self) -> Optional[CalibrationProfile]:
        choice = self.combo_config.currentData()
        if (
            isinstance(choice, tuple)
            and len(choice) == 2
            and isinstance(choice[1], CalibrationProfile)
        ):
            return choice[1]
        if self._active_profile_obj is not None and self._active_profile_obj.console == "prototipo":
            return self._active_profile_obj
        if self._saved_configs:
            return self._saved_configs[0][1]
        return None

    def _refresh_avatar_guide(self) -> None:
        prof = self._current_preview_profile()
        ctrl = get_controller_profile("prototipo")
        if prof is not None and prof.buttons:
            labels_map = {
                b: str(entry.get("label", ""))
                for b, entry in prof.buttons.items()
                if isinstance(entry, dict)
            }
            self.controller_diagram.set_console("prototipo", gesture_labels=labels_map)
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
            self.avatar_preview.set_neutral("Calibra un perfil para ver gestos")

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

    def _preselect_last_config_for_game(self, game_id: str) -> None:
        if self._library is None or not self._saved_configs:
            return
        last_name = (self._library.get_last_config_for_game("prototipo", game_id) or "").lower()
        target_idx = 0
        if last_name:
            for idx in range(len(self._saved_configs)):
                _fp, prof = self._saved_configs[idx]
                if prof.name.strip().lower() == last_name:
                    target_idx = idx
                    break
        self.combo_config.blockSignals(True)
        self.combo_config.setCurrentIndex(target_idx)
        self.combo_config.blockSignals(False)

    def refresh_favorites(self) -> None:
        if self._library is None:
            return
        for desc in MINIGAME_CATALOG:
            card = self._game_cards.get(desc.id)
            if card is not None:
                card.set_favorite(self._library.is_favorite("prototipo", desc.id))
        self._render_side_panel()

    def update_retroarch_summary(
        self,
        _status: RetroArchStatus,
        _roms_by_console: dict[str, list[RomEntry]],
    ) -> None:
        self.console_bar.set_active_console("prototipo")

    def set_environment_warning(self, message: Optional[str]) -> None:
        if message:
            self.lbl_env_banner.setText(message)
            self.env_banner.show()
        else:
            self.env_banner.hide()

    def set_no_gestures_mode(self, enabled: bool) -> None:
        self._no_gestures = bool(enabled)
        self.chk_no_gestures.blockSignals(True)
        self.chk_no_gestures.setChecked(self._no_gestures)
        self.chk_no_gestures.blockSignals(False)

        self.lbl_no_gestures_inline.setVisible(self._no_gestures)
        self.gesture_controls_box.setEnabled(not self._no_gestures)
        self.combo_config.setEnabled(not self._no_gestures)
        self.config_list.setEnabled(not self._no_gestures)
        self.btn_pretest.setEnabled((not self._no_gestures) and self._has_active_profile)
        self.btn_recal_one.setEnabled((not self._no_gestures) and self._has_active_profile)
        if self._no_gestures:
            self.general_banner.hide()
        elif self._library is not None:
            self.general_banner.setVisible(not self._library.has_general_config("prototipo"))

    def update_active_profile(
        self,
        profile: Optional[CalibrationProfile],
        pretest_passed_for_load: bool = False,
    ) -> None:
        self._active_profile_obj = profile
        if profile is None:
            self._has_active_profile = False
            self._active_profile_name = "default"
            self.lbl_cfg_title.setText("Configuración activa: Ninguna")
            self.lbl_pretest_badge.setText("Sin calibración activa")
            self.lbl_pretest_badge.setStyleSheet(tag_stylesheet("mu"))
            self.btn_pretest.setEnabled(False)
            self.btn_recal_one.setEnabled(False)
            self.controller_diagram.set_console("prototipo")
        else:
            self._has_active_profile = True
            self._active_profile_name = profile.name
            try:
                total_btns = len(get_controller_profile(profile.console).buttons)
            except KeyError:
                total_btns = 6
            gen_tag = " [GENERAL]" if profile.is_general else ""
            temp_tag = " [TEMPORAL]" if profile.is_temporary else ""
            self.lbl_cfg_title.setText(
                f"Activa: «{profile.name}»{gen_tag}{temp_tag} "
                f"({len(profile.buttons)}/{total_btns} botones)"
            )
            self.set_sensitivity_value(profile.sensitivity)
            if pretest_passed_for_load:
                self.lbl_pretest_badge.setText("Prueba previa verificada ✓")
                self.lbl_pretest_badge.setStyleSheet(tag_stylesheet("ok"))
            else:
                self.lbl_pretest_badge.setText("Prueba previa obligatoria antes de jugar")
                self.lbl_pretest_badge.setStyleSheet(tag_stylesheet("no"))
            self.btn_pretest.setEnabled(not self._no_gestures)
            self.btn_recal_one.setEnabled(not self._no_gestures)
            if profile.console == "prototipo":
                labels_map = {
                    b: str(entry.get("label", ""))
                    for b, entry in profile.buttons.items()
                    if isinstance(entry, dict)
                }
                self.controller_diagram.set_console("prototipo", gesture_labels=labels_map)

        self.refresh_console_configs()
        self.refresh_scores()

    def set_sensitivity_value(self, threshold: float) -> None:
        val = max(20, min(90, int(round(threshold * 100))))
        self.slider_sens.blockSignals(True)
        self.slider_sens.setValue(val)
        self.lbl_sens_val.setText(f"{val}%")
        self.slider_sens.blockSignals(False)

    def refresh_scores(self) -> None:
        self._render_side_panel()

    def _on_sens_changed(self, val: int) -> None:
        self.lbl_sens_val.setText(f"{val}%")
        self.sensitivity_changed.emit(round(val / 100.0, 2))
