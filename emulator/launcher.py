"""Lanzador controlado de RetroArch y vigilancia activa de foco Win32 (Parte C1, R9.4, R10.12).

Reglas y arquitectura (Fase 3):
- Parte C1: Totalmente desacoplado de las capas de interfaz gráfica y reconocimiento.
  Expone la interfaz abstracta `GameRunner` y la implementación `RetroArchLauncher`.
- Lanza exactamente `retroarch.exe -L <core_path> <rom_path>` en proceso externo controlado.
- Vigilancia activa de ventana en primer plano (`Win32 GetForegroundWindow` +
  `GetWindowThreadProcessId`):
  - Si RetroArch pierde el foco (p. ej. `Alt+Tab` o cambio de ventana), llama de inmediato
    a `release_all()` para evitar teclas atascadas y pausa el envío de gestos hasta que
    RetroArch recupere el foco.
  - Al cerrarse el proceso de RetroArch (normal o inesperadamente, B8.7 / R9.4), libera
    todas las teclas y notifica a la UI para restaurar la ventana principal y cerrar
    la ventana flotante.
"""

from __future__ import annotations

import ctypes
import platform
import subprocess
import threading
import time
from abc import ABC, abstractmethod
from ctypes import wintypes
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Protocol

from input.interfaces import InputSink

from .retroarch import ConfigSyncReport, sync_retroarch_config


class ProcessLike(Protocol):
    """Protocolo mínimo de subproceso (compatible con `subprocess.Popen` y dobles de prueba)."""

    @property
    def pid(self) -> int: ...

    def poll(self) -> Optional[int]: ...

    def terminate(self) -> None: ...

    def kill(self) -> None: ...

    def wait(self, timeout: Optional[float] = None) -> int: ...


class LaunchState(str, Enum):
    IDLE = "idle"
    RUNNING_FOCUSED = "running_focused"
    RUNNING_UNFOCUSED = "running_unfocused"
    EXITED = "exited"


@dataclass(frozen=True)
class LaunchStatus:
    """Instantánea inmutable del estado de una partida externa en RetroArch."""

    state: LaunchState
    running: bool
    has_focus: bool
    gestures_paused: bool
    pid: Optional[int] = None
    foreground_pid: Optional[int] = None
    return_code: Optional[int] = None
    console_id: Optional[str] = None
    rom_path: Optional[Path] = None
    core_path: Optional[Path] = None


def get_foreground_window_pid() -> Optional[int]:
    """Devuelve el PID del proceso de la ventana en primer plano vía Win32 `GetForegroundWindow`."""
    if platform.system() != "Windows":
        return None
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        return int(pid.value) if pid.value else None
    except Exception:
        return None


def build_retroarch_command(
    retroarch_exe: Path | str,
    core_path: Path | str,
    rom_path: Path | str,
) -> list[str]:
    """Construye la línea de comando exacta `retroarch.exe -L <core_path> <rom_path>`."""
    return [
        str(Path(retroarch_exe).resolve()),
        "-L",
        str(Path(core_path).resolve()),
        str(Path(rom_path).resolve()),
    ]


class GameRunner(ABC):
    """Interfaz abstracta de ejecución de juegos (Parte C1)."""

    @abstractmethod
    def is_running(self) -> bool:
        """Indica si el proceso/juego está actualmente en ejecución."""

    @abstractmethod
    def has_focus(self) -> bool:
        """Indica si la ventana del juego tiene foco activo para recibir gestos."""

    @abstractmethod
    def poll(self) -> LaunchStatus:
        """Evalúa estado del proceso y foco en el instante actual."""

    @abstractmethod
    def stop(self, timeout_s: float = 3.0) -> None:
        """Detiene el proceso de forma controlada y libera todas las entradas."""


class RetroArchLauncher(GameRunner):
    """Ejecuta RetroArch en proceso externo y vigila foco activo + cierre seguro."""

    def __init__(
        self,
        sink: Optional[InputSink] = None,
        on_release_all: Optional[Callable[[], None]] = None,
        on_focus_changed: Optional[Callable[[bool], None]] = None,
        on_exit: Optional[Callable[[Optional[int]], None]] = None,
        foreground_pid_provider: Optional[Callable[[], Optional[int]]] = None,
        process_factory: Optional[Callable[[list[str], Path], ProcessLike]] = None,
    ) -> None:
        self._sink = sink
        self._on_release_all = on_release_all
        self._on_focus_changed = on_focus_changed
        self._on_exit = on_exit
        self._fg_pid_provider = foreground_pid_provider or get_foreground_window_pid
        self._process_factory = process_factory or self._default_process_factory

        self._lock = threading.Lock()
        self._process: Optional[ProcessLike] = None
        self._console_id: Optional[str] = None
        self._rom_path: Optional[Path] = None
        self._core_path: Optional[Path] = None
        self._command: list[str] = []
        self._has_focus: bool = False
        self._focus_ever_checked: bool = False
        self._return_code: Optional[int] = None
        self._exit_notified: bool = False
        self._last_sync_report: Optional[ConfigSyncReport] = None

        self._watcher_stop = threading.Event()
        self._watcher_thread: Optional[threading.Thread] = None

    @staticmethod
    def _default_process_factory(cmd: list[str], cwd: Path) -> ProcessLike:
        return subprocess.Popen(cmd, cwd=str(cwd))

    @property
    def command(self) -> list[str]:
        return list(self._command)

    @property
    def last_sync_report(self) -> Optional[ConfigSyncReport]:
        return self._last_sync_report

    @property
    def pid(self) -> Optional[int]:
        with self._lock:
            return self._process.pid if self._process is not None else None

    def is_running(self) -> bool:
        with self._lock:
            if self._process is None:
                return False
            return self._process.poll() is None

    def has_focus(self) -> bool:
        with self._lock:
            return self._has_focus

    def launch(
        self,
        retroarch_exe: Path | str,
        core_path: Path | str,
        rom_path: Path | str,
        console_id: Optional[str] = None,
        sync_config: bool = True,
        key_map: Optional[Mapping[str, str]] = None,
    ) -> LaunchStatus:
        """Valida rutas, sincroniza `retroarch.cfg` (opcional) y lanza RetroArch."""
        exe = Path(retroarch_exe).resolve()
        core = Path(core_path).resolve()
        rom = Path(rom_path).resolve()

        if not exe.is_file():
            raise FileNotFoundError(f"No se encontró retroarch.exe en '{exe}'.")
        if not core.is_file():
            raise FileNotFoundError(f"No se encontró el núcleo libretro en '{core}'.")
        if not rom.is_file():
            raise FileNotFoundError(f"No se encontró la ROM en '{rom}'.")

        if self.is_running():
            self.stop()

        if sync_config:
            cfg_path = exe.parent / "retroarch.cfg"
            self._last_sync_report = sync_retroarch_config(
                config_path=cfg_path,
                console_id=console_id,
                key_map=key_map,
                create_backup=True,
                overwrite_backup=False,
            )

        cmd = build_retroarch_command(exe, core, rom)
        proc = self._process_factory(cmd, exe.parent)

        with self._lock:
            self._process = proc
            self._console_id = console_id
            self._rom_path = rom
            self._core_path = core
            self._command = cmd
            self._has_focus = False
            self._focus_ever_checked = False
            self._return_code = None
            self._exit_notified = False

        # Comprobación inicial de foco
        return self.poll()

    def _release_all_safe(self) -> None:
        if self._sink is not None:
            try:
                self._sink.release_all()
            except Exception:
                pass
        if self._on_release_all is not None:
            try:
                self._on_release_all()
            except Exception:
                pass

    def poll(self) -> LaunchStatus:
        """Verifica si RetroArch sigue abierto y si mantiene el foco en primer plano."""
        notify_focus: Optional[bool] = None
        notify_exit: Optional[int] = None
        need_release = False

        with self._lock:
            proc = self._process
            if proc is None:
                return LaunchStatus(
                    state=LaunchState.IDLE,
                    running=False,
                    has_focus=False,
                    gestures_paused=True,
                    console_id=self._console_id,
                    rom_path=self._rom_path,
                    core_path=self._core_path,
                )

            rc = proc.poll()
            if rc is not None:
                # Proceso cerrado -> liberar siempre todas las teclas y notificar una vez (R9.4, B8.7)
                self._return_code = rc
                self._has_focus = False
                pid_val = proc.pid
                need_release = True
                if not self._exit_notified:
                    self._exit_notified = True
                    notify_exit = rc
                self._process = None
                status = LaunchStatus(
                    state=LaunchState.EXITED,
                    running=False,
                    has_focus=False,
                    gestures_paused=True,
                    pid=pid_val,
                    foreground_pid=None,
                    return_code=rc,
                    console_id=self._console_id,
                    rom_path=self._rom_path,
                    core_path=self._core_path,
                )
            else:
                fg_pid = self._fg_pid_provider()
                now_focused = fg_pid is not None and fg_pid == proc.pid
                was_focused = self._has_focus
                first_check = not self._focus_ever_checked
                self._focus_ever_checked = True
                self._has_focus = now_focused

                if was_focused and not now_focused:
                    # Pérdida de foco (Alt+Tab / otra ventana): liberar teclas de inmediato
                    need_release = True
                    notify_focus = False
                elif not now_focused:
                    # Seguro defensivo: si hubiera alguna tecla presionada sin foco, liberarla
                    if self._sink is not None and self._sink.pressed_buttons():
                        need_release = True
                    if first_check:
                        notify_focus = False
                elif (not was_focused and now_focused) or (first_check and now_focused):
                    notify_focus = True

                status = LaunchStatus(
                    state=(
                        LaunchState.RUNNING_FOCUSED
                        if now_focused
                        else LaunchState.RUNNING_UNFOCUSED
                    ),
                    running=True,
                    has_focus=now_focused,
                    gestures_paused=not now_focused,
                    pid=proc.pid,
                    foreground_pid=fg_pid,
                    return_code=None,
                    console_id=self._console_id,
                    rom_path=self._rom_path,
                    core_path=self._core_path,
                )

        # Ejecutar callbacks fuera del lock para evitar deadlocks con UI o hilos de entrada
        if need_release:
            self._release_all_safe()
        if notify_focus is not None and self._on_focus_changed is not None:
            self._on_focus_changed(notify_focus)
        if notify_exit is not None and self._on_exit is not None:
            self._on_exit(notify_exit)

        return status

    def start_focus_watcher(self, interval_s: float = 0.05) -> None:
        """Inicia un hilo ligero de vigilancia de foco (opcional para uso fuera de Qt)."""
        if self._watcher_thread is not None and self._watcher_thread.is_alive():
            return
        self._watcher_stop.clear()

        def _loop() -> None:
            while not self._watcher_stop.is_set():
                st = self.poll()
                if not st.running:
                    break
                time.sleep(max(0.01, interval_s))

        self._watcher_thread = threading.Thread(
            target=_loop,
            name="MOVA-RetroArchFocusWatcher",
            daemon=True,
        )
        self._watcher_thread.start()

    def stop_focus_watcher(self) -> None:
        self._watcher_stop.set()
        if self._watcher_thread is not None and self._watcher_thread.is_alive():
            self._watcher_thread.join(timeout=1.5)
        self._watcher_thread = None

    def stop(self, timeout_s: float = 3.0) -> None:
        """Cierra el proceso de RetroArch de forma segura y libera todas las entradas."""
        self.stop_focus_watcher()
        self._release_all_safe()

        proc: Optional[ProcessLike]
        notify_exit: Optional[int] = None
        with self._lock:
            proc = self._process
            self._has_focus = False

        if proc is not None:
            rc = proc.poll()
            if rc is None:
                try:
                    proc.terminate()
                    rc = proc.wait(timeout=timeout_s)
                except Exception:
                    try:
                        proc.kill()
                        rc = proc.wait(timeout=1.0)
                    except Exception:
                        rc = -1

            with self._lock:
                self._return_code = rc
                self._process = None
                if not self._exit_notified:
                    self._exit_notified = True
                    notify_exit = rc

        self._release_all_safe()
        if notify_exit is not None and self._on_exit is not None:
            self._on_exit(notify_exit)
