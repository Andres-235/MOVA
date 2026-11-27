"""Interfaz de usuario de escritorio en PySide6 para MOVA (Fase 2)."""

from .floating_overlay import FloatingCameraOverlay
from .main_window import MainWindow
from .vision_service import VisionService

__all__ = [
    "FloatingCameraOverlay",
    "MainWindow",
    "VisionService",
]
