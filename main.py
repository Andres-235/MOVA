"""Punto de entrada principal de MOVA (Fase 2 — Interfaz PySide6, Overlay y 5 Minijuegos)."""

from __future__ import annotations

import argparse
import concurrent.futures
import ctypes
import sys
from concurrent.futures.process import ProcessPoolExecutor as _ProcessPoolExecutor
from concurrent.futures.thread import ThreadPoolExecutor as _ThreadPoolExecutor
from pathlib import Path

# Pre-resolver lazy_imports de Python 3.15 antes de usar PySide6 / MediaPipe
# para evitar colisiones con el import hook de shiboken6 (`'lazy_import' object is not callable`).
concurrent.futures.ThreadPoolExecutor = _ThreadPoolExecutor  # type: ignore[assignment]
concurrent.futures.ProcessPoolExecutor = _ProcessPoolExecutor  # type: ignore[assignment]

from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QSplashScreen  # noqa: E402


def _resolve_logo_path(logo_path: Path | None = None) -> Path:
    """Localiza `logo.png` / `ui/assets/logo.png` sin importar módulos pesados."""
    candidates: list[Path] = []
    if logo_path is not None:
        candidates.append(Path(logo_path))
    base_dir = Path(__file__).resolve().parent
    candidates.extend(
        [
            base_dir / "ui" / "assets" / "logo.png",
            base_dir / "logo.png",
            Path("ui/assets/logo.png"),
            Path("logo.png"),
        ]
    )
    for cand in candidates:
        if cand.exists():
            return cand
    return base_dir / "ui" / "assets" / "logo.png"


def _load_splash_icon(logo_path: Path | None = None) -> QIcon:
    target = _resolve_logo_path(logo_path)
    return QIcon(str(target)) if target.exists() else QIcon()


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
    canvas.fill(QColor("#0F1117"))

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    # Borde sutil coherente con la paleta oscura de MOVA
    painter.setPen(QPen(QColor("#2A2F3A"), 2))
    painter.setBrush(QColor("#0F1117"))
    painter.drawRoundedRect(1, 1, width - 2, height - 2, 20, 20)

    # Logotipo escalado suavemente a ~340x340 con esquinas redondeadas limpias
    target = _resolve_logo_path(logo_path)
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
    painter.setPen(QColor("#EEF0F5"))
    painter.drawText(QRect(20, 380, width - 40, 48), Qt.AlignCenter, "MOVA")

    sub_font = QFont("Segoe UI", 11)
    painter.setFont(sub_font)
    painter.setPen(QColor("#9CA3AF"))
    painter.drawText(
        QRect(20, 430, width - 40, 32),
        Qt.AlignCenter,
        "Iniciando MOVA...",
    )
    painter.end()

    splash = QSplashScreen(canvas, Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint)
    app_icon = _load_splash_icon(target)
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

    # 1) Crear QApplication y mostrar Splash Screen inmediatamente antes de importar módulos pesados
    app = QApplication(sys.argv)
    app.setApplicationName("MOVA")
    splash_icon: QIcon = _load_splash_icon()
    if not splash_icon.isNull():
        app.setWindowIcon(splash_icon)

    splash = create_splash_screen()
    splash.show()
    app.processEvents()

    # 2) Importar módulos pesados (OpenCV, MediaPipe, BD, VisionService, MainWindow) con splash visible
    import cv2  # noqa: F401
    import mediapipe as mp  # noqa: F401
    import numpy as np  # noqa: F401
    from mediapipe.tasks.python import BaseOptions, vision as mp_vision  # noqa: F401

    app.processEvents()

    from ui.auth.login_dialog import LoginDialog
    from ui.main_window import MainWindow
    from ui.theme.layout import APP_STYLESHEET, load_app_icon

    app_icon = load_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)
    app.setStyleSheet(APP_STYLESHEET)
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
        dlg = LoginDialog(
            repository=window.repository,
            current_user=None,
            allow_cancel=True,
            parent=None,
        )
        dlg.show()
        splash.finish(dlg)
        result = dlg.exec()
        if result != LoginDialog.Accepted or dlg.authenticated_user is None:
            window.vision.stop_camera(wait_timeout_s=1.5)
            window.close()
            return 0
        window.switch_to_user(dlg.authenticated_user)
        window.showMaximized()
    else:
        window.showMaximized()
        splash.finish(window)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
