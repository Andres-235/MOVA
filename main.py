"""Punto de entrada principal de MOVA (Fase 2 — Interfaz PySide6, Overlay y 5 Minijuegos)."""

from __future__ import annotations

import argparse
import concurrent.futures
import ctypes
import sys
from concurrent.futures.process import ProcessPoolExecutor as _ProcessPoolExecutor
from concurrent.futures.thread import ThreadPoolExecutor as _ThreadPoolExecutor
from pathlib import Path

# Pre-resolver lazy_imports de Python 3.15 e importar cv2/numpy/mediapipe ANTES de PySide6
# para evitar colisiones con el import hook de shiboken6 (`'lazy_import' object is not callable`).
concurrent.futures.ThreadPoolExecutor = _ThreadPoolExecutor  # type: ignore[assignment]
concurrent.futures.ProcessPoolExecutor = _ProcessPoolExecutor  # type: ignore[assignment]

import cv2  # noqa: F401, E402
import mediapipe as mp  # noqa: F401, E402
import numpy as np  # noqa: F401, E402
from mediapipe.tasks.python import BaseOptions, vision  # noqa: F401, E402

_PRELOADED_MP_REFS = (
    BaseOptions,
    vision.FaceLandmarker,
    vision.FaceLandmarkerOptions,
    vision.RunningMode,
)

from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QSplashScreen  # noqa: E402

from ui.main_window import MainWindow  # noqa: E402
from ui.theme.layout import APP_LOGO_PATH, APP_STYLESHEET, load_app_icon  # noqa: E402


def _set_windows_app_user_model_id(app_id: str = "mova.app.gui") -> None:
    """Registra AppUserModelID en Windows para mostrar el icono oficial en la barra de tareas."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        except Exception:
            pass


def create_splash_screen(logo_path: Path | None = None) -> QSplashScreen:
    """Construye la pantalla de carga inicial centrada con el logotipo oficial de MOVA."""
    width, height = 460, 490
    canvas = QPixmap(width, height)
    canvas.fill(QColor("#0d0f14"))

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    # Borde sutil coherente con la paleta oscura de MOVA
    painter.setPen(QPen(QColor("#262c39"), 2))
    painter.setBrush(QColor("#0d0f14"))
    painter.drawRoundedRect(1, 1, width - 2, height - 2, 20, 20)

    # Logotipo escalado suavemente a ~340x340 con esquinas redondeadas limpias
    target = Path(logo_path) if logo_path is not None else APP_LOGO_PATH
    if not target.exists():
        target = Path("ui/assets/logo.png")
    if target.exists():
        raw_logo = QPixmap(str(target))
        if not raw_logo.isNull():
            logo = raw_logo.scaled(
                340, 340, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            lx = (width - logo.width()) // 2
            ly = 26
            painter.save()
            clip = QPainterPath()
            clip.addRoundedRect(lx, ly, logo.width(), logo.height(), 28, 28)
            painter.setClipPath(clip)
            painter.drawPixmap(lx, ly, logo)
            painter.restore()

    # Nombre MOVA en tipografía grande + subtítulo de carga en la parte inferior
    title_font = QFont("Segoe UI", 28, QFont.Black)
    title_font.setItalic(True)
    painter.setFont(title_font)
    painter.setPen(QColor("#eef0f5"))
    painter.drawText(QRect(20, 380, width - 40, 48), Qt.AlignCenter, "MOVA")

    sub_font = QFont("Segoe UI", 11)
    painter.setFont(sub_font)
    painter.setPen(QColor("#8b93a4"))
    painter.drawText(
        QRect(20, 430, width - 40, 32),
        Qt.AlignCenter,
        "Cargando sistema y modelos de visión...",
    )
    painter.end()

    splash = QSplashScreen(canvas, Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint)
    app_icon = load_app_icon(target)
    if not app_icon.isNull():
        splash.setWindowIcon(app_icon)

    screen = QApplication.primaryScreen()
    if screen is not None:
        avail = screen.availableGeometry()
        splash.move(
            avail.center().x() - width // 2,
            avail.center().y() - height // 2,
        )
    return splash


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="MOVA — Control Facial Accesible (Aplicación de Escritorio PySide6)"
    )
    parser.add_argument(
        "--camera", type=int, default=0, help="Índice de cámara web (por defecto 0)"
    )
    parser.add_argument(
        "--fps", type=int, default=20, help="FPS objetivo 15..30 (por defecto 20, DP-04)"
    )
    parser.add_argument(
        "--no-gestures",
        action="store_true",
        help="Iniciar directamente en modo «Jugar sin gestos» (teclado)",
    )
    parser.add_argument(
        "--skip-login",
        action="store_true",
        help="Omitir el diálogo de inicio de sesión al arranque y entrar con el perfil activo",
    )
    args = parser.parse_args(argv)

    _set_windows_app_user_model_id("mova.app.gui")

    app = QApplication(sys.argv)
    app.setApplicationName("MOVA")
    app_icon: QIcon = load_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)
    app.setStyleSheet(APP_STYLESHEET)

    # Mostrar pantalla de carga inmediatamente antes del diagnóstico y carga de MainWindow
    splash = create_splash_screen()
    splash.show()
    app.processEvents()

    window = MainWindow(
        camera_index=args.camera,
        fps=max(15, min(30, args.fps)),
        run_startup_check=True,
        probe_camera_on_startup=not args.no_gestures,
    )
    if args.no_gestures:
        window.set_no_gestures_mode(True)
    app.aboutToQuit.connect(lambda: window.vision.stop_camera(wait_timeout_s=1.5))

    needs_login = (not args.skip_login) and (window.repository.get_remembered_user() is None)
    if needs_login:
        splash.finish(window)
        window.open_login_dialog(allow_cancel=True, detached=True)
        window.showMaximized()
    else:
        window.showMaximized()
        splash.finish(window)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
