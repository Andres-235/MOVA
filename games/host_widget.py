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
from PySide6.QtGui import QColor, QFont, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .base import (
    GAME_VARIANT_EXTENDED,
    GAME_VARIANT_LABELS,
    GAME_VARIANT_STANDARD,
    BaseMiniGame,
    GameEvent,
    normalize_game_variant,
)
from .scores import ScoreStore

_FALLBACK_DARK_COLORS: dict[str, str] = {
    "theme": "dark",
    "bg_surface": "#161A23",
    "border": "#2A2F3A",
    "border_strong": "#3A4150",
    "text_primary": "#F3F4F6",
    "text_secondary": "#C5CBD8",
    "accent": "#0A84FF",
    "accent_hover": "#2997FF",
    "text_on_accent": "#FFFFFF",
    "primary_focus_border": "#FFFFFF",
    "warning": "#FF9F0A",
    "warning_text": "#FF9F0A",
    "danger": "#FF453A",
    "danger_bg": "rgba(255, 69, 58, 0.16)",
    "danger_text": "#FF453A",
}


def _theme_colors() -> Mapping[str, str]:
    try:
        from ui.theme.layout import COLORS

        return COLORS
    except Exception:
        return _FALLBACK_DARK_COLORS


def _relative_luminance(color: QColor) -> float:
    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return (
        0.2126 * _lin(color.redF())
        + 0.7152 * _lin(color.greenF())
        + 0.0722 * _lin(color.blueF())
    )


class _HighContrastGamePainter(QPainter):
    """QPainter que garantiza fuente >= 13 px y contraste >= 4.5:1 en textos HUD sobre fondo oscuro."""

    def drawText(self, *args, **kwargs):  # type: ignore[override]
        old_font = QFont(self.font())
        old_pen = QPen(self.pen())
        font_changed = False
        pen_changed = False

        px = old_font.pixelSize()
        pt = old_font.pointSizeF()
        if px > 0 and px < 13:
            boosted_font = QFont(old_font)
            boosted_font.setPixelSize(13)
            super().setFont(boosted_font)
            font_changed = True
        elif px <= 0 and pt > 0.0 and pt < 10.0:
            boosted_font = QFont(old_font)
            boosted_font.setPointSizeF(10.5)
            super().setFont(boosted_font)
            font_changed = True

        col = old_pen.color()
        lum = _relative_luminance(col)
        # Eleva textos grises apagados de bajo contraste sobre fondo oscuro sin alterar texto oscuro sobre fondos claros
        if 0.06 <= lum < 0.36 and col.saturation() < 80:
            boosted_pen = QPen(old_pen)
            boosted_pen.setColor(QColor("#E2E8F0"))
            super().setPen(boosted_pen)
            pen_changed = True

        try:
            return super().drawText(*args, **kwargs)
        finally:
            if font_changed:
                super().setFont(old_font)
            if pen_changed:
                super().setPen(old_pen)


class _ConfirmExitDialog(QDialog):
    """Diálogo accesible de confirmación de salida con foco inicial seguro en «Seguir jugando»."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        colors = _theme_colors()
        self.setWindowTitle("¿Salir de la partida?")
        self.setModal(True)
        self.setMinimumWidth(400)
        self.setStyleSheet(
            f"QDialog {{ background-color: {colors['bg_surface']}; "
            f"color: {colors['text_primary']}; }}"
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(14)

        lbl_title = QLabel("¿Salir de la partida?", self)
        lbl_title.setStyleSheet(
            f"color: {colors['text_primary']}; font-size: 18px; font-weight: 800; "
            "border: none; background: transparent;"
        )
        lay.addWidget(lbl_title)

        lbl_body = QLabel(
            "Hay una partida en curso. Si sales ahora, regresarás al menú principal.",
            self,
        )
        lbl_body.setWordWrap(True)
        lbl_body.setStyleSheet(
            f"color: {colors['text_secondary']}; font-size: 14px; font-weight: 500; "
            "border: none; background: transparent;"
        )
        lay.addWidget(lbl_body)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 6, 0, 0)
        btn_row.setSpacing(10)

        self.btn_leave = QPushButton("Salir al menú", self)
        self.btn_leave.setProperty("variant", "ghost")
        self.btn_leave.setCursor(Qt.PointingHandCursor)
        self.btn_leave.setMinimumHeight(44)
        self.btn_leave.setAutoDefault(False)
        self.btn_leave.setDefault(False)
        self.btn_leave.setStyleSheet(
            "QPushButton { background-color: transparent; "
            f"color: {colors['danger_text']}; border: 1.5px solid {colors['border_strong']}; "
            "border-radius: 10px; padding: 8px 18px; font-size: 14px; font-weight: 700; "
            "min-height: 44px; } "
            f"QPushButton:hover {{ background-color: {colors['danger_bg']}; "
            f"border-color: {colors['danger']}; }} "
            f"QPushButton:focus {{ border: 2px solid {colors['accent']}; }}"
        )
        self.btn_leave.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_leave, stretch=1)

        self.btn_stay = QPushButton("Seguir jugando", self)
        self.btn_stay.setProperty("variant", "primary")
        self.btn_stay.setCursor(Qt.PointingHandCursor)
        self.btn_stay.setMinimumHeight(44)
        self.btn_stay.setAutoDefault(True)
        self.btn_stay.setDefault(True)
        self.btn_stay.setStyleSheet(
            f"QPushButton {{ background-color: {colors['accent']}; "
            f"color: {colors['text_on_accent']}; border: 2px solid {colors['accent']}; "
            "border-radius: 10px; padding: 8px 18px; font-size: 14px; font-weight: 700; "
            "min-height: 44px; } "
            f"QPushButton:hover {{ background-color: {colors['accent_hover']}; "
            f"border-color: {colors['accent_hover']}; }} "
            f"QPushButton:focus {{ border: 2px solid {colors['primary_focus_border']}; }}"
        )
        self.btn_stay.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_stay, stretch=1)

        lay.addLayout(btn_row)
        self.btn_stay.setFocus()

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
        self._sync_state_signals()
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
        painter = _HighContrastGamePainter(self)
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
        variant: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.game = game
        self.variant: str = normalize_game_variant(
            variant
            if variant is not None
            else getattr(game, "variant", GAME_VARIANT_STANDARD)
        )
        try:
            self.game.variant = self.variant
        except Exception:
            pass
        self.mode = "sin_gestos" if mode == "sin_gestos" else "gestos"
        self.profile_name = profile_name
        self.score_store = score_store or ScoreStore()
        self._on_pause_changed = on_pause_changed
        self._vision_pause_notified: bool = False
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
        self.best_session_score: int = 0
        self._sync_peak_score()

        self.setWindowTitle(f"MOVA — {game.title}")
        self.resize(1280, 820)
        self.setMinimumSize(720, 560)
        self.setWindowState(self.windowState() | Qt.WindowMaximized)
        self.setStyleSheet("QMainWindow { background-color: #0F1117; color: #eef0f5; }")

        central = QWidget(self)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Barra superior compacta del juego (alto contraste sobre fondo oscuro)
        top_bar = QHBoxLayout()
        mode_tag = (
            "Modo: jugar sin gestos (teclado)"
            if self.mode == "sin_gestos"
            else "Modo: gestos faciales"
        )
        self.lbl_mode = QLabel(mode_tag)
        self.lbl_mode.setStyleSheet(
            "background-color: #161A23; color: #93C5FD; border: 1px solid #2A2F3A; "
            "padding: 6px 12px; border-radius: 10px; font-weight: 700; font-size: 13.5px;"
        )
        top_bar.addWidget(self.lbl_mode)

        colors = _theme_colors()
        self.lbl_variant = QLabel(GAME_VARIANT_LABELS[self.variant])
        self.lbl_variant.setStyleSheet(
            f"background-color: {colors.get('accent_soft', 'rgba(10, 132, 255, 0.16)')}; "
            f"color: {colors['accent']}; border: 1px solid {colors['accent']}; "
            "padding: 5px 10px; border-radius: 10px; font-weight: 700; font-size: 12.5px;"
        )
        self.lbl_variant.setVisible(self.variant == GAME_VARIANT_EXTENDED)
        top_bar.addWidget(self.lbl_variant)

        best = max(
            self.best_session_score,
            self.score_store.get_high_score(
                game.score_key, profile_name=profile_name, variant=self.variant
            ),
        )
        self.lbl_best = QLabel(f"Récord: {best}")
        self.lbl_best.setStyleSheet(
            "color: #FBBF24; font-weight: 700; padding: 0 8px; font-size: 14px;"
        )
        top_bar.addWidget(self.lbl_best)

        top_bar.addStretch()

        self.btn_reset = QPushButton("Reiniciar")
        self.btn_reset.setFocusPolicy(Qt.NoFocus)
        self.btn_reset.setCursor(Qt.PointingHandCursor)
        self.btn_reset.setMinimumHeight(38)
        self.btn_reset.setStyleSheet(
            "QPushButton { background-color: #1E2430; color: #F3F4F6; padding: 7px 14px; "
            "border: 1px solid #3A4150; border-radius: 10px; font-weight: 600; font-size: 13.5px; } "
            "QPushButton:hover { border-color: #60A5FA; background-color: #252B3B; }"
        )
        self.btn_reset.clicked.connect(self._reset_game)
        top_bar.addWidget(self.btn_reset)

        colors = _theme_colors()
        warn_col = colors["warning_text"] if colors.get("theme") != "light" else colors["warning"]
        self.btn_exit = QPushButton("Salir al menú")
        self.btn_exit.setProperty("variant", "ghost")
        self.btn_exit.setFocusPolicy(Qt.NoFocus)
        self.btn_exit.setCursor(Qt.PointingHandCursor)
        self.btn_exit.setMinimumHeight(38)
        self.btn_exit.setStyleSheet(
            "QPushButton { background-color: transparent; "
            f"color: {warn_col}; padding: 7px 14px; "
            "border: 1px solid #3A4150; border-radius: 10px; font-weight: 700; font-size: 13.5px; } "
            f"QPushButton:hover {{ background-color: rgba(255, 159, 10, 0.14); border-color: {warn_col}; }}"
        )
        self.btn_exit.clicked.connect(self._on_exit_clicked)
        top_bar.addWidget(self.btn_exit)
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

        # Pie con controles del prototipo (>= 13 px, alto contraste >= 4.5:1)
        self.lbl_controls = QLabel(
            f"Controles: {game.controls_hint}   |   Teclado: Flechas/WASD, Z/Espacio = A, Enter = Start"
        )
        self.lbl_controls.setStyleSheet(
            "color: #CBD5E1; font-size: 13.5px; font-weight: 500; padding: 2px 4px;"
        )
        self.lbl_controls.setAlignment(Qt.AlignCenter)
        root.addWidget(self.lbl_controls)

        self.setCentralWidget(central)
        self.canvas.setFocus()

    def set_keyboard_only_mode(self) -> None:
        self.mode = "sin_gestos"
        self.lbl_mode.setText("Modo: jugar sin gestos (teclado)")
        self.canvas.setFocus()

    def _on_exit_clicked(self) -> None:
        if self.game.game_over:
            self.close()
            return
        was_paused = self.game.paused
        self.canvas.release_all_buttons()
        if not was_paused:
            self.game.paused = True
            self._handle_pause_changed(True)
            self.canvas.update()

        dlg = _ConfirmExitDialog(self)
        should_exit = dlg.exec() == QDialog.Accepted
        if should_exit:
            self.close()
            return

        if not was_paused:
            self.game.paused = False
            self._handle_pause_changed(False)
            self.canvas.update()
        self.canvas.setFocus()

    def _request_no_gestures(self) -> None:
        self.set_keyboard_only_mode()
        self.switch_to_no_gestures_requested.emit()

    def _sync_peak_score(self, score: Optional[int] = None) -> int:
        """Actualiza y retorna el puntaje máximo alcanzado en toda la sesión."""
        current = int(getattr(self.game, "score", 0) or 0)
        if hasattr(self.game, "get_best_session_score"):
            game_peak = int(self.game.get_best_session_score() or 0)
        else:
            game_peak = int(getattr(self.game, "best_session_score", 0) or 0)
        peak = max(int(getattr(self, "best_session_score", 0)), current, game_peak)
        if score is not None:
            peak = max(peak, int(score))
        self.best_session_score = peak
        return peak

    def _reset_game(self) -> None:
        self._sync_peak_score()
        self.game.reset()
        self.canvas.release_all_buttons()
        self.canvas.setFocus()
        self.canvas.update()

    def _handle_pause_changed(self, paused: bool) -> None:
        if self._on_pause_changed is not None:
            # En modo Extendido con menú de pausa navegable activo, evitar notificar
            # game_paused=True al servicio de visión para permitir gestos ↑, ↓ y A.
            # En modo Estándar se mantiene intacto el bloqueo R10.17 (solo Start).
            if (
                paused
                and self.variant == GAME_VARIANT_EXTENDED
                and self.game.is_pause_menu_active()
            ):
                if self._vision_pause_notified:
                    self._vision_pause_notified = False
                    self._on_pause_changed(False)
            else:
                self._vision_pause_notified = bool(paused)
                self._on_pause_changed(bool(paused))
        self.pause_changed.emit(paused)

    def _handle_score_changed(self, score: int) -> None:
        peak_score = self._sync_peak_score(score)
        best = max(
            peak_score,
            self.score_store.get_high_score(
                self.game.score_key,
                profile_name=self.profile_name,
                variant=self.variant,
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

    def _record_session_score(self) -> int:
        """Persiste en ScoreStore el puntaje máximo alcanzado en la sesión."""
        duration_s = self.get_session_duration_s()
        gesture_counts = self.get_gesture_counts()
        final_score = self._sync_peak_score()
        self.last_duration_s = duration_s
        self.last_gesture_counts = dict(gesture_counts)
        self.score_store.record_session(
            score_key=self.game.score_key,
            score=final_score,
            mode=self.mode,
            profile_name=self.profile_name,
            duration_s=duration_s,
            gesture_counts=gesture_counts,
            played_at=datetime.now().astimezone().isoformat(),
            variant=self.variant,
        )
        return final_score

    def closeEvent(self, event) -> None:
        self._sync_peak_score()
        self.canvas.stop()
        # Asegurar que el motor de visión nunca quede en estado pausado al cerrar la partida
        if self._on_pause_changed is not None:
            try:
                self._vision_pause_notified = False
                self._on_pause_changed(False)
            except Exception:
                pass
        if not self._closed_emitted:
            self._closed_emitted = True
            final_score = self._record_session_score()
            self.game_closed.emit(self.game.score_key, final_score, self.mode)
        super().closeEvent(event)


# Alias de compatibilidad para referencias externas
GameHostWidget = GameHostWindow
