"""Vista Biblioteca: juegos de todas las consolas separados por plataforma (design_reference.html)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from catalog.catalogo import VerificationStatus, get_console_catalog
from emulator.retroarch import RETRO_CONSOLE_IDS, RomEntry
from games import MINIGAME_CATALOG
from recognition.library import ConfigurationLibrary
from ui.theme.layout import (
    COLORS,
    CONSOLE_DISPLAY_TITLES,
    CONSOLE_GRADIENTS,
    tag_stylesheet,
)
from ui.widgets.console_card import GameCoverCard


class LibraryView(QWidget):
    """Biblioteca unificada de juegos jugables agrupados por consola con salto rápido."""

    open_game_requested = Signal(str, str)     # (console_id, game_id)
    favorite_toggled = Signal(str, str)        # (console_id, game_id)

    def __init__(
        self,
        library: Optional[ConfigurationLibrary] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._library = library
        self._roms_by_console: dict[str, list[RomEntry]] = {cid: [] for cid in RETRO_CONSOLE_IDS}
        self._section_widgets: dict[str, QWidget] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self._content = QWidget(self.scroll)
        root = QVBoxLayout(self._content)
        root.setContentsMargins(32, 28, 32, 32)
        root.setSpacing(14)

        lbl_h = QLabel("Biblioteca")
        lbl_h.setProperty("role", "hero")
        root.addWidget(lbl_h)

        lbl_sub = QLabel("Juegos jugables de todas las consolas, separados por plataforma.")
        lbl_sub.setProperty("role", "subtitle")
        root.addWidget(lbl_sub)

        # Píldoras de salto rápido por consola (.libjump)
        jump_row = QHBoxLayout()
        jump_row.setSpacing(8)
        for cid in ("prototipo", "atari2600", "nes", "snes", "genesis"):
            g0, _ = CONSOLE_GRADIENTS[cid]
            btn = QPushButton(f"●  {CONSOLE_DISPLAY_TITLES[cid]}")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
                f"color: {COLORS['text_primary']}; border: 1px solid transparent; "
                "border-radius: 99px; padding: 6px 14px; font-size: 12.5px; font-weight: 600; } "
                f"QPushButton:hover {{ border-color: {COLORS['accent']}; }}"
            )
            btn.clicked.connect(lambda _chk, c=cid: self._scroll_to_console(c))
            jump_row.addWidget(btn)
        jump_row.addStretch()
        root.addLayout(jump_row)

        self._sections_layout = QVBoxLayout()
        self._sections_layout.setSpacing(24)
        root.addLayout(self._sections_layout)
        root.addStretch(1)

        self.scroll.setWidget(self._content)
        outer.addWidget(self.scroll)
        self.refresh()

    def set_library(self, library: ConfigurationLibrary) -> None:
        self._library = library
        self.refresh()

    def update_roms(self, roms_by_console: dict[str, list[RomEntry]]) -> None:
        self._roms_by_console = {
            cid: list(roms_by_console.get(cid, [])) for cid in RETRO_CONSOLE_IDS
        }
        self.refresh()

    def _scroll_to_console(self, console_id: str) -> None:
        w = self._section_widgets.get(console_id)
        if w is not None:
            self.scroll.ensureWidgetVisible(w, 0, 40)

    def _on_fav_clicked(self, console_id: str, game_id: str) -> None:
        self.favorite_toggled.emit(console_id, game_id)
        self.refresh()

    def refresh(self) -> None:
        while self._sections_layout.count():
            item = self._sections_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._section_widgets.clear()

        for cid in ("prototipo", "atari2600", "nes", "snes", "genesis"):
            sec = QWidget(self._content)
            sv = QVBoxLayout(sec)
            sv.setContentsMargins(0, 8, 0, 0)
            sv.setSpacing(12)

            items: list[tuple[str, str, str, str]] = []  # (game_id, title, status_label, status_kind)
            if cid == "prototipo":
                for d in MINIGAME_CATALOG:
                    items.append((d.id, d.title, "Probado y aprobado", "ok"))
            else:
                for rom in self._roms_by_console.get(cid, []):
                    items.append((f"rom:{rom.title.lower()}", rom.title, "ROM local", "ok"))
                for cat in get_console_catalog(cid):
                    if cat.status != VerificationStatus.INCOMPATIBLE:
                        lbl = "Probado" if cat.status == VerificationStatus.PROBADO_Y_APROBADO else "Sin probar"
                        kind = "ok" if cat.status == VerificationStatus.PROBADO_Y_APROBADO else "no"
                        items.append((cat.id, cat.title, lbl, kind))

            g0, g1 = CONSOLE_GRADIENTS[cid]
            hdr = QHBoxLayout()
            hdr.setSpacing(10)

            bar = QFrame(sec)
            bar.setFixedSize(4, 22)
            bar.setStyleSheet(
                f"background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {g0}, stop:1 {g1}); "
                "border-radius: 2px; border: none;"
            )
            hdr.addWidget(bar)

            lbl_c = QLabel(CONSOLE_DISPLAY_TITLES[cid])
            lbl_c.setStyleSheet(
                f"font-size: 16.5px; font-weight: 700; color: {COLORS['text_primary']};"
            )
            hdr.addWidget(lbl_c)

            ok_n = sum(1 for _, _, _, k in items if k == "ok")
            badge = QLabel(f"{ok_n}/{len(items)} listos")
            badge.setStyleSheet(tag_stylesheet("ok" if ok_n else "no"))
            hdr.addWidget(badge)
            hdr.addStretch()

            lbl_n = QLabel(f"{len(items)} juego{'s' if len(items) != 1 else ''}")
            lbl_n.setProperty("role", "muted")
            hdr.addWidget(lbl_n)
            sv.addLayout(hdr)

            grid = QGridLayout()
            grid.setSpacing(14)
            for idx, (gid, gtitle, slabel, skind) in enumerate(items):
                is_fav = (
                    self._library.is_favorite(cid, gid) if self._library is not None else False
                )
                card = GameCoverCard(
                    console_id=cid,
                    game_id=gid,
                    title=gtitle,
                    status_label=slabel,
                    status_kind=skind,
                    color_index=idx,
                    is_favorite=is_fav,
                    parent=sec,
                )
                card.clicked.connect(self.open_game_requested.emit)
                card.favorite_clicked.connect(self._on_fav_clicked)
                grid.addWidget(card, idx // 4, idx % 4)
            sv.addLayout(grid)

            self._sections_layout.addWidget(sec)
            self._section_widgets[cid] = sec
