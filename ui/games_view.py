"""Vista de Juegos de Control Cuadrado / Minijuegos (design_reference.html + backend real).

Panel lateral derecho con un ÚNICO botón inteligente `▶ Jugar`:
- Si `Jugar sin gestos` está marcado: deshabilita el selector de configuración y abre directo con teclado.
- Si no está marcado: lanza directo la `Prueba Previa` con la configuración elegida en el combo
  (o abre calibración nueva/temporal si así se eligió en el combo), sin diálogos intermedios.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Mapping, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from catalog.consolas import get_controller_profile
from emulator.retroarch import RetroArchStatus, RomEntry
from games import MINIGAME_CATALOG, MiniGameDescriptor, ScoreStore
from games.base import (
    GAME_VARIANT_EXTENDED,
    GAME_VARIANT_LABELS,
    GAME_VARIANT_STANDARD,
    get_session_game_variant,
    normalize_game_variant,
    set_session_game_variant,
    subscribe_session_game_variant,
)
from recognition.library import ConfigurationLibrary
from recognition.storage import CalibrationProfile
from ui.theme.layout import (
    COLORS,
    CONSOLE_DISPLAY_TITLES,
    LAYOUT,
    SVG_ICONS,
    cover_gradient,
    render_console_silhouette_pixmap,
    render_svg_icon,
    style_scroll_area,
    tag_stylesheet,
)
from ui.widgets.avatar_wireframe import AvatarWireframeWidget
from ui.widgets.console_bar import ConsoleQuickBar
from ui.widgets.console_card import GameCoverCard
from ui.widgets.controller_diagram import ControllerDiagramWidget

_RULE_CODE_RE = re.compile(
    r"\(\s*[A-Z]{1,2}\d+(?:\.\d+)?(?:\s*[,;/–-]\s*[A-Z]{0,2}\d+(?:\.\d+)?)*\s*\)"
)
_META_BRACKET_RE = re.compile(
    r"\[(?:PAUSA|PAUSE|HOLD|MANTENER|OPCIONAL|OBLIGATORIO|REQUERIDO|"
    r"CONFIRMAR|CONFIRMACI[ÓO]N|MENU|MEN[ÚU]|MODO|NOTA|INFO|AUTO|PROTOTIPO|GENERAL)[^\]]*\]",
    re.IGNORECASE,
)
_TECH_TEXT_RE = re.compile(
    r"(?:\[\s*GENERAL\s*\]|\b\d+\s*/\s*\d+\s*entradas?\b|\bControl\s+Prototipo\b)",
    re.IGNORECASE,
)
_KEY_BRACKET_RE = re.compile(r"\[[^\]]+\]")
_TECLA_BACKTICK_RE = re.compile(r"tecla\s+`([^`]+)`", re.IGNORECASE)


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
    variant_changed = Signal(str)                             # "standard" | "extended"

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
        self._active_variant: str = get_session_game_variant()
        self._variant_buttons: dict[str, QPushButton] = {}
        self._active_profile_name: str = "default"
        self._active_account_id: str = "default"
        self._has_active_profile: bool = False
        self._selected_game_id: str = MINIGAME_CATALOG[0].id
        self._saved_configs: list[tuple[Path, CalibrationProfile]] = []
        self._active_profile_obj: Optional[CalibrationProfile] = None
        self._console_general_status: dict[str, bool] = {}
        self._avatar_preview_btn: str = ""
        self._avatar_pill_buttons: dict[str, QPushButton] = {}
        self._avatar_guide_expanded: bool = False
        self._build_ui()
        self._select_game(self._selected_game_id)
        subscribe_session_game_variant(self._on_session_variant_changed)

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
        outer.setContentsMargins(
            LAYOUT.page_margin_x,
            LAYOUT.page_margin_y,
            LAYOUT.page_margin_x,
            16,
        )
        outer.setSpacing(0)

        center_row = QHBoxLayout()
        center_row.setContentsMargins(0, 0, 0, 0)
        center_row.setSpacing(0)
        center_row.addStretch(1)

        container = QWidget(self)
        self._container = container
        container.setMaximumWidth(LAYOUT.page_max_width)
        container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        cv = QVBoxLayout(container)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(12)

        # 1. Barra compacta superior de cambio rápido de consola (5 píldoras unificadas)
        self.console_bar = ConsoleQuickBar(active_console="prototipo", parent=container)
        self.console_bar.console_selected.connect(self._on_console_pill_clicked)
        self._normalize_console_bar()
        cv.addWidget(self.console_bar)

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
        self.lbl_pretest_badge.setFixedHeight(26)
        self.lbl_pretest_badge.setAlignment(Qt.AlignCenter)
        self.lbl_pretest_badge.setFocusPolicy(Qt.NoFocus)
        self.lbl_pretest_badge.setStyleSheet(tag_stylesheet("no"))
        hdr.addWidget(self.lbl_pretest_badge)
        cv.addLayout(hdr)

        # Selector segmentado accesible en píldora de variante de sesión: Modo: Estándar | Extendido
        self.variant_bar = QFrame(container)
        self.variant_bar.setObjectName("gameVariantBar")
        vb_l = QVBoxLayout(self.variant_bar)
        vb_l.setContentsMargins(14, 10, 14, 10)
        vb_l.setSpacing(6)

        vb_top = QHBoxLayout()
        vb_top.setContentsMargins(0, 0, 0, 0)
        vb_top.setSpacing(10)

        self.lbl_variant_mode = QLabel("Modo:", self.variant_bar)
        vb_top.addWidget(self.lbl_variant_mode, alignment=Qt.AlignVCenter)

        self.variant_segment = QFrame(self.variant_bar)
        self.variant_segment.setObjectName("gameVariantSegment")
        self.variant_segment.setFixedHeight(44)
        self.variant_segment.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        seg_l = QHBoxLayout(self.variant_segment)
        seg_l.setContentsMargins(2, 0, 2, 0)
        seg_l.setSpacing(0)

        self.btn_variant_standard = QPushButton(
            GAME_VARIANT_LABELS[GAME_VARIANT_STANDARD], self.variant_segment
        )
        self.btn_variant_extended = QPushButton(
            GAME_VARIANT_LABELS[GAME_VARIANT_EXTENDED], self.variant_segment
        )
        for v_key, btn, acc_name in (
            (GAME_VARIANT_STANDARD, self.btn_variant_standard, "Modo Estándar"),
            (GAME_VARIANT_EXTENDED, self.btn_variant_extended, "Modo Extendido"),
        ):
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            btn.setMinimumHeight(44)
            btn.setMaximumHeight(44)
            btn.setMinimumWidth(112)
            btn.setAccessibleName(acc_name)
            btn.setToolTip(f"Cambiar variante de sesión a {GAME_VARIANT_LABELS[v_key]}")
            btn.clicked.connect(lambda _chk=False, vk=v_key: self._on_variant_clicked(vk))
            self._variant_buttons[v_key] = btn
            seg_l.addWidget(btn)
        vb_top.addWidget(self.variant_segment, alignment=Qt.AlignVCenter)
        vb_top.addStretch(1)
        vb_l.addLayout(vb_top)

        self.lbl_variant_help = QLabel(
            "Se aplica a todos los minijuegos en esta sesión (récords separados).",
            self.variant_bar,
        )
        self.lbl_variant_help.setWordWrap(True)
        vb_l.addWidget(self.lbl_variant_help)
        self._apply_variant_selector_styles()
        cv.addWidget(self.variant_bar)

        # Banner de diagnóstico de entorno (oculto si todo OK)
        self.env_banner = QFrame(container)
        self.env_banner.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['warning_bg']}; "
            f"border: 1px solid {COLORS['warning']}; border-radius: 12px; }}"
        )
        eb_l = QHBoxLayout(self.env_banner)
        eb_l.setContentsMargins(14, 10, 14, 10)
        self.lbl_env_banner = QLabel("")
        self.lbl_env_banner.setWordWrap(True)
        self.lbl_env_banner.setStyleSheet(
            f"color: {COLORS['warning_text']}; font-weight: 600; font-size: 13px; border: none;"
        )
        eb_l.addWidget(self.lbl_env_banner)
        self.env_banner.hide()
        cv.addWidget(self.env_banner)

        # Banner de Configuración General obligatoria
        self.general_banner = QFrame(container)
        self.general_banner.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['accent_soft']}; "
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
        cv.addWidget(self.general_banner)

        # Barra de búsqueda, filtro con etiqueta clara + flecha y + Nueva configuración
        filter_row = QHBoxLayout()
        filter_row.setSpacing(10)

        self.search_minigame = QLineEdit()
        self.search_minigame.setPlaceholderText("Buscar juegos…")
        self.search_minigame.setMaximumWidth(320)
        self.search_minigame.textChanged.connect(self._filter_minigames)
        filter_row.addWidget(self.search_minigame)

        self._lbl_filter = QLabel("Filtrar:", container)
        self._lbl_filter.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 13px; font-weight: 600;"
        )
        filter_row.addWidget(self._lbl_filter)

        self.combo_filter = QComboBox()
        self.combo_filter.addItem("Todos", "todos")
        self.combo_filter.addItem("Aprobados", "ok")
        self.combo_filter.addItem("Favoritos", "fav")
        self.combo_filter.setFixedWidth(152)
        self.combo_filter.setToolTip("Filtrar lista de juegos")
        self.combo_filter.currentIndexChanged.connect(lambda _: self._filter_minigames())
        filter_row.addWidget(self.combo_filter)

        self.btn_new = QPushButton("+ Nueva configuración")
        self.btn_new.setProperty("variant", "ghost")
        self.btn_new.setCursor(Qt.PointingHandCursor)
        self.btn_new.clicked.connect(self.calibrate_new_requested.emit)
        filter_row.addWidget(self.btn_new)
        filter_row.addStretch()
        cv.addLayout(filter_row)

        # 2. Cuerpo en 2 columnas: izquierda con scroll propio + panel derecho sticky fijo
        two_col = QHBoxLayout()
        two_col.setContentsMargins(0, 0, 0, 0)
        two_col.setSpacing(18)

        # Columna izquierda con scroll independiente (cuadrícula de juegos + diagrama del control)
        scroll = QScrollArea(container)
        scroll.setWidgetResizable(True)
        self._scroll = scroll
        content = QWidget(scroll)
        self._content = content
        left_col = QVBoxLayout(content)
        left_col.setContentsMargins(0, 2, 8, 16)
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

        self.controller_diagram = ControllerDiagramWidget(console_id="prototipo", parent=content)
        self._sanitize_controller_diagram_labels(refresh_raw=True)
        self._style_controller_diagram()
        left_col.addWidget(self.controller_diagram)
        left_col.addStretch(1)

        scroll.setWidget(content)
        style_scroll_area(scroll, content)
        two_col.addWidget(scroll, stretch=2)

        # Columna derecha fija (sticky): permanece siempre en pantalla al hacer scroll izquierdo
        side_scroll = QScrollArea(container)
        side_scroll.setWidgetResizable(True)
        side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side_scroll.setMinimumWidth(322)
        side_scroll.setMaximumWidth(382)
        side_scroll.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self._side_scroll = side_scroll

        side_host = QWidget(side_scroll)
        self._side_host = side_host
        side_host_lay = QVBoxLayout(side_host)
        side_host_lay.setContentsMargins(0, 2, 2, 12)
        side_host_lay.setSpacing(0)

        side_panel = QFrame(side_host)
        self._side_panel = side_panel
        side_panel.setProperty("panel", True)
        sv = QVBoxLayout(side_panel)
        sv.setContentsMargins(20, 18, 20, 18)
        sv.setSpacing(10)

        self.side_cover = QFrame(side_panel)
        self.side_cover.setObjectName("sideCoverPreview")
        self.side_cover.setFixedHeight(100)
        sc_v = QVBoxLayout(self.side_cover)
        sc_v.setContentsMargins(14, 10, 14, 10)
        sc_v.setAlignment(Qt.AlignCenter)
        self._lbl_side_cover_icon = QLabel(self.side_cover)
        self._lbl_side_cover_icon.setAlignment(Qt.AlignCenter)
        self._lbl_side_cover_icon.setPixmap(
            render_console_silhouette_pixmap("prototipo", width=68, height=42, color="#FFFFFF")
        )
        self._lbl_side_cover_icon.setStyleSheet("background: transparent; border: none;")
        sc_v.addWidget(self._lbl_side_cover_icon)
        sv.addWidget(self.side_cover)

        # Título + botón compacto de corazón (favorito) al lado
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)

        self.lbl_side_title = QLabel("")
        self.lbl_side_title.setProperty("role", "title")
        self.lbl_side_title.setWordWrap(True)
        title_row.addWidget(self.lbl_side_title, stretch=1)

        self.btn_side_fav = QPushButton("♡", side_panel)
        self.btn_side_fav.setCheckable(True)
        self.btn_side_fav.setFixedSize(40, 40)
        self.btn_side_fav.setCursor(Qt.PointingHandCursor)
        self.btn_side_fav.setToolTip("Añadir a favoritos")
        self.btn_side_fav.setAccessibleName("Alternar favorito")
        self.btn_side_fav.clicked.connect(self._on_side_fav_clicked)
        title_row.addWidget(self.btn_side_fav, alignment=Qt.AlignTop)
        sv.addLayout(title_row)

        tag_row = QHBoxLayout()
        self.lbl_side_status = QLabel("Probado y aprobado")
        self.lbl_side_status.setFixedHeight(26)
        self.lbl_side_status.setAlignment(Qt.AlignCenter)
        self.lbl_side_status.setFocusPolicy(Qt.NoFocus)
        self.lbl_side_status.setStyleSheet(tag_stylesheet("ok"))
        tag_row.addWidget(self.lbl_side_status)
        self.lbl_side_score = QLabel("Récord: 0")
        self.lbl_side_score.setFixedHeight(26)
        self.lbl_side_score.setAlignment(Qt.AlignCenter)
        self.lbl_side_score.setFocusPolicy(Qt.NoFocus)
        self.lbl_side_score.setStyleSheet(tag_stylesheet("mu"))
        tag_row.addWidget(self.lbl_side_score)
        tag_row.addStretch()
        sv.addLayout(tag_row)

        self.lbl_side_desc = QLabel("")
        self.lbl_side_desc.setWordWrap(True)
        self.lbl_side_desc.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12.5px;")
        sv.addWidget(self.lbl_side_desc)

        self.lbl_side_inputs = QLabel("")
        self.lbl_side_inputs.setWordWrap(True)
        self.lbl_side_inputs.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; font-weight: 600;"
        )
        sv.addWidget(self.lbl_side_inputs)

        # Bloque de controles de gestos (se deshabilita al marcar «Jugar sin gestos»)
        self.gesture_controls_box = QWidget(side_panel)
        gc_v = QVBoxLayout(self.gesture_controls_box)
        gc_v.setContentsMargins(0, 4, 0, 0)
        gc_v.setSpacing(6)

        lbl_cfg = QLabel("Configuración")
        self._lbl_cfg_label = lbl_cfg
        lbl_cfg.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12.5px; font-weight: 600;")
        gc_v.addWidget(lbl_cfg)

        self.combo_config = QComboBox()
        self.combo_config.setMinimumHeight(38)
        self.combo_config.currentIndexChanged.connect(self._on_config_combo_changed)
        gc_v.addWidget(self.combo_config)

        # Sensibilidad rápida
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
            f"QCheckBox {{ color: {COLORS['text_primary']}; font-weight: 600; padding: 4px 0 2px 0; }}"
        )
        self.chk_no_gestures.toggled.connect(self._on_chk_no_gestures_toggled)
        sv.addWidget(self.chk_no_gestures)

        # Confirmación ligera en línea del modo «Jugar sin gestos»
        self.lbl_no_gestures_inline = QLabel(
            "Se iniciará sin reconocimiento de gestos (teclado estándar)."
        )
        self.lbl_no_gestures_inline.setWordWrap(True)
        self.lbl_no_gestures_inline.setStyleSheet(
            f"color: {COLORS['success_text']}; font-size: 12.5px; font-weight: 600;"
        )
        self.lbl_no_gestures_inline.hide()
        sv.addWidget(self.lbl_no_gestures_inline)

        # ÚNICO BOTÓN INTELIGENTE ▶ Jugar (siempre visible)
        self.btn_play = QPushButton("▶ Jugar")
        self.btn_play.setProperty("variant", "primary")
        self.btn_play.setMinimumHeight(44)
        self.btn_play.setCursor(Qt.PointingHandCursor)
        self.btn_play.clicked.connect(self._on_smart_play_clicked)
        sv.addWidget(self.btn_play)

        self.lbl_cfg_title = QLabel("Configuración activa: Ninguna")
        self.lbl_cfg_title.setWordWrap(True)
        self.lbl_cfg_title.setProperty("role", "muted")
        sv.addWidget(self.lbl_cfg_title)

        # Sección plegable «Guía visual del gesto» con AvatarWireframeWidget
        self.avatar_guide_card = QFrame(side_panel)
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

        self._avatar_pills_grid = QGridLayout()
        self._avatar_pills_grid.setSpacing(5)
        ctrl_proto = get_controller_profile("prototipo")
        for idx, btn_spec in enumerate(ctrl_proto.buttons):
            pb = QPushButton(btn_spec.name, self.avatar_guide_body)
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
        agb_v.addLayout(self._avatar_pills_grid)
        self.avatar_guide_body.setVisible(False)
        self.avatar_preview.stop_animation()
        ag_v.addWidget(self.avatar_guide_body)
        sv.addWidget(self.avatar_guide_card)

        side_host_lay.addWidget(side_panel)
        side_host_lay.addStretch(1)
        side_scroll.setWidget(side_host)
        style_scroll_area(side_scroll, side_host)
        two_col.addWidget(side_scroll, stretch=1)

        if hasattr(self.controller_diagram, "button_clicked"):
            self.controller_diagram.button_clicked.connect(self._preview_gesture_button)
        elif hasattr(self.controller_diagram, "button_selected"):
            self.controller_diagram.button_selected.connect(self._preview_gesture_button)

        cv.addLayout(two_col, stretch=1)
        center_row.addWidget(container, stretch=1000)
        center_row.addStretch(1)
        outer.addLayout(center_row, stretch=1)

    def apply_theme(self) -> None:
        style_scroll_area(self._scroll, self._content)
        style_scroll_area(self._side_scroll, self._side_host)
        self._normalize_console_bar()
        self._apply_variant_selector_styles()
        self._style_controller_diagram()
        self._lbl_filter.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 13px; font-weight: 600;"
        )
        self.env_banner.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['warning_bg']}; "
            f"border: 1px solid {COLORS['warning']}; border-radius: 12px; }}"
        )
        self.lbl_env_banner.setStyleSheet(
            f"color: {COLORS['warning_text']}; font-weight: 600; font-size: 13px; border: none;"
        )
        self.general_banner.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['accent_soft']}; "
            f"border: 1px solid {COLORS['accent']}; border-radius: 12px; }}"
        )
        self.lbl_general_banner.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-weight: 600; font-size: 12.5px; border: none;"
        )
        self.lbl_side_status.setStyleSheet(tag_stylesheet("ok"))
        self.lbl_side_score.setStyleSheet(tag_stylesheet("mu"))
        self.lbl_side_desc.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12.5px;")
        self.lbl_side_inputs.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; font-weight: 600;"
        )
        self._lbl_cfg_label.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; font-weight: 600;"
        )
        self._lbl_sens_label.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        self.lbl_sens_val.setStyleSheet(
            f"color: {COLORS['accent']}; font-weight: 700; font-size: 12px;"
        )
        self.chk_no_gestures.setStyleSheet(
            f"QCheckBox {{ color: {COLORS['text_primary']}; font-weight: 600; padding: 4px 0 2px 0; }}"
        )
        self.lbl_no_gestures_inline.setStyleSheet(
            f"color: {COLORS['success_text']}; font-size: 12.5px; font-weight: 600;"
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
            "border-radius: 7px; padding: 4px 6px; font-size: 11.5px; font-weight: 600; min-height: 24px; } "
            f"QPushButton:checked {{ background-color: {COLORS['accent_soft']}; "
            f"color: {COLORS['accent']}; border-color: {COLORS['accent']}; }} "
            f"QPushButton:hover {{ border-color: {COLORS['accent']}; }}"
        )
        for pb in self._avatar_pill_buttons.values():
            pb.setStyleSheet(pill_css)
        if not self._has_active_profile:
            self.lbl_pretest_badge.setStyleSheet(tag_stylesheet("mu"))
        elif "verificada" in self.lbl_pretest_badge.text().lower():
            self.lbl_pretest_badge.setStyleSheet(tag_stylesheet("ok"))
        else:
            self.lbl_pretest_badge.setStyleSheet(tag_stylesheet("no"))
        self._apply_fav_button_style(self.btn_side_fav.isChecked())
        self.avatar_preview.update()

    def _apply_fav_button_style(self, is_fav: bool) -> None:
        if is_fav:
            self.btn_side_fav.setText("♥")
            self.btn_side_fav.setToolTip("Quitar de favoritos")
            self.btn_side_fav.setStyleSheet(
                f"QPushButton {{ background-color: {COLORS['danger_bg']}; "
                f"color: {COLORS['danger_text']}; border: 2px solid {COLORS['danger']}; "
                "border-radius: 10px; font-size: 18px; font-weight: 700; padding: 0px; } "
                f"QPushButton:hover {{ border-color: {COLORS['danger_text']}; }} "
                f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
            )
        else:
            self.btn_side_fav.setText("♡")
            self.btn_side_fav.setToolTip("Añadir a favoritos")
            self.btn_side_fav.setStyleSheet(
                f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
                f"color: {COLORS['text_muted']}; border: 2px solid {COLORS['border']}; "
                "border-radius: 10px; font-size: 18px; font-weight: 700; padding: 0px; } "
                f"QPushButton:hover {{ color: {COLORS['danger_text']}; "
                f"border-color: {COLORS['danger']}; background-color: {COLORS['danger_bg']}; }} "
                f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
            )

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

    def _normalize_console_bar(self) -> None:
        """Unifica indicadores (●/○ sin mezclar ✓ y •) y nombres completos en la barra de consolas."""
        for btn in self.console_bar.findChildren(QPushButton):
            cid = self._infer_console_id_from_pill(btn)
            if cid is None:
                continue
            full_name = CONSOLE_DISPLAY_TITLES[cid]
            raw_txt = btn.text()
            if cid in self._console_general_status:
                has_gen = bool(self._console_general_status[cid])
            else:
                has_gen = ("✓" in raw_txt) or ("✔" in raw_txt) or ("●" in raw_txt)
            indicator = "●" if has_gen else "○"
            btn.setText(f"{indicator} {full_name}")
            btn.setToolTip(
                f"{full_name} — Configuración General lista"
                if has_gen
                else f"{full_name} — Configuración General pendiente"
            )
        self._style_console_bar()

    def _style_console_bar(self) -> None:
        """Aplica colores del tema activo a la barra superior de consolas sin fondos negros fijos."""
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
        active_css = (
            f"QPushButton {{ background-color: {COLORS['accent']}; "
            f"color: {COLORS['text_on_accent']}; border: 1px solid {COLORS['accent']}; "
            "border-radius: 10px; padding: 6px 14px; font-size: 13px; font-weight: 700; min-height: 22px; } "
            f"QPushButton:hover {{ background-color: {COLORS['accent_hover']}; "
            f"border-color: {COLORS['accent_hover']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['primary_focus_border']}; }}"
        )
        idle_css = (
            f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
            f"color: {COLORS['text_primary']}; border: 1px solid {COLORS['border']}; "
            "border-radius: 10px; padding: 6px 14px; font-size: 13px; font-weight: 600; min-height: 22px; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_card_hover']}; "
            f"border-color: {COLORS['accent']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        for btn in self.console_bar.findChildren(QPushButton):
            cid = self._infer_console_id_from_pill(btn)
            is_active = (cid == "prototipo") if cid is not None else btn.isChecked()
            btn.setStyleSheet(active_css if is_active else idle_css)

    def _style_controller_diagram(self) -> None:
        """Aplica `COLORS['bg_surface']` / `COLORS['bg_elevated']` y textos legibles al diagrama del control."""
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

    @staticmethod
    def _format_game_copy(text: str, *, show_keys: bool) -> str:
        """Limpia códigos de reglas y etiquetas internas; muestra teclas solo en modo teclado."""
        out = _RULE_CODE_RE.sub("", str(text or ""))
        out = _META_BRACKET_RE.sub("", out)
        if not show_keys:
            out = _KEY_BRACKET_RE.sub("", out)
        out = re.sub(r"\(\s*\)", "", out)
        out = re.sub(r"\s{2,}", " ", out)
        out = re.sub(r"\s+([,.;:·])", r"\1", out)
        out = re.sub(r"([,·])\s*(?=[,·])", "", out)
        return out.strip(" ,;·-")

    @classmethod
    def _format_diagram_line(cls, line: str, *, show_keys: bool) -> str:
        out = _RULE_CODE_RE.sub("", line)
        out = _META_BRACKET_RE.sub("", out)
        out = _TECH_TEXT_RE.sub("", out)
        if show_keys:
            out = _TECLA_BACKTICK_RE.sub(r"[\1]", out)
        else:
            out = _TECLA_BACKTICK_RE.sub("Sin gesto asignado", out)
            out = _KEY_BRACKET_RE.sub("", out)
        out = re.sub(r"\(\s*\)", "", out)
        out = re.sub(r"[ \t]{2,}", " ", out)
        out = re.sub(r"\s*[·—|-]\s*$", "", out)
        out = re.sub(r"^\s*[·—|-]\s*", "", out)
        return out.strip()

    def _sanitize_controller_diagram_labels(self, *, refresh_raw: bool = False) -> None:
        """Limpia códigos técnicos del diagrama y muestra teclas solo en modo sin gestos."""
        for lbl in self.controller_diagram.findChildren(QLabel):
            raw = lbl.property("_raw_diagram_text")
            if refresh_raw or raw is None:
                raw = lbl.text()
                lbl.setProperty("_raw_diagram_text", raw)
            raw_str = str(raw or "")
            cleaned_lines = [
                cl
                for ln in raw_str.splitlines()
                if (cl := self._format_diagram_line(ln, show_keys=self._no_gestures))
            ]
            cleaned = "\n".join(cleaned_lines).strip()
            lbl.setText(cleaned)
            if not cleaned and raw_str.strip():
                lbl.hide()
            elif cleaned:
                lbl.show()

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
        self._sync_active_config_label()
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
        self.lbl_side_title.setText(desc.title)
        self.lbl_side_desc.setText(
            self._format_game_copy(desc.description, show_keys=self._no_gestures)
        )
        inputs_clean = self._format_game_copy(desc.inputs_used, show_keys=self._no_gestures)
        self.lbl_side_inputs.setText(f"Entradas: {inputs_clean}" if inputs_clean else "")

        best = self.score_store.get_high_score(
            desc.score_key,
            profile_name=self._active_account_id or "default",
            variant=self._active_variant,
        )
        self.lbl_side_score.setText(f"Récord: {best}")

        is_fav = (
            self._library.is_favorite("prototipo", desc.id)
            if self._library is not None
            else False
        )
        self.btn_side_fav.blockSignals(True)
        self.btn_side_fav.setChecked(is_fav)
        self.btn_side_fav.blockSignals(False)
        self._apply_fav_button_style(is_fav)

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
        self._console_general_status = {str(k).strip().lower(): bool(v) for k, v in status_map.items()}
        self.console_bar.set_general_status(status_map)
        self._normalize_console_bar()
        has_proto_gen = bool(status_map.get("prototipo", False))
        self.general_banner.setVisible((not has_proto_gen) and (not self._no_gestures))

    def _on_config_combo_changed(self, _index: int = -1) -> None:
        self._sync_active_config_label()
        self._refresh_avatar_guide()

    def _sync_active_config_label(self) -> None:
        """Sincroniza la etiqueta inferior `Activa: «...»` con el perfil elegido en el combo."""
        choice = self.combo_config.currentData()
        if (
            isinstance(choice, tuple)
            and len(choice) == 2
            and isinstance(choice[1], CalibrationProfile)
        ):
            prof = choice[1]
            self._active_profile_name = prof.name
            self._has_active_profile = True
            self.lbl_cfg_title.setText(f"Activa: «{prof.name}»")
            return
        if self._saved_configs and choice == "__new__":
            self.lbl_cfg_title.setText("Se creará una nueva configuración al jugar")
            return
        if self._saved_configs and choice == "__temp__":
            self.lbl_cfg_title.setText("Se usará una configuración temporal al jugar")
            return
        if self._active_profile_obj is not None:
            self.lbl_cfg_title.setText(f"Activa: «{self._active_profile_obj.name}»")
            return
        self.lbl_cfg_title.setText("Configuración activa: Ninguna")

    def refresh_console_configs(self) -> None:
        """Lista las configuraciones de `prototipo` en el combo del panel lateral."""
        self.combo_config.blockSignals(True)
        self.combo_config.clear()
        self._saved_configs.clear()

        if self._library is not None:
            configs = self._library.list_console_configs("prototipo")
            self._saved_configs = list(configs)
            for fpath, prof in configs:
                tip = self._library.format_config_tooltip("prototipo", prof)
                self.combo_config.addItem(prof.name, (fpath, prof))
                self.combo_config.setItemData(
                    self.combo_config.count() - 1, tip, Qt.ToolTipRole
                )

        self.combo_config.addItem("+ Nueva configuración…", "__new__")
        self.combo_config.addItem("⚡ Configuración temporal", "__temp__")
        self.combo_config.blockSignals(False)
        self._preselect_last_config_for_game(self._selected_game_id)
        self._sync_active_config_label()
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
        target_name = last_name
        if not target_name and self._active_profile_obj is not None:
            target_name = self._active_profile_obj.name.strip().lower()
        target_idx = 0
        if target_name:
            for idx in range(len(self._saved_configs)):
                _fp, prof = self._saved_configs[idx]
                if prof.name.strip().lower() == target_name:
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
        self._normalize_console_bar()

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
        self.btn_pretest.setEnabled((not self._no_gestures) and self._has_active_profile)
        self.btn_recal_one.setEnabled((not self._no_gestures) and self._has_active_profile)
        if self._no_gestures:
            self.general_banner.hide()
        elif self._library is not None:
            self.general_banner.setVisible(not self._library.has_general_config("prototipo"))
        self._sanitize_controller_diagram_labels(refresh_raw=False)
        self._render_side_panel()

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
            self._sanitize_controller_diagram_labels(refresh_raw=True)
            self._style_controller_diagram()
        else:
            self._has_active_profile = True
            self._active_profile_name = profile.name
            self.lbl_cfg_title.setText(f"Activa: «{profile.name}»")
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
            self._sanitize_controller_diagram_labels(refresh_raw=True)
            self._style_controller_diagram()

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

    # ------------------------------------------------------------------
    # Variante de sesión («Estándar» | «Extendido»)
    # ------------------------------------------------------------------

    def get_game_variant(self) -> str:
        return self._active_variant

    def set_game_variant(self, variant: str, *, emit: bool = False) -> str:
        normalized = normalize_game_variant(variant)
        changed = normalized != self._active_variant
        self._active_variant = normalized
        self._apply_variant_selector_styles()
        self._render_side_panel()
        if emit and changed:
            self.variant_changed.emit(normalized)
        return normalized

    def _on_variant_clicked(self, variant: str) -> None:
        normalized = set_session_game_variant(variant)
        self._active_variant = normalized
        self._apply_variant_selector_styles()
        self._render_side_panel()
        self.variant_changed.emit(normalized)

    def _on_session_variant_changed(self, variant: str) -> None:
        normalized = normalize_game_variant(variant)
        if normalized == self._active_variant:
            return
        self._active_variant = normalized
        self._apply_variant_selector_styles()
        self._render_side_panel()

    def _apply_variant_selector_styles(self) -> None:
        self.variant_bar.setStyleSheet(
            f"QFrame#gameVariantBar {{ background-color: {COLORS['bg_surface']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
        )
        self.variant_segment.setStyleSheet(
            f"QFrame#gameVariantSegment {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 22px; }}"
        )
        self.lbl_variant_mode.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 13.5px; font-weight: 700; "
            "border: none; background: transparent;"
        )
        self.lbl_variant_help.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; font-weight: 500; "
            "border: none; background: transparent;"
        )
        active_css = (
            f"QPushButton {{ background-color: {COLORS['accent']}; "
            f"color: {COLORS['text_on_accent']}; border: 2px solid {COLORS['accent']}; "
            "border-radius: 20px; margin: 2px 0px; padding: 0px 18px; "
            "font-size: 13px; font-weight: 700; min-height: 36px; max-height: 36px; outline: none; } "
            f"QPushButton:hover {{ background-color: {COLORS['accent_hover']}; "
            f"border-color: {COLORS['accent_hover']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['primary_focus_border']}; }}"
        )
        idle_css = (
            f"QPushButton {{ background-color: transparent; "
            f"color: {COLORS['text_primary']}; border: 2px solid transparent; "
            "border-radius: 20px; margin: 2px 0px; padding: 0px 18px; "
            "font-size: 13px; font-weight: 600; min-height: 36px; max-height: 36px; outline: none; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_card_hover']}; "
            f"border-color: {COLORS['border_strong']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        for v_key, btn in self._variant_buttons.items():
            is_sel = v_key == self._active_variant
            btn.blockSignals(True)
            btn.setChecked(is_sel)
            btn.blockSignals(False)
            btn.setStyleSheet(active_css if is_sel else idle_css)
