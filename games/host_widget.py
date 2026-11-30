"""Ventana PySide6 anfitriona para ejecutar cualquiera de los 5 minijuegos propios.

Recibe entradas tanto por teclado estándar / SendInputSink (flechas, Z=A, Enter=Start)
como por inyección lógica directa si se usa en modo simulado, sin acoplar los juegos
al motor de reconocimiento (R9.8, C1).
"""

from __future__ import annotations

from datetime import datetime
import time
from typing import Callable, Mapping, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QPainter
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .base import BaseMiniGame, GameEvent
from .scores import ScoreStore

# Mapa de teclas Qt -> botón lógico del control prototipo (6 entradas, A3.2)
# Coincide 1:1 con CONTROL_PROTOTIPO.default_key_map (SendInputSink) + alias cómodos en modo teclado
QT_KEY_TO_BUTTON: dict[int, str] = {
    Qt.Key_Up: "Arriba",
    Qt.Key_Down: "Abajo",
    Qt.Key_Left: "Izquierda",
    Qt.Key_Right: "Derecha",
    Qt.Key_Z: "A",
    Qt.Key_Return: "Start",
    Qt.Key_Enter: "Start",
}

QT_KEYBOARD_EXTRA_ALIASES: dict[int, str] = {
    Qt.Key_W: "Arriba",
    Qt.Key_S: "Abajo",
    Qt.Key_A: "Izquierda",
    Qt.Key_D: "Derecha",
    Qt.Key_Space: "A",
    Qt.Key_P: "Start",
}


class GameCanvasWidget(QWidget):
    """Lienzo a 60 fps que ejecuta un `BaseMiniGame` y mide hold en ms."""

    pause_changed = Signal(bool)
    score_changed = Signal(int)
    button_pressed = Signal(str)

    def __init__(
        self,
        game: BaseMiniGame,
        allow_keyboard_aliases: bool = True,
        hold_confirm_ms: int = 600,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.game = game
        self.allow_keyboard_aliases = allow_keyboard_aliases
        self.hold_confirm_ms = hold_confirm_ms
        self._held_start_ms: dict[str, float] = {}
        self._last_tick = time.perf_counter()
        self._last_paused = game.paused
        self._last_score = game.score

        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(640, 480)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self._timer = QTimer(self)
        self._timer.setInterval(16)  # ~60 fps
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    def set_hold_confirm_ms(self, ms: int) -> None:
        self.hold_confirm_ms = max(300, min(1500, int(ms)))

    def dispatch_button(self, kind: str, button: str) -> None:
        """Envía un evento lógico (`press` / `release`) al minijuego."""
        now_ms = time.perf_counter() * 1000.0
        if kind == "press":
            is_new_press = button not in self._held_start_ms
            if is_new_press:
                self._held_start_ms[button] = now_ms
            self.game.handle_event(GameEvent("press", button))
            if is_new_press:
                self.button_pressed.emit(button)
        elif kind == "release":
            self._held_start_ms.pop(button, None)
            self.game.handle_event(GameEvent("release", button))
        self._sync_state_signals()
        self.update()

    def release_all_buttons(self) -> None:
        for btn in list(self._held_start_ms.keys()):
            self.dispatch_button("release", btn)

    def _resolve_key(self, key: int) -> Optional[str]:
        btn = QT_KEY_TO_BUTTON.get(key)
        if btn is not None:
            return btn
        if self.allow_keyboard_aliases:
            return QT_KEYBOARD_EXTRA_ALIASES.get(key)
        return None

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.isAutoRepeat():
            event.accept()
            return
        btn = self._resolve_key(event.key())
        if btn is not None:
            self.dispatch_button("press", btn)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.isAutoRepeat():
            event.accept()
            return
        btn = self._resolve_key(event.key())
        if btn is not None:
            self.dispatch_button("release", btn)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def _on_tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.05, max(0.0, now - self._last_tick))
        self._last_tick = now

        now_ms = now * 1000.0
        for btn, start_ms in list(self._held_start_ms.items()):
            dur = int(max(0.0, now_ms - start_ms))
            self.game.set_hold_state(btn, dur, self.hold_confirm_ms)

        self.game.update(dt)
        self._sync_state_signals()
        self.update()

    def _sync_state_signals(self) -> None:
        if self.game.paused != self._last_paused:
            self._last_paused = self.game.paused
            self.pause_changed.emit(self.game.paused)
        if self.game.score != self._last_score:
            self._last_score = self.game.score
            self.score_changed.emit(self.game.score)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        self.game.draw(painter, self.width(), self.height())
        painter.end()

    def stop(self) -> None:
        self._timer.stop()
        self.release_all_buttons()


class GameHostWindow(QMainWindow):
    """Ventana dedicada de partida para ejecutar un minijuego propio."""

    game_closed = Signal(str, int, str)  # (score_key, final_score, mode)
    pause_changed = Signal(bool)
    switch_to_no_gestures_requested = Signal()

    def __init__(
        self,
        game: BaseMiniGame,
        mode: str = "gestos",
        profile_name: str = "default",
        score_store: Optional[ScoreStore] = None,
        hold_confirm_ms: int = 600,
        on_pause_changed: Optional[Callable[[bool], None]] = None,
        gesture_labels: Optional[Mapping[str, str]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.game = game
        self.mode = "sin_gestos" if mode == "sin_gestos" else "gestos"
        self.profile_name = profile_name
        self.score_store = score_store or ScoreStore()
        self._on_pause_changed = on_pause_changed
        self._closed_emitted = False
        self._session_started_mono: float = time.monotonic()
        self._gesture_labels: dict[str, str] = {
            str(k): str(v).strip()
            for k, v in (gesture_labels or {}).items()
            if str(k).strip() and str(v).strip()
        }
        self._gesture_counts: dict[str, int] = {}
        self._canvas_press_counts: dict[str, int] = {}
        self.last_duration_s: float = 0.0
        self.last_gesture_counts: dict[str, int] = {}

        self.setWindowTitle(f"MOVA — {game.title}")
        self.resize(1280, 820)
        self.setMinimumSize(720, 560)
        self.setWindowState(self.windowState() | Qt.WindowMaximized)
        self.setStyleSheet("QMainWindow { background-color: #0F1117; color: #eef0f5; }")

        central = QWidget(self)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Barra superior compacta del juego
        top_bar = QHBoxLayout()
        mode_tag = (
            "Modo: Jugar sin gestos (Teclado)"
            if self.mode == "sin_gestos"
            else f"Modo: Gestos faciales ({profile_name})"
        )
        self.lbl_mode = QLabel(mode_tag)
        self.lbl_mode.setStyleSheet(
            "background-color: #161a22; color: #0a84ff; border: 1px solid #262c39; "
            "padding: 6px 12px; border-radius: 10px; font-weight: 700; font-size: 12.5px;"
        )
        top_bar.addWidget(self.lbl_mode)

        best = self.score_store.get_high_score(game.score_key, profile_name=profile_name)
        self.lbl_best = QLabel(f"Récord: {best}")
        self.lbl_best.setStyleSheet("color: #ff9f0a; font-weight: 700; padding: 0 8px; font-size: 13px;")
        top_bar.addWidget(self.lbl_best)

        top_bar.addStretch()

        if self.mode == "gestos":
            self.btn_no_gestures = QPushButton("Jugar sin gestos")
            self.btn_no_gestures.setFocusPolicy(Qt.NoFocus)
            self.btn_no_gestures.setStyleSheet(
                "QPushButton { background-color: #1f2430; color: #eef0f5; border: 1px solid #262c39; "
                "padding: 7px 14px; border-radius: 10px; font-weight: 600; } "
                "QPushButton:hover { border-color: #0a84ff; }"
            )
            self.btn_no_gestures.clicked.connect(self._request_no_gestures)
            top_bar.addWidget(self.btn_no_gestures)

        btn_reset = QPushButton("Reiniciar")
        btn_reset.setFocusPolicy(Qt.NoFocus)
        btn_reset.setStyleSheet(
            "QPushButton { background-color: #1f2430; color: #eef0f5; padding: 7px 14px; "
            "border: 1px solid #262c39; border-radius: 10px; font-weight: 600; } "
            "QPushButton:hover { border-color: #0a84ff; }"
        )
        btn_reset.clicked.connect(self._reset_game)
        top_bar.addWidget(btn_reset)

        btn_exit = QPushButton("Salir al menú")
        btn_exit.setFocusPolicy(Qt.NoFocus)
        btn_exit.setStyleSheet(
            "QPushButton { background-color: #ff453a; color: #ffffff; padding: 7px 14px; "
            "border: none; border-radius: 10px; font-weight: 700; } "
            "QPushButton:hover { background-color: #ff5e54; }"
        )
        btn_exit.clicked.connect(self.close)
        top_bar.addWidget(btn_exit)
        root.addLayout(top_bar)

        # Lienzo de juego
        self.canvas = GameCanvasWidget(
            game=game,
            allow_keyboard_aliases=True,
            hold_confirm_ms=hold_confirm_ms,
            parent=central,
        )
        self.canvas.pause_changed.connect(self._handle_pause_changed)
        self.canvas.score_changed.connect(self._handle_score_changed)
        self.canvas.button_pressed.connect(self._on_canvas_button_pressed)
        root.addWidget(self.canvas, stretch=1)

        # Pie con controles del prototipo
        self.lbl_controls = QLabel(
            f"Controles: {game.controls_hint}   |   Teclado: Flechas/WASD, Z/Espacio = A, Enter = Start"
        )
        self.lbl_controls.setStyleSheet("color: #94A3B8; font-size: 11px;")
        self.lbl_controls.setAlignment(Qt.AlignCenter)
        root.addWidget(self.lbl_controls)

        self.setCentralWidget(central)
        self.canvas.setFocus()

    def set_keyboard_only_mode(self) -> None:
        self.mode = "sin_gestos"
        self.lbl_mode.setText("Modo: Jugar sin gestos (Teclado)")
        if hasattr(self, "btn_no_gestures"):
            self.btn_no_gestures.hide()
        self.canvas.setFocus()

    def _request_no_gestures(self) -> None:
        self.set_keyboard_only_mode()
        self.switch_to_no_gestures_requested.emit()

    def _reset_game(self) -> None:
        self.game.reset()
        self.canvas.release_all_buttons()
        self.canvas.setFocus()
        self.canvas.update()

    def _handle_pause_changed(self, paused: bool) -> None:
        if self._on_pause_changed is not None:
            self._on_pause_changed(paused)
        self.pause_changed.emit(paused)

    def _handle_score_changed(self, score: int) -> None:
        best = max(
            score,
            self.score_store.get_high_score(
                self.game.score_key, profile_name=self.profile_name
            ),
        )
        self.lbl_best.setText(f"Récord: {best}")

    def record_gesture_activation(self, gesture_label: str) -> None:
        """Registra una activación real de gesto durante la partida."""
        clean = str(gesture_label or "").strip()
        if not clean:
            return
        self._gesture_counts[clean] = self._gesture_counts.get(clean, 0) + 1

    def _on_canvas_button_pressed(self, button: str) -> None:
        if self.mode != "gestos":
            return
        lbl = self._gesture_labels.get(button, button).strip()
        if lbl:
            self._canvas_press_counts[lbl] = self._canvas_press_counts.get(lbl, 0) + 1

    def get_session_duration_s(self) -> float:
        elapsed = max(0.0, time.monotonic() - self._session_started_mono)
        return round(elapsed, 2) if elapsed >= 0.01 else round(elapsed, 4)

    def get_gesture_counts(self) -> dict[str, int]:
        if self._gesture_counts:
            return dict(self._gesture_counts)
        if self._canvas_press_counts:
            return dict(self._canvas_press_counts)
        return {}

    def closeEvent(self, event) -> None:
        self.canvas.stop()
        if not self._closed_emitted:
            self._closed_emitted = True
            duration_s = self.get_session_duration_s()
            gesture_counts = self.get_gesture_counts()
            self.last_duration_s = duration_s
            self.last_gesture_counts = dict(gesture_counts)
            self.score_store.record_session(
                score_key=self.game.score_key,
                score=self.game.score,
                mode=self.mode,
                profile_name=self.profile_name,
                duration_s=duration_s,
                gesture_counts=gesture_counts,
                played_at=datetime.now().astimezone().isoformat(),
            )
            self.game_closed.emit(self.game.score_key, self.game.score, self.mode)
        super().closeEvent(event)
