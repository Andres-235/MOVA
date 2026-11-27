"""Capa de gestión de acciones e inyección de entradas de MOVA (C1)."""

from .interfaces import InputSink
from .manager import (
    ActionManager,
    ActionManagerConfig,
    ActionState,
    get_foreground_window_pid,
)
from .sendinput_sink import (
    DEFAULT_BUTTON_KEY_MAP,
    INPUT,
    SCANCODES,
    DryRunInputSink,
    SendInputSink,
)

__all__ = [
    "ActionManager",
    "ActionManagerConfig",
    "ActionState",
    "DEFAULT_BUTTON_KEY_MAP",
    "DryRunInputSink",
    "INPUT",
    "InputSink",
    "SCANCODES",
    "SendInputSink",
    "get_foreground_window_pid",
]
