"""Resolución unificada de rutas en desarrollo y empaquetado PyInstaller (Fase 3).

- En modo desarrollo: tanto `bundle_root` como `app_root` apuntan a la raíz del proyecto.
- En ejecutable congelado (`sys.frozen`):
  - `get_bundle_root()` apunta a `sys._MEIPASS` (recursos de solo lectura empaquetados,
    como `data/models/face_landmarker.task`).
  - `get_app_root()` apunta a la carpeta del `.exe` (datos persistentes editables:
    `data/calibrations/`, `data/scores.json`, `external/`, `roms/`).
"""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    """Devuelve True si MOVA se ejecuta desde un ejecutable PyInstaller."""
    return bool(getattr(sys, "frozen", False))


def get_bundle_root() -> Path:
    """Raíz de recursos de solo lectura (raíz del repo o `sys._MEIPASS`)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if is_frozen() and meipass:
        return Path(meipass).resolve()
    return Path(__file__).resolve().parent.parent


def get_app_root() -> Path:
    """Raíz de la aplicación junto al ejecutable (o raíz del proyecto en desarrollo)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_model_path() -> Path:
    """Localiza `data/models/face_landmarker.task` priorizando copia local junto al exe."""
    rel = Path("data") / "models" / "face_landmarker.task"
    app_candidate = get_app_root() / rel
    if app_candidate.exists():
        return app_candidate
    bundle_candidate = get_bundle_root() / rel
    if bundle_candidate.exists():
        return bundle_candidate
    return app_candidate


def get_calibrations_dir() -> Path:
    """Directorio persistente para configuraciones JSON de calibración."""
    return get_app_root() / "data" / "calibrations"


def get_scores_path() -> Path:
    """Archivo persistente para récords y estadísticas locales."""
    return get_app_root() / "data" / "scores.json"
