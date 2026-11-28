"""Persistencia local en JSON como diccionario por botón y aislamiento por cuenta (R4.1–R4.22, R2.18).

Reglas cubiertas:
- R4.22 [C]: El almacenamiento de una configuración es un diccionario por entrada
  (p. ej. "A": {label, samples: [8 vectores], weights: [...]}). Al recalibrar un solo botón,
  solo se sobrescribe esa clave sin crear duplicados ni tocar el resto del archivo.
- R4.3 / R4.4 [C]: Nombre obligatorio y único dentro de la misma consola/control.
- R4.16 [C]: No se muestran ni requieren fechas de creación/modificación.
- R4.21 / R2.18 [C]: Aislamiento estricto de datos y configuraciones por perfil/cuenta local.
- R5.1 [C]: Las configuraciones temporales viven solo en memoria (`is_temporary=True`) y no
  se escriben a disco salvo confirmación explícita del usuario.
- B5.3 [C]: Validación de etiqueta recordatoria por botón.
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np

from catalog.consolas import validate_gesture_label
from core.paths import get_calibrations_dir

from .classifier import compute_subspace_weights
from .features import FEATURE_DIM
from .neutral import NeutralReference

DEFAULT_CALIBRATIONS_DIR = get_calibrations_dir()
DEFAULT_SENSITIVITY: float = 0.55
MIN_SENSITIVITY: float = 0.15
MAX_SENSITIVITY: float = 0.95
_RESERVED_META_FILES = frozenset(
    {"library_state.json", "attempt_counters.json", "accounts.json"}
)


def normalize_sensitivity(sensitivity: float, default: float = DEFAULT_SENSITIVITY) -> float:
    """Acota y normaliza el umbral de sensibilidad por configuración (`0.15`..`0.95`)."""
    try:
        val = float(sensitivity)
        if not math.isfinite(val):
            val = float(default)
    except (TypeError, ValueError):
        val = float(default)
    return round(max(MIN_SENSITIVITY, min(MAX_SENSITIVITY, val)), 3)


def align_raw_sample_to_base_neutral(
    raw_sample: Sequence[float] | np.ndarray,
    session_neutral_raw: Sequence[float] | np.ndarray,
    base_neutral_raw: Sequence[float] | np.ndarray,
) -> np.ndarray:
    """Alinea una muestra cruda de sesión al espacio neutral base del perfil:
    `aligned_raw = sample - session_neutral + base_neutral`.

    Así, al recalibrar 1 botón con pose neutral de sesión, el punto de reposo base
    del perfil no se desplaza y los demás botones ya calibrados siguen alineados.
    """
    sample_arr = np.asarray(raw_sample, dtype=np.float64)
    sess_arr = np.asarray(session_neutral_raw, dtype=np.float64)
    base_arr = np.asarray(base_neutral_raw, dtype=np.float64)
    if (
        sample_arr.shape != (FEATURE_DIM,)
        or sess_arr.shape != (FEATURE_DIM,)
        or base_arr.shape != (FEATURE_DIM,)
    ):
        raise ValueError(
            f"Dimensiones incompatibles al alinear muestra (esperado ({FEATURE_DIM},))."
        )
    return sample_arr - sess_arr + base_arr


def validate_button_samples(
    samples: list[list[float]], button_name: str = ""
) -> list[list[float]]:
    """Valida que un botón tenga vectores de muestra reales y finitos (R4.22, R7.2)."""
    if not isinstance(samples, (list, tuple)) or len(samples) == 0:
        raise ValueError(
            f"El botón '{button_name}' debe incluir muestras calibradas reales (no solo etiqueta)."
        )
    cleaned: list[list[float]] = []
    for idx, vec in enumerate(samples):
        if not isinstance(vec, (list, tuple)) or len(vec) != FEATURE_DIM:
            raise ValueError(
                f"Muestra #{idx + 1} de '{button_name}' con dimensión inválida "
                f"(esperado {FEATURE_DIM})."
            )
        floats: list[float] = []
        for val in vec:
            fv = float(val)
            if not math.isfinite(fv):
                raise ValueError(
                    f"Muestra #{idx + 1} de '{button_name}' contiene valores no finitos."
                )
            floats.append(fv)
        cleaned.append(floats)
    return cleaned


def build_button_entry(
    samples: list[list[float]],
    label: str,
    peak_ratio: float = 0.25,
    button_name: Optional[str] = None,
) -> dict[str, Any]:
    """Construye la entrada serializable de un botón con sus muestras reales y pesos de subespacio."""
    clean_samples = validate_button_samples(samples, button_name=button_name or label or "botón")
    weights = compute_subspace_weights(
        clean_samples, peak_ratio=peak_ratio, button_name=button_name
    )
    return {
        "label": label,
        "samples": clean_samples,
        "weights": [round(float(w), 6) for w in weights],
    }


@dataclass
class CalibrationProfile:
    """Configuración calibrada completa de un control."""

    name: str
    console: str
    neutral: NeutralReference
    buttons: dict[str, dict[str, Any]] = field(default_factory=dict)
    sensitivity: float = 0.55  # Barrera 2: ajuste general por configuración (R6.13)
    deadzone_radius: float = 0.55  # Barrera 1 (A7.16)
    debounce_frames: int = 3  # Barrera 3 (A7.16)
    hold_confirm_ms: int = 600  # DP-08 / F.4
    is_general: bool = False  # B4.3 / R4.6: Configuración General de la consola
    is_temporary: bool = False  # R5.1: En memoria para una sola partida (no se persiste)
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "name": self.name,
            "console": self.console,
            "is_general": bool(self.is_general),
            "sensitivity": float(self.sensitivity),
            "deadzone_radius": float(self.deadzone_radius),
            "debounce_frames": int(self.debounce_frames),
            "hold_confirm_ms": int(self.hold_confirm_ms),
            "neutral": self.neutral.to_dict(),
            "buttons": self.buttons,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CalibrationProfile":
        return cls(
            schema_version=int(data.get("schema_version", 1)),
            name=str(data["name"]),
            console=str(data["console"]),
            is_general=bool(data.get("is_general", False)),
            is_temporary=False,
            sensitivity=normalize_sensitivity(data.get("sensitivity", DEFAULT_SENSITIVITY)),
            deadzone_radius=float(data.get("deadzone_radius", 0.55)),
            debounce_frames=int(data.get("debounce_frames", 3)),
            hold_confirm_ms=int(data.get("hold_confirm_ms", 600)),
            neutral=NeutralReference.from_dict(data["neutral"]),
            buttons=dict(data.get("buttons", {})),
        )

    def clone(
        self,
        *,
        name: Optional[str] = None,
        is_general: Optional[bool] = None,
        is_temporary: Optional[bool] = None,
    ) -> "CalibrationProfile":
        """Crea una copia profunda independiente (útil para variantes y sesiones temporales)."""
        cloned_dict = json.loads(json.dumps(self.to_dict()))
        copy_prof = CalibrationProfile.from_dict(cloned_dict)
        if name is not None:
            copy_prof.name = name
        if is_general is not None:
            copy_prof.is_general = is_general
        if is_temporary is not None:
            copy_prof.is_temporary = is_temporary
        return copy_prof


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9ÁÉÍÓÚáéíóúÜüÑñ _-]", "", name.strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    if not cleaned:
        raise ValueError("El nombre de la configuración es obligatorio (R4.3).")
    return f"{cleaned}.json"


def _safe_account_slug(account_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9ÁÉÍÓÚáéíóúÜüÑñ_-]", "_", account_id.strip().lower())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "default"


def get_account_calibrations_dir(
    base_dir: Optional[Path] = None, account_id: str = "default"
) -> Path:
    """Devuelve el directorio aislado de calibraciones para una cuenta/perfil local (R4.21)."""
    root = Path(base_dir) if base_dir is not None else DEFAULT_CALIBRATIONS_DIR
    slug = _safe_account_slug(account_id)
    if slug == "default":
        return root
    return root / "accounts" / slug


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def list_calibrations(directory: Optional[Path] = None) -> list[Path]:
    """Lista los archivos JSON de calibración disponibles en el directorio del perfil."""
    base = Path(directory) if directory is not None else DEFAULT_CALIBRATIONS_DIR
    if not base.exists():
        return []
    return sorted(
        p
        for p in base.glob("*.json")
        if p.is_file() and p.name.lower() not in _RESERVED_META_FILES
    )


def get_calibration_path(
    name: str,
    directory: Optional[Path] = None,
    console: Optional[str] = None,
) -> Path:
    base = Path(directory) if directory is not None else DEFAULT_CALIBRATIONS_DIR
    fname = _safe_filename(name)
    default_target = base / fname
    if console is not None and default_target.exists():
        # Si ya existe un archivo con el mismo nombre para OTRA consola, usar prefijo de consola
        try:
            existing = load_calibration(default_target)
            if existing.console.strip().lower() != console.strip().lower():
                return base / f"{console.strip().lower()}__{fname}"
        except Exception:
            pass
    return default_target


def find_calibration_by_name(
    name: str,
    directory: Optional[Path] = None,
    console: Optional[str] = None,
) -> Optional[Path]:
    """Localiza una configuración por nombre (opcionalmente acotada por consola, R4.4)."""
    target_name = name.strip().lower()
    if not target_name:
        return None
    target_console = console.strip().lower() if console is not None else None
    for fpath in list_calibrations(directory=directory):
        try:
            prof = load_calibration(fpath)
        except Exception:
            continue
        if prof.name.strip().lower() == target_name:
            if target_console is None or prof.console.strip().lower() == target_console:
                return fpath
    return None


def calibration_exists(
    name: str,
    directory: Optional[Path] = None,
    console: Optional[str] = None,
) -> bool:
    """Comprueba si ya existe una configuración con ese nombre (global o en la consola, R4.4)."""
    cleaned = name.strip()
    if not cleaned:
        return False
    if find_calibration_by_name(cleaned, directory=directory, console=console) is not None:
        return True
    if console is None:
        try:
            return get_calibration_path(cleaned, directory=directory).exists()
        except ValueError:
            return False
    return False


def is_profile_feature_compatible(profile: CalibrationProfile) -> bool:
    """Verifica que el perfil coincida con la dimensión actual de características."""
    if len(profile.neutral.raw_vector) != FEATURE_DIM:
        return False
    for entry in profile.buttons.values():
        samples = entry.get("samples", [])
        if samples and len(samples[0]) != FEATURE_DIM:
            return False
    return True


def has_valid_button_samples(
    profile: CalibrationProfile, min_samples_per_button: int = 8
) -> bool:
    """Comprueba que todos los botones del perfil guarden sus muestras reales (R4.22, R7.2)."""
    if not profile.buttons:
        return False
    for entry in profile.buttons.values():
        samples = entry.get("samples")
        if not isinstance(samples, list) or len(samples) < min_samples_per_button:
            return False
        for vec in samples:
            if not isinstance(vec, list) or len(vec) != FEATURE_DIM:
                return False
    return True


def save_calibration(
    profile: CalibrationProfile,
    path: Optional[Path] = None,
    directory: Optional[Path] = None,
    overwrite: bool = True,
) -> Path:
    """Guarda la configuración completa en JSON de forma atómica sin crear duplicados.

    - Impide guardar configuraciones temporales (`is_temporary=True`) accidentalmente (R5.1).
    - Valida que cada botón guardado conserve sus muestras reales (no solo etiqueta, R4.22).
    - Si `overwrite=False` y ya existe un archivo con el mismo nombre en esa consola,
      lanza `FileExistsError` para impedir sobrescrituras silenciosas (R4.4, R5.4).
    """
    if profile.is_temporary:
        raise ValueError(
            "Una configuración temporal funciona en memoria y no debe guardarse en disco "
            "hasta confirmación explícita del usuario (R5.1, R5.2)."
        )
    if not profile.name.strip():
        raise ValueError("El nombre de la configuración es obligatorio (R4.3).")

    # Verificar que ningún botón se guarde solo con etiqueta sin sus muestras reales
    for bname, entry in profile.buttons.items():
        if not isinstance(entry, dict) or not entry.get("samples"):
            raise ValueError(
                f"El botón '{bname}' no tiene muestras calibradas para guardar (R4.22)."
            )

    if path is not None:
        target = Path(path)
    else:
        existing_same = find_calibration_by_name(
            profile.name, directory=directory, console=profile.console
        )
        if existing_same is not None:
            target = existing_same
        else:
            target = get_calibration_path(
                profile.name, directory=directory, console=profile.console
            )

    if not overwrite and target.exists():
        raise FileExistsError(
            f"Ya existe una configuración llamada '{profile.name}' en '{target}'."
        )
    _atomic_write_json(target, profile.to_dict())
    return target


def _recompute_profile_weights(profile: CalibrationProfile) -> CalibrationProfile:
    """Recalcula los pesos de subespacio de todos los botones compatibles al cargar un perfil.

    Permite que configuraciones ya guardadas en disco hereden automáticamente mejoras de
    desacoplamiento (prioridad de `head_yaw` en Izquierda/Derecha, `head_pitch` sin ojos/cejas
    en Arriba/Abajo, etc.) sin obligar al usuario a recalibrar.
    """
    for bname, entry in profile.buttons.items():
        if not isinstance(entry, dict) or "weights" not in entry:
            continue
        samples = entry.get("samples")
        if (
            isinstance(samples, list)
            and len(samples) > 0
            and isinstance(samples[0], list)
            and len(samples[0]) == FEATURE_DIM
        ):
            w = compute_subspace_weights(samples, button_name=bname)
            entry["weights"] = [round(float(val), 6) for val in w]
    return profile


def load_calibration(path: Path) -> CalibrationProfile:
    """Carga una configuración calibrada desde JSON recalculando sus pesos de subespacio."""
    with Path(path).open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    profile = CalibrationProfile.from_dict(data)
    return _recompute_profile_weights(profile)


load_calibration_profile = load_calibration


def delete_calibration(path: Path) -> None:
    """Elimina un archivo de configuración local (tras confirmación explícita en UI)."""
    target = Path(path)
    if target.exists():
        target.unlink()


def rename_calibration(
    path: Path,
    new_name: str,
    directory: Optional[Path] = None,
    overwrite: bool = False,
) -> Path:
    """Renombra una configuración validando unicidad en su consola/directorio (R4.4, R4.12)."""
    cleaned_name = new_name.strip()
    if not cleaned_name:
        raise ValueError("El nombre de la configuración es obligatorio (R4.3).")

    source = Path(path)
    target_dir = Path(directory) if directory is not None else source.parent

    with source.open("r", encoding="utf-8") as fh:
        raw_data = json.load(fh)
    console_id = str(raw_data.get("console", "prototipo"))

    existing_same = find_calibration_by_name(
        cleaned_name, directory=target_dir, console=console_id
    )
    if (
        existing_same is not None
        and existing_same.resolve() != source.resolve()
        and not overwrite
    ):
        raise FileExistsError(
            f"Ya existe una configuración con el nombre '{cleaned_name}' en esta consola."
        )

    new_path = get_calibration_path(
        cleaned_name, directory=target_dir, console=console_id
    )
    if new_path.resolve() != source.resolve() and new_path.exists() and not overwrite:
        raise FileExistsError(
            f"Ya existe una configuración con el nombre '{cleaned_name}'."
        )

    raw_data["name"] = cleaned_name
    _atomic_write_json(new_path, raw_data)
    if new_path.resolve() != source.resolve() and source.exists():
        source.unlink()
    return new_path


def update_button_label_in_file(
    path: Path, button_name: str, label: str
) -> CalibrationProfile:
    """Actualiza solo la etiqueta recordatoria de un botón sin recalibrar (B5.3)."""
    ok, result = validate_gesture_label(label)
    if not ok:
        raise ValueError(f"Etiqueta inválida para '{button_name}': {result}")

    target = Path(path)
    with target.open("r", encoding="utf-8") as fh:
        raw_data = json.load(fh)
    buttons = raw_data.setdefault("buttons", {})
    if button_name not in buttons:
        raise KeyError(f"El botón '{button_name}' no está calibrado en '{target.name}'.")
    buttons[button_name]["label"] = result
    _atomic_write_json(target, raw_data)
    return CalibrationProfile.from_dict(raw_data)


def load_sensitivity_from_file(
    path: Optional[Path], default: float = DEFAULT_SENSITIVITY
) -> float:
    """Lee la sensibilidad persistida en un archivo de configuración como fuente única de verdad."""
    fallback = normalize_sensitivity(default)
    if path is None:
        return fallback
    target = Path(path)
    if not target.exists():
        return fallback
    try:
        with target.open("r", encoding="utf-8") as fh:
            raw_data = json.load(fh)
        if isinstance(raw_data, dict) and "sensitivity" in raw_data:
            return normalize_sensitivity(raw_data["sensitivity"], default=fallback)
    except Exception:
        pass
    return fallback


def update_sensitivity_in_file(
    path: Path, sensitivity: float
) -> CalibrationProfile:
    """Actualiza la sensibilidad general de una configuración (R6.13)."""
    clamped = normalize_sensitivity(sensitivity)
    target = Path(path)
    with target.open("r", encoding="utf-8") as fh:
        raw_data = json.load(fh)
    raw_data["sensitivity"] = clamped
    _atomic_write_json(target, raw_data)
    return CalibrationProfile.from_dict(raw_data)


def set_general_flag_in_file(path: Path, is_general: bool) -> CalibrationProfile:
    """Marca o desmarca el indicador `is_general` de un archivo de configuración sin duplicarlo."""
    target = Path(path)
    with target.open("r", encoding="utf-8") as fh:
        raw_data = json.load(fh)
    raw_data["is_general"] = bool(is_general)
    _atomic_write_json(target, raw_data)
    return CalibrationProfile.from_dict(raw_data)


def update_single_button_in_file(
    path: Path,
    button_name: str,
    samples: list[list[float]],
    label: str,
) -> CalibrationProfile:
    """Sobrescribe ÚNICAMENTE la clave del botón indicado en el JSON existente (R4.22).

    El resto del archivo (pose neutral, sensibilidad, `is_general` y demás botones) permanece
    intacto y nunca se crea un archivo duplicado.
    """
    ok, result = validate_gesture_label(label)
    if not ok:
        raise ValueError(f"Etiqueta inválida para '{button_name}': {result}")
    validate_button_samples(samples, button_name=button_name)

    target = Path(path)
    with target.open("r", encoding="utf-8") as fh:
        raw_data = json.load(fh)

    buttons = raw_data.setdefault("buttons", {})
    buttons[button_name] = build_button_entry(samples, result, button_name=button_name)
    _atomic_write_json(target, raw_data)
    return CalibrationProfile.from_dict(raw_data)


def update_single_button_in_memory(
    profile: CalibrationProfile,
    button_name: str,
    samples: list[list[float]],
    label: str,
) -> CalibrationProfile:
    """Actualiza un único botón en memoria sin tocar el disco (para sesiones temporales R5.1)."""
    ok, result = validate_gesture_label(label)
    if not ok:
        raise ValueError(f"Etiqueta inválida para '{button_name}': {result}")
    validate_button_samples(samples, button_name=button_name)
    profile.buttons[button_name] = build_button_entry(
        samples, result, button_name=button_name
    )
    return profile


_VERSION_SUFFIX_RE = re.compile(r"\s*\(v(\d+)\)\s*$", re.IGNORECASE)


def next_version_name(
    base_name: str,
    directory: Optional[Path] = None,
    console: Optional[str] = None,
) -> str:
    """Genera el siguiente nombre de versión único en la consola (ej. «Perfil (v2)»)."""
    cleaned = base_name.strip() or "Configuración"
    root = _VERSION_SUFFIX_RE.sub("", cleaned).strip() or cleaned
    version = 2
    while True:
        candidate = f"{root} (v{version})"
        if not calibration_exists(candidate, directory=directory, console=console):
            return candidate
        version += 1


def save_single_button_as_new_version(
    source_profile: CalibrationProfile,
    button_name: str,
    samples: list[list[float]],
    label: str,
    directory: Optional[Path] = None,
    new_name: Optional[str] = None,
) -> tuple[CalibrationProfile, Path]:
    """Recalibra 1 botón y guarda el resultado como una versión aparte sin tocar la original.

    Preserva intacta la configuración original y todos sus demás botones/pose neutral.
    """
    ok, result = validate_gesture_label(label)
    if not ok:
        raise ValueError(f"Etiqueta inválida para '{button_name}': {result}")
    validate_button_samples(samples, button_name=button_name)

    version_name = (
        new_name.strip()
        if new_name and new_name.strip()
        else next_version_name(
            source_profile.name, directory=directory, console=source_profile.console
        )
    )
    cloned = source_profile.clone(
        name=version_name, is_general=False, is_temporary=False
    )
    cloned.buttons[button_name] = build_button_entry(
        samples, result, button_name=button_name
    )
    new_path = save_calibration(cloned, directory=directory, overwrite=False)
    return cloned, new_path
