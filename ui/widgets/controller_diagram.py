"""Diagrama visual claro de la Distribución del control por consola (R3.6, B3.3, A3.1, A3.2)."""

from __future__ import annotations

from typing import Mapping, Optional

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from catalog.consolas import CONTROL_PROTOTIPO, ControllerProfile, get_controller_profile


class _GamepadCanvas(QWidget):
    """Lienzo QPainter que dibuja la silueta del control y sus entradas lógicas activas."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._profile: ControllerProfile = CONTROL_PROTOTIPO
        self.setMinimumSize(300, 145)
        self.setMaximumHeight(165)

    def set_profile(self, profile: ControllerProfile) -> None:
        self._profile = profile
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()

        # Fondo del diagrama
        painter.fillRect(0, 0, w, h, QColor("#0d0f14"))

        # Cuerpo del mando centrado
        body_w = min(w - 24, 330)
        body_h = min(h - 24, 122)
        bx = (w - body_w) / 2.0
        by = (h - body_h) / 2.0
        body_rect = QRectF(bx, by, body_w, body_h)

        cid = self._profile.id
        if cid == "snes":
            # Gatillos L y R atenuados/excluidos (A3.1: fuera de alcance ≤ 8)
            painter.setPen(QPen(QColor("#343c4e"), 1, Qt.DashLine))
            painter.setBrush(QBrush(QColor("#161a22")))
            painter.drawRoundedRect(QRectF(bx + 26, by - 9, 52, 12), 5, 5)
            painter.drawRoundedRect(QRectF(bx + body_w - 78, by - 9, 52, 12), 5, 5)
            painter.setFont(QFont("Segoe UI", 7))
            painter.setPen(QColor("#8b93a4"))
            painter.drawText(QRectF(bx + 26, by - 10, 52, 12), Qt.AlignCenter, "L (no)")
            painter.drawText(QRectF(bx + body_w - 78, by - 10, 52, 12), Qt.AlignCenter, "R (no)")

        radius = 14 if cid == "prototipo" else 28
        painter.setPen(QPen(QColor("#0a84ff"), 2))
        painter.setBrush(QBrush(QColor("#1f2430")))
        painter.drawRoundedRect(body_rect, radius, radius)

        # Cruceta direccional (izquierda) presente en todos los controles
        dpad_cx = bx + 66
        dpad_cy = by + body_h / 2.0
        self._draw_dpad(painter, dpad_cx, dpad_cy)

        # Botones centrales (Start / Select / Pausa)
        mid_cx = bx + body_w / 2.0
        mid_cy = by + body_h / 2.0 + 10
        if cid == "nes":
            self._draw_pill_btn(painter, mid_cx - 26, mid_cy, "SL", "Select", is_pause=False)
            self._draw_pill_btn(painter, mid_cx + 26, mid_cy, "ST", "Start", is_pause=True)
        elif cid == "atari2600":
            self._draw_pill_btn(painter, mid_cx, mid_cy, "ST", "Pausa", is_pause=True)
        else:
            self._draw_pill_btn(painter, mid_cx, mid_cy, "ST", "Start", is_pause=True)

        # Botones de acción (derecha) según la consola (A3.1, A3.2)
        act_cx = bx + body_w - 74
        act_cy = by + body_h / 2.0
        if cid == "prototipo":
            self._draw_circle_btn(painter, act_cx, act_cy, 20, "A", "#22C55E")
        elif cid == "atari2600":
            self._draw_circle_btn(painter, act_cx, act_cy, 21, "F", "#EF4444", sub="Fuego")
        elif cid == "nes":
            self._draw_circle_btn(painter, act_cx - 22, act_cy + 4, 17, "B", "#EF4444")
            self._draw_circle_btn(painter, act_cx + 20, act_cy - 6, 17, "A", "#EF4444")
        elif cid == "snes":
            # Y (izquierda), B (abajo), A (derecha); X (arriba) excluido
            self._draw_circle_btn(painter, act_cx - 24, act_cy, 15, "Y", "#22C55E")
            self._draw_circle_btn(painter, act_cx, act_cy + 20, 15, "B", "#EAB308")
            self._draw_circle_btn(painter, act_cx + 24, act_cy, 15, "A", "#EF4444")
            # X atenuado (fuera de alcance)
            painter.setPen(QPen(QColor("#475569"), 1, Qt.DashLine))
            painter.setBrush(QBrush(QColor("#0F172A")))
            painter.drawEllipse(QRectF(act_cx - 12, act_cy - 32, 24, 24))
            painter.setPen(QColor("#64748B"))
            painter.setFont(QFont("Segoe UI", 8))
            painter.drawText(QRectF(act_cx - 12, act_cy - 32, 24, 24), Qt.AlignCenter, "X×")
        elif cid == "genesis":
            self._draw_circle_btn(painter, act_cx - 28, act_cy + 10, 15, "A", "#38BDF8")
            self._draw_circle_btn(painter, act_cx, act_cy, 15, "B", "#38BDF8")
            self._draw_circle_btn(painter, act_cx + 28, act_cy - 10, 15, "C", "#38BDF8")

        painter.end()

    def _draw_dpad(self, painter: QPainter, cx: float, cy: float) -> None:
        arm = 13.0
        span = 36.0
        painter.setPen(QPen(QColor("#94A3B8"), 1.5))
        painter.setBrush(QBrush(QColor("#0F172A")))
        painter.drawRoundedRect(QRectF(cx - arm, cy - span, arm * 2, span * 2), 4, 4)
        painter.drawRoundedRect(QRectF(cx - span, cy - arm, span * 2, arm * 2), 4, 4)

        painter.setPen(QColor("#38BDF8"))
        painter.setFont(QFont("Segoe UI", 10, QFont.Bold))
        painter.drawText(QRectF(cx - 12, cy - span, 24, 22), Qt.AlignCenter, "↑")
        painter.drawText(QRectF(cx - 12, cy + span - 22, 24, 22), Qt.AlignCenter, "↓")
        painter.drawText(QRectF(cx - span, cy - 11, 22, 22), Qt.AlignCenter, "←")
        painter.drawText(QRectF(cx + span - 22, cy - 11, 22, 22), Qt.AlignCenter, "→")

    def _draw_pill_btn(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        symbol: str,
        caption: str,
        is_pause: bool,
    ) -> None:
        rect = QRectF(cx - 20, cy - 9, 40, 18)
        border = QColor("#FACC15") if is_pause else QColor("#94A3B8")
        painter.setPen(QPen(border, 1.5))
        painter.setBrush(QBrush(QColor("#0F172A")))
        painter.drawRoundedRect(rect, 8, 8)
        painter.setPen(QColor("#F8FAFC"))
        painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
        painter.drawText(rect, Qt.AlignCenter, symbol)
        painter.setFont(QFont("Segoe UI", 7))
        painter.setPen(QColor("#CBD5E1"))
        painter.drawText(QRectF(cx - 28, cy + 11, 56, 14), Qt.AlignCenter, caption)

    def _draw_circle_btn(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        radius: float,
        symbol: str,
        color_hex: str,
        sub: str = "",
    ) -> None:
        rect = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)
        painter.setPen(QPen(QColor(color_hex), 2))
        painter.setBrush(QBrush(QColor("#0F172A")))
        painter.drawEllipse(rect)
        painter.setPen(QColor("#F8FAFC"))
        painter.setFont(QFont("Segoe UI", 10, QFont.Bold))
        painter.drawText(rect, Qt.AlignCenter, symbol)
        if sub:
            painter.setFont(QFont("Segoe UI", 7))
            painter.setPen(QColor("#CBD5E1"))
            painter.drawText(QRectF(cx - 28, cy + radius + 2, 56, 14), Qt.AlignCenter, sub)


class ControllerDiagramWidget(QFrame):
    """Panel visual de «Distribución del control» con diagrama y leyenda de botones/gestos."""

    def __init__(
        self, console_id: str = "prototipo", parent: Optional[QWidget] = None
    ) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self._console_id: str = console_id
        self._gesture_labels: dict[str, str] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(8)

        hdr = QHBoxLayout()
        self.lbl_title = QLabel("Distribución del control")
        self.lbl_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #eef0f5;")
        hdr.addWidget(self.lbl_title)
        hdr.addStretch()
        self.lbl_count = QLabel("6/8 entradas")
        self.lbl_count.setStyleSheet(
            "background-color: #1f2430; color: #8b93a4; border: none; "
            "border-radius: 99px; padding: 3px 10px; font-size: 11px; font-weight: 700;"
        )
        hdr.addWidget(self.lbl_count)
        root.addLayout(hdr)

        body = QHBoxLayout()
        body.setSpacing(12)

        self.canvas = _GamepadCanvas(self)
        body.addWidget(self.canvas, stretch=3)

        self.lbl_legend = QLabel("")
        self.lbl_legend.setWordWrap(True)
        self.lbl_legend.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.lbl_legend.setStyleSheet(
            "background-color: #0d0f14; border: 1px solid #262c39; border-radius: 10px; "
            "padding: 10px 12px; color: #c5cbd8; font-size: 11.5px;"
        )
        body.addWidget(self.lbl_legend, stretch=2)
        root.addLayout(body)

        self.set_console(console_id)

    def set_console(
        self,
        console_id: str,
        gesture_labels: Optional[Mapping[str, str]] = None,
    ) -> None:
        try:
            profile = get_controller_profile(console_id)
        except KeyError:
            profile = CONTROL_PROTOTIPO
        self._console_id = profile.id
        self._gesture_labels = dict(gesture_labels) if gesture_labels else {}

        self.canvas.set_profile(profile)
        self.lbl_title.setText(f"Distribución del control — {profile.display_name}")
        self.lbl_count.setText(f"{len(profile.buttons)}/8 entradas (A3.1)")

        lines: list[str] = []
        for btn in profile.buttons:
            pause_tag = " [PAUSA]" if btn.is_pause else ""
            g_lbl = self._gesture_labels.get(btn.name)
            if g_lbl:
                lines.append(
                    f"• {btn.name} ({btn.symbol}) → «{g_lbl}» [{btn.default_key}]{pause_tag}"
                )
            else:
                lines.append(
                    f"• {btn.name} ({btn.symbol}) → tecla `{btn.default_key}`{pause_tag}"
                )
        if profile.id == "snes":
            lines.append("• Excluidos (A3.1): X, Select, L, R")
        self.lbl_legend.setText("\n".join(lines))
