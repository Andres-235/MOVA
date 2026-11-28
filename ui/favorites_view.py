"""Vista Favoritos fiel a design_reference.html conectada a ConfigurationLibrary."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from catalog.catalogo import ALL_CONSOLE_IDS, get_console_catalog
from emulator.retroarch import RETRO_CONSOLE_IDS, RomEntry
from games import MINIGAME_CATALOG
from recognition.library import ConfigurationLibrary
from ui.theme.layout import (
    CONSOLE_DISPLAY_TITLES,
    LAYOUT,
    format_rom_title,
    style_scroll_area,
)
from ui.widgets.console_card import GameCoverCard


class FavoritesView(QWidget):
    """Muestra todos los juegos marcados como favoritos por el usuario activo."""

    open_game_requested = Signal(str, str)  # (console_id, game_id)
    favorite_toggled = Signal(str, str)     # (console_id, game_id)

    def __init__(
        self,
        library: Optional[ConfigurationLibrary] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._library = library
        self._roms_by_console: dict[str, list[RomEntry]] = {cid: [] for cid in RETRO_CONSOLE_IDS}
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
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

        lbl_h = QLabel("Favoritos", container)
        lbl_h.setProperty("role", "hero")
        cv.addWidget(lbl_h)

        self.lbl_empty = QLabel("Marca juegos con ♡ para tenerlos aquí.", container)
        self.lbl_empty.setProperty("role", "subtitle")
        cv.addWidget(self.lbl_empty)

        self._grid_host = QWidget(container)
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(14)
        cv.addWidget(self._grid_host)

        center_row.addWidget(container, stretch=1000)
        center_row.addStretch(1)
        root.addLayout(center_row)
        root.addStretch(1)

        scroll.setWidget(content)
        style_scroll_area(scroll, content)
        outer.addWidget(scroll)
        self.refresh()

    def set_library(self, library: ConfigurationLibrary) -> None:
        self._library = library
        self.refresh()

    def update_roms(self, roms_by_console: dict[str, list[RomEntry]]) -> None:
        self._roms_by_console = {
            cid: list(roms_by_console.get(cid, [])) for cid in RETRO_CONSOLE_IDS
        }
        self.refresh()

    def _on_fav_clicked(self, console_id: str, game_id: str) -> None:
        self.favorite_toggled.emit(console_id, game_id)
        self.refresh()

    def _resolve_title(self, console_id: str, game_id: str) -> str:
        if console_id == "prototipo":
            for d in MINIGAME_CATALOG:
                if d.id == game_id:
                    return d.title
        else:
            for rom in self._roms_by_console.get(console_id, []):
                if f"rom:{rom.title.lower()}" == game_id:
                    return format_rom_title(rom.title)
            for entry in get_console_catalog(console_id):
                if entry.id == game_id:
                    return entry.title
        if game_id.startswith("rom:"):
            return format_rom_title(game_id[4:])
        return format_rom_title(game_id) if console_id != "prototipo" else game_id

    def refresh(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

        fav_items: list[tuple[str, str, str]] = []
        if self._library is not None:
            state = self._library._load_state()
            fav_map: dict[str, list[str]] = state.get("favorites", {})
            for cid in ALL_CONSOLE_IDS:
                for gid in fav_map.get(cid, []):
                    fav_items.append((cid, str(gid), self._resolve_title(cid, str(gid))))

        self.lbl_empty.setVisible(len(fav_items) == 0)
        for idx, (cid, gid, title) in enumerate(fav_items):
            card = GameCoverCard(
                console_id=cid,
                game_id=gid,
                title=title,
                status_label=CONSOLE_DISPLAY_TITLES.get(cid, cid),
                status_kind="ac",
                color_index=idx,
                is_favorite=True,
                parent=self._grid_host,
            )
            card.clicked.connect(self.open_game_requested.emit)
            card.favorite_clicked.connect(self._on_fav_clicked)
            self._grid.addWidget(card, idx // 4, idx % 4)
