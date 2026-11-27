"""Inyección de entradas de teclado en Windows vía SendInput y scancodes (R9.12).

Reglas cubiertas:
- R9.12 [C]: Usar `SendInput` / scancodes de hardware directamente (descartando `pyautogui`).
- R9.4 / R10.19 [C]: `release_all()` libera inmediatamente todas las teclas activas para
  garantizar cero botones atascados (R9.5 #2, C5 #2).
- C1: Esta capa solo mapea nombres lógicos de botón a scancodes; nunca conoce el significado
  semántico de un botón dentro de un juego.
"""

from __future__ import annotations

import atexit
import ctypes
import platform
import threading
import weakref
from ctypes import wintypes
from typing import Mapping, Optional

from .interfaces import InputSink

# Constantes de la API Win32 SendInput
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

# Tipo ULONG_PTR dependiente de arquitectura (64 bits en Windows 10/11 x64)
ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("ii", _INPUT_UNION),
    ]


# Scancodes de hardware IBM PC Set 1: (scancode, is_extended)
# Las teclas de flecha requieren KEYEVENTF_EXTENDEDKEY para que RetroArch y Windows
# las reconozcan como cruceta y no como teclado numérico.
SCANCODES: dict[str, tuple[int, bool]] = {
    # Direcciones (extendidas)
    "up": (0x48, True),
    "down": (0x50, True),
    "left": (0x4B, True),
    "right": (0x4D, True),
    # Control / sistema
    "enter": (0x1C, False),
    "return": (0x1C, False),
    "space": (0x39, False),
    "esc": (0x01, False),
    "escape": (0x01, False),
    "tab": (0x0F, False),
    "backspace": (0x0E, False),
    "lshift": (0x2A, False),
    "rshift": (0x36, False),
    "lctrl": (0x1D, False),
    "rctrl": (0x1D, True),
    "lalt": (0x38, False),
    "ralt": (0x38, True),
    # Letras (layout estándar US/ES físico)
    "q": (0x10, False),
    "w": (0x11, False),
    "e": (0x12, False),
    "r": (0x13, False),
    "t": (0x14, False),
    "y": (0x15, False),
    "u": (0x16, False),
    "i": (0x17, False),
    "o": (0x18, False),
    "p": (0x19, False),
    "a": (0x1E, False),
    "s": (0x1F, False),
    "d": (0x20, False),
    "f": (0x21, False),
    "g": (0x22, False),
    "h": (0x23, False),
    "j": (0x24, False),
    "k": (0x25, False),
    "l": (0x26, False),
    "z": (0x2C, False),
    "x": (0x2D, False),
    "c": (0x2E, False),
    "v": (0x2F, False),
    "b": (0x30, False),
    "n": (0x31, False),
    "m": (0x32, False),
    # Números fila superior
    "1": (0x02, False),
    "2": (0x03, False),
    "3": (0x04, False),
    "4": (0x05, False),
    "5": (0x06, False),
    "6": (0x07, False),
    "7": (0x08, False),
    "8": (0x09, False),
    "9": (0x0A, False),
    "0": (0x0B, False),
}

# Mapeo por defecto RetroPad (teclado estándar compatible con RetroArch y minijuegos)
DEFAULT_BUTTON_KEY_MAP: dict[str, str] = {
    "Arriba": "up",
    "Abajo": "down",
    "Izquierda": "left",
    "Derecha": "right",
    "A": "z",
    "B": "x",
    "Y": "a",
    "C": "c",
    "Fuego": "z",
    "Start": "enter",
    "Select": "rshift",
    "Pausa/Select": "enter",
}

_ACTIVE_SINKS: "weakref.WeakSet[SendInputSink]" = weakref.WeakSet()


def _emergency_release_all() -> None:
    """Seguro al cerrar Python para no dejar jamás una tecla atascada."""
    for sink in list(_ACTIVE_SINKS):
        try:
            sink.release_all()
        except Exception:
            pass


atexit.register(_emergency_release_all)


def build_key_input(scancode: int, is_extended: bool, key_up: bool) -> INPUT:
    """Construye la estructura Win32 `INPUT` lista para `SendInput`."""
    flags = KEYEVENTF_SCANCODE
    if is_extended:
        flags |= KEYEVENTF_EXTENDEDKEY
    if key_up:
        flags |= KEYEVENTF_KEYUP

    ki = KEYBDINPUT(wVk=0, wScan=scancode, dwFlags=flags, time=0, dwExtraInfo=0)
    return INPUT(type=INPUT_KEYBOARD, ii=_INPUT_UNION(ki=ki))


class SendInputSink(InputSink):
    """Inyector de entradas reales en Windows usando `user32.SendInput` y scancodes."""

    def __init__(
        self,
        key_map: Optional[Mapping[str, str]] = None,
        enabled: bool = True,
    ) -> None:
        if platform.system() != "Windows":
            raise RuntimeError("SendInputSink requiere Windows 10/11 (DP-06, R9.12).")

        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32.SendInput.argtypes = (
            wintypes.UINT,
            ctypes.POINTER(INPUT),
            ctypes.c_int,
        )
        self._user32.SendInput.restype = wintypes.UINT

        self._key_map: dict[str, str] = dict(DEFAULT_BUTTON_KEY_MAP)
        if key_map:
            self._key_map.update(key_map)

        # Validar que todas las teclas del mapa existan en SCANCODES
        for btn, key_name in self._key_map.items():
            if key_name.lower() not in SCANCODES:
                raise ValueError(
                    f"Tecla desconocida '{key_name}' asignada al botón '{btn}'."
                )

        self._enabled = bool(enabled)
        self._lock = threading.Lock()
        self._pressed: set[str] = set()
        _ACTIVE_SINKS.add(self)

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        """Activa o desactiva la inyección real; al desactivar libera todas las teclas."""
        if not enabled:
            self.release_all()
        with self._lock:
            self._enabled = bool(enabled)

    def get_mapped_key(self, button: str) -> Optional[str]:
        return self._key_map.get(button)

    def set_key_map(self, key_map: Mapping[str, str]) -> None:
        """Actualiza el mapa lógico -> tecla validando scancodes y liberando teclas activas."""
        merged = dict(DEFAULT_BUTTON_KEY_MAP)
        merged.update(key_map)
        for btn, key_name in merged.items():
            if key_name.lower() not in SCANCODES:
                raise ValueError(
                    f"Tecla desconocida '{key_name}' asignada al botón '{btn}'."
                )
        self.release_all()
        with self._lock:
            self._key_map = merged

    def press(self, button: str) -> None:
        with self._lock:
            if button in self._pressed:
                return
            key_name = self._key_map.get(button)
            if key_name is None:
                return
            if self._enabled:
                scancode, is_ext = SCANCODES[key_name.lower()]
                self._send_scancode(scancode, is_ext, key_up=False)
            self._pressed.add(button)

    def release(self, button: str) -> None:
        with self._lock:
            if button not in self._pressed:
                return
            key_name = self._key_map.get(button)
            if key_name is not None and self._enabled:
                scancode, is_ext = SCANCODES[key_name.lower()]
                self._send_scancode(scancode, is_ext, key_up=True)
            self._pressed.discard(button)

    def release_all(self) -> None:
        """Libera en bloque todas las teclas actualmente presionadas (R9.4, R10.19)."""
        with self._lock:
            if not self._pressed:
                return
            buttons_to_release = list(self._pressed)
            self._pressed.clear()
            if not self._enabled:
                return

            events: list[INPUT] = []
            for btn in buttons_to_release:
                key_name = self._key_map.get(btn)
                if key_name is None:
                    continue
                scancode, is_ext = SCANCODES[key_name.lower()]
                events.append(build_key_input(scancode, is_ext, key_up=True))

            if events:
                arr = (INPUT * len(events))(*events)
                self._user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))

    def pressed_buttons(self) -> set[str]:
        with self._lock:
            return set(self._pressed)

    def _send_scancode(self, scancode: int, is_extended: bool, key_up: bool) -> None:
        inp = build_key_input(scancode, is_extended, key_up=key_up)
        sent = self._user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        if sent != 1:
            err = ctypes.get_last_error()
            raise OSError(
                f"SendInput falló al enviar scancode 0x{scancode:02X} (WinError={err})."
            )

    def __enter__(self) -> "SendInputSink":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release_all()


class DryRunInputSink(InputSink):
    """Implementación segura en memoria para pruebas unitarias y modo simulación."""

    def __init__(self, key_map: Optional[Mapping[str, str]] = None) -> None:
        self._key_map: dict[str, str] = dict(DEFAULT_BUTTON_KEY_MAP)
        if key_map:
            self._key_map.update(key_map)
        self._pressed: set[str] = set()
        self.history: list[tuple[str, str]] = []  # ("press"|"release"|"release_all", button)

    def press(self, button: str) -> None:
        if button in self._pressed:
            return
        self._pressed.add(button)
        self.history.append(("press", button))

    def release(self, button: str) -> None:
        if button not in self._pressed:
            return
        self._pressed.discard(button)
        self.history.append(("release", button))

    def release_all(self) -> None:
        if not self._pressed:
            return
        for btn in sorted(self._pressed):
            self.history.append(("release", btn))
        self._pressed.clear()
        self.history.append(("release_all", "*"))

    def set_key_map(self, key_map: Mapping[str, str]) -> None:
        self.release_all()
        merged = dict(DEFAULT_BUTTON_KEY_MAP)
        merged.update(key_map)
        self._key_map = merged

    def pressed_buttons(self) -> set[str]:
        return set(self._pressed)
