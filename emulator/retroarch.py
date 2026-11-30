"""Gestor de RetroArch, validación de núcleos, escáner de ROMs y sincronización de `retroarch.cfg`.

Reglas y arquitectura (Fase 3):
- Parte C1: Este módulo es 100 % independiente de la interfaz gráfica y del motor facial.
- R3.1 / A3.1 [C]: Soporta exactamente las 4 consolas objetivo:
  Atari 2600 (6), NES (8), SNES (8), Sega Genesis / Mega Drive (8).
- R3.11 / R3.12 [C]: Toda ROM local detectada automáticamente se marca como «No verificado»
  hasta que supere los 4 criterios de R3.13; nunca se presenta como verificada sin pruebas.
- R9.12 [C]: Sincroniza `input_player1_*` en `retroarch.cfg` exactamente con las teclas que
  inyecta `SendInputSink`, creando respaldo `retroarch.cfg.bak` y evitando conflictos con hotkeys.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional, Sequence

from catalog.consolas import CONSOLAS, ControllerProfile, get_controller_profile
from core.paths import get_app_root
from input.sendinput_sink import DEFAULT_BUTTON_KEY_MAP, SCANCODES

# Patrón oficial de RetroArch: clave = "valor" (preservando espacios y comentarios finales)
_CFG_LINE_RE = re.compile(r'^(\s*)([A-Za-z0-9_]+)(\s*=\s*)"([^"]*)"(.*)$')

# Normalización de nombres de tecla de MOVA/SendInput -> sintaxis oficial de retroarch.cfg
_MOVA_TO_RETROARCH_KEY: dict[str, str] = {
    "esc": "escape",
    "return": "enter",
}

# Hotkeys de RetroArch que pueden interferir si comparten tecla con Jugador 1 o se disparan solos
_KNOWN_HOTKEY_KEYS: tuple[str, ...] = (
    "input_exit_emulator",
    "input_pause_toggle",
    "input_reset",
    "input_toggle_fast_forward",
    "input_hold_fast_forward",
    "input_toggle_slowmotion",
    "input_hold_slowmotion",
    "input_rewind",
    "input_frame_advance",
    "input_menu_toggle",
    "input_save_state",
    "input_load_state",
    "input_screenshot",
    "input_audio_mute",
    "input_toggle_fullscreen",
    "input_cheat_index_minus",
    "input_cheat_index_plus",
    "input_cheat_toggle",
    "input_shader_next",
    "input_shader_prev",
    "input_volume_up",
    "input_volume_down",
    "input_state_slot_increase",
    "input_state_slot_decrease",
    "input_fps_toggle",
    "input_grab_mouse_toggle",
    "input_game_focus_toggle",
    "input_desktop_menu_toggle",
    "input_netplay_game_watch",
    "input_netplay_player_chat",
)

# Prefijos de claves `input_*` que NO son hotkeys de teclado (no deben tocarse)
_NON_HOTKEY_INPUT_PREFIXES: tuple[str, ...] = (
    "input_player",
    "input_driver",
    "input_joypad",
    "input_autodetect",
    "input_poll",
    "input_max_users",
    "input_axis",
    "input_analog",
    "input_bind",
    "input_duty",
    "input_turbo",
    "input_remap",
    "input_osk",
    "input_keyboard",
    "input_rumble",
    "input_overlay",
    "input_sensors",
    "input_descriptor",
    "input_block",
    "input_hotkey_",
    "input_auto_",
    "input_device_",
    "input_quit_gamepad",
    "input_menu_toggle_gamepad",
    "input_menu_swap",
    "input_nowinkey",
    "input_enable_hotkey",
)

# Sufijos de ejes/botones de gamepad/ratón en retroarch.cfg (no son teclas de teclado)
_NON_KEYBOARD_SUFFIXES: tuple[str, ...] = ("_axis", "_btn", "_mbtn")

# Orden canónico de las 4 consolas objetivo (R3.1)
RETRO_CONSOLE_IDS: tuple[str, ...] = ("atari2600", "nes", "snes", "genesis")

# Pantalla completa sin bordes (permite FloatingCameraOverlay encima) y relación 4:3 por defecto
DEFAULT_RETROARCH_VIDEO_SETTINGS: dict[str, str] = {
    "video_fullscreen": "true",
    "video_windowed_fullscreen": "true",
    "video_window_save_positions": "true",
    "video_windowed_position_width": "1152",
    "video_windowed_position_height": "864",
    "video_scale_integer": "false",
    "aspect_ratio_index": "22",
}


@dataclass(frozen=True)
class ConsoleEmulatorSpec:
    """Especificación de núcleo libretro y extensiones de ROM para una consola de MOVA."""

    console_id: str
    display_name: str
    core_filename: str
    fallback_cores: tuple[str, ...]
    extensions: tuple[str, ...]
    description: str

    @property
    def controller_profile(self) -> ControllerProfile:
        return get_controller_profile(self.console_id)


CONSOLE_EMULATOR_SPECS: dict[str, ConsoleEmulatorSpec] = {
    "atari2600": ConsoleEmulatorSpec(
        console_id="atari2600",
        display_name="Atari 2600",
        core_filename="stella_libretro.dll",
        fallback_cores=("stella2014_libretro.dll",),
        extensions=(".a26",),
        description="Control de 6 entradas (↑ ↓ ← → + Fuego + Pausa/Select) — Núcleo Stella.",
    ),
    "nes": ConsoleEmulatorSpec(
        console_id="nes",
        display_name="NES",
        core_filename="fceumm_libretro.dll",
        fallback_cores=("nestopia_libretro.dll", "mesen_libretro.dll"),
        extensions=(".nes",),
        description="Control de 8 entradas (↑ ↓ ← → + A, B, Start, Select) — Núcleo FCEUmm.",
    ),
    "snes": ConsoleEmulatorSpec(
        console_id="snes",
        display_name="SNES",
        core_filename="bsnes_libretro.dll",
        fallback_cores=("snes9x_libretro.dll",),
        extensions=(".sfc", ".smc"),
        description="Control de 8 entradas (↑ ↓ ← → + A, B, Y, Start) — Núcleo bsnes.",
    ),
    "genesis": ConsoleEmulatorSpec(
        console_id="genesis",
        display_name="Sega Genesis / Mega Drive",
        core_filename="blastem_libretro.dll",
        fallback_cores=("genesis_plus_gx_libretro.dll", "picodrive_libretro.dll"),
        extensions=(".md", ".bin", ".gen", ".smd"),
        description="Control de 8 entradas (↑ ↓ ← → + A, B, C, Start) — Núcleo BlastEm.",
    ),
}

# Mapa extensión -> console_id (prioridad de clasificación automática)
EXTENSION_TO_CONSOLE: dict[str, str] = {}
for _cid, _spec in CONSOLE_EMULATOR_SPECS.items():
    for _ext in _spec.extensions:
        EXTENSION_TO_CONSOLE[_ext.lower()] = _cid


@dataclass(frozen=True)
class CoreStatus:
    """Estado de instalación de un núcleo libretro para una consola."""

    console_id: str
    expected_core: str
    installed: bool
    core_path: Optional[Path] = None
    used_fallback: bool = False


@dataclass(frozen=True)
class RetroArchStatus:
    """Diagnóstico completo de la instalación local de RetroArch y sus 4 núcleos."""

    found: bool
    exe_path: Optional[Path]
    install_dir: Optional[Path]
    config_path: Optional[Path]
    config_exists: bool
    cores_dir: Optional[Path]
    cores: dict[str, CoreStatus] = field(default_factory=dict)

    @property
    def all_cores_installed(self) -> bool:
        return bool(self.cores) and all(c.installed for c in self.cores.values())

    @property
    def installed_core_count(self) -> int:
        return sum(1 for c in self.cores.values() if c.installed)

    def get_core_path(self, console_id: str) -> Optional[Path]:
        st = self.cores.get(console_id.strip().lower())
        return st.core_path if (st is not None and st.installed) else None


@dataclass(frozen=True)
class RomEntry:
    """Entrada descubierta de una ROM local clasificada por consola."""

    console_id: str
    path: Path
    title: str
    extension: str
    source_folder: str
    size_bytes: int = 0
    verification_status: str = "No verificado"  # R3.11 / R3.12: nunca asumir verificado


@dataclass(frozen=True)
class ConfigSyncReport:
    """Resultado de una sincronización segura de `retroarch.cfg`."""

    config_path: Path
    backup_path: Optional[Path]
    backup_created: bool
    console_id: Optional[str]
    player1_bindings: dict[str, str]
    hotkey_updates: dict[str, str]
    disabled_conflicting_hotkeys: tuple[str, ...]
    video_updates: dict[str, str] = field(default_factory=dict)


def normalize_retroarch_key(key_name: str) -> str:
    """Convierte un nombre de tecla de MOVA/SendInput a la clave exacta de `retroarch.cfg`."""
    cleaned = key_name.strip().lower()
    if cleaned == "nul":
        return "nul"
    ra_key = _MOVA_TO_RETROARCH_KEY.get(cleaned, cleaned)
    # Validar que exista en SCANCODES o en su alias de RetroArch
    reverse_check = "esc" if ra_key == "escape" else ra_key
    if reverse_check not in SCANCODES:
        raise ValueError(
            f"Tecla '{key_name}' no tiene scancode registrado en SendInputSink."
        )
    return ra_key


def detect_retroarch_executable(
    base_dir: Optional[Path] = None,
    manual_path: Optional[Path | str] = None,
    extra_candidates: Sequence[Path] = (),
) -> Optional[Path]:
    """Autodetecta `retroarch.exe` en rutas estándar o valida una ruta manual.

    Orden de búsqueda:
    1. Ruta manual (archivo `retroarch.exe` o carpeta que lo contiene).
    2. `<base_dir>/external/RetroArch-Win64/retroarch.exe`
    3. `<base_dir>/external/retroarch/retroarch.exe`
    4. Rutas candidatas adicionales opcionales.
    """
    if manual_path is not None and str(manual_path).strip():
        candidate = Path(manual_path)
        if candidate.is_dir():
            candidate = candidate / "retroarch.exe"
        if candidate.is_file():
            return candidate.resolve()
        return None

    root = Path(base_dir).resolve() if base_dir is not None else get_app_root()
    candidates: list[Path] = [
        root / "external" / "RetroArch-Win64" / "retroarch.exe",
        root / "external" / "retroarch" / "retroarch.exe",
    ]
    candidates.extend(Path(p) for p in extra_candidates)

    for cand in candidates:
        if cand.is_dir():
            cand = cand / "retroarch.exe"
        if cand.is_file():
            return cand.resolve()
    return None


def inspect_retroarch(
    base_dir: Optional[Path] = None,
    manual_path: Optional[Path | str] = None,
) -> RetroArchStatus:
    """Inspecciona `retroarch.exe`, `retroarch.cfg` y los 4 núcleos en `cores/`."""
    exe = detect_retroarch_executable(base_dir=base_dir, manual_path=manual_path)
    if exe is None:
        empty_cores = {
            cid: CoreStatus(
                console_id=cid,
                expected_core=spec.core_filename,
                installed=False,
                core_path=None,
            )
            for cid, spec in CONSOLE_EMULATOR_SPECS.items()
        }
        return RetroArchStatus(
            found=False,
            exe_path=None,
            install_dir=None,
            config_path=None,
            config_exists=False,
            cores_dir=None,
            cores=empty_cores,
        )

    install_dir = exe.parent
    config_path = install_dir / "retroarch.cfg"
    cores_dir = install_dir / "cores"

    core_map: dict[str, CoreStatus] = {}
    for cid, spec in CONSOLE_EMULATOR_SPECS.items():
        primary = cores_dir / spec.core_filename
        if primary.is_file():
            core_map[cid] = CoreStatus(
                console_id=cid,
                expected_core=spec.core_filename,
                installed=True,
                core_path=primary.resolve(),
                used_fallback=False,
            )
            continue

        found_fallback: Optional[Path] = None
        for fb_name in spec.fallback_cores:
            fb_path = cores_dir / fb_name
            if fb_path.is_file():
                found_fallback = fb_path.resolve()
                break

        core_map[cid] = CoreStatus(
            console_id=cid,
            expected_core=spec.core_filename,
            installed=found_fallback is not None,
            core_path=found_fallback,
            used_fallback=found_fallback is not None,
        )

    return RetroArchStatus(
        found=True,
        exe_path=exe,
        install_dir=install_dir,
        config_path=config_path,
        config_exists=config_path.is_file(),
        cores_dir=cores_dir,
        cores=core_map,
    )


def classify_rom_extension(path: Path | str) -> Optional[str]:
    """Clasifica una ruta de ROM por su extensión a una de las 4 consolas objetivo.

    Nota técnica sobre `.bin`:
    - Si existe un archivo hermano `.cue` con el mismo nombre, corresponde a una imagen de
      disco CD (p. ej. `SuperDisc-Version/*.bin`), por lo que no se clasifica como cartucho
      de Sega Genesis.
    """
    rom_path = Path(path)
    ext = rom_path.suffix.lower()
    if ext == ".bin":
        if rom_path.with_suffix(".cue").exists():
            return None
        return "genesis"
    return EXTENSION_TO_CONSOLE.get(ext)


def default_rom_search_dirs(
    base_dir: Optional[Path] = None,
    retroarch_install_dir: Optional[Path] = None,
) -> list[Path]:
    """Devuelve las carpetas predeterminadas donde escanear ROMs recursivamente."""
    root = Path(base_dir).resolve() if base_dir is not None else get_app_root()
    raw_dirs: list[Path] = []
    if retroarch_install_dir is not None:
        raw_dirs.append(Path(retroarch_install_dir) / "downloads")
    raw_dirs.extend(
        [
            root / "external" / "RetroArch-Win64" / "downloads",
            root / "external" / "retroarch" / "downloads",
            root / "roms",
        ]
    )

    unique: list[Path] = []
    seen: set[Path] = set()
    for d in raw_dirs:
        resolved = d.resolve()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    return unique


def scan_roms(
    search_dirs: Optional[Sequence[Path]] = None,
    base_dir: Optional[Path] = None,
    retroarch_install_dir: Optional[Path] = None,
) -> dict[str, list[RomEntry]]:
    """Escanea recursivamente directorios de ROMs y las clasifica por consola."""
    dirs = (
        [Path(d) for d in search_dirs]
        if search_dirs is not None
        else default_rom_search_dirs(
            base_dir=base_dir, retroarch_install_dir=retroarch_install_dir
        )
    )

    by_console: dict[str, list[RomEntry]] = {cid: [] for cid in RETRO_CONSOLE_IDS}
    seen_files: set[Path] = set()

    for root_dir in dirs:
        if not root_dir.exists() or not root_dir.is_dir():
            continue
        for file_path in sorted(root_dir.rglob("*")):
            if not file_path.is_file():
                continue
            resolved = file_path.resolve()
            if resolved in seen_files:
                continue

            cid = classify_rom_extension(resolved)
            if cid is None:
                continue

            seen_files.add(resolved)
            try:
                rel_parent = resolved.parent.relative_to(root_dir.resolve())
                rel_str = (
                    root_dir.name
                    if str(rel_parent) in (".", "")
                    else f"{root_dir.name}/{rel_parent.as_posix()}"
                )
            except Exception:
                rel_str = resolved.parent.name

            try:
                size_bytes = resolved.stat().st_size
            except OSError:
                size_bytes = 0

            by_console[cid].append(
                RomEntry(
                    console_id=cid,
                    path=resolved,
                    title=resolved.stem,
                    extension=resolved.suffix.lower(),
                    source_folder=rel_str,
                    size_bytes=size_bytes,
                    verification_status="No verificado",
                )
            )

    for cid in by_console:
        by_console[cid].sort(key=lambda e: e.title.lower())
    return by_console


def build_player1_key_bindings(
    console_id: Optional[str] = None,
    key_map: Optional[Mapping[str, str]] = None,
) -> dict[str, str]:
    """Construye los pares `input_player1_*` sincronizados con `SendInputSink`.

    Mapea las entradas lógicas de MOVA (`Arriba`, `Abajo`, `Izquierda`, `Derecha`,
    `A`, `B`, `X`, `Y`, `C`, `Fuego`, `Start`, `Select`, `Pausa/Select`) a los
    botones RetroPad exactos de RetroArch para cada consola (6 u 8 entradas).
    """
    merged = dict(DEFAULT_BUTTON_KEY_MAP)
    cid = console_id.strip().lower() if console_id else None
    if cid and cid in CONSOLAS:
        merged.update(CONSOLAS[cid].default_key_map)
    if key_map:
        merged.update(key_map)

    k_up = normalize_retroarch_key(merged.get("Arriba", "up"))
    k_down = normalize_retroarch_key(merged.get("Abajo", "down"))
    k_left = normalize_retroarch_key(merged.get("Izquierda", "left"))
    k_right = normalize_retroarch_key(merged.get("Derecha", "right"))
    k_a = normalize_retroarch_key(merged.get("A", "z"))
    k_b = normalize_retroarch_key(merged.get("B", "x"))
    k_x = normalize_retroarch_key(merged.get("X", "s"))
    k_y = normalize_retroarch_key(merged.get("Y", "a"))
    k_c = normalize_retroarch_key(merged.get("C", "c"))
    k_fire = normalize_retroarch_key(merged.get("Fuego", k_a))
    k_start = normalize_retroarch_key(
        merged.get("Pausa/Select", merged.get("Start", "enter"))
        if cid == "atari2600"
        else merged.get("Start", "enter")
    )
    k_select = normalize_retroarch_key(merged.get("Select", "rshift"))

    bindings: dict[str, str] = {
        "input_player1_up": k_up,
        "input_player1_down": k_down,
        "input_player1_left": k_left,
        "input_player1_right": k_right,
        "input_player1_a": k_a,
        "input_player1_b": k_b,
        "input_player1_x": k_x,
        "input_player1_y": k_y,
        "input_player1_start": k_start,
        "input_player1_select": k_select,
    }

    if cid == "atari2600":
        # En Stella (libretro), el botón de disparo de Atari 2600 corresponde a RetroPad B
        # y la pausa/inicio al botón Start; asignamos `Fuego` a B y A para máxima compatibilidad.
        bindings["input_player1_b"] = k_fire
        bindings["input_player1_a"] = k_fire
        bindings["input_player1_start"] = k_start
        bindings["input_player1_select"] = k_select
    elif cid == "genesis":
        # En BlastEm (mando clásico de 3 botones de Mega Drive / Genesis):
        # Genesis A -> RetroPad Y, Genesis B -> RetroPad B, Genesis C -> RetroPad A.
        bindings["input_player1_y"] = k_a
        bindings["input_player1_b"] = k_b
        bindings["input_player1_a"] = k_c
        bindings["input_player1_start"] = k_start

    return bindings


def read_retroarch_config(config_path: Path) -> dict[str, str]:
    """Lee las claves `clave = "valor"` de un archivo `retroarch.cfg`."""
    path = Path(config_path)
    if not path.is_file():
        raise FileNotFoundError(f"No se encontró retroarch.cfg en '{path}'.")

    result: dict[str, str] = {}
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            match = _CFG_LINE_RE.match(line.rstrip("\r\n"))
            if match:
                result[match.group(2)] = match.group(4)
    return result


def _is_keyboard_hotkey_key(key: str) -> bool:
    """Determina si una clave de `retroarch.cfg` es un hotkey de teclado."""
    if key in _KNOWN_HOTKEY_KEYS:
        return True
    if not key.startswith("input_"):
        return False
    if key.endswith(_NON_KEYBOARD_SUFFIXES):
        return False
    for prefix in _NON_HOTKEY_INPUT_PREFIXES:
        if key.startswith(prefix):
            return False
    return True


def write_retroarch_config(
    config_path: Path,
    updates: Mapping[str, str],
    create_backup: bool = True,
    overwrite_backup: bool = False,
) -> tuple[Optional[Path], bool]:
    """Actualiza claves en `retroarch.cfg` preservando intactas todas las demás líneas.

    - Crea respaldo automático `retroarch.cfg.bak` antes de modificar si `create_backup=True`.
    - Escribe de forma atómica vía archivo temporal para evitar corrupción ante cortes.
    - Devuelve `(backup_path, backup_created)`.
    """
    path = Path(config_path)
    backup_path: Optional[Path] = None
    backup_created = False

    if path.exists():
        if create_backup:
            backup_path = Path(f"{path}.bak")
            if overwrite_backup or not backup_path.exists():
                shutil.copy2(path, backup_path)
                backup_created = True
        raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines(
            keepends=True
        )
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        raw_lines = []

    seen: set[str] = set()
    out_lines: list[str] = []
    line_ending = "\n"

    for raw in raw_lines:
        if raw.endswith("\r\n"):
            line_ending = "\r\n"
            body = raw[:-2]
            ending = "\r\n"
        elif raw.endswith("\n"):
            body = raw[:-1]
            ending = "\n"
        else:
            body = raw
            ending = ""

        match = _CFG_LINE_RE.match(body)
        if match and match.group(2) in updates:
            key = match.group(2)
            new_val = str(updates[key])
            seen.add(key)
            out_lines.append(
                f'{match.group(1)}{key}{match.group(3)}"{new_val}"{match.group(5)}{ending}'
            )
        else:
            out_lines.append(raw)

    # Asegurar salto de línea final antes de anexar claves que no existían en el archivo
    missing_keys = [k for k in updates if k not in seen]
    if missing_keys:
        if out_lines and not out_lines[-1].endswith(("\n", "\r\n")):
            out_lines[-1] = out_lines[-1] + line_ending
        for key in missing_keys:
            out_lines.append(f'{key} = "{updates[key]}"{line_ending}')

    tmp_path = Path(f"{path}.tmp")
    with tmp_path.open("w", encoding="utf-8", newline="") as fh:
        fh.writelines(out_lines)
    os.replace(tmp_path, path)
    return backup_path, backup_created


def sync_retroarch_config(
    config_path: Path,
    console_id: Optional[str] = None,
    key_map: Optional[Mapping[str, str]] = None,
    hotkey_enable_key: str = "rctrl",
    create_backup: bool = True,
    overwrite_backup: bool = False,
    apply_window_defaults: bool = True,
) -> ConfigSyncReport:
    """Sincroniza controles Jugador 1, hotkeys seguros y tamaño de ventana cómodo en `retroarch.cfg`.

    1. Lee las claves existentes (si el archivo ya existe).
    2. Calcula los mapeos exactos `input_player1_*` compatibles con `SendInputSink`.
    3. Asigna `input_enable_hotkey` a una tecla segura (`rctrl` por defecto, nunca en conflicto
       con Jugador 1) para impedir que pulsaciones simples activen hotkeys de RetroArch.
    4. Detecta cualquier hotkey de teclado en `retroarch.cfg` (incluyendo `input_exit_emulator`,
       `input_pause_toggle`, `input_reset`, etc.) que entre en conflicto con las teclas de
       Jugador 1 y lo desactiva (`"nul"`).
    5. Configura un tamaño de ventana amplio y cómodo (`1152x864`, `video_scale_integer = "false"`,
       `aspect_ratio_index = "22"` / 4:3 core-provided).
    6. Crea respaldo `retroarch.cfg.bak` y guarda de forma atómica preservando el resto del archivo.
    """
    path = Path(config_path)
    existing = read_retroarch_config(path) if path.is_file() else {}

    p1_bindings = build_player1_key_bindings(console_id=console_id, key_map=key_map)
    reserved_p1_keys = {val.lower() for val in p1_bindings.values() if val and val != "nul"}

    # Elegir tecla segura para `input_enable_hotkey` que nunca colisione con Jugador 1
    safe_hotkey_enabler = hotkey_enable_key.strip().lower()
    if safe_hotkey_enabler in reserved_p1_keys:
        for fallback_hk in ("rctrl", "lalt", "ralt", "tab", "nul"):
            if fallback_hk not in reserved_p1_keys:
                safe_hotkey_enabler = fallback_hk
                break

    hotkey_updates: dict[str, str] = {
        "input_enable_hotkey": safe_hotkey_enabler,
    }
    disabled_hotkeys: list[str] = []

    # Comprobar todos los hotkeys conocidos y cualquier otro hotkey de teclado en retroarch.cfg
    candidate_hotkeys = set(_KNOWN_HOTKEY_KEYS)
    for k in existing:
        if _is_keyboard_hotkey_key(k):
            candidate_hotkeys.add(k)

    for hk in sorted(candidate_hotkeys):
        cur_val = existing.get(hk, "").strip().lower()
        if cur_val and cur_val != "nul" and cur_val in reserved_p1_keys:
            hotkey_updates[hk] = "nul"
            disabled_hotkeys.append(hk)

    # Si `input_exit_emulator` tenía conflicto o no existía, asegurar valor seguro sin colisión
    if "input_exit_emulator" in existing:
        cur_exit = existing["input_exit_emulator"].strip().lower()
        if cur_exit in reserved_p1_keys:
            hotkey_updates["input_exit_emulator"] = "nul"
            if "input_exit_emulator" not in disabled_hotkeys:
                disabled_hotkeys.append("input_exit_emulator")

    video_updates: dict[str, str] = (
        dict(DEFAULT_RETROARCH_VIDEO_SETTINGS) if apply_window_defaults else {}
    )

    all_updates: dict[str, str] = {}
    all_updates.update(p1_bindings)
    all_updates.update(hotkey_updates)
    all_updates.update(video_updates)

    backup_path, backup_created = write_retroarch_config(
        path,
        updates=all_updates,
        create_backup=create_backup,
        overwrite_backup=overwrite_backup,
    )

    return ConfigSyncReport(
        config_path=path,
        backup_path=backup_path,
        backup_created=backup_created,
        console_id=console_id,
        player1_bindings=p1_bindings,
        hotkey_updates=hotkey_updates,
        disabled_conflicting_hotkeys=tuple(disabled_hotkeys),
        video_updates=video_updates,
    )


def get_compatible_consoles_for_profile(profile_console_id: str) -> tuple[str, ...]:
    """Devuelve consolas compatibles para un perfil calibrado (exactas + prototipo 6 botones)."""
    cid = profile_console_id.strip().lower()
    if cid in RETRO_CONSOLE_IDS:
        return (cid,)
    if cid == "prototipo":
        # El control prototipo de 6 entradas (↑↓←→ + A + Start) coincide en teclas con Atari 2600
        # y sirve como compatibilidad parcial (6/8) para probar NES/SNES/Genesis.
        return RETRO_CONSOLE_IDS
    return ()


class RetroArchManager:
    """Fachada de alto nivel para autodetección, cores, escaneo de ROMs y sync de configuración."""

    def __init__(
        self,
        base_dir: Optional[Path] = None,
        manual_exe_path: Optional[Path | str] = None,
    ) -> None:
        self._base_dir = Path(base_dir).resolve() if base_dir is not None else get_app_root()
        self._manual_exe_path: Optional[Path] = (
            Path(manual_exe_path) if manual_exe_path else None
        )
        self._extra_rom_dirs: list[Path] = []
        self._manual_roms: dict[str, list[RomEntry]] = {cid: [] for cid in RETRO_CONSOLE_IDS}

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    @property
    def manual_exe_path(self) -> Optional[Path]:
        return self._manual_exe_path

    def set_manual_exe_path(self, path: Optional[Path | str]) -> RetroArchStatus:
        """Permite al usuario elegir manualmente la ruta de `retroarch.exe` desde la UI."""
        self._manual_exe_path = Path(path) if path and str(path).strip() else None
        return self.get_status()

    def get_status(self) -> RetroArchStatus:
        return inspect_retroarch(
            base_dir=self._base_dir,
            manual_path=self._manual_exe_path,
        )

    def add_rom_directory(self, directory: Path | str) -> None:
        d = Path(directory).resolve()
        if d.is_dir() and d not in self._extra_rom_dirs:
            self._extra_rom_dirs.append(d)

    def register_local_rom(
        self, rom_path: Path | str, forced_console_id: Optional[str] = None
    ) -> RomEntry:
        """Registra una ROM local seleccionada o arrastrada por el usuario."""
        p = Path(rom_path).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"La ROM seleccionada no existe: '{p}'.")

        cid = forced_console_id.strip().lower() if forced_console_id else classify_rom_extension(p)
        if cid not in CONSOLE_EMULATOR_SPECS:
            supported = ", ".join(sorted(EXTENSION_TO_CONSOLE.keys()))
            raise ValueError(
                f"Extensión '{p.suffix}' no compatible con las 4 consolas objetivo ({supported})."
            )

        entry = RomEntry(
            console_id=cid,
            path=p,
            title=p.stem,
            extension=p.suffix.lower(),
            source_folder=p.parent.name,
            size_bytes=p.stat().st_size,
            verification_status="No verificado",
        )
        existing_paths = {e.path for e in self._manual_roms[cid]}
        if entry.path not in existing_paths:
            self._manual_roms[cid].append(entry)
        return entry

    def scan_all_roms(self) -> dict[str, list[RomEntry]]:
        """Escanea todas las carpetas predeterminadas + extras + ROMs añadidas manualmente."""
        status = self.get_status()
        dirs = default_rom_search_dirs(
            base_dir=self._base_dir,
            retroarch_install_dir=status.install_dir,
        )
        for extra in self._extra_rom_dirs:
            if extra not in dirs:
                dirs.append(extra)

        scanned = scan_roms(search_dirs=dirs)
        for cid, manual_list in self._manual_roms.items():
            known = {e.path for e in scanned[cid]}
            for entry in manual_list:
                if entry.path.is_file() and entry.path not in known:
                    scanned[cid].append(entry)
                    known.add(entry.path)
            scanned[cid].sort(key=lambda e: e.title.lower())
        return scanned

    def sync_controls(
        self,
        console_id: Optional[str] = None,
        key_map: Optional[Mapping[str, str]] = None,
        overwrite_backup: bool = False,
    ) -> ConfigSyncReport:
        """Sincroniza `retroarch.cfg` de la instalación detectada."""
        status = self.get_status()
        if not status.found or status.config_path is None:
            raise FileNotFoundError(
                "No se detectó RetroArch. Selecciona la ruta de retroarch.exe primero."
            )
        return sync_retroarch_config(
            config_path=status.config_path,
            console_id=console_id,
            key_map=key_map,
            create_backup=True,
            overwrite_backup=overwrite_backup,
        )
