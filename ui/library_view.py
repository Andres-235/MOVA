"""Vista Biblioteca: juegos de todas las consolas con nombres legibles y semántica de colores."""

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
    QSizePolicy,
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
    format_rom_title,
    style_scroll_area,
    tag_stylesheet,
)
from ui.widgets.console_card import GameCoverCard


def _rom_status_badge(verification_status: object) -> tuple[str, str]:
    """Devuelve `(etiqueta, kind)` con semántica estricta (`ok` verde, `no` ámbar, `in` rojo)."""
    raw = str(verification_status or "").strip().lower()
    if "incompat" in raw:
        return "Incompatible", "in"
    if "no verif" in raw or "sin probar" in raw:
        return "Sin probar", "no"
    return "ROM local", "ok"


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
        self._console_jump_btns: dict[str, QPushButton] = {}
        self._selected_console: str = "prototipo"
        self._section_title_labels: list[QLabel] = []
        self._section_badges: list[tuple[QLabel, str]] = []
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

        center_row = QHBoxLayout()
        center_row.setContentsMargins(0, 0, 0, 0)
        center_row.addStretch(1)

        container = QWidget(self._content)
        self._container = container
        container.setMaximumWidth(1200)
        container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        cv = QVBoxLayout(container)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(14)

        lbl_h = QLabel("Biblioteca", container)
        lbl_h.setProperty("role", "hero")
        cv.addWidget(lbl_h)

        lbl_sub = QLabel(
            "Juegos jugables de todas las consolas, separados por plataforma.", container
        )
        lbl_sub.setProperty("role", "subtitle")
        cv.addWidget(lbl_sub)

        # Píldoras de salto rápido por consola
        jump_row = QHBoxLayout()
        jump_row.setSpacing(8)
        for cid in ("prototipo", "atari2600", "nes", "snes", "genesis"):
            btn = QPushButton(f"●  {CONSOLE_DISPLAY_TITLES[cid]}", container)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _chk, c=cid: self._scroll_to_console(c))
            self._console_jump_btns[cid] = btn
            jump_row.addWidget(btn)
        jump_row.addStretch()
        cv.addLayout(jump_row)
        self._apply_console_tab_styles()

        self._sections_layout = QVBoxLayout()
        self._sections_layout.setSpacing(24)
        cv.addLayout(self._sections_layout)

        center_row.addWidget(container, stretch=1000)
        center_row.addStretch(1)
        root.addLayout(center_row)
        root.addStretch(1)

        self.scroll.setWidget(self._content)
        style_scroll_area(self.scroll, self._content)
        outer.addWidget(self.scroll)
        self.refresh()

    def _apply_console_tab_styles(self) -> None:
        selected_css = (
            f"QPushButton {{ background-color: {COLORS['accent']}; "
            f"color: {COLORS['text_on_accent']}; border: 2px solid {COLORS['accent']}; "
            "border-radius: 99px; padding: 6px 14px; font-size: 13px; font-weight: 700; } "
            f"QPushButton:hover {{ background-color: {COLORS['accent_hover']}; "
            f"border-color: {COLORS['accent_hover']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['primary_focus_border']}; }}"
        )
        idle_css = (
            f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
            f"color: {COLORS['text_primary']}; border: 1px solid {COLORS['border']}; "
            "border-radius: 99px; padding: 6px 14px; font-size: 13px; font-weight: 600; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_card_hover']}; "
            f"border-color: {COLORS['accent']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        for cid, btn in self._console_jump_btns.items():
            is_sel = cid == self._selected_console
            btn.setChecked(is_sel)
            btn.setStyleSheet(selected_css if is_sel else idle_css)

    def apply_theme(self) -> None:
        style_scroll_area(self.scroll, self._content)
        self._apply_console_tab_styles()
        for lbl_c in self._section_title_labels:
            lbl_c.setStyleSheet(
                f"font-size: 16.5px; font-weight: 700; color: {COLORS['text_primary']};"
            )
        for badge, kind in self._section_badges:
            badge.setStyleSheet(tag_stylesheet(kind))

    def set_library(self, library: ConfigurationLibrary) -> None:
        self._library = library
        self.refresh()

    def update_roms(self, roms_by_console: dict[str, list[RomEntry]]) -> None:
        self._roms_by_console = {
            cid: list(roms_by_console.get(cid, [])) for cid in RETRO_CONSOLE_IDS
        }
        self.refresh()

    def _scroll_to_console(self, console_id: str) -> None:
        self._selected_console = console_id
        self._apply_console_tab_styles()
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
        self._section_title_labels.clear()
        self._section_badges.clear()

        for cid in ("prototipo", "atari2600", "nes", "snes", "genesis"):
            sec = QWidget(self._container)
            sv = QVBoxLayout(sec)
            sv.setContentsMargins(0, 8, 0, 0)
            sv.setSpacing(12)

            items: list[tuple[str, str, str, str]] = []  # (game_id, display_title, status_label, status_kind)
            if cid == "prototipo":
                for d in MINIGAME_CATALOG:
                    items.append((d.id, d.title, "Probado y aprobado", "ok"))
            else:
                for rom in self._roms_by_console.get(cid, []):
                    lbl, kind = _rom_status_badge(rom.verification_status)
                    # Mantiene el game_id interno `rom:<stem>` intacto para lanzar el juego
                    items.append((f"rom:{rom.title.lower()}", format_rom_title(rom.title), lbl, kind))
                for cat in get_console_catalog(cid):
                    if cat.status == VerificationStatus.PROBADO_Y_APROBADO:
                        items.append((cat.id, cat.title, "Probado y aprobado", "ok"))
                    elif cat.status == VerificationStatus.NO_VERIFICADO:
                        items.append((cat.id, cat.title, "Sin probar", "no"))
                    # Los incompatibles del catálogo de referencia se excluyen de juegos jugables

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

            lbl_c = QLabel(CONSOLE_DISPLAY_TITLES[cid], sec)
            lbl_c.setStyleSheet(
                f"font-size: 16.5px; font-weight: 700; color: {COLORS['text_primary']};"
            )
            self._section_title_labels.append(lbl_c)
            hdr.addWidget(lbl_c)

            ok_n = sum(1 for _, _, _, k in items if k == "ok")
            badge_kind = "ok" if ok_n else "no"
            badge = QLabel(f"{ok_n}/{len(items)} listos", sec)
            badge.setStyleSheet(tag_stylesheet(badge_kind))
            self._section_badges.append((badge, badge_kind))
            hdr.addWidget(badge)
            hdr.addStretch()

            lbl_n = QLabel(f"{len(items)} juego{'s' if len(items) != 1 else ''}", sec)
            lbl_n.setProperty("role", "muted")
            hdr.addWidget(lbl_n)
            sv.addLayout(hdr)

            grid = QGridLayout()
            grid.setSpacing(14)
            for col in range(4):
                grid.setColumnStretch(col, 1)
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
