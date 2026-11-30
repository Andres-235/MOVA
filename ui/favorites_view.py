"""Vista Favoritos: fila «Continuar jugando» sin duplicados, tarjetas fluidas ordenables y estado vacío."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from catalog.catalogo import ALL_CONSOLE_IDS, VerificationStatus, get_console_catalog
from emulator.retroarch import RETRO_CONSOLE_IDS, RomEntry
from games import MINIGAME_CATALOG, ScoreStore
from recognition.library import ConfigurationLibrary
from ui.library_view import (
    FlowCardLayout,
    GameLibraryCard,
    _rom_status_badge,
    collect_activity_index,
    format_activity_metadata,
    hex_to_rgba,
)
from ui.theme.layout import (
    COLORS,
    LAYOUT,
    format_rom_title,
    style_scroll_area,
)


class FavoritesView(QWidget):
    """Muestra historial reciente no favorito («Continuar jugando»), favoritos ordenables y estado vacío."""

    open_game_requested = Signal(str, str)  # (console_id, game_id)
    favorite_toggled = Signal(str, str)     # (console_id, game_id)
    explore_library_requested = Signal()

    def __init__(
        self,
        library: Optional[ConfigurationLibrary] = None,
        score_store: Optional[ScoreStore] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._library = library
        self._score_store = score_store
        self._account_id: str = "default"
        self._roms_by_console: dict[str, list[RomEntry]] = {cid: [] for cid in RETRO_CONSOLE_IDS}
        self._sort_mode: str = "recent"  # "recent" | "name"
        self._sort_btns: dict[str, QPushButton] = {}
        self._cards: list[GameLibraryCard] = []
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self._content = QWidget(self._scroll)
        root = QVBoxLayout(self._content)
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

        container = QWidget(self._content)
        self._container = container
        container.setMaximumWidth(LAYOUT.page_max_width)
        container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        cv = QVBoxLayout(container)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(14)

        lbl_h = QLabel("Favoritos", container)
        lbl_h.setProperty("role", "hero")
        lbl_h.setContentsMargins(0, 0, 0, 0)
        lbl_h.setIndent(0)
        cv.addWidget(lbl_h)

        lbl_sub = QLabel(
            "Accede rápido a tus partidas recientes y a los juegos que marcaste como favoritos.",
            container,
        )
        lbl_sub.setProperty("role", "subtitle")
        cv.addWidget(lbl_sub)

        # 1. Fila destacada «Continuar jugando» (solo juegos recientes NO marcados como favoritos)
        self._continue_section = QWidget(container)
        cs_lay = QVBoxLayout(self._continue_section)
        cs_lay.setContentsMargins(0, 4, 0, 6)
        cs_lay.setSpacing(10)

        lbl_continue_sec = QLabel("Continuar jugando", self._continue_section)
        lbl_continue_sec.setProperty("role", "section")
        cs_lay.addWidget(lbl_continue_sec)

        self._continue_host = QWidget(self._continue_section)
        self._continue_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._continue_flow = FlowCardLayout(self._continue_host, h_spacing=14, v_spacing=14)
        cs_lay.addWidget(self._continue_host)

        self._continue_section.hide()
        cv.addWidget(self._continue_section)

        # 2. Barra de sección + ordenación de favoritos (Recientes / Nombre A-Z)
        self._favs_header_wrap = QWidget(container)
        fh_lay = QHBoxLayout(self._favs_header_wrap)
        fh_lay.setContentsMargins(0, 6, 0, 0)
        fh_lay.setSpacing(10)

        self._lbl_favs_sec = QLabel("Tus favoritos", self._favs_header_wrap)
        self._lbl_favs_sec.setProperty("role", "section")
        fh_lay.addWidget(self._lbl_favs_sec)

        self._lbl_favs_count = QLabel("", self._favs_header_wrap)
        self._lbl_favs_count.setProperty("role", "muted")
        fh_lay.addWidget(self._lbl_favs_count)
        fh_lay.addStretch(1)

        lbl_sort = QLabel("Ordenar:", self._favs_header_wrap)
        lbl_sort.setProperty("role", "muted")
        fh_lay.addWidget(lbl_sort)

        for key, label in (("recent", "Recientes"), ("name", "Nombre A-Z")):
            btn = QPushButton(label, self._favs_header_wrap)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            btn.setMinimumHeight(36)
            btn.clicked.connect(lambda _chk, k=key: self._set_sort_mode(k))
            self._sort_btns[key] = btn
            fh_lay.addWidget(btn)

        cv.addWidget(self._favs_header_wrap)

        self._grid_host = QWidget(container)
        self._grid_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._grid = FlowCardLayout(self._grid_host, h_spacing=14, v_spacing=14)
        cv.addWidget(self._grid_host)

        # 3. Estado vacío con texto guía y botón para explorar Biblioteca
        self.empty_state_panel = QFrame(container)
        self.empty_state_panel.setObjectName("favoritesEmptyPanel")
        es_lay = QVBoxLayout(self.empty_state_panel)
        es_lay.setContentsMargins(32, 36, 32, 36)
        es_lay.setSpacing(12)
        es_lay.setAlignment(Qt.AlignCenter)

        self._lbl_empty_icon = QLabel("♡", self.empty_state_panel)
        self._lbl_empty_icon.setFixedSize(56, 56)
        self._lbl_empty_icon.setAlignment(Qt.AlignCenter)
        es_lay.addWidget(self._lbl_empty_icon, alignment=Qt.AlignCenter)

        self._lbl_empty_title = QLabel(
            "Todavía no tienes juegos favoritos", self.empty_state_panel
        )
        self._lbl_empty_title.setAlignment(Qt.AlignCenter)
        es_lay.addWidget(self._lbl_empty_title)

        self.lbl_empty = QLabel(
            "Marca juegos con ♡ en Biblioteca o Inicio para reunirlos aquí y abrirlos más rápido.",
            self.empty_state_panel,
        )
        self.lbl_empty.setAlignment(Qt.AlignCenter)
        self.lbl_empty.setWordWrap(True)
        es_lay.addWidget(self.lbl_empty)

        self.btn_explore_library = QPushButton("Explorar Biblioteca", self.empty_state_panel)
        self.btn_explore_library.setCursor(Qt.PointingHandCursor)
        self.btn_explore_library.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_explore_library.setMinimumHeight(44)
        self.btn_explore_library.setMinimumWidth(188)
        self.btn_explore_library.clicked.connect(self.explore_library_requested.emit)
        es_lay.addWidget(self.btn_explore_library, alignment=Qt.AlignCenter)

        cv.addWidget(self.empty_state_panel)

        center_row.addWidget(container, stretch=1000)
        center_row.addStretch(1)
        root.addLayout(center_row)
        root.addStretch(1)

        self._scroll.setWidget(self._content)
        style_scroll_area(self._scroll, self._content)
        outer.addWidget(self._scroll)

        self._apply_inline_styles()
        self.refresh()

    def _apply_inline_styles(self) -> None:
        accent_bg_soft = hex_to_rgba(COLORS["accent"], 0.15)
        accent_bg_hover = hex_to_rgba(COLORS["accent"], 0.22)
        accent_border_soft = hex_to_rgba(COLORS["accent"], 0.45)
        selected_css = (
            f"QPushButton {{ background-color: {accent_bg_soft}; "
            f"color: {COLORS['accent']}; border: 1px solid {accent_border_soft}; "
            "border-radius: 99px; padding: 6px 14px; font-size: 13px; font-weight: 700; } "
            f"QPushButton:hover {{ background-color: {accent_bg_hover}; "
            f"border-color: {COLORS['accent']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        idle_css = (
            f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
            f"color: {COLORS['text_primary']}; border: 1px solid {COLORS['border']}; "
            "border-radius: 99px; padding: 6px 14px; font-size: 13px; font-weight: 600; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_card_hover']}; "
            f"border-color: {COLORS['border_strong']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        for key, btn in self._sort_btns.items():
            is_sel = key == self._sort_mode
            btn.setChecked(is_sel)
            btn.setStyleSheet(selected_css if is_sel else idle_css)

        self.empty_state_panel.setStyleSheet(
            f"QFrame#favoritesEmptyPanel {{ background-color: {COLORS['bg_surface']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 16px; }}"
        )
        self._lbl_empty_icon.setStyleSheet(
            f"background-color: {COLORS['accent_soft']}; color: {COLORS['accent']}; "
            f"border: 1px solid {COLORS['accent']}; border-radius: 28px; "
            "font-size: 24px; font-weight: 700;"
        )
        self._lbl_empty_title.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 17px; font-weight: 700; "
            "border: none; background: transparent;"
        )
        self.lbl_empty.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 13.5px; font-weight: 500; "
            "border: none; background: transparent;"
        )
        self.btn_explore_library.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['accent']}; "
            f"color: {COLORS['text_on_accent']}; border: 2px solid {COLORS['accent']}; "
            "border-radius: 10px; padding: 8px 20px; font-size: 14px; font-weight: 700; "
            "min-height: 44px; } "
            f"QPushButton:hover {{ background-color: {COLORS['accent_hover']}; "
            f"border-color: {COLORS['accent_hover']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['primary_focus_border']}; }}"
        )

    def apply_theme(self) -> None:
        style_scroll_area(self._scroll, self._content)
        self._apply_inline_styles()
        for card in self._cards:
            card.apply_theme()

    def _set_sort_mode(self, mode: str) -> None:
        if mode not in ("recent", "name"):
            return
        self._sort_mode = mode
        self._apply_inline_styles()
        self.refresh()

    def set_library(
        self, library: ConfigurationLibrary, account_id: str = "default"
    ) -> None:
        self._library = library
        self._account_id = account_id or "default"
        self.refresh()

    def update_roms(self, roms_by_console: dict[str, list[RomEntry]]) -> None:
        self._roms_by_console = {
            cid: list(roms_by_console.get(cid, [])) for cid in RETRO_CONSOLE_IDS
        }
        self.refresh()

    def _on_fav_clicked(self, console_id: str, game_id: str) -> None:
        self.favorite_toggled.emit(console_id, game_id)
        self.refresh()

    def _resolve_game_info(
        self, console_id: str, game_id: str
    ) -> tuple[str, str, str, bool]:
        """Devuelve `(título, status_label, status_kind, playable)` para cualquier juego."""
        if console_id == "prototipo":
            for d in MINIGAME_CATALOG:
                if d.id == game_id:
                    return d.title, "Probado y aprobado", "ok", True
            return game_id, "Probado y aprobado", "ok", True

        for rom in self._roms_by_console.get(console_id, []):
            if f"rom:{rom.title.lower()}" == game_id:
                lbl, kind = _rom_status_badge(rom.verification_status)
                return format_rom_title(rom.title), lbl, kind, True

        for entry in get_console_catalog(console_id):
            if entry.id == game_id:
                if entry.status == VerificationStatus.PROBADO_Y_APROBADO:
                    return entry.title, "Probado y aprobado", "ok", False
                if entry.status == VerificationStatus.NO_VERIFICADO:
                    return entry.title, "Sin probar", "no", False
                return entry.title, "Incompatible", "in", False

        if game_id.startswith("rom:"):
            return format_rom_title(game_id[4:]), "Sin probar", "no", False
        return format_rom_title(game_id), "Sin probar", "no", False

    @staticmethod
    def _clear_layout(layout: QLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

    def refresh(self) -> None:
        self._clear_layout(self._continue_flow)
        self._clear_layout(self._grid)
        self._cards.clear()

        activity_by_game, recent_list = collect_activity_index(
            self._score_store, self._account_id, self._roms_by_console
        )

        # Conjunto exacto de favoritos para garantizar cero duplicados con «Continuar jugando»
        fav_keys: set[tuple[str, str]] = set()
        fav_items: list[tuple[int, float, int, str, str, str, str, str, bool]] = []
        if self._library is not None:
            state = self._library._load_state()
            fav_map: dict[str, list[str]] = state.get("favorites", {})
            order_idx = 0
            for cid in ALL_CONSOLE_IDS:
                for gid in fav_map.get(cid, []):
                    gid_s = str(gid)
                    fav_keys.add((cid, gid_s))
                    title, slabel, skind, playable = self._resolve_game_info(cid, gid_s)
                    ts, sess = activity_by_game.get((cid, gid_s), (0.0, 0))
                    fav_items.append(
                        (order_idx, ts, sess, cid, gid_s, title, slabel, skind, playable)
                    )
                    order_idx += 1

        # 1. Fila destacada «Continuar jugando»: excluye estrictamente cualquier favorito
        non_fav_recent = [
            item
            for item in recent_list
            if (item[1], item[2]) not in fav_keys
            and not (self._library is not None and self._library.is_favorite(item[1], item[2]))
        ]
        recent_to_show = non_fav_recent[:2]
        if recent_to_show:
            self._continue_section.show()
            for ts, cid, gid, fallback_title in recent_to_show:
                title, slabel, skind, playable = self._resolve_game_info(cid, gid)
                if not title:
                    title = fallback_title
                _, sess = activity_by_game.get((cid, gid), (ts, 1))
                act_text = format_activity_metadata(ts if ts > 0 else None, sess)
                card = GameLibraryCard(
                    console_id=cid,
                    game_id=gid,
                    title=title,
                    status_label=slabel,
                    status_kind=skind,
                    activity_text=act_text,
                    is_favorite=False,
                    playable=playable,
                    view_mode="grid",
                    parent=self._continue_host,
                )
                card.clicked.connect(self.open_game_requested.emit)
                card.favorite_clicked.connect(self._on_fav_clicked)
                self._cards.append(card)
                self._continue_flow.addWidget(card)
        else:
            self._continue_section.hide()

        # 2. Favoritos guardados (ordenables por Recientes o Nombre A-Z)
        if self._sort_mode == "name":
            fav_items.sort(key=lambda it: it[5].casefold())
        else:
            fav_items.sort(key=lambda it: (it[1], -it[0]), reverse=True)

        has_favs = len(fav_items) > 0
        self._favs_header_wrap.setVisible(has_favs)
        self._grid_host.setVisible(has_favs)
        self.empty_state_panel.setVisible(not has_favs)
        self.lbl_empty.setVisible(not has_favs)

        if has_favs:
            self._lbl_favs_count.setText(
                f"{len(fav_items)} juego{'s' if len(fav_items) != 1 else ''}"
            )
            for _ord, ts, sess, cid, gid, title, slabel, skind, playable in fav_items:
                act_text = format_activity_metadata(ts if ts > 0 else None, sess)
                card = GameLibraryCard(
                    console_id=cid,
                    game_id=gid,
                    title=title,
                    status_label=slabel,
                    status_kind=skind,
                    activity_text=act_text,
                    is_favorite=True,
                    playable=playable,
                    view_mode="grid",
                    parent=self._grid_host,
                )
                card.clicked.connect(self.open_game_requested.emit)
                card.favorite_clicked.connect(self._on_fav_clicked)
                self._cards.append(card)
                self._grid.addWidget(card)
