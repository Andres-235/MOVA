"""Vista Consolas fiel a design_reference.html."""

from __future__ import annotations

from typing import Mapping, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from emulator.retroarch import RETRO_CONSOLE_IDS, RomEntry
from ui.widgets.console_card import ConsoleCard


class ConsolesView(QWidget):
    """Cuadrícula de las 5 plataformas (4 consolas retro + Control cuadrado)."""

    open_console_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._cards: dict[str, ConsoleCard] = {}
        self._roms_by_console: dict[str, list[RomEntry]] = {cid: [] for cid in RETRO_CONSOLE_IDS}
        self._general_status: dict[str, bool] = {}
        self._gesture_labels_by_console: dict[str, dict[str, str]] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
        root = QVBoxLayout(content)
        root.setContentsMargins(32, 28, 32, 32)
        root.setSpacing(14)

        lbl_h = QLabel("Consolas", content)
        lbl_h.setProperty("role", "hero")
        root.addWidget(lbl_h)

        lbl_sub = QLabel("Cada consola guarda su propia configuración de gestos.", content)
        lbl_sub.setProperty("role", "subtitle")
        root.addWidget(lbl_sub)

        grid = QGridLayout()
        grid.setSpacing(16)
        order = ("atari2600", "nes", "snes", "genesis", "prototipo")
        for idx, cid in enumerate(order):
            card = ConsoleCard(cid, configured=False, parent=content)
            card.clicked.connect(self.open_console_requested.emit)
            self._cards[cid] = card
            grid.addWidget(card, idx // 4, idx % 4)
        root.addLayout(grid)
        root.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll)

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
        for cid, card in self._cards.items():
            card.update_status(
                configured=bool(status_map.get(cid, False)),
                local_roms=self._roms_by_console.get(cid, ()),
                gesture_labels=self._gesture_labels_by_console.get(cid, {}),
            )

    def update_roms(self, roms_by_console: dict[str, list[RomEntry]]) -> None:
        self._roms_by_console = {
            cid: list(roms_by_console.get(cid, [])) for cid in RETRO_CONSOLE_IDS
        }
        for cid, card in self._cards.items():
            card.update_status(
                configured=bool(self._general_status.get(cid, False)),
                local_roms=self._roms_by_console.get(cid, ()),
                gesture_labels=self._gesture_labels_by_console.get(cid, {}),
            )
