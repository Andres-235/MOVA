"""Script reproducible de empaquetado de escritorio Windows con PyInstaller (Fase 3, C2).

Uso recomendado:
    python build_exe.py
    python build_exe.py --clean
    python build_exe.py --dry-run
    python build_exe.py --onefile
    python build_exe.py --include-retroarch

Requisitos:
    pip install pyinstaller

Empaqueta MOVA en `dist/MOVA/` (`--onedir` por defecto según C2) incluyendo:
- Punto de entrada `main.py` y todos los paquetes de MOVA (`catalog`, `core`,
  `emulator`, `games`, `input`, `recognition`, `ui`).
- Modelo offline `data/models/face_landmarker.task` (R1.1 / R1.12).
- Recursos de interfaz (`ui/`) y runtime de MediaPipe / OpenCV / PySide6-Essentials.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

APP_NAME = "MOVA"
REQUIRED_MODEL_REL = Path("data") / "models" / "face_landmarker.task"
MOVA_PACKAGES: tuple[str, ...] = (
    "catalog",
    "core",
    "emulator",
    "games",
    "input",
    "recognition",
    "ui",
)
HIDDEN_IMPORTS: tuple[str, ...] = (
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "cv2",
    "numpy",
    "mediapipe",
    "mediapipe.tasks.python",
    "mediapipe.tasks.python.vision",
)
EXCLUDED_MODULES: tuple[str, ...] = (
    "tkinter",
    "matplotlib",
    "pytest",
    "IPython",
    "notebook",
)


@dataclass(frozen=True)
class BuildOptions:
    """Opciones reproducibles del empaquetado PyInstaller."""

    project_root: Path
    output_dir: Path
    work_dir: Path
    onefile: bool = False
    console: bool = False
    clean: bool = False
    include_retroarch: bool = False
    icon_path: Optional[Path] = None


def validate_build_inputs(project_root: Path) -> list[str]:
    """Valida que existan los archivos obligatorios antes de invocar PyInstaller."""
    root = Path(project_root).resolve()
    errors: list[str] = []

    entry = root / "main.py"
    if not entry.is_file():
        errors.append(f"No se encontró el punto de entrada obligatorio: {entry}")

    model = root / REQUIRED_MODEL_REL
    if not model.is_file() or model.stat().st_size == 0:
        errors.append(
            f"Falta el modelo offline obligatorio '{model}'. "
            "Descárgalo antes de empaquetar para garantizar operación 100 % offline (R1.1)."
        )

    for pkg in MOVA_PACKAGES:
        if not (root / pkg).is_dir():
            errors.append(f"Falta el paquete de código fuente '{pkg}/' en {root}.")

    return errors


def collect_data_entries(project_root: Path) -> list[tuple[Path, str]]:
    """Recopila recursos no-Python que deben empaquetarse con `--add-data`."""
    root = Path(project_root).resolve()
    entries: list[tuple[Path, str]] = [
        (root / REQUIRED_MODEL_REL, str(Path("data") / "models")),
    ]

    # Incluir recursos estáticos de UI si existen (iconos, QSS, imágenes, fuentes)
    ui_assets_dir = root / "ui" / "assets"
    if ui_assets_dir.is_dir():
        entries.append((ui_assets_dir, str(Path("ui") / "assets")))

    # Incluir archivo de licencia si existe (R1.11)
    for doc_name in ("LICENSE", "LICENSE.txt", "ESPECIFICACION_MOVA.md"):
        doc = root / doc_name
        if doc.is_file():
            entries.append((doc, "."))

    return entries


def build_pyinstaller_command(
    options: BuildOptions,
    python_executable: str = sys.executable,
) -> list[str]:
    """Construye la lista exacta y reproducible de argumentos de PyInstaller."""
    root = options.project_root.resolve()
    sep = os.pathsep  # ';' en Windows, ':' en POSIX

    cmd: list[str] = [
        python_executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--name",
        APP_NAME,
        "--distpath",
        str(options.output_dir.resolve()),
        "--workpath",
        str(options.work_dir.resolve()),
        "--specpath",
        str(options.work_dir.resolve()),
        "--onefile" if options.onefile else "--onedir",
        "--console" if options.console else "--windowed",
    ]

    if options.clean:
        cmd.append("--clean")

    if options.icon_path is not None and options.icon_path.is_file():
        cmd.extend(["--icon", str(options.icon_path.resolve())])

    # Datos obligatorios: modelo offline MediaPipe + recursos UI
    for src, dest in collect_data_entries(root):
        cmd.extend(["--add-data", f"{src}{sep}{dest}"])

    # Recopilar submódulos propios y assets/binarios nativos de MediaPipe
    for pkg in MOVA_PACKAGES:
        cmd.extend(["--collect-submodules", pkg])
    cmd.extend(["--collect-all", "mediapipe"])

    for hidden in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", hidden])

    for excluded in EXCLUDED_MODULES:
        cmd.extend(["--exclude-module", excluded])

    cmd.append(str((root / "main.py").resolve()))
    return cmd


def _prepare_runtime_folders(options: BuildOptions) -> None:
    """Crea carpetas escribibles junto al ejecutable y copia RetroArch si se solicitó."""
    target_root = (
        options.output_dir.resolve()
        if options.onefile
        else (options.output_dir.resolve() / APP_NAME)
    )
    (target_root / "data" / "calibrations").mkdir(parents=True, exist_ok=True)
    (target_root / "roms").mkdir(parents=True, exist_ok=True)

    if options.include_retroarch:
        for rel in ("external/RetroArch-Win64", "external/retroarch"):
            src = options.project_root / rel
            if src.is_dir():
                dst = target_root / rel
                shutil.copytree(
                    src,
                    dst,
                    dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("saves", "states", "screenshots", "logs"),
                )
                break


def run_build(options: BuildOptions, dry_run: bool = False) -> int:
    """Valida requisitos, construye el comando y ejecuta PyInstaller."""
    errors = validate_build_inputs(options.project_root)
    if errors:
        for err in errors:
            print(f"[ERROR] {err}", file=sys.stderr)
        return 2

    cmd = build_pyinstaller_command(options)
    print("Comando PyInstaller generado:")
    print("  " + " ".join(f'"{arg}"' if " " in arg else arg for arg in cmd))

    if dry_run:
        print("[DRY-RUN] Validación exitosa. No se ejecutó PyInstaller.")
        return 0

    if importlib.util.find_spec("PyInstaller") is None:
        print(
            "[ERROR] PyInstaller no está instalado en este entorno Python.\n"
            "Instálalo con: pip install pyinstaller",
            file=sys.stderr,
        )
        return 3

    proc = subprocess.run(cmd, cwd=str(options.project_root.resolve()))
    if proc.returncode != 0:
        return proc.returncode

    _prepare_runtime_folders(options)
    dist_target = (
        options.output_dir / f"{APP_NAME}.exe"
        if options.onefile
        else options.output_dir / APP_NAME / f"{APP_NAME}.exe"
    )
    print(f"[OK] Empaquetado finalizado: {dist_target.resolve()}")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Empaqueta MOVA para Windows con PyInstaller (Fase 3)."
    )
    parser.add_argument(
        "--onefile",
        action="store_true",
        help="Generar un único ejecutable (por defecto usa --onedir según C2).",
    )
    parser.add_argument(
        "--console",
        action="store_true",
        help="Mantener consola visible para depuración (por defecto --windowed).",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Limpiar caché de PyInstaller antes de compilar.",
    )
    parser.add_argument(
        "--include-retroarch",
        action="store_true",
        help="Copiar external/RetroArch-Win64/ junto al paquete generado.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("dist"),
        help="Carpeta de salida (por defecto: dist/).",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=Path("build"),
        help="Carpeta temporal de compilación (por defecto: build/).",
    )
    parser.add_argument(
        "--icon",
        type=Path,
        default=None,
        help="Ruta opcional a un archivo .ico para el ejecutable.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Solo validar recursos e imprimir el comando PyInstaller sin compilar.",
    )

    args = parser.parse_args(argv)
    project_root = Path(__file__).resolve().parent
    opts = BuildOptions(
        project_root=project_root,
        output_dir=(project_root / args.output_dir)
        if not args.output_dir.is_absolute()
        else args.output_dir,
        work_dir=(project_root / args.work_dir)
        if not args.work_dir.is_absolute()
        else args.work_dir,
        onefile=args.onefile,
        console=args.console,
        clean=args.clean,
        include_retroarch=args.include_retroarch,
        icon_path=args.icon,
    )
    return run_build(opts, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
