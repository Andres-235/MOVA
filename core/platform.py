"""Diagnóstico automático local de hardware, SO, modelo y cámara (C4 #1, R1.3–R1.10, DP-06).

Reglas cubiertas:
- R1.1 / R1.12 [C]: Comprobación 100 % local y offline; no envía datos de hardware.
- R1.3 [C]: Verifica SO, CPU/arquitectura, RAM, SendInput, modelo offline y cámara.
- R1.10 / DP-06 [C]: Windows 10 (1809+, build >= 17763) o Windows 11, 64 bits.
- Modo degradado elegante: si falta cámara o hay bloqueo de permisos, informa con
  claridad y mantiene activo el modo «Jugar sin gestos» (A15).
"""

from __future__ import annotations

import ctypes
import os
import platform
import sys
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

import cv2

from .paths import get_model_path


class CheckStatus(str, Enum):
    OK = "ok"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class CheckItem:
    """Resultado individual de una verificación de entorno."""

    key: str
    title: str
    status: CheckStatus
    summary: str
    detail: str = ""


@dataclass(frozen=True)
class PlatformRequirements:
    """Umbrales mínimos locales para ejecutar MOVA."""

    min_windows_build: int = 17763  # Windows 10 1809+ (DP-06)
    min_cpu_threads: int = 2
    min_ram_gb: float = 4.0
    camera_index: int = 0
    model_path: Path = field(default_factory=get_model_path)


@dataclass(frozen=True)
class EnvironmentReport:
    """Resumen completo del diagnóstico automático al inicio."""

    items: tuple[CheckItem, ...] = field(default_factory=tuple)
    os_supported: bool = True
    sendinput_available: bool = True
    model_available: bool = True
    camera_available: bool = True
    ram_total_gb: float = 0.0
    ram_available_gb: float = 0.0
    cpu_threads: int = 1
    camera_resolution: tuple[int, int] = (0, 0)

    @property
    def gestures_ready(self) -> bool:
        """True si el reconocimiento facial por cámara puede operar."""
        return self.os_supported and self.model_available and self.camera_available

    @property
    def blocking_issues(self) -> list[CheckItem]:
        return [item for item in self.items if item.status == CheckStatus.ERROR]

    @property
    def warnings(self) -> list[CheckItem]:
        return [item for item in self.items if item.status == CheckStatus.WARNING]

    def summary_banner(self) -> str:
        """Mensaje claro de estado para la interfaz principal."""
        if self.gestures_ready:
            return (
                "Entorno verificado correctamente: cámara, modelo MediaPipe offline "
                "y SendInput listos para reconocimiento facial."
            )
        reasons = [item.summary for item in self.items if item.status != CheckStatus.OK]
        joined = " | ".join(reasons) if reasons else "Cámara o modelo no disponible."
        return (
            f"Reconocimiento por gestos no disponible ({joined}). "
            "Se activó el modo «Jugar sin gestos» para jugar con teclado normal."
        )


def _query_windows_memory_gb() -> tuple[float, float]:
    """Consulta RAM total y disponible vía Win32 GlobalMemoryStatusEx."""
    if platform.system() != "Windows":
        return 0.0, 0.0

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    mem = MEMORYSTATUSEX()
    mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
        return mem.ullTotalPhys / (1024**3), mem.ullAvailPhys / (1024**3)
    return 0.0, 0.0


def _parse_windows_build() -> int:
    """Obtiene el número de compilación de Windows (ej. 19045, 22631)."""
    ver = platform.version()  # e.g. '10.0.22631'
    parts = ver.split(".")
    if len(parts) >= 3:
        try:
            return int(parts[2])
        except ValueError:
            pass
    try:
        return int(sys.getwindowsversion().build)  # type: ignore[attr-defined]
    except Exception:
        return 0


def _probe_camera(
    camera_index: int,
    retries: int = 2,
    retry_delay_s: float = 0.15,
) -> tuple[bool, tuple[int, int], str]:
    """Comprueba apertura y captura real de un fotograma probando todos los backends sin dejarla abierta."""
    last_msg = "No se detectó cámara o el permiso de cámara en Windows está bloqueado."
    last_res = (0, 0)

    backends: tuple[Optional[int], ...] = (
        (cv2.CAP_DSHOW, cv2.CAP_MSMF, None)
        if platform.system() == "Windows"
        else (None,)
    )

    for attempt in range(max(0, retries) + 1):
        for backend in backends:
            cap: Optional[cv2.VideoCapture] = None
            try:
                cap = (
                    cv2.VideoCapture(camera_index, backend)
                    if backend is not None
                    else cv2.VideoCapture(camera_index)
                )
                if cap is None or not cap.isOpened():
                    last_msg = "No se detectó cámara o el permiso de cámara en Windows está bloqueado."
                    last_res = (0, 0)
                    continue

                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                ok = False
                frame = None
                for _ in range(4):
                    ok, frame = cap.read()
                    if ok and frame is not None and frame.size > 0:
                        break
                    time.sleep(0.03)

                w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                if ok and frame is not None and frame.size > 0:
                    res = (int(frame.shape[1]), int(frame.shape[0]))
                    msg = f"Cámara [{camera_index}] operativa ({res[0]}×{res[1]})."
                    # Liberar explícitamente aquí y esperar un breve margen para que DirectShow/MSMF
                    # suelte el dispositivo antes de que VisionService abra la sesión persistente.
                    cap.release()
                    cap = None
                    time.sleep(0.05)
                    return True, res, msg

                last_res = (w, h)
                last_msg = (
                    "La cámara se abrió pero no entregó fotogramas (puede estar en uso por otra app)."
                )
            except Exception as exc:
                last_msg = f"Error al acceder a la cámara: {exc}"
                last_res = (0, 0)
            finally:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass

        if attempt < retries and retry_delay_s > 0.0:
            time.sleep(retry_delay_s)

    return False, last_res, last_msg


# Alias público para diagnóstico y pruebas directas
probe_camera_index = _probe_camera


def run_environment_check(
    requirements: Optional[PlatformRequirements] = None,
    probe_camera: bool = True,
    active_camera_resolution: Optional[tuple[int, int]] = None,
) -> EnvironmentReport:
    """Ejecuta el diagnóstico completo local de MOVA (C4 #1, R1.3)."""
    req = requirements or PlatformRequirements()
    items: list[CheckItem] = []

    # 1. Sistema Operativo y arquitectura 64 bits (DP-06, R1.10)
    sys_name = platform.system()
    release = platform.release()
    arch = platform.machine()
    is_64 = ctypes.sizeof(ctypes.c_void_p) == 8
    os_ok = False
    if sys_name == "Windows" and is_64:
        build = _parse_windows_build()
        if build == 0 or build >= req.min_windows_build:
            os_ok = True
            items.append(
                CheckItem(
                    key="os",
                    title="Sistema Operativo",
                    status=CheckStatus.OK,
                    summary=f"Windows {release} 64 bits (build {build})",
                    detail=f"Arquitectura {arch}, Python {sys.version.split()[0]}.",
                )
            )
        else:
            items.append(
                CheckItem(
                    key="os",
                    title="Sistema Operativo",
                    status=CheckStatus.WARNING,
                    summary=f"Windows build {build} anterior a 1809 ({req.min_windows_build})",
                    detail="Se recomienda Windows 10 (1809+) o Windows 11 de 64 bits (DP-06).",
                )
            )
            os_ok = True
    else:
        items.append(
            CheckItem(
                key="os",
                title="Sistema Operativo",
                status=CheckStatus.ERROR,
                summary=f"{sys_name} {'64' if is_64 else '32'} bits no soportado",
                detail="MOVA requiere Windows 10 (1809+) o Windows 11 de 64 bits (DP-06).",
            )
        )

    # 2. CPU
    cpu_threads = os.cpu_count() or 1
    cpu_status = (
        CheckStatus.OK if cpu_threads >= req.min_cpu_threads else CheckStatus.WARNING
    )
    items.append(
        CheckItem(
            key="cpu",
            title="Procesador (CPU)",
            status=cpu_status,
            summary=f"{cpu_threads} hilos lógicos disponibles",
            detail="MediaPipe Face Landmarker lite corre en CPU sin GPU obligatoria (C3).",
        )
    )

    # 3. RAM
    total_gb, avail_gb = _query_windows_memory_gb()
    if total_gb > 0:
        ram_status = (
            CheckStatus.OK if total_gb >= req.min_ram_gb else CheckStatus.WARNING
        )
        items.append(
            CheckItem(
                key="ram",
                title="Memoria RAM",
                status=ram_status,
                summary=f"{total_gb:.1f} GB total ({avail_gb:.1f} GB libre)",
                detail="Presupuesto objetivo de MOVA: <= 150 MB en reposo, <= 250 MB jugando (C3).",
            )
        )
    else:
        items.append(
            CheckItem(
                key="ram",
                title="Memoria RAM",
                status=CheckStatus.WARNING,
                summary="No se pudo consultar RAM física",
                detail="Verificación de RAM disponible solo en Windows.",
            )
        )

    # 4. Win32 SendInput (R9.12)
    sendinput_ok = False
    if sys_name == "Windows":
        try:
            from input.sendinput_sink import INPUT

            struct_size = ctypes.sizeof(INPUT)
            expected = 40 if is_64 else 28
            sendinput_ok = struct_size == expected
            items.append(
                CheckItem(
                    key="sendinput",
                    title="Inyección Win32 SendInput",
                    status=CheckStatus.OK if sendinput_ok else CheckStatus.ERROR,
                    summary=f"API SendInput lista (INPUT={struct_size} bytes)",
                    detail="Inyección por scancodes de hardware para juegos y emuladores (R9.12).",
                )
            )
        except Exception as exc:
            items.append(
                CheckItem(
                    key="sendinput",
                    title="Inyección Win32 SendInput",
                    status=CheckStatus.ERROR,
                    summary="SendInput no disponible",
                    detail=str(exc),
                )
            )
    else:
        items.append(
            CheckItem(
                key="sendinput",
                title="Inyección Win32 SendInput",
                status=CheckStatus.WARNING,
                summary="No disponible fuera de Windows",
                detail="Se usará modo teclado local.",
            )
        )

    # 5. Modelo offline face_landmarker.task (R1.1, R1.12)
    model_path = Path(req.model_path)
    model_ok = model_path.exists() and model_path.stat().st_size > 0
    if model_ok:
        size_mb = model_path.stat().st_size / (1024 * 1024)
        items.append(
            CheckItem(
                key="model",
                title="Modelo MediaPipe offline",
                status=CheckStatus.OK,
                summary=f"face_landmarker.task verificado ({size_mb:.1f} MB)",
                detail=f"Ruta local: {model_path}",
            )
        )
    else:
        items.append(
            CheckItem(
                key="model",
                title="Modelo MediaPipe offline",
                status=CheckStatus.ERROR,
                summary="Falta data/models/face_landmarker.task",
                detail=(
                    f"No se encontró el modelo offline en '{model_path}'. "
                    "Coloca face_landmarker.task para activar el reconocimiento sin Internet."
                ),
            )
        )

    # 6. Cámara web (R6.1, B5.2)
    cam_ok = False
    cam_res = (0, 0)
    if active_camera_resolution is not None:
        # VisionService ya tiene propiedad exclusiva de la cámara y entrega fotogramas activos:
        # no abrir un segundo VideoCapture que provoque bloqueo en Windows DirectShow.
        cam_ok = True
        cam_res = (int(active_camera_resolution[0]), int(active_camera_resolution[1]))
        cam_msg = f"Cámara [{req.camera_index}] activa en sesión compartida ({cam_res[0]}×{cam_res[1]})."
        items.append(
            CheckItem(
                key="camera",
                title="Cámara Web",
                status=CheckStatus.OK,
                summary="Cámara disponible",
                detail=cam_msg,
            )
        )
    elif probe_camera:
        cam_ok, cam_res, cam_msg = _probe_camera(req.camera_index)
        items.append(
            CheckItem(
                key="camera",
                title="Cámara Web",
                status=CheckStatus.OK if cam_ok else CheckStatus.ERROR,
                summary="Cámara disponible" if cam_ok else "Cámara no disponible / bloqueada",
                detail=cam_msg,
            )
        )
    else:
        items.append(
            CheckItem(
                key="camera",
                title="Cámara Web",
                status=CheckStatus.WARNING,
                summary="Sondeo de cámara omitido",
                detail="No se sondeó hardware de cámara en este modo.",
            )
        )

    return EnvironmentReport(
        items=tuple(items),
        os_supported=os_ok,
        sendinput_available=sendinput_ok,
        model_available=model_ok,
        camera_available=cam_ok,
        ram_total_gb=total_gb,
        ram_available_gb=avail_gb,
        cpu_threads=cpu_threads,
        camera_resolution=cam_res,
    )
