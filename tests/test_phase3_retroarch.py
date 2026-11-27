"""Pruebas automatizadas de la Fase 3 de MOVA:
- Autodetección de RetroArch (`RetroArch-Win64` / `retroarch` / ruta manual) y los 4 núcleos.
- Escaneo recursivo de ROMs (`downloads/`, `ROM-Version/`, `roms/`) y clasificación por extensión.
- Lectura y escritura segura de `retroarch.cfg` con respaldo `.bak`, mapeo exacto de Jugador 1
  con `SendInputSink` y desactivación de hotkeys en conflicto sin dañar otras claves.
- Lanzador externo `retroarch.exe -L <core> <rom>` y vigilancia activa de foco Win32:
  liberación inmediata de teclas (`release_all()`) al perder foco y al cerrar RetroArch.
- Compensación de mandíbula en `recognition/features.py`: no-interferencia entre
  `head_pitch` hacia abajo (`Abajo`) y apertura bucal (`A`).
- Empaquetado reproducible con `build_exe.py` y smoke tests PySide6 + desacoplamiento C1.
"""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import pytest

import build_exe
from catalog.consolas import CONSOLAS
from emulator import (
    CONSOLE_EMULATOR_SPECS,
    RETRO_CONSOLE_IDS,
    LaunchState,
    RetroArchLauncher,
    RetroArchManager,
    build_player1_key_bindings,
    build_retroarch_command,
    classify_rom_extension,
    detect_retroarch_executable,
    inspect_retroarch,
    read_retroarch_config,
    scan_roms,
    sync_retroarch_config,
)
from games import ScoreStore
from input.sendinput_sink import DryRunInputSink
from recognition.classifier import IndependentButtonKNN
from recognition.features import (
    FEATURE_DIM,
    FEATURE_NAMES,
    GeometricFeatureExtractor,
)
from recognition.neutral import NeutralReference
from recognition.storage import CalibrationProfile, build_button_entry, save_calibration


# ---------------------------------------------------------------------------
# Helpers sintéticos
# ---------------------------------------------------------------------------


def _create_fake_retroarch(
    root: Path,
    folder_name: str = "RetroArch-Win64",
    cores: tuple[str, ...] = (
        "stella_libretro.dll",
        "fceumm_libretro.dll",
        "bsnes_libretro.dll",
        "blastem_libretro.dll",
    ),
    cfg_content: Optional[str] = None,
) -> Path:
    ra_dir = root / "external" / folder_name
    (ra_dir / "cores").mkdir(parents=True, exist_ok=True)
    exe = ra_dir / "retroarch.exe"
    exe.write_bytes(b"MZ_FAKE_RETROARCH")
    for core_name in cores:
        (ra_dir / "cores" / core_name).write_bytes(b"FAKE_DLL")

    cfg = ra_dir / "retroarch.cfg"
    if cfg_content is not None:
        cfg.write_text(cfg_content, encoding="utf-8")
    else:
        cfg.write_text(
            '# Comentario de usuario preservado\n'
            'video_driver = "glcore"\n'
            'audio_driver = "wasapi"\n'
            'savestate_auto_save = "false"\n'
            'input_enable_hotkey = "nul"\n'
            'input_exit_emulator = "escape"\n'
            'input_pause_toggle = "p"\n'
            'input_reset = "z"\n'
            'input_rewind = "x"\n'
            'input_player1_up = "w"\n'
            'input_player1_down = "s"\n'
            'input_player1_left = "a"\n'
            'input_player1_right = "d"\n'
            'input_player1_a = "x"\n'
            'input_player1_b = "z"\n'
            'input_player1_x = "s"\n'
            'input_player1_y = "a"\n'
            'input_player1_start = "enter"\n'
            'input_player1_select = "rshift"\n',
            encoding="utf-8",
        )
    return ra_dir


class _FakeProcess:
    """Doble determinista de `subprocess.Popen` para probar foco y cierre seguro."""

    def __init__(self, pid: int = 4242) -> None:
        self._pid = pid
        self._returncode: Optional[int] = None
        self.terminated = False
        self.killed = False

    @property
    def pid(self) -> int:
        return self._pid

    def poll(self) -> Optional[int]:
        return self._returncode

    def terminate(self) -> None:
        self.terminated = True
        self._returncode = 0

    def kill(self) -> None:
        self.killed = True
        self._returncode = -9

    def wait(self, timeout: Optional[float] = None) -> int:
        if self._returncode is None:
            self._returncode = 0
        return self._returncode

    def finish(self, code: int = 0) -> None:
        self._returncode = code


def _make_3d_face(z_sign: float = -1.0) -> np.ndarray:
    """Construye 478 landmarks en coordenadas normalizadas [0..1] con profundidad 3D realista.

    `z_sign = -1.0` reproduce la convención real de MediaPipe (-Z hacia la cámara).
    `z_sign = +1.0` reproduce la convención +Z hacia la cámara.
    """
    aspect = 640.0 / 480.0
    pts = np.zeros((478, 3), dtype=np.float64)

    # Tercio superior rígido: ojos, entrecejo/puente nasal, frente, punta nasal
    pts[33] = [-0.10, 0.00, 0.00]
    pts[133] = [-0.04, 0.00, 0.00]
    pts[362] = [0.04, 0.00, 0.00]
    pts[263] = [0.10, 0.00, 0.00]

    pts[159] = [-0.07, -0.015, 0.00]
    pts[145] = [-0.07, 0.015, 0.00]
    pts[158] = [-0.06, -0.015, 0.00]
    pts[153] = [-0.06, 0.015, 0.00]

    pts[386] = [0.07, -0.015, 0.00]
    pts[374] = [0.07, 0.015, 0.00]
    pts[385] = [0.06, -0.015, 0.00]
    pts[380] = [0.06, 0.015, 0.00]

    pts[107] = [-0.03, -0.045, 0.01 * z_sign]
    pts[105] = [-0.07, -0.050, 0.01 * z_sign]
    pts[70] = [-0.10, -0.042, 0.00]
    pts[336] = [0.03, -0.045, 0.01 * z_sign]
    pts[334] = [0.07, -0.050, 0.01 * z_sign]
    pts[300] = [0.10, -0.042, 0.00]

    pts[168] = [0.00, -0.01, 0.02 * z_sign]   # entrecejo / puente nasal
    pts[1] = [0.00, 0.06, 0.065 * z_sign]     # punta nasal rígida
    pts[10] = [0.00, -0.14, -0.01 * z_sign]   # frente
    pts[152] = [0.00, 0.18, 0.00]             # mentón
    pts[234] = [-0.15, 0.02, -0.04 * z_sign]
    pts[454] = [0.15, 0.02, -0.04 * z_sign]
    pts[205] = [-0.07, 0.06, 0.01 * z_sign]
    pts[425] = [0.07, 0.06, 0.01 * z_sign]

    # Boca y labios
    pts[61] = [-0.05, 0.11, 0.01 * z_sign]
    pts[291] = [0.05, 0.11, 0.01 * z_sign]
    pts[13] = [0.00, 0.105, 0.02 * z_sign]
    pts[14] = [0.00, 0.115, 0.02 * z_sign]
    pts[0] = [0.00, 0.095, 0.02 * z_sign]
    pts[17] = [0.00, 0.125, 0.02 * z_sign]

    out = np.empty_like(pts)
    out[:, 0] = 0.5 + pts[:, 0] / aspect
    out[:, 1] = 0.5 + pts[:, 1]
    out[:, 2] = pts[:, 2] / aspect
    return out


def _rotate_head_pitch_down(landmarks: np.ndarray, angle_deg: float, z_sign: float = -1.0) -> np.ndarray:
    """Rota rígidamente la cabeza hacia abajo (`angle_deg > 0`) alrededor del eje X ocular."""
    aspect = 640.0 / 480.0
    pts = np.empty_like(landmarks)
    pts[:, 0] = (landmarks[:, 0] - 0.5) * aspect
    pts[:, 1] = landmarks[:, 1] - 0.5
    pts[:, 2] = landmarks[:, 2] * aspect

    theta = math.radians(angle_deg)
    c, s = math.cos(theta), math.sin(theta)
    # Con +Y abajo: al mirar hacia abajo la frente (y<0) avanza hacia la cámara (z_sign)
    # y la nariz protruding (z*z_sign > 0) desciende (+Y).
    z_cam = pts[:, 2] * z_sign  # positivo hacia la cámara
    y_new = pts[:, 1] * c + z_cam * s
    z_cam_new = -pts[:, 1] * s + z_cam * c

    out = np.empty_like(landmarks)
    out[:, 0] = 0.5 + pts[:, 0] / aspect
    out[:, 1] = 0.5 + y_new
    out[:, 2] = (z_cam_new * z_sign) / aspect
    return out


def _apply_open_mouth(landmarks: np.ndarray) -> np.ndarray:
    """Abre la boca desplazando labio inferior y mentón sin mover el tercio superior."""
    lm = landmarks.copy()
    lm[14, 1] += 0.052   # labio inferior interno baja
    lm[17, 1] += 0.055   # labio inferior externo baja
    lm[152, 1] += 0.048  # mentón baja fuerte
    return lm


# ---------------------------------------------------------------------------
# 1. Autodetección de RetroArch y los 4 núcleos (Item 1)
# ---------------------------------------------------------------------------


def test_autodetect_retroarch_win64_fallback_manual_and_cores(tmp_path: Path):
    # 1) Sin instalación -> found=False y 0/4 núcleos
    empty_status = inspect_retroarch(base_dir=tmp_path)
    assert empty_status.found is False
    assert empty_status.installed_core_count == 0
    assert empty_status.all_cores_installed is False

    # 2) Autodetección en external/retroarch/retroarch.exe con solo 2 núcleos
    _create_fake_retroarch(
        tmp_path,
        folder_name="retroarch",
        cores=("stella_libretro.dll", "fceumm_libretro.dll"),
    )
    st_alt = inspect_retroarch(base_dir=tmp_path)
    assert st_alt.found is True
    assert st_alt.exe_path is not None and st_alt.exe_path.parent.name == "retroarch"
    assert st_alt.config_exists is True
    assert st_alt.cores["atari2600"].installed is True
    assert st_alt.cores["nes"].installed is True
    assert st_alt.cores["snes"].installed is False
    assert st_alt.cores["genesis"].installed is False
    assert st_alt.installed_core_count == 2

    # 3) Autodetección prioritaria en external/RetroArch-Win64/retroarch.exe con los 4 núcleos
    _create_fake_retroarch(tmp_path, folder_name="RetroArch-Win64")
    st_win64 = inspect_retroarch(base_dir=tmp_path)
    assert st_win64.found is True
    assert st_win64.exe_path is not None and st_win64.exe_path.parent.name == "RetroArch-Win64"
    assert st_win64.all_cores_installed is True
    assert st_win64.installed_core_count == 4
    assert st_win64.get_core_path("atari2600").name == "stella_libretro.dll"  # type: ignore[union-attr]
    assert st_win64.get_core_path("nes").name == "fceumm_libretro.dll"  # type: ignore[union-attr]
    assert st_win64.get_core_path("snes").name == "bsnes_libretro.dll"  # type: ignore[union-attr]
    assert st_win64.get_core_path("genesis").name == "blastem_libretro.dll"  # type: ignore[union-attr]

    # 4) Selector manual de ruta (carpeta o archivo ejecutable)
    custom_dir = tmp_path / "mi_emulador_personal"
    (custom_dir / "cores").mkdir(parents=True)
    custom_exe = custom_dir / "retroarch.exe"
    custom_exe.write_bytes(b"CUSTOM")
    assert detect_retroarch_executable(manual_path=custom_dir) == custom_exe.resolve()
    assert detect_retroarch_executable(manual_path=custom_exe) == custom_exe.resolve()


def test_recursive_rom_scanner_and_extension_classification(tmp_path: Path):
    ra_dir = _create_fake_retroarch(tmp_path)
    downloads = ra_dir / "downloads"
    (downloads / "ROM-Version").mkdir(parents=True)
    (downloads / "SuperDisc-Version").mkdir(parents=True)
    roms_dir = tmp_path / "roms" / "nes_pack"
    roms_dir.mkdir(parents=True)

    (downloads / "sheepitup_ntsc.a26").write_bytes(b"A26")
    (downloads / "Alter Ego.nes").write_bytes(b"NES")
    (roms_dir / "Homebrew.nes").write_bytes(b"NES2")
    (downloads / "ROM-Version" / "Super Boss Gaiden.sfc").write_bytes(b"SNES")
    (downloads / "Cave Story.md").write_bytes(b"MD")
    (downloads / "FoxLand_Demo.bin").write_bytes(b"GEN_BIN")
    # Imagen CD (.bin + .cue) NO debe clasificarse como cartucho Genesis
    (downloads / "SuperDisc-Version" / "SuperDisc.bin").write_bytes(b"CD_BIN")
    (downloads / "SuperDisc-Version" / "SuperDisc.cue").write_text("FILE", encoding="utf-8")
    (downloads / "README.txt").write_text("readme", encoding="utf-8")

    assert classify_rom_extension(downloads / "SuperDisc-Version" / "SuperDisc.bin") is None
    assert classify_rom_extension(downloads / "FoxLand_Demo.bin") == "genesis"

    scanned = scan_roms(base_dir=tmp_path, retroarch_install_dir=ra_dir)
    assert [r.title for r in scanned["atari2600"]] == ["sheepitup_ntsc"]
    assert [r.title for r in scanned["nes"]] == ["Alter Ego", "Homebrew"]
    assert [r.title for r in scanned["snes"]] == ["Super Boss Gaiden"]
    assert [r.title for r in scanned["genesis"]] == ["Cave Story", "FoxLand_Demo"]
    # Todas las ROMs locales descubiertas se marcan «No verificado» (R3.11 / R3.12)
    for entries in scanned.values():
        for entry in entries:
            assert entry.verification_status == "No verificado"


# ---------------------------------------------------------------------------
# 2. Edición segura de retroarch.cfg con respaldo .bak sin dañar otras claves
# ---------------------------------------------------------------------------


def test_safe_retroarch_cfg_sync_backup_preserves_other_keys_and_resolves_hotkeys(tmp_path: Path):
    ra_dir = _create_fake_retroarch(tmp_path)
    cfg_path = ra_dir / "retroarch.cfg"
    original_text = cfg_path.read_text(encoding="utf-8")

    # Sincronizar para SNES (8 entradas: ↑↓←→ + A=z, B=x, Y=a, Start=enter)
    report = sync_retroarch_config(cfg_path, console_id="snes")
    assert report.backup_created is True
    assert report.backup_path == Path(f"{cfg_path}.bak")
    assert report.backup_path.exists()
    # El respaldo .bak conserva EXACTAMENTE el archivo original previo a la edición
    assert report.backup_path.read_text(encoding="utf-8") == original_text

    updated = read_retroarch_config(cfg_path)
    # Claves no relacionadas y comentarios permanecen intactos
    assert updated["video_driver"] == "glcore"
    assert updated["audio_driver"] == "wasapi"
    assert updated["savestate_auto_save"] == "false"
    assert "# Comentario de usuario preservado" in cfg_path.read_text(encoding="utf-8")

    # Mapeo Jugador 1 coincide exactamente con SendInputSink
    expected_snes = build_player1_key_bindings("snes")
    assert updated["input_player1_up"] == "up"
    assert updated["input_player1_down"] == "down"
    assert updated["input_player1_left"] == "left"
    assert updated["input_player1_right"] == "right"
    assert updated["input_player1_a"] == expected_snes["input_player1_a"] == "z"
    assert updated["input_player1_b"] == expected_snes["input_player1_b"] == "x"
    assert updated["input_player1_y"] == expected_snes["input_player1_y"] == "a"
    assert updated["input_player1_start"] == "enter"

    # Hotkeys: `input_enable_hotkey` asignado a tecla segura (`rctrl`) y
    # hotkeys en conflicto con Jugador 1 (`input_reset="z"`, `input_rewind="x"`) desactivados ("nul")
    assert updated["input_enable_hotkey"] == "rctrl"
    assert updated["input_reset"] == "nul"
    assert updated["input_rewind"] == "nul"
    assert "input_reset" in report.disabled_conflicting_hotkeys
    assert "input_rewind" in report.disabled_conflicting_hotkeys
    # Hotkey sin conflicto (`input_pause_toggle="p"`) no se destruye innecesariamente
    assert updated["input_pause_toggle"] == "p"

    # Segunda sincronización (Atari 2600, 6 entradas) conserva el .bak original intacto
    report2 = sync_retroarch_config(cfg_path, console_id="atari2600")
    assert report2.backup_created is False
    assert report2.backup_path.read_text(encoding="utf-8") == original_text  # type: ignore[union-attr]
    updated_atari = read_retroarch_config(cfg_path)
    assert updated_atari["input_player1_b"] == "z"
    assert updated_atari["input_player1_start"] == "enter"
    assert updated_atari["video_driver"] == "glcore"


# ---------------------------------------------------------------------------
# 3. Lanzador externo y vigilancia de foco Win32 -> release_all() inmediato
# ---------------------------------------------------------------------------


def test_retroarch_launcher_command_focus_loss_release_all_and_exit_cleanup(tmp_path: Path):
    ra_dir = _create_fake_retroarch(tmp_path)
    exe = ra_dir / "retroarch.exe"
    core = ra_dir / "cores" / "fceumm_libretro.dll"
    rom = tmp_path / "Alter Ego.nes"
    rom.write_bytes(b"NES_ROM")

    sink = DryRunInputSink()
    focus_events: list[bool] = []
    exit_codes: list[Optional[int]] = []
    extra_releases: list[str] = []
    spawned_cmds: list[list[str]] = []

    fake_proc = _FakeProcess(pid=7777)
    current_fg_pid: list[Optional[int]] = [7777]  # RetroArch comienza en foco

    def _factory(cmd: list[str], _cwd: Path) -> _FakeProcess:
        spawned_cmds.append(cmd)
        return fake_proc

    launcher = RetroArchLauncher(
        sink=sink,
        on_release_all=lambda: extra_releases.append("released"),
        on_focus_changed=lambda focused: focus_events.append(focused),
        on_exit=lambda rc: exit_codes.append(rc),
        foreground_pid_provider=lambda: current_fg_pid[0],
        process_factory=_factory,
    )

    # 1) Lanzar `retroarch.exe -L <core_path> <rom_path>`
    st_init = launcher.launch(exe, core, rom, console_id="nes", sync_config=True)
    assert spawned_cmds == [build_retroarch_command(exe, core, rom)]
    assert spawned_cmds[0][1] == "-L"
    assert st_init.state == LaunchState.RUNNING_FOCUSED
    assert st_init.has_focus is True
    assert st_init.gestures_paused is False
    assert focus_events == [True]

    # Simular teclas mantenidas mientras RetroArch tiene foco
    sink.press("Derecha")
    sink.press("A")
    assert sink.pressed_buttons() == {"Derecha", "A"}

    # 2) Usuario hace Alt+Tab -> otra ventana (PID 9999) toma el foco
    current_fg_pid[0] = 9999
    st_lost = launcher.poll()
    assert st_lost.state == LaunchState.RUNNING_UNFOCUSED
    assert st_lost.has_focus is False
    assert st_lost.gestures_paused is True
    # Liberación INMEDIATA de todas las teclas (cero teclas atascadas)
    assert sink.pressed_buttons() == set()
    assert ("release_all", "*") in sink.history
    assert len(extra_releases) >= 1
    assert focus_events == [True, False]

    # 3) Usuario regresa a RetroArch -> foco recuperado y gestos reanudados
    current_fg_pid[0] = 7777
    st_back = launcher.poll()
    assert st_back.state == LaunchState.RUNNING_FOCUSED
    assert st_back.has_focus is True
    assert st_back.gestures_paused is False
    assert focus_events == [True, False, True]

    # 4) Tecla presionada cuando RetroArch se cierra inesperadamente -> libera todo y notifica cierre
    sink.press("Abajo")
    assert sink.pressed_buttons() == {"Abajo"}
    fake_proc.finish(code=0)
    st_exit = launcher.poll()
    assert st_exit.state == LaunchState.EXITED
    assert st_exit.running is False
    assert sink.pressed_buttons() == set()
    assert exit_codes == [0]
    # Sondeos posteriores no duplican notificación de cierre
    launcher.poll()
    assert exit_codes == [0]


# ---------------------------------------------------------------------------
# 4. Compensación de mandíbula: `head_pitch` abajo vs `mouth_open` (Item 4)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("z_sign", [-1.0, 1.0])
def test_head_pitch_down_unaffected_by_open_mouth_and_simultaneous_detection(z_sign: float):
    extractor = GeometricFeatureExtractor()
    neutral_lm = _make_3d_face(z_sign=z_sign)
    neutral_raw = extractor.extract_raw(neutral_lm, 640, 480)
    assert neutral_raw is not None

    # 1) Mirar hacia abajo (22°) con boca cerrada
    down_lm = _rotate_head_pitch_down(neutral_lm, angle_deg=22.0, z_sign=z_sign)
    down_raw = extractor.extract_raw(down_lm, 640, 480)
    assert down_raw is not None
    down_delta = extractor.normalize_against_neutral(down_raw, neutral_raw)

    # 2) Abrir la boca en pose neutral (solo `A`)
    open_lm = _apply_open_mouth(neutral_lm)
    open_raw = extractor.extract_raw(open_lm, 640, 480)
    assert open_raw is not None
    open_delta = extractor.normalize_against_neutral(open_raw, neutral_raw)

    # 3) Mirar hacia abajo (22°) Y abrir la boca simultáneamente (`Abajo` + `A`),
    # incluso con una matriz de transformación contaminada por la apertura mandibular
    down_open_lm = _apply_open_mouth(down_lm)
    contaminated_mat = np.eye(4, dtype=np.float64)
    # Perturbación de pitch en matriz 4x4 simulando arrastre mandibular de MediaPipe PnP
    ang = math.radians(-18.0)
    contaminated_mat[1, 1] = math.cos(ang)
    contaminated_mat[1, 2] = -math.sin(ang)
    contaminated_mat[2, 1] = math.sin(ang)
    contaminated_mat[2, 2] = math.cos(ang)
    down_open_raw = extractor.extract_raw(
        down_open_lm, 640, 480, transformation_matrix=contaminated_mat
    )
    assert down_open_raw is not None
    down_open_delta = extractor.normalize_against_neutral(down_open_raw, neutral_raw)

    idx_pitch = FEATURE_NAMES.index("head_pitch")
    idx_open = FEATURE_NAMES.index("mouth_open")
    idx_mar = FEATURE_NAMES.index("mouth_aspect_ratio")

    # Abrir la boca NO desplaza `head_pitch` en absoluto (compensación del tercio superior)
    assert abs(open_delta[idx_pitch]) < 1e-6
    assert down_delta[idx_pitch] > 1.0
    assert down_open_delta[idx_pitch] == pytest.approx(down_delta[idx_pitch], abs=1e-6)
    assert down_open_delta[idx_open] > 1.5
    assert down_open_delta[idx_mar] > 1.5

    # Clasificador KNN independiente por botón detecta AMBOS (`Abajo` y `A`) simultáneamente
    clf = IndependentButtonKNN().fit(
        {
            "Abajo": build_button_entry([down_delta.tolist()] * 8, "Mirar abajo"),
            "A": build_button_entry([open_delta.tolist()] * 8, "Abrir la boca"),
        }
    )
    res_both = clf.evaluate(down_open_delta)
    assert res_both.in_deadzone is False
    assert res_both.scores["Abajo"] > 0.90
    assert res_both.scores["A"] > 0.85


# ---------------------------------------------------------------------------
# 5. Empaquetado reproducible PyInstaller (`build_exe.py`)
# ---------------------------------------------------------------------------


def test_build_exe_validation_and_reproducible_pyinstaller_command(tmp_path: Path):
    project_root = Path(__file__).resolve().parent.parent
    assert build_exe.validate_build_inputs(project_root) == []

    opts = build_exe.BuildOptions(
        project_root=project_root,
        output_dir=tmp_path / "dist",
        work_dir=tmp_path / "build",
        onefile=False,
        console=False,
        clean=True,
    )
    cmd = build_exe.build_pyinstaller_command(opts)
    joined = " ".join(cmd)
    assert "--onedir" in cmd
    assert "--windowed" in cmd
    assert "--clean" in cmd
    assert "face_landmarker.task" in joined
    assert "--collect-all" in cmd and "mediapipe" in cmd
    assert "--collect-submodules" in cmd and "ui" in cmd and "emulator" in cmd
    assert build_exe.run_build(opts, dry_run=True) == 0


# ---------------------------------------------------------------------------
# 6. Smoke tests UI PySide6 (RetroArchView, GamesView, MainWindow) y C1
# ---------------------------------------------------------------------------


def _get_qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    return app


def test_retroarch_view_games_view_and_main_window_phase3_wiring(tmp_path: Path):
    _get_qapp()
    from ui.main_window import MainWindow
    from ui.vision_service import VisionService

    ra_dir = _create_fake_retroarch(tmp_path)
    (ra_dir / "downloads" / "ROM-Version").mkdir(parents=True)
    (ra_dir / "downloads" / "Alter Ego.nes").write_bytes(b"NES")
    (ra_dir / "downloads" / "ROM-Version" / "Super Boss.sfc").write_bytes(b"SNES")
    (ra_dir / "downloads" / "sheepitup.a26").write_bytes(b"A26")
    (ra_dir / "downloads" / "Cave Story.md").write_bytes(b"MD")

    cal_dir = tmp_path / "calibrations"
    neutral = NeutralReference([0.0] * FEATURE_DIM, [0.01] * FEATURE_DIM, sample_count=40)
    vec = [0.0] * FEATURE_DIM
    vec[3] = 2.0
    nes_prof = CalibrationProfile(
        name="perfil_nes_8",
        console="nes",
        neutral=neutral,
        is_general=True,
        buttons={
            b.name: build_button_entry([vec] * 8, f"Gesto {b.name}")
            for b in CONSOLAS["nes"].buttons
        },
    )
    save_calibration(nes_prof, directory=cal_dir)

    mgr = RetroArchManager(base_dir=tmp_path)
    vision = VisionService(use_real_sendinput=False)
    win = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=vision,
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        retroarch_manager=mgr,
    )

    # Las 4 consolas reflejan núcleos y ROMs detectadas
    assert win.retroarch_view.current_status.all_cores_installed is True
    assert len(win.retroarch_view.roms_by_console["nes"]) == 1
    assert len(win.retroarch_view.roms_by_console["snes"]) == 1
    assert len(win.retroarch_view.roms_by_console["atari2600"]) == 1
    assert len(win.retroarch_view.roms_by_console["genesis"]) == 1

    # B3.5/B4.3: abrir SNES sin Configuración General redirige primero a crearla
    win.games_view.open_console_requested.emit("snes")
    assert win.retroarch_view.selected_console == "snes"
    assert win.stack.currentWidget() is win.calibration_view
    assert win.calibration_view.is_general_mode is True

    # Abrir NES (que SÍ tiene Configuración General) navega directo a RetroArchView
    win.games_view.open_console_requested.emit("nes")
    assert win.retroarch_view.selected_console == "nes"
    assert win.stack.currentWidget() is win.retroarch_view
    assert win.retroarch_view.combo_profile.currentData() is not None
    assert win.retroarch_view.btn_play.isEnabled() is True
    assert "Jugar" in win.retroarch_view.btn_play.text()

    # CalibrationView soporta dinámicamente 8 botones al elegir SNES / NES / Genesis
    win.calibration_view.start_full_mode(console_id="snes")
    assert len(win.calibration_view._label_inputs) == 8
    win.calibration_view.start_full_mode(console_id="atari2600")
    assert len(win.calibration_view._label_inputs) == 6

    win.close()


def test_c1_decoupling_emulator_has_no_ui_or_recognition_imports():
    """Verifica Parte C1: `emulator/` no importa PySide6, `ui/` ni `recognition/`."""
    root = Path(__file__).resolve().parent.parent
    for py_file in (root / "emulator").glob("*.py"):
        src = py_file.read_text(encoding="utf-8")
        assert "PySide6" not in src, f"{py_file} acoplado a PySide6"
        assert "from ui" not in src and "import ui" not in src, f"{py_file} acoplado a ui/"
        assert "from recognition" not in src and "import recognition" not in src, (
            f"{py_file} acoplado a recognition/"
        )
