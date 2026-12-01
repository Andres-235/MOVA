"""Ventana flotante de cámara always-on-top sobre los juegos (R10.1–R10.20).

Reglas cubiertas:
- R10.1–R10.10 [C]: Compacta, always-on-top, tamaño fijo no redimensionable,
  movible arrastrando, borde discreto, no cerrable manualmente durante partida,
  se cierra junto con el juego y se reutiliza en prueba previa y partida.
- R10.12 [C]: Cada nueva partida restablece su posición en la esquina superior izquierda.
- R10.13–R10.16 [C]: Indicadores minimalistas y circulares (máx. 3 simultáneos, R7.12–R7.13),
  aparecen mientras se reconoce el gesto y desaparecen de inmediato; sin cambio de color.
- R10.17–R10.18 [C]: Oculta indicadores de acción en estado pausado.
- R7.17 / DP-08 [C]: Círculo de carga de 600 ms para confirmación mantenida.
- R9.4 / R10.11 / R10.19 [C]: Alerta visual al perder el rostro (sin pausar el juego).
- R6.13 [C]: Control rápido de sensibilidad general + accesos a recalibrar 1 botón y «Sin gestos».
"""

from __future__ import annotations

import os
from typing import Iterable, Optional

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from catalog.consolas import CONSOLAS, CONTROL_PROTOTIPO
from input.manager import ActionState, get_foreground_window_pid
from ui.theme.layout import LAYOUT, bgr_frame_to_qpixmap

_BUTTON_SYMBOLS: dict[str, str] = {}
for _ctrl in CONSOLAS.values():
    for _btn in _ctrl.buttons:
        _BUTTON_SYMBOLS.setdefault(_btn.name, _btn.symbol)

FOCUS_PAUSED_LABEL = "Pausado (ventana en segundo plano)"


class _OverlayVideoCanvas(QWidget):
    """Lienzo interno de la cámara flotante con indicadores circulares y anillo de 600 ms."""

    def __init__(self, width: int, height: int, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(width, height)
        self._pixmap: Optional[QPixmap] = None
        self._active_buttons: tuple[str, ...] = ()
        self._hold_button: Optional[str] = None
        self._hold_progress: float = 0.0
        self._hold_ms: int = 0
        self._hold_target_ms: int = 600
        self._face_detected: bool = True
        self._paused: bool = False
        self._explicit_focus_paused: bool = False
        self._state_focus_paused: bool = False
        self._pause_button: str = CONTROL_PROTOTIPO.pause_button
        self._pretest_badge: str = ""
        self._pretest_recognized: bool = False

    @property
    def _focus_paused(self) -> bool:
        return self._explicit_focus_paused or self._state_focus_paused

    def set_frame(
        self, frame_bgr: Optional[np.ndarray], landmarks: Optional[np.ndarray] = None
    ) -> None:
        if frame_bgr is not None and frame_bgr.size > 0:
            self._pixmap = bgr_frame_to_qpixmap(
                frame_bgr,
                landmarks=landmarks,
                target_size=(self.width(), self.height()),
            )
        self.update()

    def set_action_state(
        self, state: Optional[ActionState], hold_target_ms: int = 600
    ) -> None:
        self._hold_target_ms = hold_target_ms
        if state is None:
            self._active_buttons = ()
            self._hold_button = None
            self._hold_progress = 0.0
            self._hold_ms = 0
            self._face_detected = False
            self._paused = False
            self._state_focus_paused = False
        else:
            self._face_detected = state.face_detected
            self._paused = state.paused
            self._state_focus_paused = bool(getattr(state, "focus_paused", False))
            # R10.18: en pausa ocultamos indicadores salvo el botón de pausa si se activa
            if state.paused or self._focus_paused:
                self._active_buttons = (
                    tuple(b for b in state.active_buttons if b == self._pause_button)[:3]
                    if (state.paused and not self._focus_paused)
                    else ()
                )
            else:
                self._active_buttons = state.active_buttons[:3]

            # Priorizar el botón A para el círculo de 600 ms (F.4 / R7.17)
            if "A" in self._active_buttons:
                hb = "A"
            elif self._active_buttons:
                hb = self._active_buttons[0]
            else:
                hb = None

            self._hold_button = hb
            if hb is not None:
                self._hold_progress = float(state.hold_progress.get(hb, 0.0))
                self._hold_ms = int(state.hold_durations_ms.get(hb, 0))
            else:
                self._hold_progress = 0.0
                self._hold_ms = 0
        self.update()

    def set_pretest_badge(self, text: str, recognized: bool = False) -> None:
        self._pretest_badge = text
        self._pretest_recognized = recognized
        self.update()

    def pretest_badge_rect(self) -> QRectF:
        """Rectángulo superior izquierdo del indicador del botón evaluado (§22.1, R8.3)."""
        return QRectF(8, 8, max(80, self.width() - 16), 28)

    def set_focus_paused(self, paused: bool) -> None:
        self._explicit_focus_paused = bool(paused)
        if not paused:
            self._state_focus_paused = False
        if self._focus_paused:
            self._active_buttons = ()
            self._hold_button = None
            self._hold_progress = 0.0
            self._hold_ms = 0
        self.update()

    def set_pause_button(self, button_name: str) -> None:
        self._pause_button = button_name or CONTROL_PROTOTIPO.pause_button

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()

        painter.fillRect(0, 0, w, h, QColor("#0d0f14"))
        if self._pixmap is not None:
            px = (w - self._pixmap.width()) // 2
            py = (h - self._pixmap.height()) // 2
            painter.drawPixmap(px, py, self._pixmap)

        # Etiqueta de botón evaluado durante la prueba previa ARRIBA A LA IZQUIERDA (§22.1, R8.3, R8.9)
        badge_visible = bool(self._pretest_badge)
        if badge_visible:
            badge_rect = self.pretest_badge_rect()
            bg = QColor(14, 36, 22, 232) if self._pretest_recognized else QColor(22, 26, 34, 232)
            border = QColor("#30d158") if self._pretest_recognized else QColor("#0a84ff")
            painter.setPen(QPen(border, 1.5))
            painter.setBrush(QBrush(bg))
            painter.drawRoundedRect(badge_rect, 8, 8)
            painter.setPen(QColor("#eef0f5"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
            painter.drawText(
                QRectF(badge_rect.x() + 8, badge_rect.y(), badge_rect.width() - 16, badge_rect.height()),
                Qt.AlignVCenter | Qt.AlignLeft,
                self._pretest_badge,
            )

        # Indicadores circulares minimalistas en la esquina superior izquierda (R10.13–R10.16)
        # Máximo 3, uno al lado del otro, sin cambio de color (aparición/desaparición).
        ind_cy = 56 if badge_visible else 26
        for idx, btn in enumerate(self._active_buttons[:3]):
            cx = 26 + idx * 42
            cy = ind_cy
            r = 16
            painter.setPen(QPen(QColor("#eef0f5"), 2))
            painter.setBrush(QBrush(QColor(22, 26, 34, 210)))
            painter.drawEllipse(QRectF(cx - r, cy - r, 2 * r, 2 * r))
            painter.setFont(QFont("Segoe UI", 10, QFont.Bold))
            painter.setPen(QColor("#eef0f5"))
            sym = _BUTTON_SYMBOLS.get(btn, btn[:2])
            painter.drawText(QRectF(cx - r, cy - r, 2 * r, 2 * r), Qt.AlignCenter, sym)

        # Círculo de carga de 600 ms en esquina inferior derecha (R7.17, DP-08)
        if self._hold_button is not None and not self._paused:
            cx, cy = w - 34, h - 34
            r = 24
            rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
            painter.setPen(QPen(QColor(38, 44, 57, 220), 4))
            painter.setBrush(QBrush(QColor(22, 26, 34, 200)))
            painter.drawEllipse(rect)

            prog = max(0.0, min(1.0, self._hold_progress))
            ring_color = QColor("#30d158") if prog >= 1.0 else QColor("#0a84ff")
            painter.setPen(QPen(ring_color, 5, Qt.SolidLine, Qt.RoundCap))
            painter.setBrush(Qt.NoBrush)
            painter.drawArc(rect, 90 * 16, int(-360.0 * prog * 16))

            painter.setPen(QColor("#F8FAFC"))
            painter.setFont(QFont("Segoe UI", 11, QFont.Bold))
            sym = _BUTTON_SYMBOLS.get(self._hold_button, self._hold_button[:2])
            painter.drawText(rect, Qt.AlignCenter, sym)

        # Alerta visual al perder el rostro (R9.4, R10.11, R10.19) — sin pausar el juego
        if not self._face_detected:
            painter.setPen(QPen(QColor("#ff453a"), 4))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(2, 2, w - 4, h - 4)

            # Insignia visual compacta superior derecha (debajo si hay badge pretest)
            warn_y = 42 if badge_visible else 8
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(255, 69, 58, 225)))
            painter.drawRoundedRect(QRectF(w - 118, warn_y, 110, 24), 6, 6)
            painter.setPen(QColor("#ffffff"))
            painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
            painter.drawText(QRectF(w - 118, warn_y, 110, 24), Qt.AlignCenter, "! SIN ROSTRO")

        if self._focus_paused:
            # Borde ámbar e indicador explícito cuando el juego pierde foco (teclas liberadas)
            if self._face_detected:
                painter.setPen(QPen(QColor("#ff9f0a"), 3))
                painter.setBrush(Qt.NoBrush)
                painter.drawRect(2, 2, w - 4, h - 4)
            banner_rect = QRectF(6, h - 28, w - 12, 22)
            painter.setPen(QPen(QColor("#ff9f0a"), 1.5))
            painter.setBrush(QBrush(QColor(40, 28, 12, 235)))
            painter.drawRoundedRect(banner_rect, 6, 6)
            painter.setPen(QColor("#ff9f0a"))
            painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
            painter.drawText(banner_rect, Qt.AlignCenter, FOCUS_PAUSED_LABEL)

        painter.end()


class FloatingCameraOverlay(QWidget):
    """Ventana flotante compacta always-on-top con controles rápidos (R10.1–R10.20)."""

    sensitivity_changed = Signal(float)
    recalibrate_button_requested = Signal()
    no_gestures_requested = Signal()

    def __init__(
        self,
        initial_sensitivity: float = 0.55,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.locked_for_game: bool = False
        self._drag_offset: Optional[QPoint] = None
        self._should_be_visible: bool = False
        self._hidden_by_minimize: bool = False
        self._hidden_by_background: bool = False
        self._allowed_external_pids: set[int] = set()
        self._app_filter_installed: bool = False

        self.setWindowFlags(
            Qt.Tool
            | Qt.WindowStaysOnTopHint
            | Qt.FramelessWindowHint
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        if hasattr(Qt, "WA_MacAlwaysShowToolWindow"):
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow, True)
        self.setFixedSize(LAYOUT.overlay_width, LAYOUT.overlay_height)
        self.setStyleSheet(
            "FloatingCameraOverlay, QFrame#overlayRoot { "
            "background-color: #161A23; "
            "border: 1px solid #2A2F3A; "
            "border-radius: 14px; }"
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        frame = QFrame(self)
        frame.setObjectName("overlayRoot")
        vbox = QVBoxLayout(frame)
        vbox.setContentsMargins(7, 7, 7, 7)
        vbox.setSpacing(6)

        # Lienzo de cámara con landmarks, indicadores circulares y círculo de 600 ms
        self.canvas = _OverlayVideoCanvas(
            LAYOUT.overlay_cam_width, LAYOUT.overlay_cam_height, parent=frame
        )
        vbox.addWidget(self.canvas)

        # Control rápido de sensibilidad general (R6.13)
        sens_row = QHBoxLayout()
        sens_row.setSpacing(6)
        lbl_s = QLabel("Sens.")
        lbl_s.setStyleSheet("color: #CBD5E1; font-size: 12px; font-weight: 600; border: none;")
        sens_row.addWidget(lbl_s)

        self.slider_sens = QSlider(Qt.Horizontal)
        self.slider_sens.setRange(20, 90)
        self.slider_sens.setValue(int(round(initial_sensitivity * 100)))
        self.slider_sens.setFocusPolicy(Qt.NoFocus)
        self.slider_sens.valueChanged.connect(self._on_slider_changed)
        sens_row.addWidget(self.slider_sens, stretch=1)

        self.lbl_sens_val = QLabel(f"{int(round(initial_sensitivity * 100))}%")
        self.lbl_sens_val.setFixedWidth(36)
        self.lbl_sens_val.setStyleSheet("color: #93C5FD; font-size: 12px; font-weight: 700; border: none;")
        sens_row.addWidget(self.lbl_sens_val)
        vbox.addLayout(sens_row)

        # Accesos rápidos: Recalibrar 1 botón y Jugar sin gestos (botón único unificado)
        actions_row = QHBoxLayout()
        actions_row.setSpacing(6)

        self.btn_recal = QPushButton("Recalibrar 1 botón")
        self.btn_recal.setFocusPolicy(Qt.NoFocus)
        self.btn_recal.setCursor(Qt.PointingHandCursor)
        self.btn_recal.setStyleSheet(
            "QPushButton { background-color: #1E2430; color: #F3F4F6; border: 1px solid #3A4150; "
            "border-radius: 8px; padding: 5px 8px; font-size: 11.5px; font-weight: 600; } "
            "QPushButton:hover { border-color: #60A5FA; background-color: #252B3B; }"
        )
        self.btn_recal.clicked.connect(self.recalibrate_button_requested.emit)
        actions_row.addWidget(self.btn_recal)

        self.btn_no_gestures = QPushButton("Jugar sin gestos")
        self.btn_no_gestures.setFocusPolicy(Qt.NoFocus)
        self.btn_no_gestures.setCursor(Qt.PointingHandCursor)
        self.btn_no_gestures.setStyleSheet(
            "QPushButton { background-color: rgba(255, 159, 10, 0.18); color: #FBBF24; border: 1px solid #F59E0B; "
            "border-radius: 8px; padding: 5px 8px; font-size: 11.5px; font-weight: 700; } "
            "QPushButton:hover { background-color: rgba(255, 159, 10, 0.28); }"
        )
        self.btn_no_gestures.clicked.connect(self.no_gestures_requested.emit)
        actions_row.addWidget(self.btn_no_gestures)
        vbox.addLayout(actions_row)

        outer.addWidget(frame)
        self.reset_position()
        self.setVisible(False)

        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            self._app_filter_installed = True

    def reset_position(self) -> None:
        """Coloca la ventana en la esquina superior izquierda (R10.2, R10.12)."""
        self.move(LAYOUT.overlay_default_x, LAYOUT.overlay_default_y)

    def set_sensitivity_value(self, threshold: float) -> None:
        val = max(20, min(90, int(round(threshold * 100))))
        self.slider_sens.blockSignals(True)
        self.slider_sens.setValue(val)
        self.lbl_sens_val.setText(f"{val}%")
        self.slider_sens.blockSignals(False)

    def update_view(
        self,
        frame_bgr: Optional[np.ndarray],
        landmarks: Optional[np.ndarray],
        state: Optional[ActionState],
        hold_target_ms: int = 600,
    ) -> None:
        self.canvas.set_frame(frame_bgr, landmarks=landmarks)
        self.canvas.set_action_state(state, hold_target_ms=hold_target_ms)

    def set_pretest_badge(self, text: str, recognized: bool = False) -> None:
        self.canvas.set_pretest_badge(text, recognized=recognized)

    def set_focus_paused(self, paused: bool) -> None:
        self.canvas.set_focus_paused(paused)

    @property
    def is_focus_paused(self) -> bool:
        return self.canvas._focus_paused

    @property
    def focus_status_text(self) -> str:
        return FOCUS_PAUSED_LABEL if self.canvas._focus_paused else ""

    def set_pause_button(self, button_name: str) -> None:
        self.canvas.set_pause_button(button_name)

    def setVisible(self, visible: bool) -> None:
        if visible:
            self._should_be_visible = True
            self._hidden_by_minimize = False
            self._hidden_by_background = False
        elif not (self._hidden_by_minimize or self._hidden_by_background):
            self._should_be_visible = False
        super().setVisible(visible)

    def set_allowed_external_pids(self, pids: Optional[Iterable[int]] = None) -> None:
        """Define procesos externos autorizados (p. ej. `retroarch.exe`) sobre los que el overlay permanece visible."""
        self._allowed_external_pids = {int(p) for p in (pids or ()) if p is not None}

    def _apply_visibility_state(self) -> None:
        if not self._should_be_visible:
            return
        should_hide = self._hidden_by_minimize or self._hidden_by_background
        if should_hide:
            if self.isVisible():
                super().setVisible(False)
        else:
            if not self.isVisible():
                super().setVisible(True)
                self.raise_()

    def set_hidden_for_minimize(self, hidden: bool) -> None:
        """Oculta temporalmente la cámara cuando el usuario minimiza MOVA y la restaura al volver."""
        self._hidden_by_minimize = bool(hidden)
        self._apply_visibility_state()

    def set_hidden_for_background(self, hidden: bool) -> None:
        """Oculta la cámara cuando el foco pasa a otra app externa distinta de RetroArch."""
        self._hidden_by_background = bool(hidden)
        self._apply_visibility_state()

    def force_close(self) -> None:
        """Cierre controlado al terminar la partida o pasar a «Jugar sin gestos» (R10.10)."""
        self.locked_for_game = False
        self._should_be_visible = False
        self._hidden_by_minimize = False
        self._hidden_by_background = False
        self._allowed_external_pids.clear()
        self.canvas.set_focus_paused(False)
        super().setVisible(False)

    def _sync_visibility_with_mova_windows(self) -> None:
        """Sincroniza visibilidad con el estado minimizado de las ventanas de MOVA."""
        if not self._should_be_visible:
            return
        app = QApplication.instance()
        if app is None:
            return

        game_windows: list[QMainWindow] = []
        main_windows: list[QMainWindow] = []
        for w in app.topLevelWidgets():
            if w is self or not isinstance(w, QMainWindow):
                continue
            if type(w).__name__ == "GameHostWindow":
                game_windows.append(w)
            else:
                main_windows.append(w)

        if game_windows:
            mova_minimized = all(w.isMinimized() for w in game_windows)
        elif main_windows:
            # Si MainWindow se minimizó automáticamente para lanzar RetroArch (`_minimized_for_game=True`),
            # no se trata de un minimizado manual del usuario.
            mova_minimized = all(
                w.isMinimized() and not bool(getattr(w, "_minimized_for_game", False))
                for w in main_windows
            )
        else:
            mova_minimized = False

        self.set_hidden_for_minimize(mova_minimized)

    def _sync_visibility_with_foreground_app(self) -> None:
        """Oculta la cámara si el foco pertenece a otra app externa (p. ej. navegador) distinta de RetroArch."""
        if not self._should_be_visible:
            return
        fg_pid = get_foreground_window_pid()
        if fg_pid is None:
            return
        allowed = (fg_pid == os.getpid()) or (fg_pid in self._allowed_external_pids)
        self.set_hidden_for_background(not allowed)

    def eventFilter(self, obj, event) -> bool:
        etype = event.type()
        if etype == QEvent.ApplicationDeactivate:
            self._sync_visibility_with_foreground_app()
            return False
        if etype == QEvent.ApplicationActivate:
            self.set_hidden_for_background(False)
            self._sync_visibility_with_mova_windows()
            return False
        if obj is not self and isinstance(obj, QMainWindow):
            if etype == QEvent.WindowStateChange:
                self._sync_visibility_with_mova_windows()
            elif etype == QEvent.Close and type(obj).__name__ == "GameHostWindow":
                if self.locked_for_game:
                    self.force_close()
        return super().eventFilter(obj, event)

    def _on_slider_changed(self, value: int) -> None:
        self.lbl_sens_val.setText(f"{value}%")
        self.sensitivity_changed.emit(round(value / 100.0, 2))

    # Arrastre libre por el jugador si tapa algo importante (R10.4)
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_offset = None
            event.accept()

    # R10.7 [C]: No puede cerrarse manualmente durante la partida
    def closeEvent(self, event) -> None:
        if self.locked_for_game:
            event.ignore()
            return
        super().closeEvent(event)
