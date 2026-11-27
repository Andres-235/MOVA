"""Barra superior compacta de cambio rápido de consola (píldoras clicables, B3, B6)."""

from __future__ import annotations

from typing import Mapping, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from catalog.catalogo import ALL_CONSOLE_IDS, CONSOLE_PILL_LABELS


class ConsoleQuickBar(QFrame):
    """Barra compacta con píldoras clicables para cambiar rápidamente de consola activa."""

    console_selected = Signal(str)  # "prototipo" | "atari2600" | "nes" | "snes" | "genesis"

    def __init__(
        self,
        active_console: str = "prototipo",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("panel", True)
        self.setStyleSheet(
            "QFrame[panel='true'] { background-color: #161a22; "
            "border: 1px solid #262c39; border-radius: 14px; }"
        )
        self._active_console: str = active_console
        self._general_status: dict[str, bool] = {cid: False for cid in ALL_CONSOLE_IDS}
        self._buttons: dict[str, QPushButton] = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(6)

        lbl = QLabel("Consola:")
        lbl.setStyleSheet("color: #8b93a4; font-weight: 700; font-size: 12px; padding-right: 4px; border: none;")
        layout.addWidget(lbl)

        for cid in ALL_CONSOLE_IDS:
            btn = QPushButton(CONSOLE_PILL_LABELS[cid])
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _chk, c=cid: self._on_pill_clicked(c))
            self._buttons[cid] = btn
            layout.addWidget(btn)

        layout.addStretch()
        self._refresh_styles()

    @property
    def active_console(self) -> str:
        return self._active_console

    def pill_buttons(self) -> dict[str, QPushButton]:
        return dict(self._buttons)

    def set_active_console(self, console_id: str) -> None:
        cid = console_id.strip().lower()
        if cid not in self._buttons:
            return
        self._active_console = cid
        self._refresh_styles()

    def set_general_status(self, status_by_console: Mapping[str, bool]) -> None:
        """Actualiza el indicador visual de si cada consola tiene su Configuración General."""
        for cid in ALL_CONSOLE_IDS:
            if cid in status_by_console:
                self._general_status[cid] = bool(status_by_console[cid])
        self._refresh_styles()

    def _on_pill_clicked(self, console_id: str) -> None:
        self._refresh_styles()
        self.console_selected.emit(console_id)

    def _refresh_styles(self) -> None:
        for cid, btn in self._buttons.items():
            active = cid == self._active_console
            has_gen = self._general_status.get(cid, False)
            marker = "✓" if has_gen else "•"
            base_label = CONSOLE_PILL_LABELS[cid]
            btn.blockSignals(True)
            btn.setChecked(active)
            btn.setText(f"{marker} {base_label}")
            btn.setToolTip(
                f"{base_label} — Configuración General lista"
                if has_gen
                else f"{base_label} — Requiere crear su Configuración General al jugar con gestos"
            )
            btn.blockSignals(False)

            if active:
                btn.setStyleSheet(
                    "QPushButton { background-color: #0a84ff; color: #ffffff; "
                    "border: 1px solid #0a84ff; border-radius: 16px; "
                    "padding: 6px 14px; font-size: 12px; font-weight: 700; }"
                )
            elif has_gen:
                btn.setStyleSheet(
                    "QPushButton { background-color: #1f2430; color: #30d158; "
                    "border: 1px solid rgba(48, 209, 88, 0.45); border-radius: 16px; "
                    "padding: 6px 14px; font-size: 12px; font-weight: 600; } "
                    "QPushButton:hover { background-color: #252b39; border-color: #0a84ff; color: #eef0f5; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background-color: #1f2430; color: #8b93a4; "
                    "border: 1px solid transparent; border-radius: 16px; "
                    "padding: 6px 14px; font-size: 12px; font-weight: 600; } "
                    "QPushButton:hover { background-color: #252b39; border-color: #0a84ff; color: #eef0f5; }"
                )
