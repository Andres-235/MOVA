"""Vista Inicio (`Mis consolas`) fiel a design_reference.html con backend real."""

from __future__ import annotations

from typing import Mapping, Optional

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

from catalog.catalogo import get_console_catalog
from emulator.retroarch import RETRO_CONSOLE_IDS, RetroArchStatus, RomEntry
from games import MINIGAME_CATALOG, ScoreStore
from recognition.library import ConfigurationLibrary
from ui.theme.layout import (
    COLORS,
    CONSOLE_DISPLAY_TITLES,
    CONSOLE_ROM_EXTENSIONS,
    tag_stylesheet,
)
from ui.widgets.console_card import ConsoleCard, GameCoverCard


class _ClickablePanel(QFrame):
    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class HomeView(QWidget):
    """Pantalla de inicio: 4 consolas con degradados, Control cuadrado, 5 Minijuegos y ROMs locales."""

    open_console_requested = Signal(str)       # console_id
    open_game_requested = Signal(str, str)     # (console_id, game_id)
    favorite_toggled = Signal(str, str)        # (console_id, game_id)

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
        self._console_cards: dict[str, ConsoleCard] = {}
        self._minigame_cards: dict[str, GameCoverCard] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
        self._content = content
        root = QVBoxLayout(content)
        root.setContentsMargins(32, 28, 32, 32)
        root.setSpacing(14)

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

        # Cabecera «Mis consolas»
        lbl_hero = QLabel("Mis consolas")
        lbl_hero.setProperty("role", "hero")
        root.addWidget(lbl_hero)

        lbl_sub = QLabel("Elige una consola para explorar sus juegos.")
        lbl_sub.setProperty("role", "subtitle")
        root.addWidget(lbl_sub)

        # 1. Las 4 tarjetas de consolas con sus degradados exactos
        con_grid = QGridLayout()
        con_grid.setSpacing(16)
        for idx, cid in enumerate(("atari2600", "nes", "snes", "genesis")):
            card = ConsoleCard(cid, configured=False, parent=content)
            card.clicked.connect(self.open_console_requested.emit)
            self._console_cards[cid] = card
            con_grid.addWidget(card, 0, idx)
        root.addLayout(con_grid)

        # 2. Control de prueba — Control cuadrado
        lbl_proto_sec = QLabel("Control de prueba")
        lbl_proto_sec.setProperty("role", "section")
        lbl_proto_sec.setContentsMargins(0, 18, 0, 0)
        root.addWidget(lbl_proto_sec)

        proto_row = QHBoxLayout()
        self.proto_card = _ClickablePanel(content)
        self.proto_card.setObjectName("protoCard")
        self.proto_card.setMinimumWidth(600)
        self.proto_card.setMaximumWidth(780)
        self.proto_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.proto_card.setStyleSheet(
            f"QFrame#protoCard {{ background-color: {COLORS['bg_surface']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 14px; }} "
            f"QFrame#protoCard:hover {{ border-color: {COLORS['accent']}; }}"
        )
        self.proto_card.clicked.connect(lambda: self.open_console_requested.emit("prototipo"))
        pv = QHBoxLayout(self.proto_card)
        pv.setContentsMargins(18, 16, 18, 16)
        pv.setSpacing(14)

        lbl_plus = QLabel("✚", self.proto_card)
        lbl_plus.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        lbl_plus.setStyleSheet(
            "font-size: 30px; font-weight: 800; color: #30d158; background: transparent; border: none;"
        )
        pv.addWidget(lbl_plus)

        p_txt = QVBoxLayout()
        p_txt.setSpacing(3)
        p_name = QLabel("Control cuadrado", self.proto_card)
        p_name.setStyleSheet(
            f"font-size: 16px; font-weight: 700; color: {COLORS['text_primary']}; border: none;"
        )
        p_txt.addWidget(p_name)
        self.lbl_proto_sub = QLabel("4 direcciones + A + Start · 5 minijuegos", self.proto_card)
        self.lbl_proto_sub.setWordWrap(True)
        self.lbl_proto_sub.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.lbl_proto_sub.setStyleSheet(
            f"font-family: 'Segoe UI', Arial, sans-serif; font-size: 12.5px; "
            f"color: {COLORS['text_muted']}; border: none;"
        )
        p_txt.addWidget(self.lbl_proto_sub)
        pv.addLayout(p_txt, stretch=1)

        self.badge_proto = QLabel("Prototipo", self.proto_card)
        self.badge_proto.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.badge_proto.setStyleSheet(tag_stylesheet("ac"))
        pv.addWidget(self.badge_proto, alignment=Qt.AlignVCenter)
        proto_row.addWidget(self.proto_card)
        proto_row.addStretch()
        root.addLayout(proto_row)

        # 3. Minijuegos (cuadrícula de los 5 Minijuegos propios)
        lbl_mini_sec = QLabel("Minijuegos")
        lbl_mini_sec.setProperty("role", "section")
        lbl_mini_sec.setContentsMargins(0, 18, 0, 0)
        root.addWidget(lbl_mini_sec)

        lbl_mini_sub = QLabel(
            "Los 5 juegos propios de MOVA. Se controlan con el control cuadrado y también con el teclado."
        )
        lbl_mini_sub.setProperty("role", "subtitle")
        root.addWidget(lbl_mini_sub)

        mini_grid = QGridLayout()
        mini_grid.setSpacing(14)
        for idx, desc in enumerate(MINIGAME_CATALOG):
            card = GameCoverCard(
                console_id="prototipo",
                game_id=desc.id,
                title=desc.title,
                status_label="Probado y aprobado",
                status_kind="ok",
                color_index=idx,
                is_favorite=False,
                parent=content,
            )
            card.clicked.connect(self.open_game_requested.emit)
            card.favorite_clicked.connect(self._on_fav_clicked)
            self._minigame_cards[desc.id] = card
            mini_grid.addWidget(card, 0, idx)
        root.addLayout(mini_grid)

        # 4. Tus ROMs por consola (resumen real por consola)
        lbl_roms_sec = QLabel("Tus ROMs por consola")
        lbl_roms_sec.setProperty("role", "section")
        lbl_roms_sec.setContentsMargins(0, 18, 0, 0)
        root.addWidget(lbl_roms_sec)

        lbl_roms_sub = QLabel(
            "Lo que hay en tu carpeta de ROMs y en qué estado está cada título."
        )
        lbl_roms_sub.setProperty("role", "subtitle")
        root.addWidget(lbl_roms_sub)

        self.roms_grid = QGridLayout()
        self.roms_grid.setSpacing(16)
        root.addLayout(self.roms_grid)

        lbl_tip = QLabel(
            "Usa «catálogo» para ver los juegos disponibles en cada consola y el icono 🎮 para inspeccionar sus entradas."
        )
        lbl_tip.setProperty("role", "muted")
        lbl_tip.setContentsMargins(0, 8, 0, 0)
        root.addWidget(lbl_tip)
        root.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        self._rebuild_roms_summary()

    def set_library(self, library: ConfigurationLibrary, account_id: str = "default") -> None:
        self._library = library
        self._account_id = account_id
        self.refresh_favorites()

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
        self.lbl_proto_sub.setText(
            "4 direcciones + A + Start · 5 minijuegos"
            + (" · configurada" if has_proto else "")
        )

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
        self._rebuild_roms_summary()

    def refresh_favorites(self) -> None:
        if self._library is None:
            return
        for desc in MINIGAME_CATALOG:
            card = self._minigame_cards.get(desc.id)
            if card is not None:
                card.set_favorite(self._library.is_favorite("prototipo", desc.id))

    def _on_fav_clicked(self, console_id: str, game_id: str) -> None:
        self.favorite_toggled.emit(console_id, game_id)
        self.refresh_favorites()

    def _rebuild_roms_summary(self) -> None:
        while self.roms_grid.count():
            item = self.roms_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

        for idx, cid in enumerate(("atari2600", "nes", "snes", "genesis")):
            panel = QFrame(self._content)
            panel.setProperty("panel", True)
            pv = QVBoxLayout(panel)
            pv.setContentsMargins(16, 14, 16, 14)
            pv.setSpacing(8)

            local_roms = self._roms_by_console.get(cid, [])
            ref_entries = get_console_catalog(cid)

            hdr = QHBoxLayout()
            lbl_name = QLabel(CONSOLE_DISPLAY_TITLES[cid])
            lbl_name.setStyleSheet(
                f"font-size: 15px; font-weight: 700; color: {COLORS['text_primary']}; border: none;"
            )
            hdr.addWidget(lbl_name)
            hdr.addStretch()

            count_badge = QLabel(
                f"{len(local_roms)} ROM{'s' if len(local_roms) != 1 else ''} local{'es' if len(local_roms) != 1 else ''}"
            )
            count_badge.setStyleSheet(tag_stylesheet("ok" if local_roms else "no"))
            hdr.addWidget(count_badge)
            pv.addLayout(hdr)

            ext_label = CONSOLE_ROM_EXTENSIONS[cid]
            if local_roms:
                for rom in local_roms[:6]:
                    row_btn = QPushButton(f"  {rom.title}")
                    row_btn.setCursor(Qt.PointingHandCursor)
                    row_btn.setStyleSheet(
                        f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
                        f"color: {COLORS['text_primary']}; border: 1px solid transparent; "
                        "border-radius: 10px; padding: 8px 12px; text-align: left; font-size: 13px; } "
                        f"QPushButton:hover {{ border-color: {COLORS['accent']}; }}"
                    )
                    gid = f"rom:{rom.title.lower()}"
                    row_btn.setToolTip(f"{rom.path} · {rom.verification_status}")
                    row_btn.clicked.connect(
                        lambda _chk, c=cid, g=gid: self.open_game_requested.emit(c, g)
                    )
                    pv.addWidget(row_btn)
            else:
                empty = QLabel(
                    f"Sin ROMs .{ext_label.lower()} locales aún · {len(ref_entries)} títulos de referencia disponibles."
                )
                empty.setWordWrap(True)
                empty.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12.5px; border: none;")
                pv.addWidget(empty)

                btn_open = QPushButton(f"Explorar {CONSOLE_DISPLAY_TITLES[cid]} →")
                btn_open.setProperty("variant", "ghost")
                btn_open.setCursor(Qt.PointingHandCursor)
                btn_open.clicked.connect(lambda _chk, c=cid: self.open_console_requested.emit(c))
                pv.addWidget(btn_open)

            pv.addStretch(1)
            self.roms_grid.addWidget(panel, idx // 2, idx % 2)
