"""Tarjetas visuales reutilizables de consola (`.con`) y portada de juego (`.cov`)."""

from __future__ import annotations

from typing import Mapping, Optional, Sequence

from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from catalog.catalogo import VerificationStatus, get_console_catalog
from catalog.consolas import get_controller_profile
from emulator.retroarch import RomEntry
from ui.theme.layout import (
    COLORS,
    CONSOLE_DISPLAY_TITLES,
    CONSOLE_GRADIENTS,
    cover_gradient,
    format_rom_title,
    render_console_silhouette_pixmap,
    tag_stylesheet,
)
from ui.widgets.controller_diagram import ControllerDiagramWidget


class _ReadOnlyCatalogPopup(QDialog):
    """Ventana emergente informativa de solo lectura con juegos de la consola (R3.7, R3.8)."""

    def __init__(
        self,
        console_id: str,
        local_roms: Sequence[RomEntry] = (),
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        title = CONSOLE_DISPLAY_TITLES.get(console_id, console_id.upper())
        self.setWindowTitle(f"Catálogo — {title} (solo lectura)")
        self.setMinimumWidth(420)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(10)

        lbl_h = QLabel(f"Juegos de {title}")
        lbl_h.setProperty("role", "title")
        root.addWidget(lbl_h)

        lbl_sub = QLabel(
            "Vista informativa de solo lectura (R3.7). Selecciona la consola para abrir y jugar."
        )
        lbl_sub.setWordWrap(True)
        lbl_sub.setProperty("role", "subtitle")
        root.addWidget(lbl_sub)

        if local_roms:
            lbl_loc = QLabel(f"ROMs locales detectadas ({len(local_roms)}):")
            lbl_loc.setStyleSheet(f"color: {COLORS['accent']}; font-weight: 700; font-size: 12.5px;")
            root.addWidget(lbl_loc)
            for rom in local_roms[:8]:
                row = QLabel(
                    f"• {format_rom_title(rom.title)} ({rom.extension}) — {rom.verification_status}"
                )
                row.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 12.5px;")
                root.addWidget(row)

        ref = get_console_catalog(console_id)
        if ref:
            lbl_ref = QLabel(f"Catálogo de referencia ({len(ref)}):")
            lbl_ref.setStyleSheet(f"color: {COLORS['text_muted']}; font-weight: 700; font-size: 12.5px;")
            root.addWidget(lbl_ref)
            for entry in ref:
                icon = (
                    "✓"
                    if entry.status == VerificationStatus.PROBADO_Y_APROBADO
                    else ("•" if entry.status == VerificationStatus.NO_VERIFICADO else "✕")
                )
                row = QLabel(f"{icon}  {entry.title}  —  {entry.status.value}")
                row.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12.5px;")
                root.addWidget(row)

        btn_close = QPushButton("Cerrar")
        btn_close.setProperty("variant", "primary")
        btn_close.clicked.connect(self.accept)
        root.addWidget(btn_close, alignment=Qt.AlignRight)


class ControllerDiagramPopover(QFrame):
    """Popover visual flotante (hover sobre 🎮) que incrusta `ControllerDiagramWidget`."""

    def __init__(
        self,
        console_id: str,
        gesture_labels: Optional[Mapping[str, str]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setObjectName("controllerDiagramPopover")
        self.setStyleSheet(
            f"QFrame#controllerDiagramPopover {{ background-color: {COLORS['bg_surface']}; "
            f"border: 1.5px solid {COLORS['accent']}; border-radius: 14px; }}"
        )
        self.setMinimumWidth(540)
        self.setMaximumWidth(640)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(0)

        self.diagram = ControllerDiagramWidget(console_id=console_id, parent=self)
        self.diagram.set_console(console_id, gesture_labels=gesture_labels)
        root.addWidget(self.diagram)

        self.adjustSize()
        self.setVisible(False)

    def update_diagram(
        self,
        console_id: str,
        gesture_labels: Optional[Mapping[str, str]] = None,
    ) -> None:
        self.diagram.set_console(console_id, gesture_labels=gesture_labels)
        self.adjustSize()

    def show_near(self, anchor: QWidget) -> None:
        self.adjustSize()
        sz = self.sizeHint()
        w = max(self.width(), sz.width())
        h = max(self.height(), sz.height())

        anchor_br = anchor.mapToGlobal(QPoint(anchor.width(), anchor.height()))
        anchor_tl = anchor.mapToGlobal(QPoint(0, 0))

        # Posicionar preferentemente debajo y alineado al borde derecho del botón 🎮
        x = anchor_br.x() - w
        y = anchor_br.y() + 8

        screen = QGuiApplication.screenAt(anchor_tl) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if y + h > avail.bottom() - 8:
                y = anchor_tl.y() - h - 8
            x = max(avail.left() + 8, min(x, avail.right() - w - 8))
            y = max(avail.top() + 8, min(y, avail.bottom() - h - 8))

        self.move(x, y)
        self.show()
        self.raise_()


class _ControllerInfoPopup(QDialog):
    """Ventana emergente con la distribución del control de la consola (R3.6)."""

    def __init__(
        self,
        console_id: str,
        gesture_labels: Optional[Mapping[str, str]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        title = CONSOLE_DISPLAY_TITLES.get(console_id, console_id.upper())
        self.setWindowTitle(f"Distribución del control — {title}")
        self.setMinimumWidth(620)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)
        diag = ControllerDiagramWidget(console_id=console_id, parent=self)
        diag.set_console(console_id, gesture_labels=gesture_labels)
        root.addWidget(diag)
        btn = QPushButton("Cerrar", self)
        btn.setProperty("variant", "primary")
        btn.clicked.connect(self.accept)
        root.addWidget(btn, alignment=Qt.AlignRight)


class ConsoleCard(QFrame):
    """Tarjeta de consola con degradado exacto de design_reference.html."""

    clicked = Signal(str)  # console_id

    def __init__(
        self,
        console_id: str,
        configured: bool = False,
        local_roms: Sequence[RomEntry] = (),
        gesture_labels: Optional[Mapping[str, str]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.console_id = console_id
        self._local_roms = list(local_roms)
        self._gesture_labels: dict[str, str] = dict(gesture_labels) if gesture_labels else {}
        self._pad_popover: Optional[ControllerDiagramPopover] = None
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(210)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        g0, g1 = CONSOLE_GRADIENTS.get(console_id, ("#1f2430", "#0d0f14"))
        self.setObjectName(f"consoleCard_{console_id}")
        self.setStyleSheet(
            f"QFrame#consoleCard_{console_id} {{ "
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {g0}, stop:1 {g1}); "
            f"border: 1px solid {COLORS['border']}; border-radius: 14px; }} "
            f"QFrame#consoleCard_{console_id}:hover {{ border: 1.5px solid {COLORS['accent']}; }}"
        )

        ctrl = get_controller_profile(console_id)
        title = CONSOLE_DISPLAY_TITLES.get(console_id, ctrl.display_name)

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(6)

        # Fila superior: silueta SVG propia del mando (MIT-safe) + píldora catálogo
        top = QHBoxLayout()
        top.setSpacing(8)
        self.lbl_silhouette = QLabel(self)
        self.lbl_silhouette.setPixmap(
            render_console_silhouette_pixmap(console_id, width=62, height=38, color="#FFFFFF")
        )
        self.lbl_silhouette.setFixedSize(64, 40)
        self.lbl_silhouette.setStyleSheet("background: transparent; border: none;")
        top.addWidget(self.lbl_silhouette, alignment=Qt.AlignLeft | Qt.AlignTop)
        top.addStretch()

        self.btn_catalog = QPushButton("catálogo", self)
        self.btn_catalog.setCursor(Qt.PointingHandCursor)
        self.btn_catalog.setStyleSheet(
            "QPushButton { background-color: rgba(255, 255, 255, 0.16); color: #ffffff; "
            "border: none; border-radius: 99px; padding: 3px 10px; font-size: 11px; font-weight: 600; "
            "min-height: 18px; } "
            "QPushButton:hover { background-color: rgba(255, 255, 255, 0.28); }"
        )
        self.btn_catalog.clicked.connect(self._open_catalog_popup)
        top.addWidget(self.btn_catalog, alignment=Qt.AlignTop)
        v.addLayout(top)

        v.addStretch(1)

        # Fila inferior: título + subtítulo a la izquierda, botón 🎮 a la derecha
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)

        self.lbl_title = QLabel(title, self)
        self.lbl_title.setStyleSheet(
            "color: #ffffff; font-size: 17px; font-weight: 700; background: transparent; border: none;"
        )
        text_col.addWidget(self.lbl_title)

        self.lbl_meta = QLabel("", self)
        self.lbl_meta.setStyleSheet(
            "color: rgba(255, 255, 255, 0.80); font-size: 12.5px; background: transparent; border: none;"
        )
        text_col.addWidget(self.lbl_meta)
        bottom.addLayout(text_col, stretch=1)

        self.btn_pad = QPushButton("🎮", self)
        self.btn_pad.setFixedSize(42, 30)
        self.btn_pad.setCursor(Qt.PointingHandCursor)
        self.btn_pad.setToolTip("")
        self.btn_pad.setStyleSheet(
            "QPushButton { background-color: rgba(255, 255, 255, 0.16); color: #ffffff; "
            "border: none; border-radius: 9px; padding: 0px; font-size: 13px; } "
            "QPushButton:hover { background-color: rgba(0, 0, 0, 0.65); }"
        )
        self.btn_pad.installEventFilter(self)
        self.btn_pad.clicked.connect(self._open_pad_popup)
        bottom.addWidget(self.btn_pad, alignment=Qt.AlignBottom)

        v.addLayout(bottom)
        self.update_status(
            configured=configured,
            local_roms=local_roms,
            gesture_labels=gesture_labels,
        )

    @property
    def pad_popover(self) -> Optional[ControllerDiagramPopover]:
        return self._pad_popover

    def update_status(
        self,
        configured: bool,
        local_roms: Sequence[RomEntry] = (),
        gesture_labels: Optional[Mapping[str, str]] = None,
    ) -> None:
        self._local_roms = list(local_roms)
        if gesture_labels is not None:
            self._gesture_labels = dict(gesture_labels)
        elif not configured:
            self._gesture_labels = {}
        if self._pad_popover is not None:
            self._pad_popover.update_diagram(self.console_id, gesture_labels=self._gesture_labels)

        ctrl = get_controller_profile(self.console_id)
        suffix = " · configurada" if configured else ""
        self.lbl_meta.setText(f"{len(ctrl.buttons)} entradas{suffix}")

        ref = get_console_catalog(self.console_id)
        lines = [f"Juegos de {CONSOLE_DISPLAY_TITLES.get(self.console_id, ctrl.display_name)} (solo lectura):"]
        for rom in self._local_roms[:5]:
            lines.append(f"• {format_rom_title(rom.title)} ({rom.extension})")
        for entry in ref[:6]:
            mark = "✓" if entry.status == VerificationStatus.PROBADO_Y_APROBADO else "•"
            lines.append(f"{mark} {entry.title}")
        self.btn_catalog.setToolTip("\n".join(lines))

    def _show_pad_popover(self) -> None:
        if self._pad_popover is None:
            self._pad_popover = ControllerDiagramPopover(
                console_id=self.console_id,
                gesture_labels=self._gesture_labels,
                parent=self.window(),
            )
        else:
            self._pad_popover.update_diagram(self.console_id, gesture_labels=self._gesture_labels)
        self._pad_popover.show_near(self.btn_pad)

    def _hide_pad_popover(self) -> None:
        if self._pad_popover is not None and self._pad_popover.isVisible():
            self._pad_popover.hide()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.btn_pad:
            etype = event.type()
            if etype == QEvent.Enter:
                self._show_pad_popover()
            elif etype in (QEvent.Leave, QEvent.Hide, QEvent.MouseButtonPress):
                self._hide_pad_popover()
        return super().eventFilter(watched, event)

    def hideEvent(self, event) -> None:
        self._hide_pad_popover()
        super().hideEvent(event)

    def _open_catalog_popup(self) -> None:
        self._hide_pad_popover()
        dlg = _ReadOnlyCatalogPopup(self.console_id, local_roms=self._local_roms, parent=self)
        dlg.exec()

    def _open_pad_popup(self) -> None:
        self._hide_pad_popover()
        dlg = _ControllerInfoPopup(
            self.console_id, gesture_labels=self._gesture_labels, parent=self
        )
        dlg.exec()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.console_id)
        super().mouseReleaseEvent(event)


class GameCoverCard(QFrame):
    """Portada de juego con degradado, insignia de estado y estrella/corazón de favorito."""

    clicked = Signal(str, str)          # (console_id, game_id)
    favorite_clicked = Signal(str, str) # (console_id, game_id)

    def __init__(
        self,
        console_id: str,
        game_id: str,
        title: str,
        status_label: str,
        status_kind: str = "ok",
        color_index: int = 0,
        is_favorite: bool = False,
        selected: bool = False,
        subtitle: str = "",
        show_fav_button: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.console_id = console_id
        self.game_id = game_id
        self._color_index = color_index
        self._selected = selected
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        self.cover_box = QFrame(self)
        self.cover_box.setObjectName("gameCoverBox")
        self.cover_box.setMinimumHeight(138)
        cv = QVBoxLayout(self.cover_box)
        cv.setContentsMargins(10, 8, 10, 10)
        cv.setSpacing(4)

        top = QHBoxLayout()
        top.addStretch()
        self.btn_fav = QPushButton("♥" if is_favorite else "♡", self.cover_box)
        self.btn_fav.setFixedSize(28, 24)
        self.btn_fav.setCursor(Qt.PointingHandCursor)
        self.btn_fav.setToolTip("Añadir o quitar de favoritos")
        self.btn_fav.setStyleSheet(
            "QPushButton { background-color: rgba(0, 0, 0, 0.45); color: #ffffff; "
            "border: none; border-radius: 99px; font-size: 13px; padding: 0px; min-height: 18px; } "
            "QPushButton:hover { background-color: rgba(0, 0, 0, 0.72); }"
        )
        self.btn_fav.clicked.connect(
            lambda: self.favorite_clicked.emit(self.console_id, self.game_id)
        )
        self.btn_fav.setVisible(show_fav_button)
        top.addWidget(self.btn_fav)
        cv.addLayout(top)

        cv.addStretch(1)

        lbl_title = QLabel(title)
        lbl_title.setWordWrap(True)
        lbl_title.setStyleSheet(
            "color: #ffffff; font-size: 14px; font-weight: 700; "
            "background: transparent; border: none;"
        )
        cv.addWidget(lbl_title)
        if subtitle:
            lbl_sub = QLabel(subtitle)
            lbl_sub.setStyleSheet(
                "color: rgba(255, 255, 255, 0.78); font-size: 11px; "
                "background: transparent; border: none;"
            )
            cv.addWidget(lbl_sub)

        outer.addWidget(self.cover_box)

        self.lbl_tag = QLabel(status_label)
        self.lbl_tag.setStyleSheet(tag_stylesheet(status_kind))
        self.lbl_tag.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        outer.addWidget(self.lbl_tag)

        self._apply_cover_style()

    def set_selected(self, selected: bool) -> None:
        self._selected = bool(selected)
        self._apply_cover_style()

    def set_favorite(self, is_favorite: bool) -> None:
        self.btn_fav.setText("♥" if is_favorite else "♡")

    def _apply_cover_style(self) -> None:
        c0, c1 = cover_gradient(self._color_index)
        border = f"2px solid {COLORS['accent']}" if self._selected else "2px solid transparent"
        self.cover_box.setStyleSheet(
            f"QFrame#gameCoverBox {{ "
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {c0}, stop:1 {c1}); "
            f"border: {border}; border-radius: 12px; }}"
        )

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.console_id, self.game_id)
        super().mouseReleaseEvent(event)
