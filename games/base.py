"""Contrato común para los 5 minijuegos propios de MOVA (Parte F, F.3.1, R9.8).

Reglas cubiertas:
- R9.8 [C]: Los minijuegos NUNCA acceden a la cámara ni al reconocedor directamente.
  Reciben únicamente eventos lógicos de las 6 entradas del control prototipo.
- F.3.1 [C]: Contrato mínimo `reset()`, `handle_event(event)`, `update(dt)`, `draw(surface)`
  y atributos `score`, `score_key`, `game_over`.
- F.3.4 [C]: La pausa en todos los minijuegos se controla con `Start`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import functools
import inspect
from typing import Any, Callable, Literal, Optional
import weakref

PROTOTYPE_BUTTONS = ("Arriba", "Abajo", "Izquierda", "Derecha", "A", "Start")

GAME_VARIANT_STANDARD: Literal["standard"] = "standard"
GAME_VARIANT_EXTENDED: Literal["extended"] = "extended"
GAME_VARIANT_VALUES: tuple[str, str] = (GAME_VARIANT_STANDARD, GAME_VARIANT_EXTENDED)
GAME_VARIANT_LABELS: dict[str, str] = {
    GAME_VARIANT_STANDARD: "Estándar",
    GAME_VARIANT_EXTENDED: "Extendido",
}

_session_game_variant: str = GAME_VARIANT_STANDARD
_session_variant_listeners: list[weakref.ref[Any]] = []


def normalize_game_variant(variant: Optional[str]) -> Literal["standard", "extended"]:
    """Normaliza cualquier valor de variante al conjunto interno `standard` | `extended`."""
    raw = str(variant or "").strip().lower()
    if raw in ("extended", "extendido"):
        return GAME_VARIANT_EXTENDED
    return GAME_VARIANT_STANDARD


def get_session_game_variant() -> Literal["standard", "extended"]:
    """Punto único de verdad en sesión (no persistente) de la variante de minijuegos."""
    return (
        GAME_VARIANT_EXTENDED
        if _session_game_variant == GAME_VARIANT_EXTENDED
        else GAME_VARIANT_STANDARD
    )


def _make_listener_ref(callback: Callable[[str], None]) -> weakref.ref[Any]:
    if inspect.ismethod(callback):
        return weakref.WeakMethod(callback)
    return weakref.ref(callback)


def subscribe_session_game_variant(callback: Callable[[str], None]) -> None:
    """Suscribe un callback (vía referencia débil) a cambios de la variante en sesión."""
    live: list[weakref.ref[Any]] = []
    already = False
    for ref in _session_variant_listeners:
        cb = ref()
        if cb is None:
            continue
        live.append(ref)
        if cb == callback:
            already = True
    if not already:
        live.append(_make_listener_ref(callback))
    _session_variant_listeners[:] = live


def unsubscribe_session_game_variant(callback: Callable[[str], None]) -> None:
    """Elimina un callback previamente suscrito a cambios de variante en sesión."""
    _session_variant_listeners[:] = [
        ref
        for ref in _session_variant_listeners
        if (cb := ref()) is not None and cb != callback
    ]


def set_session_game_variant(variant: Optional[str]) -> Literal["standard", "extended"]:
    """Actualiza la variante activa solo en memoria de sesión y notifica suscriptores."""
    global _session_game_variant
    normalized = normalize_game_variant(variant)
    changed = normalized != _session_game_variant
    _session_game_variant = normalized
    if changed:
        live: list[weakref.ref[Any]] = []
        callbacks: list[Callable[[str], None]] = []
        for ref in _session_variant_listeners:
            cb = ref()
            if cb is not None:
                live.append(ref)
                callbacks.append(cb)
        _session_variant_listeners[:] = live
        for cb in callbacks:
            try:
                cb(normalized)
            except Exception:
                pass
    return normalized


def reset_session_game_variant() -> Literal["standard", "extended"]:
    """Restablece la variante de sesión a `"standard"` (valor inicial al arrancar)."""
    return set_session_game_variant(GAME_VARIANT_STANDARD)


@dataclass(frozen=True)
class GameEvent:
    """Evento lógico de entrada enviado por SendInput/teclado o gestor de acciones."""

    kind: Literal["press", "release"]
    button: str


@dataclass(frozen=True)
class MenuOption:
    """Opción navegable en menús internos y pausa extendida (`variant == 'extended'`)."""

    id: str
    label: str
    description: str = ""


EXTENDED_PAUSE_OPTIONS: tuple[MenuOption, ...] = (
    MenuOption("resume", "Continuar partida", "Vuelve a la partida en curso"),
    MenuOption("change_mode", "Cambiar modo / tamaño", "Vuelve al menú interno del juego"),
    MenuOption("restart", "Reiniciar partida", "Comienza una partida nueva"),
)

_KEYBOARD_CONFIRM_BUTTONS: frozenset[str] = frozenset(
    {"Enter", "Return", "Espacio", "Space", "Start"}
)


class BaseMiniGame(ABC):
    """Clase base abstracta de los 5 minijuegos propios de MOVA."""

    title: str = "Minijuego"
    subtitle: str = ""
    score_key: str = "minigame"
    controls_hint: str = "↑ ↓ ← → mover | Start pausa"

    def __init__(
        self,
        variant: str = GAME_VARIANT_STANDARD,
        hold_confirm_ms: int = 600,
    ) -> None:
        pending = getattr(self, "_init_variant_override", None)
        self.variant: str = normalize_game_variant(
            pending if pending is not None else variant
        )
        self.hold_confirm_ms: int = max(100, int(hold_confirm_ms))
        self.score: int = 0
        self.game_over: bool = False
        self.paused: bool = False
        self.status_message: str = ""
        self.in_internal_menu: bool = False
        self._internal_menu_index: int = 0
        self._pause_menu_index: int = 0
        self._menu_a_held: bool = False
        self._menu_a_hold_ms: float = 0.0
        self._menu_hold_progress: float = 0.0
        self._menu_hold_triggered: bool = False
        self._hold_driven_by_host: bool = False
        self.session_metadata: dict[str, Any] = {"variant": self.variant}

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)

        orig_init = cls.__dict__.get("__init__")
        if orig_init is not None and not getattr(orig_init, "_mova_variant_wrapped", False):
            sig = inspect.signature(orig_init)
            params = sig.parameters
            accepts_variant = ("variant" in params) or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
            if not accepts_variant:

                @functools.wraps(orig_init)
                def _wrapped_init(
                    self: BaseMiniGame, *args: Any, **init_kwargs: Any
                ) -> None:
                    has_explicit = "variant" in init_kwargs
                    variant_arg = init_kwargs.pop("variant", None)
                    if has_explicit:
                        self._init_variant_override = normalize_game_variant(variant_arg)
                    try:
                        orig_init(self, *args, **init_kwargs)
                    finally:
                        self.__dict__.pop("_init_variant_override", None)
                    if has_explicit:
                        self.variant = normalize_game_variant(variant_arg)
                    elif not hasattr(self, "variant"):
                        self.variant = GAME_VARIANT_STANDARD

                setattr(_wrapped_init, "_mova_variant_wrapped", True)
                cls.__init__ = _wrapped_init  # type: ignore[method-assign]

        orig_draw = cls.__dict__.get("draw")
        if (
            orig_draw is None
            or getattr(orig_draw, "__isabstractmethod__", False)
            or getattr(orig_draw, "_mova_overlay_wrapped", False)
        ):
            return

        @functools.wraps(orig_draw)
        def _wrapped_draw(
            self: BaseMiniGame, surface: Any, width: int = 640, height: int = 480
        ) -> None:
            was_paused = self.paused
            was_game_over = self.game_over
            in_menu = bool(getattr(self, "in_internal_menu", False))
            if was_paused or was_game_over or in_menu:
                # Ocultar temporalmente el texto nativo de PAUSA/VICTORIA/FIN para que solo se dibuje la tarjeta limpia
                self.paused = False
                self.game_over = False
                try:
                    orig_draw(self, surface, width, height)
                finally:
                    self.paused = was_paused
                    self.game_over = was_game_over
                self.draw_status_overlay(surface, width, height)
            else:
                orig_draw(self, surface, width, height)

        setattr(_wrapped_draw, "_mova_overlay_wrapped", True)
        cls.draw = _wrapped_draw  # type: ignore[method-assign]

    def draw_status_overlay(
        self, surface: Any, width: int = 640, height: int = 480
    ) -> None:
        """Dibuja la tarjeta superpuesta de menú interno extendido, PAUSA o FIN DE LA PARTIDA."""
        if self.is_extended_variant() and self.in_internal_menu:
            options = self.get_internal_menu_options()
            if options:
                self._draw_navigable_menu_overlay(
                    surface,
                    width,
                    height,
                    title=self.get_internal_menu_title(),
                    subtitle=self.get_internal_menu_subtitle(),
                    options=options,
                    selected_index=self._internal_menu_index,
                )
                return

        if self.is_pause_menu_active():
            self._draw_navigable_menu_overlay(
                surface,
                width,
                height,
                title="PAUSA",
                subtitle="Modo Extendido",
                options=self.get_pause_menu_options(),
                selected_index=self._pause_menu_index,
            )
            return

        if not (self.game_over or self.paused):
            return
        if surface is None or not hasattr(surface, "drawRoundedRect"):
            return
        try:
            from PySide6.QtCore import QRectF, Qt
            from PySide6.QtGui import QBrush, QColor, QFont, QPen
        except Exception:
            return

        w = max(1.0, float(width))
        h = max(1.0, float(height))

        surface.save()
        try:
            # Oscurecimiento suave del tablero para aislar sprites subyacentes
            surface.fillRect(0, 0, int(w), int(h), QColor(10, 12, 18, 130))

            card_w = min(470.0, max(320.0, w * 0.64))
            card_h = 192.0 if self.game_over else 154.0
            card_x = (w - card_w) / 2.0
            card_y = (h - card_h) / 2.0
            card_rect = QRectF(card_x, card_y, card_w, card_h)

            # Tarjeta oscura semitransparente (~86% opacidad), radio 14 px, borde sutil
            surface.setBrush(QBrush(QColor(15, 19, 28, 220)))
            surface.setPen(QPen(QColor(148, 163, 184, 115), 1.5))
            surface.drawRoundedRect(card_rect, 14.0, 14.0)

            title_font = QFont("Segoe UI", 18, QFont.Bold)
            sub_font = QFont("Segoe UI", 11, QFont.DemiBold)
            hint_font = QFont("Segoe UI", 10, QFont.Bold)

            if self.game_over:
                surface.setFont(title_font)
                surface.setPen(QColor("#F8FAFC"))
                surface.drawText(
                    QRectF(card_x + 16, card_y + 18, card_w - 32, 36),
                    Qt.AlignCenter,
                    "FIN DE LA PARTIDA",
                )

                clean_msg = str(self.status_message or "").strip()
                if clean_msg and str(self.score) not in clean_msg:
                    sub_text = f"{clean_msg}\nPuntos: {self.score}"
                elif clean_msg:
                    sub_text = clean_msg
                else:
                    sub_text = f"Puntuación final: {self.score}"
                surface.setFont(sub_font)
                surface.setPen(QColor("#E2E8F0"))
                surface.drawText(
                    QRectF(card_x + 20, card_y + 58, card_w - 40, 56),
                    Qt.AlignCenter | Qt.TextWordWrap,
                    sub_text,
                )

                pill_rect = QRectF(card_x + 24, card_y + card_h - 54, card_w - 48, 36)
                surface.setBrush(QBrush(QColor(10, 132, 255, 44)))
                surface.setPen(QPen(QColor(96, 165, 250, 165), 1.2))
                surface.drawRoundedRect(pill_rect, 10.0, 10.0)
                surface.setFont(hint_font)
                surface.setPen(QColor("#E0F2FE"))
                surface.drawText(
                    pill_rect,
                    Qt.AlignCenter,
                    "↻  Pulsa A o Espacio para reiniciar",
                )
            else:
                surface.setFont(title_font)
                surface.setPen(QColor("#F8FAFC"))
                surface.drawText(
                    QRectF(card_x + 16, card_y + 18, card_w - 32, 38),
                    Qt.AlignCenter,
                    "PAUSA",
                )

                surface.setFont(sub_font)
                surface.setPen(QColor("#CBD5E1"))
                surface.drawText(
                    QRectF(card_x + 18, card_y + 60, card_w - 36, 26),
                    Qt.AlignCenter,
                    "Partida en pausa",
                )

                pill_rect = QRectF(card_x + 24, card_y + card_h - 50, card_w - 48, 34)
                surface.setBrush(QBrush(QColor(148, 163, 184, 34)))
                surface.setPen(QPen(QColor(148, 163, 184, 120), 1.0))
                surface.drawRoundedRect(pill_rect, 10.0, 10.0)
                surface.setFont(hint_font)
                surface.setPen(QColor("#E2E8F0"))
                surface.drawText(
                    pill_rect,
                    Qt.AlignCenter,
                    "▶  Pulsa Start o Enter para continuar",
                )
        finally:
            surface.restore()

    def _draw_navigable_menu_overlay(
        self,
        surface: Any,
        width: int,
        height: int,
        *,
        title: str,
        subtitle: str,
        options: tuple[MenuOption, ...],
        selected_index: int,
    ) -> None:
        if not options or surface is None or not hasattr(surface, "drawRoundedRect"):
            return
        try:
            from PySide6.QtCore import QRectF, Qt
            from PySide6.QtGui import QBrush, QColor, QFont, QPen
        except Exception:
            return

        w = max(1.0, float(width))
        h = max(1.0, float(height))
        n = len(options)
        sel = max(0, min(selected_index, n - 1))

        row_h = 52.0
        row_gap = 10.0
        header_h = 78.0
        footer_h = 50.0
        card_w = min(500.0, max(340.0, w * 0.70))
        card_h = min(h - 24.0, header_h + n * row_h + max(0, n - 1) * row_gap + footer_h + 16.0)
        card_x = (w - card_w) / 2.0
        card_y = (h - card_h) / 2.0

        surface.save()
        try:
            surface.fillRect(0, 0, int(w), int(h), QColor(10, 12, 18, 155))

            card_rect = QRectF(card_x, card_y, card_w, card_h)
            surface.setBrush(QBrush(QColor(15, 19, 28, 232)))
            surface.setPen(QPen(QColor(148, 163, 184, 130), 1.5))
            surface.drawRoundedRect(card_rect, 14.0, 14.0)

            surface.setFont(QFont("Segoe UI", 18, QFont.Bold))
            surface.setPen(QColor("#F8FAFC"))
            surface.drawText(
                QRectF(card_x + 20, card_y + 14, card_w - 40, 34),
                Qt.AlignCenter,
                title,
            )

            surface.setFont(QFont("Segoe UI", 10, QFont.DemiBold))
            surface.setPen(QColor("#94A3B8"))
            surface.drawText(
                QRectF(card_x + 20, card_y + 46, card_w - 40, 22),
                Qt.AlignCenter,
                subtitle,
            )

            list_y = card_y + header_h
            opt_w = card_w - 44.0
            opt_x = card_x + 22.0
            opt_font = QFont("Segoe UI", 12, QFont.Bold)
            desc_font = QFont("Segoe UI", 9)

            for idx, opt in enumerate(options):
                y = list_y + idx * (row_h + row_gap)
                rect = QRectF(opt_x, y, opt_w, row_h)
                is_sel = idx == sel

                if is_sel:
                    surface.setBrush(QBrush(QColor(10, 132, 255, 58)))
                    surface.setPen(QPen(QColor("#38BDF8"), 2.0))
                else:
                    surface.setBrush(QBrush(QColor(30, 36, 48, 185)))
                    surface.setPen(QPen(QColor(71, 85, 105, 120), 1.0))
                surface.drawRoundedRect(rect, 10.0, 10.0)

                if is_sel and self._menu_hold_progress > 0.0:
                    fill_w = max(8.0, (opt_w - 4.0) * min(1.0, self._menu_hold_progress))
                    prog_rect = QRectF(opt_x + 2.0, y + row_h - 7.0, fill_w, 5.0)
                    surface.setPen(Qt.NoPen)
                    surface.setBrush(QBrush(QColor("#38BDF8")))
                    surface.drawRoundedRect(prog_rect, 2.5, 2.5)

                prefix = "▸  " if is_sel else "   "
                surface.setFont(opt_font)
                surface.setPen(QColor("#F8FAFC") if is_sel else QColor("#CBD5E1"))
                if opt.description:
                    surface.drawText(
                        QRectF(opt_x + 14, y + 6, opt_w - 28, 22),
                        Qt.AlignLeft | Qt.AlignVCenter,
                        f"{prefix}{opt.label}",
                    )
                    surface.setFont(desc_font)
                    surface.setPen(QColor("#BAE6FD") if is_sel else QColor("#94A3B8"))
                    surface.drawText(
                        QRectF(opt_x + 28, y + 27, opt_w - 42, 18),
                        Qt.AlignLeft | Qt.AlignVCenter,
                        opt.description,
                    )
                else:
                    surface.drawText(
                        QRectF(opt_x + 14, y, opt_w - 28, row_h),
                        Qt.AlignLeft | Qt.AlignVCenter,
                        f"{prefix}{opt.label}",
                    )

            hint_rect = QRectF(card_x + 22, card_y + card_h - 42, card_w - 44, 28)
            surface.setBrush(QBrush(QColor(148, 163, 184, 28)))
            surface.setPen(QPen(QColor(148, 163, 184, 95), 1.0))
            surface.drawRoundedRect(hint_rect, 8.0, 8.0)
            surface.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
            surface.setPen(QColor("#E2E8F0"))
            surface.drawText(
                hint_rect,
                Qt.AlignCenter,
                "↑ ↓ elegir  ·  Mantén A o pulsa Enter/Espacio para confirmar",
            )
        finally:
            surface.restore()

    # ------------------------------------------------------------------
    # Sistema opcional de menú interno y pausa navegable (solo Extendido)
    # ------------------------------------------------------------------

    def is_extended_variant(self) -> bool:
        return self.variant == GAME_VARIANT_EXTENDED

    def get_internal_menu_title(self) -> str:
        return self.title

    def get_internal_menu_subtitle(self) -> str:
        return "Elige una opción para comenzar"

    def get_internal_menu_options(self) -> tuple[MenuOption, ...]:
        return ()

    def get_pause_menu_options(self) -> tuple[MenuOption, ...]:
        return EXTENDED_PAUSE_OPTIONS

    def has_internal_menu(self) -> bool:
        return self.is_extended_variant() and bool(self.get_internal_menu_options())

    def is_pause_menu_active(self) -> bool:
        return (
            self.is_extended_variant()
            and self.paused
            and not self.game_over
            and not self.in_internal_menu
        )

    def is_menu_active(self) -> bool:
        return self.is_extended_variant() and (
            self.in_internal_menu or self.is_pause_menu_active()
        )

    def get_active_menu_index(self) -> int:
        if self.in_internal_menu:
            return self._internal_menu_index
        return self._pause_menu_index

    def get_session_metadata(self) -> dict[str, Any]:
        return dict(self.session_metadata)

    def _reset_menu_hold_state(self) -> None:
        self._menu_a_held = False
        self._menu_a_hold_ms = 0.0
        self._menu_hold_progress = 0.0
        self._menu_hold_triggered = False
        self._hold_driven_by_host = False

    def open_internal_menu(self) -> bool:
        """Abre el menú interno del juego si `variant == 'extended'` y define opciones."""
        if not self.has_internal_menu():
            return False
        options = self.get_internal_menu_options()
        self._internal_menu_index = max(0, min(self._internal_menu_index, len(options) - 1))
        self.in_internal_menu = True
        self.paused = False
        self.game_over = False
        self._reset_menu_hold_state()
        return True

    def close_internal_menu(self) -> None:
        self.in_internal_menu = False
        self._reset_menu_hold_state()

    def on_internal_menu_selected(self, option_id: str) -> None:
        """Hook sobrescribible cuando el jugador confirma una opción del menú interno."""
        self.close_internal_menu()

    def restart_match(self) -> None:
        """Reinicia la partida conservando la configuración elegida sin volver al menú."""
        self.in_internal_menu = False
        self.paused = False
        self._reset_menu_hold_state()
        self.reset()

    def on_pause_menu_selected(self, option_id: str) -> None:
        """Ejecuta la opción seleccionada del menú de pausa extendido."""
        self._reset_menu_hold_state()
        if option_id == "resume":
            self.paused = False
        elif option_id == "change_mode":
            self.paused = False
            if not self.open_internal_menu():
                self.restart_match()
        elif option_id == "restart":
            self.restart_match()

    def _confirm_active_menu(self) -> None:
        if not self.is_menu_active():
            return
        if self.in_internal_menu:
            options = self.get_internal_menu_options()
            if not options:
                self.close_internal_menu()
                return
            idx = max(0, min(self._internal_menu_index, len(options) - 1))
            chosen = options[idx]
            self._reset_menu_hold_state()
            self.on_internal_menu_selected(chosen.id)
        elif self.is_pause_menu_active():
            options = self.get_pause_menu_options()
            if not options:
                self.paused = False
                self._reset_menu_hold_state()
                return
            idx = max(0, min(self._pause_menu_index, len(options) - 1))
            chosen = options[idx]
            self._reset_menu_hold_state()
            self.on_pause_menu_selected(chosen.id)

    def handle_menu_event(self, event: GameEvent) -> bool:
        """Procesa navegación y confirmación en menús solo cuando `variant == 'extended'`.

        Devuelve `True` si el evento fue consumido por el menú interno o de pausa.
        En `variant == 'standard'` devuelve siempre `False`.
        """
        if not self.is_extended_variant():
            return False

        # Abrir menú de pausa extendido con Start durante una partida activa
        if not self.is_menu_active():
            if event.kind == "press" and event.button == "Start" and not self.game_over:
                self.paused = True
                self._pause_menu_index = 0
                self._reset_menu_hold_state()
                return True
            return False

        if event.kind == "release":
            if event.button == "A":
                self._reset_menu_hold_state()
            return True

        if event.kind != "press":
            return True

        options = (
            self.get_internal_menu_options()
            if self.in_internal_menu
            else self.get_pause_menu_options()
        )
        if not options:
            self.in_internal_menu = False
            self.paused = False
            self._reset_menu_hold_state()
            return True

        if event.button == "Arriba":
            if self.in_internal_menu:
                self._internal_menu_index = (self._internal_menu_index - 1) % len(options)
            else:
                self._pause_menu_index = (self._pause_menu_index - 1) % len(options)
            self._reset_menu_hold_state()
            return True

        if event.button == "Abajo":
            if self.in_internal_menu:
                self._internal_menu_index = (self._internal_menu_index + 1) % len(options)
            else:
                self._pause_menu_index = (self._pause_menu_index + 1) % len(options)
            self._reset_menu_hold_state()
            return True

        if event.button == "A":
            self._menu_a_held = True
            self._menu_a_hold_ms = 0.0
            self._menu_hold_progress = 0.0
            self._menu_hold_triggered = False
            return True

        if event.button in _KEYBOARD_CONFIRM_BUTTONS:
            self._confirm_active_menu()
            return True

        return True

    def update_menu(self, dt: float) -> bool:
        """Avanza el temporizador de mantener `A` mientras un menú extendido está abierto.

        Devuelve `True` si el menú está activo y la simulación del juego debe mantenerse detenida.
        """
        if not self.is_menu_active():
            return False
        if (
            self._menu_a_held
            and not self._hold_driven_by_host
            and not self._menu_hold_triggered
        ):
            self._menu_a_hold_ms += max(0.0, float(dt)) * 1000.0
            target_ms = max(100.0, float(self.hold_confirm_ms))
            self._menu_hold_progress = min(1.0, self._menu_a_hold_ms / target_ms)
            if self._menu_a_hold_ms >= target_ms:
                self._menu_hold_triggered = True
                self._confirm_active_menu()
        return True

    def toggle_pause(self) -> None:
        """Alterna pausa excepto si la partida ya terminó (F.3.4)."""
        if not self.game_over:
            self.paused = not self.paused
            if self.paused and self.is_extended_variant():
                self._pause_menu_index = 0
                self._reset_menu_hold_state()

    def set_hold_state(
        self, button: str, duration_ms: int, hold_confirm_ms: int = 600
    ) -> None:
        """Hook opcional para juegos que usan pulsación mantenida (R7.17, F.4) y menús extendidos."""
        self.hold_confirm_ms = max(100, int(hold_confirm_ms))
        if not self.is_menu_active():
            if self._hold_driven_by_host:
                self._reset_menu_hold_state()
            return
        if button == "A" and duration_ms > 0:
            self._hold_driven_by_host = True
            self._menu_hold_progress = min(
                1.0, float(duration_ms) / float(self.hold_confirm_ms)
            )
            if duration_ms >= self.hold_confirm_ms and not self._menu_hold_triggered:
                self._menu_hold_triggered = True
                self._confirm_active_menu()
        elif self._hold_driven_by_host or not self._menu_a_held:
            self._hold_driven_by_host = False
            self._menu_hold_progress = 0.0
            self._menu_hold_triggered = False

    @abstractmethod
    def reset(self) -> None:
        """Reinicia la partida desde cero."""

    @abstractmethod
    def handle_event(self, event: GameEvent) -> None:
        """Procesa un evento lógico de entrada (press / release)."""

    @abstractmethod
    def update(self, dt: float) -> None:
        """Avanza la simulación del juego `dt` segundos."""

    @abstractmethod
    def draw(self, surface: Any, width: int = 640, height: int = 480) -> None:
        """Dibuja el estado actual del juego sobre `surface` (QPainter)."""
