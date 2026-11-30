"""Vista Inicio (`Mis consolas`) con tarjeta «Continuar jugando», siluetas SVG y backend real."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import time
from typing import Mapping, Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from catalog.catalogo import VerificationStatus, get_console_catalog
from catalog.consolas import CONTROL_PROTOTIPO, get_controller_profile
from emulator.retroarch import RETRO_CONSOLE_IDS, RetroArchStatus, RomEntry
from games import MINIGAME_CATALOG, ScoreStore
from recognition.library import ConfigurationLibrary
from ui.library_view import (
    FlowCardLayout,
    GameLibraryCard,
    collect_activity_index,
    format_activity_metadata,
    hex_to_rgba,
)
from ui.theme.layout import (
    COLORS,
    CONSOLE_DISPLAY_TITLES,
    LAYOUT,
    console_accent_color,
    format_rom_title,
    render_console_silhouette_pixmap,
    style_scroll_area,
    tag_stylesheet,
)


class _ConsoleControlDialog(QDialog):
    """Diálogo accesible para inspeccionar la distribución de botones y catálogo de una consola."""

    open_games_requested = Signal(str)

    def __init__(
        self,
        console_id: str,
        *,
        gesture_labels: Optional[Mapping[str, str]] = None,
        local_roms: Sequence[RomEntry] = (),
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._console_id = console_id
        self._accent_hex = console_accent_color(console_id)
        cname = CONSOLE_DISPLAY_TITLES.get(console_id, console_id.upper())
        self.setWindowTitle(f"Control y catálogo — {cname}")
        self.setMinimumWidth(520)
        self.setMaximumWidth(640)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        # Cabecera con silueta y nombre
        hdr = QHBoxLayout()
        hdr.setSpacing(12)

        lbl_icon = QLabel(self)
        lbl_icon.setFixedSize(68, 44)
        lbl_icon.setAlignment(Qt.AlignCenter)
        lbl_icon.setStyleSheet(
            f"background-color: {hex_to_rgba(self._accent_hex, 0.14)}; "
            f"border: 1px solid {hex_to_rgba(self._accent_hex, 0.38)}; "
            "border-radius: 10px;"
        )
        lbl_icon.setPixmap(
            render_console_silhouette_pixmap(
                console_id, width=54, height=32, color=self._accent_hex
            )
        )
        hdr.addWidget(lbl_icon, alignment=Qt.AlignVCenter)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        lbl_t = QLabel(cname, self)
        lbl_t.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 18px; font-weight: 800; border: none;"
        )
        title_col.addWidget(lbl_t)
        lbl_s = QLabel("Distribución de entradas del control y catálogo disponible.", self)
        lbl_s.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 13px; border: none;")
        title_col.addWidget(lbl_s)
        hdr.addLayout(title_col, stretch=1)
        root.addLayout(hdr)

        # Distribución de entradas del control
        lbl_ctrl = QLabel("Entradas del control", self)
        lbl_ctrl.setProperty("role", "section")
        root.addWidget(lbl_ctrl)

        try:
            ctrl = get_controller_profile(console_id)
            btn_names = list(ctrl.button_names)
        except Exception:
            btn_names = list(CONTROL_PROTOTIPO.button_names)

        labels_map = dict(gesture_labels or {})
        ctrl_frame = QFrame(self)
        ctrl_frame.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_surface']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
        )
        cf_grid = QGridLayout(ctrl_frame)
        cf_grid.setContentsMargins(14, 12, 14, 12)
        cf_grid.setSpacing(8)
        for idx, bname in enumerate(btn_names):
            assigned = labels_map.get(bname, "")
            row_w = QFrame(ctrl_frame)
            row_w.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
                f"border: 1px solid {COLORS['border']}; border-radius: 8px; }}"
            )
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(10, 6, 10, 6)
            rl.setSpacing(8)
            lbl_b = QLabel(str(bname), row_w)
            lbl_b.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 13px; font-weight: 700; border: none;"
            )
            lbl_g = QLabel(assigned if assigned else "Sin gesto", row_w)
            lbl_g.setStyleSheet(
                f"color: {COLORS['accent'] if assigned else COLORS['text_muted']}; "
                "font-size: 12.5px; font-weight: 600; border: none;"
            )
            rl.addWidget(lbl_b)
            rl.addStretch(1)
            rl.addWidget(lbl_g)
            cf_grid.addWidget(row_w, idx // 2, idx % 2)
        root.addWidget(ctrl_frame)

        # Catálogo / ROMs
        lbl_cat = QLabel("Catálogo de juegos", self)
        lbl_cat.setProperty("role", "section")
        root.addWidget(lbl_cat)

        cat_frame = QFrame(self)
        cat_frame.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_surface']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
        )
        cat_lay = QVBoxLayout(cat_frame)
        cat_lay.setContentsMargins(14, 12, 14, 12)
        cat_lay.setSpacing(6)

        entries_summary: list[tuple[str, str, str]] = []
        if console_id == "prototipo":
            for d in MINIGAME_CATALOG:
                entries_summary.append((d.title, "Probado y aprobado", "ok"))
        else:
            for rom in local_roms:
                entries_summary.append((format_rom_title(rom.title), "Archivo local", "ok"))
            for entry in get_console_catalog(console_id):
                if entry.status == VerificationStatus.PROBADO_Y_APROBADO:
                    entries_summary.append((entry.title, "Probado y aprobado", "ok"))
                elif entry.status == VerificationStatus.NO_VERIFICADO:
                    entries_summary.append((entry.title, "Sin probar", "no"))

        if entries_summary:
            for title, status_txt, kind in entries_summary[:8]:
                er = QHBoxLayout()
                er.setSpacing(8)
                lt = QLabel(title, cat_frame)
                lt.setStyleSheet(
                    f"color: {COLORS['text_primary']}; font-size: 13px; font-weight: 600; border: none;"
                )
                ls = QLabel(status_txt, cat_frame)
                ls.setFixedHeight(24)
                ls.setAlignment(Qt.AlignCenter)
                ls.setStyleSheet(tag_stylesheet(kind))
                er.addWidget(lt, stretch=1)
                er.addWidget(ls)
                cat_lay.addLayout(er)
            if len(entries_summary) > 8:
                more = QLabel(f"+ {len(entries_summary) - 8} juegos más en Biblioteca.", cat_frame)
                more.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; border: none;")
                cat_lay.addWidget(more)
        else:
            empty = QLabel("Sin títulos registrados aún para esta consola.", cat_frame)
            empty.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 13px; border: none;")
            cat_lay.addWidget(empty)
        root.addWidget(cat_frame)

        # Botones inferiores
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_close = QPushButton("Cerrar", self)
        btn_close.setProperty("variant", "ghost")
        btn_close.setMinimumHeight(44)
        btn_close.setCursor(Qt.PointingHandCursor)
        btn_close.clicked.connect(self.reject)
        btn_row.addWidget(btn_close)

        btn_open = QPushButton("Ver juegos", self)
        btn_open.setProperty("variant", "primary")
        btn_open.setMinimumHeight(44)
        btn_open.setCursor(Qt.PointingHandCursor)
        btn_open.clicked.connect(self._on_open_games)
        btn_row.addWidget(btn_open)
        root.addLayout(btn_row)

    def _on_open_games(self) -> None:
        self.open_games_requested.emit(self._console_id)
        self.accept()


class _HomeConsoleCard(QFrame):
    """Tarjeta de consola para Inicio con color fijo, botón principal «Ver juegos» y secundario «Ver control»."""

    clicked = Signal(str)
    inspect_control_requested = Signal(str)

    def __init__(
        self,
        console_id: str,
        *,
        configured: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.console_id = console_id
        self._configured = bool(configured)
        self._local_roms_count = 0
        self._gesture_count = 0
        self._catalog_count = len(get_console_catalog(console_id))
        self._accent_hex = console_accent_color(console_id)

        self.setObjectName("homeConsoleCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Franja superior fija del color de la consola
        self._top_bar = QFrame(self)
        self._top_bar.setFixedHeight(4)
        lay.addWidget(self._top_bar)

        body = QWidget(self)
        body.setStyleSheet("background: transparent; border: none;")
        bv = QVBoxLayout(body)
        bv.setContentsMargins(16, 14, 16, 16)
        bv.setSpacing(10)

        # Fila superior: silueta SVG + estado de configuración
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(10)

        self._lbl_icon = QLabel(body)
        self._lbl_icon.setFixedSize(64, 42)
        self._lbl_icon.setAlignment(Qt.AlignCenter)
        top_row.addWidget(self._lbl_icon, alignment=Qt.AlignVCenter)
        top_row.addStretch(1)

        self._lbl_status = QLabel("", body)
        self._lbl_status.setFixedHeight(26)
        self._lbl_status.setAlignment(Qt.AlignCenter)
        self._lbl_status.setFocusPolicy(Qt.NoFocus)
        top_row.addWidget(self._lbl_status, alignment=Qt.AlignTop)
        bv.addLayout(top_row)

        # Título + metadato breve
        self._lbl_title = QLabel(
            CONSOLE_DISPLAY_TITLES.get(console_id, console_id.upper()), body
        )
        bv.addWidget(self._lbl_title)

        self._lbl_meta = QLabel("", body)
        self._lbl_meta.setWordWrap(True)
        bv.addWidget(self._lbl_meta)

        bv.addStretch(1)

        # Jerarquía de acciones: único botón principal «Ver juegos» + enlace accesible «Ver control»
        actions_col = QVBoxLayout()
        actions_col.setContentsMargins(0, 2, 0, 0)
        actions_col.setSpacing(2)

        self.btn_view_games = QPushButton("Ver juegos", body)
        self.btn_view_games.setCursor(Qt.PointingHandCursor)
        self.btn_view_games.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_view_games.setMinimumHeight(44)
        self.btn_view_games.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_view_games.clicked.connect(lambda: self.clicked.emit(self.console_id))
        actions_col.addWidget(self.btn_view_games)

        self.btn_view_control = QPushButton("Ver control", body)
        self.btn_view_control.setProperty("variant", "link")
        self.btn_view_control.setCursor(Qt.PointingHandCursor)
        self.btn_view_control.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_view_control.setMinimumHeight(44)
        self.btn_view_control.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_view_control.clicked.connect(
            lambda: self.inspect_control_requested.emit(self.console_id)
        )
        actions_col.addWidget(self.btn_view_control)
        bv.addLayout(actions_col)

        lay.addWidget(body, stretch=1)
        self._refresh_labels()
        self.apply_theme()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            child = self.childAt(event.position().toPoint())
            if not isinstance(child, QPushButton):
                self.clicked.emit(self.console_id)
        super().mouseReleaseEvent(event)

    def update_status(
        self,
        *,
        configured: bool = False,
        local_roms: Sequence[RomEntry] = (),
        gesture_labels: Optional[Mapping[str, str]] = None,
    ) -> None:
        self._configured = bool(configured)
        self._local_roms_count = len(local_roms) if local_roms is not None else 0
        self._gesture_count = len(gesture_labels) if gesture_labels else 0
        self._refresh_labels()
        self._apply_status_style()

    def _refresh_labels(self) -> None:
        self._lbl_status.setText("Configurada" if self._configured else "Sin configurar")
        parts: list[str] = []
        if self._local_roms_count > 0:
            s = "s" if self._local_roms_count != 1 else ""
            es = "es" if self._local_roms_count != 1 else ""
            parts.append(f"{self._local_roms_count} ROM{s} local{es}")
        else:
            parts.append(f"{self._catalog_count} juegos en catálogo")
        if self._gesture_count > 0:
            parts.append(f"{self._gesture_count} gestos activos")
        self._lbl_meta.setText(" · ".join(parts))

    def _apply_status_style(self) -> None:
        self._lbl_status.setStyleSheet(tag_stylesheet("ok" if self._configured else "no"))

    def apply_theme(self) -> None:
        self._accent_hex = console_accent_color(self.console_id)
        self.setStyleSheet(
            f"QFrame#homeConsoleCard {{ background-color: {COLORS['bg_surface']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 14px; }} "
            f"QFrame#homeConsoleCard:hover {{ border-color: {COLORS['border_strong']}; }}"
        )
        self._top_bar.setStyleSheet(
            f"background-color: {self._accent_hex}; border: none; "
            "border-top-left-radius: 13px; border-top-right-radius: 13px;"
        )
        self._lbl_icon.setStyleSheet(
            f"background-color: {hex_to_rgba(self._accent_hex, 0.14)}; "
            f"border: 1px solid {hex_to_rgba(self._accent_hex, 0.35)}; "
            "border-radius: 10px;"
        )
        self._lbl_icon.setPixmap(
            render_console_silhouette_pixmap(
                self.console_id, width=52, height=30, color=self._accent_hex
            )
        )
        self._lbl_title.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 16px; font-weight: 700; "
            "border: none; background: transparent;"
        )
        self._lbl_meta.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 12.5px; font-weight: 500; "
            "border: none; background: transparent;"
        )
        self.btn_view_games.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['accent']}; "
            f"color: {COLORS['text_on_accent']}; border: 2px solid {COLORS['accent']}; "
            "border-radius: 10px; padding: 8px 10px; font-size: 13px; font-weight: 700; "
            "min-height: 44px; } "
            f"QPushButton:hover {{ background-color: {COLORS['accent_hover']}; "
            f"border-color: {COLORS['accent_hover']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['primary_focus_border']}; }}"
        )
        self.btn_view_control.setStyleSheet(
            "QPushButton { background-color: transparent; "
            f"color: {COLORS['accent']}; border: 2px solid transparent; "
            "border-radius: 10px; padding: 6px 10px; font-size: 13.5px; font-weight: 600; "
            "min-height: 44px; text-align: center; } "
            f"QPushButton:hover {{ color: {COLORS['accent_hover']}; "
            "text-decoration: underline; background-color: transparent; border-color: transparent; } "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; "
            "background-color: transparent; }}"
        )
        self._apply_status_style()


class _ClickablePanel(QFrame):
    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            child = self.childAt(event.position().toPoint())
            if not isinstance(child, QPushButton):
                self.clicked.emit()
        super().mouseReleaseEvent(event)


class HomeView(QWidget):
    """Pantalla de inicio: «Continuar jugando», 4 consolas + Control cuadrado y 5 Minijuegos."""

    open_console_requested = Signal(str)       # console_id
    open_game_requested = Signal(str, str)     # (console_id, game_id)
    favorite_toggled = Signal(str, str)        # (console_id, game_id)
    inspect_control_requested = Signal(str)    # console_id

    def __init__(
        self,
        score_store: Optional[ScoreStore] = None,
        library: Optional[ConfigurationLibrary] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.score_store = score_store or ScoreStore()
        self._library = library
        self._account_id = "default"
        self._roms_by_console: dict[str, list[RomEntry]] = {cid: [] for cid in RETRO_CONSOLE_IDS}
        self._general_status: dict[str, bool] = {}
        self._gesture_labels_by_console: dict[str, dict[str, str]] = {}
        self._console_cards: dict[str, _HomeConsoleCard] = {}
        self._minigame_cards: dict[str, GameLibraryCard] = {}
        self._recent_played: Optional[tuple[float, str, str, str, str]] = None  # (ts, cid, gid, title, profile)
        self._continue_target: tuple[str, str] = (
            "prototipo",
            MINIGAME_CATALOG[0].id if MINIGAME_CATALOG else "snake",
        )
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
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

        # Banner de diagnóstico de entorno (oculto si todo OK)
        self.env_banner = QFrame(container)
        eb_l = QHBoxLayout(self.env_banner)
        eb_l.setContentsMargins(14, 10, 14, 10)
        self.lbl_env_banner = QLabel("", self.env_banner)
        self.lbl_env_banner.setWordWrap(True)
        eb_l.addWidget(self.lbl_env_banner)
        self.env_banner.hide()
        cv.addWidget(self.env_banner)

        # 0. Tarjeta destacada «Continuar jugando»
        self.continue_card = QFrame(container)
        self.continue_card.setObjectName("continuePlayingCard")
        cc_lay = QHBoxLayout(self.continue_card)
        cc_lay.setContentsMargins(22, 18, 22, 18)
        cc_lay.setSpacing(18)

        self.lbl_continue_icon = QLabel(self.continue_card)
        self.lbl_continue_icon.setFixedSize(72, 48)
        self.lbl_continue_icon.setAlignment(Qt.AlignCenter)
        cc_lay.addWidget(self.lbl_continue_icon, alignment=Qt.AlignVCenter)

        cc_txt = QVBoxLayout()
        cc_txt.setSpacing(4)
        self.lbl_continue_eyebrow = QLabel("CONTINUAR JUGANDO", self.continue_card)
        cc_txt.addWidget(self.lbl_continue_eyebrow)

        self.lbl_continue_title = QLabel("", self.continue_card)
        cc_txt.addWidget(self.lbl_continue_title)

        self.lbl_continue_meta = QLabel("", self.continue_card)
        self.lbl_continue_meta.setWordWrap(True)
        cc_txt.addWidget(self.lbl_continue_meta)
        cc_lay.addLayout(cc_txt, stretch=1)

        self.btn_continue = QPushButton("▶  Continuar", self.continue_card)
        self.btn_continue.setProperty("variant", "primary")
        self.btn_continue.setProperty("actionBtn", True)
        self.btn_continue.setMinimumHeight(44)
        self.btn_continue.setMinimumWidth(156)
        self.btn_continue.setCursor(Qt.PointingHandCursor)
        self.btn_continue.clicked.connect(self._on_continue_clicked)
        cc_lay.addWidget(self.btn_continue, alignment=Qt.AlignVCenter)
        cv.addWidget(self.continue_card)

        # Cabecera «Mis consolas»
        lbl_hero = QLabel("Mis consolas", container)
        lbl_hero.setProperty("role", "hero")
        lbl_hero.setContentsMargins(0, 0, 0, 0)
        lbl_hero.setIndent(0)
        cv.addWidget(lbl_hero)

        lbl_sub = QLabel("Elige una consola para explorar sus juegos.", container)
        lbl_sub.setProperty("role", "subtitle")
        cv.addWidget(lbl_sub)

        # 1. Las 4 tarjetas de consolas con color fijo, botón «Ver juegos» y secundario «Ver control»
        con_grid = QGridLayout()
        con_grid.setSpacing(16)
        for idx, cid in enumerate(("atari2600", "nes", "snes", "genesis")):
            card = _HomeConsoleCard(cid, configured=False, parent=container)
            card.clicked.connect(self.open_console_requested.emit)
            card.inspect_control_requested.connect(self._on_inspect_control_clicked)
            self._console_cards[cid] = card
            con_grid.addWidget(card, 0, idx)
        cv.addLayout(con_grid)

        # 2. Control de prueba — Control cuadrado (B3.2)
        lbl_proto_sec = QLabel("Control de prueba", container)
        lbl_proto_sec.setProperty("role", "section")
        lbl_proto_sec.setContentsMargins(0, 14, 0, 0)
        cv.addWidget(lbl_proto_sec)

        proto_row = QHBoxLayout()
        self.proto_card = _ClickablePanel(container)
        self.proto_card.setObjectName("protoCard")
        self.proto_card.setMinimumWidth(560)
        self.proto_card.setMaximumWidth(820)
        self.proto_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.proto_card.clicked.connect(lambda: self.open_console_requested.emit("prototipo"))
        pv = QHBoxLayout(self.proto_card)
        pv.setContentsMargins(18, 16, 18, 16)
        pv.setSpacing(14)

        self._lbl_proto_icon = QLabel(self.proto_card)
        self._lbl_proto_icon.setFixedSize(58, 36)
        self._lbl_proto_icon.setStyleSheet("background: transparent; border: none;")
        pv.addWidget(self._lbl_proto_icon, alignment=Qt.AlignVCenter)

        p_txt = QVBoxLayout()
        p_txt.setSpacing(4)
        proto_title_row = QHBoxLayout()
        proto_title_row.setContentsMargins(0, 0, 0, 0)
        proto_title_row.setSpacing(8)
        self._lbl_proto_name = QLabel("Control cuadrado", self.proto_card)
        proto_title_row.addWidget(self._lbl_proto_name)
        self._lbl_proto_status = QLabel("Sin configurar", self.proto_card)
        self._lbl_proto_status.setFixedHeight(25)
        self._lbl_proto_status.setAlignment(Qt.AlignCenter)
        self._lbl_proto_status.setFocusPolicy(Qt.NoFocus)
        proto_title_row.addWidget(self._lbl_proto_status)
        proto_title_row.addStretch(1)
        p_txt.addLayout(proto_title_row)

        self.lbl_proto_sub = QLabel(
            "6 entradas: 4 direcciones, A y Start", self.proto_card
        )
        self.lbl_proto_sub.setWordWrap(True)
        self.lbl_proto_sub.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        p_txt.addWidget(self.lbl_proto_sub)
        pv.addLayout(p_txt, stretch=1)

        self.btn_proto_control = QPushButton("Ver control", self.proto_card)
        self.btn_proto_control.setProperty("variant", "link")
        self.btn_proto_control.setCursor(Qt.PointingHandCursor)
        self.btn_proto_control.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_proto_control.setMinimumHeight(44)
        self.btn_proto_control.clicked.connect(
            lambda: self._on_inspect_control_clicked("prototipo")
        )
        pv.addWidget(self.btn_proto_control, alignment=Qt.AlignVCenter)

        self.btn_proto_games = QPushButton("Ver juegos", self.proto_card)
        self.btn_proto_games.setCursor(Qt.PointingHandCursor)
        self.btn_proto_games.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_proto_games.setMinimumHeight(44)
        self.btn_proto_games.setMinimumWidth(124)
        self.btn_proto_games.clicked.connect(
            lambda: self.open_console_requested.emit("prototipo")
        )
        pv.addWidget(self.btn_proto_games, alignment=Qt.AlignVCenter)
        proto_row.addWidget(self.proto_card)
        proto_row.addStretch()
        cv.addLayout(proto_row)

        # 3. Minijuegos (reutiliza GameLibraryCard con el color fijo de Control cuadrado)
        lbl_mini_sec = QLabel("Minijuegos", container)
        lbl_mini_sec.setProperty("role", "section")
        lbl_mini_sec.setContentsMargins(0, 14, 0, 0)
        cv.addWidget(lbl_mini_sec)

        lbl_mini_sub = QLabel(
            "Los 5 juegos propios de MOVA. Se controlan con el control cuadrado y también con el teclado.",
            container,
        )
        lbl_mini_sub.setProperty("role", "subtitle")
        cv.addWidget(lbl_mini_sub)

        self._mini_host = QWidget(container)
        self._mini_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._mini_flow = FlowCardLayout(self._mini_host, h_spacing=14, v_spacing=14)
        for desc in MINIGAME_CATALOG:
            card = GameLibraryCard(
                console_id="prototipo",
                game_id=desc.id,
                title=desc.title,
                status_label="Probado y aprobado",
                status_kind="ok",
                activity_text="Sin partidas aún",
                is_favorite=False,
                playable=True,
                view_mode="grid",
                parent=self._mini_host,
            )
            card.clicked.connect(self.open_game_requested.emit)
            card.favorite_clicked.connect(self._on_fav_clicked)
            self._minigame_cards[desc.id] = card
            self._mini_flow.addWidget(card)
        cv.addWidget(self._mini_host)

        center_row.addWidget(container, stretch=1000)
        center_row.addStretch(1)
        root.addLayout(center_row)
        root.addStretch(1)

        scroll.setWidget(content)
        style_scroll_area(scroll, content)
        outer.addWidget(scroll)
        self._apply_inline_styles()
        self._refresh_minigame_cards_activity()
        self._refresh_continue_card()

    def _apply_inline_styles(self) -> None:
        self.env_banner.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['warning_bg']}; "
            f"border: 1px solid {COLORS['warning']}; border-radius: 12px; }}"
        )
        self.lbl_env_banner.setStyleSheet(
            f"color: {COLORS['warning']}; font-weight: 600; font-size: 13px; border: none;"
        )
        self.continue_card.setStyleSheet(
            f"QFrame#continuePlayingCard {{ "
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            f"stop:0 {COLORS['continue_grad_0']}, stop:0.65 {COLORS['bg_surface']}, "
            f"stop:1 {COLORS['continue_grad_1']}); "
            f"border: 1px solid {COLORS['border_strong']}; border-radius: 16px; }}"
        )
        self.lbl_continue_icon.setStyleSheet(
            f"background-color: {COLORS['accent_soft']}; "
            f"border: 1px solid {COLORS['accent']}; border-radius: 12px;"
        )
        self.lbl_continue_eyebrow.setStyleSheet(
            f"color: {COLORS['accent']}; font-size: 11px; font-weight: 800; "
            "letter-spacing: 1px; border: none; background: transparent;"
        )
        self.lbl_continue_title.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 20px; font-weight: 800; "
            "border: none; background: transparent;"
        )
        self.lbl_continue_meta.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 13px; font-weight: 500; "
            "border: none; background: transparent;"
        )
        self.proto_card.setStyleSheet(
            f"QFrame#protoCard {{ background-color: {COLORS['bg_surface']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 14px; }} "
            f"QFrame#protoCard:hover {{ border-color: {COLORS['accent']}; }}"
        )
        self._lbl_proto_icon.setPixmap(
            render_console_silhouette_pixmap(
                "prototipo", width=56, height=34, color=console_accent_color("prototipo")
            )
        )
        self._lbl_proto_name.setStyleSheet(
            f"font-size: 16px; font-weight: 700; color: {COLORS['text_primary']}; border: none;"
        )
        has_proto = bool(self._general_status.get("prototipo", False))
        self._lbl_proto_status.setStyleSheet(tag_stylesheet("ok" if has_proto else "no"))
        self.lbl_proto_sub.setStyleSheet(
            f"font-family: 'Segoe UI', Arial, sans-serif; font-size: 13px; "
            f"color: {COLORS['text_muted']}; border: none;"
        )
        self.btn_proto_games.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['accent']}; "
            f"color: {COLORS['text_on_accent']}; border: 2px solid {COLORS['accent']}; "
            "border-radius: 10px; padding: 8px 14px; font-size: 13px; font-weight: 700; "
            "min-height: 44px; } "
            f"QPushButton:hover {{ background-color: {COLORS['accent_hover']}; "
            f"border-color: {COLORS['accent_hover']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['primary_focus_border']}; }}"
        )
        self.btn_proto_control.setStyleSheet(
            "QPushButton { background-color: transparent; "
            f"color: {COLORS['accent']}; border: 2px solid transparent; "
            "border-radius: 10px; padding: 6px 12px; font-size: 13.5px; font-weight: 600; "
            "min-height: 44px; } "
            f"QPushButton:hover {{ color: {COLORS['accent_hover']}; "
            "text-decoration: underline; background-color: transparent; border-color: transparent; } "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; "
            "background-color: transparent; }}"
        )

    def apply_theme(self) -> None:
        style_scroll_area(self._scroll, self._content)
        self._apply_inline_styles()
        for card in self._console_cards.values():
            card.apply_theme()
        for card in self._minigame_cards.values():
            card.apply_theme()
        self._refresh_continue_card()

    def _on_inspect_control_clicked(self, console_id: str) -> None:
        self.inspect_control_requested.emit(console_id)
        dlg = _ConsoleControlDialog(
            console_id,
            gesture_labels=self._gesture_labels_by_console.get(console_id, {}),
            local_roms=self._roms_by_console.get(console_id, ()),
            parent=self,
        )
        dlg.open_games_requested.connect(self.open_console_requested.emit)
        dlg.exec()

    def _on_continue_clicked(self) -> None:
        cid, gid = self._continue_target
        self.open_game_requested.emit(cid, gid)

    def _resolve_profile_name_for_game(self, console_id: str, game_id: str) -> str:
        if self._library is None:
            return "Sin perfil configurado"
        try:
            last_cfg = self._library.get_last_config_for_game(console_id, game_id)
            if last_cfg:
                return str(last_cfg)
        except Exception:
            pass
        try:
            gen = self._library.get_general_config(console_id)
            if gen is not None:
                return str(gen[1].name)
        except Exception:
            pass
        try:
            cfgs = self._library.list_console_configs(console_id)
            if cfgs:
                return str(cfgs[0][1].name)
        except Exception:
            pass
        return "Sin perfil calibrado aún"

    def record_recent_game(
        self,
        console_id: str,
        game_id: str,
        title: str = "",
        played_at: Optional[float] = None,
        profile_name: str = "",
        *,
        persist: bool = True,
    ) -> None:
        """Registra en memoria y persiste en disco el último juego lanzado o cerrado."""
        cid = (console_id or "prototipo").strip().lower()
        gid = str(game_id or "").strip()
        if not gid:
            return
        if played_at is None:
            now_dt = datetime.now().astimezone()
            ts = now_dt.timestamp()
            iso_ts = now_dt.isoformat()
        else:
            ts = float(played_at)
            iso_ts = datetime.fromtimestamp(ts).astimezone().isoformat()

        resolved_title = title.strip()
        if not resolved_title:
            _, _, resolved_title = self._decode_game_key(gid, default_console=cid)
        elif cid != "prototipo":
            resolved_title = format_rom_title(resolved_title)

        resolved_profile = (profile_name or "").strip() or self._resolve_profile_name_for_game(
            cid, gid
        )
        self._recent_played = (ts, cid, gid, resolved_title, resolved_profile)

        if persist:
            try:
                self.score_store.set_last_played(
                    game_id=gid,
                    title=resolved_title,
                    console_id=cid,
                    profile_name=resolved_profile,
                    account_id=self._account_id,
                    timestamp=iso_ts,
                )
            except Exception:
                pass
        self.refresh_continue_playing()

    def refresh_continue_playing(self) -> None:
        """Actualiza la tarjeta «Continuar jugando» comparando marcas de tiempo reales."""
        self._refresh_minigame_cards_activity()
        self._refresh_continue_card()

    @staticmethod
    def _parse_timestamp(value: object) -> Optional[float]:
        if isinstance(value, (int, float)) and value > 0:
            return float(value)
        if isinstance(value, str) and value.strip():
            raw = value.strip()
            try:
                return float(raw)
            except ValueError:
                pass
            try:
                return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
            except Exception:
                return None
        return None

    def _collect_last_played_candidates(self) -> list[tuple[float, int, str, str, str, str]]:
        """Lee el registro persistido `last_played` desde `ScoreStore` (`scores.json`)."""
        candidates: list[tuple[float, int, str, str, str, str]] = []
        try:
            getter = getattr(self.score_store, "get_last_played", None)
            rec = getter(self._account_id) if callable(getter) else None
        except Exception:
            rec = None
        if not isinstance(rec, dict) or not rec.get("game_id"):
            return candidates

        ts = None
        for tk in ("timestamp", "played_at", "last_played_at", "last_played_ts", "updated_at"):
            ts = self._parse_timestamp(rec.get(tk))
            if ts is not None:
                break
        if ts is None:
            ts = 1.0
        raw_cid = str(rec.get("console_id") or rec.get("console") or "").strip().lower()
        raw_gid = str(rec.get("game_id") or "").strip()
        raw_title = str(rec.get("title") or "").strip()
        prof_name = str(rec.get("profile_name") or "").strip()
        cid, gid, title = self._decode_game_key(
            raw_gid, default_console=raw_cid, explicit_title=raw_title
        )
        candidates.append((ts, 500, cid, gid, title, prof_name))
        return candidates

    def _collect_scores_candidates(self) -> list[tuple[float, int, str, str, str, str]]:
        """Lee `data/scores.json` (`ScoreStore`) incluyendo los 5 minijuegos y sesiones RetroArch."""
        candidates: list[tuple[float, int, str, str, str, str]] = []

        summary = self.score_store.get_summary(self._account_id)
        for idx, (gkey, info) in enumerate(summary.items()):
            if not isinstance(info, dict):
                continue
            sessions = int(info.get("sessions_gestos", 0)) + int(
                info.get("sessions_sin_gestos", 0)
            )
            best = int(info.get("best_score", 0))
            if sessions <= 0 and best <= 0:
                continue
            ts = None
            for tk in (
                "played_at",
                "last_played_ts",
                "last_played_at",
                "last_played",
                "updated_at",
                "timestamp",
            ):
                ts = self._parse_timestamp(info.get(tk))
                if ts is not None:
                    break
            if ts is None:
                # Registros heredados sin timestamp real no deben superar marcas ISO reales
                ts = float(idx + 1)
            cid, gid, title = self._decode_game_key(gkey)
            candidates.append((ts, sessions, cid, gid, title, ""))

        # Revisar también historial explícito de sesiones en scores.json si existe
        try:
            raw = self.score_store._load_raw()
            hist = raw.get("history") or raw.get("sessions") or []
            if isinstance(hist, list):
                for idx, item in enumerate(hist):
                    if not isinstance(item, dict):
                        continue
                    prof = str(item.get("profile_name") or item.get("profile") or "default")
                    if prof != self._account_id:
                        continue
                    gkey = str(item.get("game_key") or item.get("game_id") or "")
                    if not gkey:
                        continue
                    ts = None
                    for tk in ("played_at", "timestamp", "ended_at", "created_at"):
                        ts = self._parse_timestamp(item.get(tk))
                        if ts is not None:
                            break
                    if ts is None:
                        ts = float(idx + 1) * 0.5
                    cid, gid, title = self._decode_game_key(gkey)
                    candidates.append((ts, 1, cid, gid, title, ""))
        except Exception:
            pass
        return candidates

    def _collect_library_candidates(self) -> list[tuple[float, int, str, str, str, str]]:
        """Lee `library_state.json` en solo lectura para detectar la última ROM o juego asignado."""
        if self._library is None:
            return []
        candidates: list[tuple[float, int, str, str, str, str]] = []
        raw: Optional[dict] = None
        try:
            state_path = getattr(self._library, "state_path", None)
            if state_path is not None and Path(state_path).exists():
                with Path(state_path).open("r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
                    if isinstance(loaded, dict):
                        raw = loaded
            elif hasattr(self._library, "_load_raw"):
                loaded = self._library._load_raw()
                if isinstance(loaded, dict):
                    raw = loaded
        except Exception:
            raw = None

        if not isinstance(raw, dict):
            return candidates

        def _append_record(val: dict, fallback_key: str = "", fallback_console: str = "", idx: int = 0) -> None:
            ts = None
            for tk in (
                "timestamp",
                "played_at",
                "last_played_ts",
                "last_played_at",
                "last_played",
                "updated_at",
            ):
                ts = self._parse_timestamp(val.get(tk))
                if ts is not None:
                    break
            if ts is None:
                if not (str(fallback_key).startswith("rom:") or fallback_console in RETRO_CONSOLE_IDS):
                    return
                ts = float(idx + 1) * 0.25
            if ts <= 0.0:
                return

            raw_cid = str(val.get("console_id") or val.get("console") or fallback_console or "")
            raw_gid = str(val.get("game_id") or fallback_key)
            if not raw_gid:
                return
            raw_title = str(val.get("title") or val.get("game_title") or "")
            prof_name = str(val.get("profile_name") or "").strip()
            cid, gid, title = self._decode_game_key(
                raw_gid, default_console=raw_cid, explicit_title=raw_title
            )
            candidates.append((ts, 1, cid, gid, title, prof_name))

        # Buscar marcas de tiempo en estructuras de historial / asignaciones por juego
        def _scan_game_map(mapping: object, fallback_console: str = "") -> None:
            if not isinstance(mapping, dict):
                return
            # Si el nodo ya es un registro directo {game_id, title, console_id, timestamp}
            if mapping.get("game_id") and any(
                tk in mapping for tk in ("timestamp", "played_at", "last_played_at", "console_id")
            ):
                _append_record(mapping, fallback_key=str(mapping.get("game_id") or ""), fallback_console=fallback_console)
                return
            for idx, (k, val) in enumerate(mapping.items()):
                if not isinstance(val, dict):
                    continue
                if k in ("prototipo", "atari2600", "nes", "snes", "genesis") and not any(
                    tk in val
                    for tk in ("config_name", "last_config", "game_id", "timestamp", "updated_at")
                ):
                    _scan_game_map(val, fallback_console=k)
                    continue
                _append_record(val, fallback_key=str(k), fallback_console=fallback_console, idx=idx)

        for top_key in ("last_played", "recent_games", "game_configs", "assignments", "games"):
            node = raw.get(top_key)
            if isinstance(node, list):
                for idx, item in enumerate(node):
                    if isinstance(item, dict):
                        _append_record(item, fallback_key=str(item.get("game_id") or idx), idx=idx)
            elif isinstance(node, dict):
                _scan_game_map(node)
        return candidates

    def _refresh_continue_card(self) -> None:
        candidates: list[tuple[float, int, str, str, str, str]] = []
        if self._recent_played is not None:
            ts, cid, gid, title, prof_name = self._recent_played
            candidates.append((ts, 999, cid, gid, title, prof_name))
        candidates.extend(self._collect_last_played_candidates())
        candidates.extend(self._collect_scores_candidates())
        candidates.extend(self._collect_library_candidates())

        saved_profile = ""
        if candidates:
            candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
            _, _, cid, gid, title, saved_profile = candidates[0]
            eyebrow = "CONTINUAR JUGANDO"
        else:
            rec = MINIGAME_CATALOG[0]
            cid, gid, title = "prototipo", rec.id, rec.title
            eyebrow = "RECOMENDADO PARA EMPEZAR"

        self._continue_target = (cid, gid)
        cname = CONSOLE_DISPLAY_TITLES.get(cid, cid.upper())
        profile_name = self._resolve_profile_name_for_game(cid, gid)
        if saved_profile and profile_name in ("Sin perfil configurado", "Sin perfil calibrado aún"):
            profile_name = saved_profile

        self.lbl_continue_eyebrow.setText(eyebrow)
        self.lbl_continue_title.setText(title)
        self.lbl_continue_meta.setText(f"{cname}  ·  Configuración activa: {profile_name}")
        self.lbl_continue_icon.setPixmap(
            render_console_silhouette_pixmap(cid, width=54, height=34, color=COLORS["accent"])
        )

    def _decode_game_key(
        self,
        gkey: str,
        *,
        default_console: str = "",
        explicit_title: str = "",
    ) -> tuple[str, str, str]:
        raw = str(gkey or "").strip()
        low = raw.lower()
        for desc in MINIGAME_CATALOG:
            if desc.score_key.lower() == low or desc.id.lower() == low:
                return "prototipo", desc.id, desc.title
        if "::" in raw:
            cpart, gpart = raw.split("::", 1)
            return self._decode_game_key(
                gpart, default_console=cpart.strip().lower(), explicit_title=explicit_title
            )
        if low.startswith("retroarch_"):
            parts = raw.split("_", 2)
            if len(parts) == 3:
                cid = parts[1].lower()
                raw_title = parts[2]
                return cid, f"rom:{raw_title.lower()}", format_rom_title(explicit_title or raw_title)
        if low.startswith("rom:"):
            stem = raw[4:]
            if default_console in RETRO_CONSOLE_IDS:
                return default_console, f"rom:{stem.lower()}", format_rom_title(explicit_title or stem)
            for cid, roms in self._roms_by_console.items():
                for rom in roms:
                    if rom.title.lower() == stem.lower():
                        return cid, f"rom:{rom.title.lower()}", format_rom_title(rom.title)
            return "nes", f"rom:{stem.lower()}", format_rom_title(explicit_title or stem)
        if default_console in RETRO_CONSOLE_IDS:
            return default_console, f"rom:{low}", format_rom_title(explicit_title or raw)
        rec = MINIGAME_CATALOG[0]
        return "prototipo", rec.id, rec.title

    def set_library(self, library: ConfigurationLibrary, account_id: str = "default") -> None:
        if account_id != self._account_id:
            self._recent_played = None
        self._library = library
        self._account_id = account_id
        self.refresh_favorites()
        self._refresh_continue_card()

    def set_environment_warning(self, message: Optional[str]) -> None:
        if message:
            self.lbl_env_banner.setText(message)
            self.env_banner.show()
        else:
            self.env_banner.hide()

    def set_console_general_status(
        self,
        status_map: Mapping[str, bool],
        gesture_labels_by_console: Optional[Mapping[str, Mapping[str, str]]] = None,
    ) -> None:
        self._general_status = dict(status_map)
        if gesture_labels_by_console is not None:
            self._gesture_labels_by_console = {
                cid: dict(lbls) for cid, lbls in gesture_labels_by_console.items()
            }
        for cid, card in self._console_cards.items():
            card.update_status(
                configured=bool(status_map.get(cid, False)),
                local_roms=self._roms_by_console.get(cid, ()),
                gesture_labels=self._gesture_labels_by_console.get(cid, {}),
            )
        has_proto = bool(status_map.get("prototipo", False))
        self._lbl_proto_status.setText("Configurada" if has_proto else "Sin configurar")
        self._lbl_proto_status.setStyleSheet(tag_stylesheet("ok" if has_proto else "no"))
        self.lbl_proto_sub.setText("6 entradas: 4 direcciones, A y Start")
        self._refresh_continue_card()

    def update_retroarch_summary(
        self, _status: RetroArchStatus, roms_by_console: dict[str, list[RomEntry]]
    ) -> None:
        self._roms_by_console = {
            cid: list(roms_by_console.get(cid, [])) for cid in RETRO_CONSOLE_IDS
        }
        for cid, card in self._console_cards.items():
            card.update_status(
                configured=bool(self._general_status.get(cid, False)),
                local_roms=self._roms_by_console.get(cid, ()),
                gesture_labels=self._gesture_labels_by_console.get(cid, {}),
            )
        self._refresh_continue_card()

    def _refresh_minigame_cards_activity(self) -> None:
        activity_by_game, _ = collect_activity_index(
            self.score_store, self._account_id, self._roms_by_console
        )
        for desc in MINIGAME_CATALOG:
            card = self._minigame_cards.get(desc.id)
            if card is not None:
                last_ts, sess = activity_by_game.get(("prototipo", desc.id), (0.0, 0))
                card.set_activity_text(
                    format_activity_metadata(last_ts if last_ts > 0 else None, sess)
                )

    def refresh_favorites(self) -> None:
        self._refresh_minigame_cards_activity()
        if self._library is None:
            return
        for desc in MINIGAME_CATALOG:
            card = self._minigame_cards.get(desc.id)
            if card is not None:
                card.set_favorite(self._library.is_favorite("prototipo", desc.id))
        self._refresh_continue_card()

    def _on_fav_clicked(self, console_id: str, game_id: str) -> None:
        self.favorite_toggled.emit(console_id, game_id)
        self.refresh_favorites()
