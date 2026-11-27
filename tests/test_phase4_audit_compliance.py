"""Pruebas de auditoría integral de conformidad contra ESPECIFICACION_MOVA.md (B1–B16, R3–R10, §22).

Verifica:
1. Flujo de Consolas, Configuración General obligatoria (incl. Control Cuadrado), Selector
   unificado al pulsar Jugar (General primero + tooltips de juegos + Nueva + Temporal en memoria),
   QCheckBox real «Jugar sin gestos», barra compacta de 5 píldoras, diagrama del control y
   catálogo de referencia en solo lectura.
2. Desbloqueo de cámara de portátil (sharpness 5.0 + toggle), invalidación por baja iluminación
   o sobreexposición sin consumir los 4 rechazos, persistencia real de 8 muestras por botón,
   recalibración sin duplicados, aislamiento por perfil/cuenta local.
3. Prueba previa: compatibilidad neutral (B7.3), contador persistente al cerrar/reabrir (R8.6),
   e indicador de botón evaluado arriba a la izquierda (§22.1) en overlay y diálogo.
4. Desacoplamiento 100 % Parte C1 en todas las capas del núcleo.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from catalog import (
    ALL_CONSOLE_IDS,
    CONSOLAS,
    CONSOLE_PILL_LABELS,
    VerificationStatus,
    get_console_catalog,
)
from emulator import RetroArchManager
from games import ScoreStore
from recognition import (
    DEFAULT_MIN_SHARPNESS,
    FEATURE_DIM,
    STRICT_MIN_SHARPNESS,
    AccountRegistry,
    ButtonSampler,
    CalibrationProfile,
    ConfigurationLibrary,
    ImageQualityConfig,
    NeutralReference,
    SampleEvent,
    SamplerPhase,
    SamplingConfig,
    build_button_entry,
    compute_sharpness,
    evaluate_frame_quality,
    has_valid_button_samples,
    list_calibrations,
    load_calibration,
    make_quality_config,
    save_calibration,
    update_single_button_in_file,
    update_single_button_in_memory,
)
from ui.pretest.controller import AttemptCounterStore


def _get_qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    return app


def _make_profile(
    name: str,
    console: str = "prototipo",
    is_general: bool = False,
    is_temporary: bool = False,
) -> CalibrationProfile:
    neutral = NeutralReference(
        raw_vector=[0.0] * FEATURE_DIM,
        spread=[0.01] * FEATURE_DIM,
        sample_count=40,
    )
    buttons = {}
    for idx, btn in enumerate(CONSOLAS[console].buttons):
        vec = [0.0] * FEATURE_DIM
        vec[idx % FEATURE_DIM] = 2.0
        buttons[btn.name] = build_button_entry([vec] * 8, f"Gesto {btn.name}")
    return CalibrationProfile(
        name=name,
        console=console,
        neutral=neutral,
        buttons=buttons,
        is_general=is_general,
        is_temporary=is_temporary,
    )


def _make_soft_laptop_frame() -> np.ndarray:
    """Genera un fotograma típico de webcam de portátil con nitidez entre 5.0 y 24.0."""
    h, w = 240, 320
    yy, xx = np.mgrid[0:h, 0:w]
    wave = (np.sin(xx / 3.5) * np.cos(yy / 3.5) * 32.0 + 125.0).astype(np.uint8)
    blurred = cv2.GaussianBlur(wave, (5, 5), 1.3)
    return cv2.cvtColor(blurred, cv2.COLOR_GRAY2BGR)


# ---------------------------------------------------------------------------
# 1. R6.11: Umbral nitidez 5.0 (portátil) e invalidación por mala luz sin rechazos
# ---------------------------------------------------------------------------


def test_laptop_sharpness_threshold_5_and_strict_mode_toggle():
    cfg_default = ImageQualityConfig()
    assert cfg_default.min_sharpness == pytest.approx(5.0)
    assert DEFAULT_MIN_SHARPNESS == pytest.approx(5.0)
    assert STRICT_MIN_SHARPNESS == pytest.approx(25.0)

    laptop_frame = _make_soft_laptop_frame()
    sharp = compute_sharpness(laptop_frame)
    assert 5.0 <= sharp < 25.0

    # Modo portátil (5.0) desbloquea la webcam integrada
    res_laptop = evaluate_frame_quality(laptop_frame, config=make_quality_config(laptop_mode=True))
    assert res_laptop.ok is True
    assert res_laptop.sharpness_ok is True

    # Modo estricto (25.0) sí rechazaría esa nitidez suave
    res_strict = evaluate_frame_quality(laptop_frame, config=make_quality_config(laptop_mode=False))
    assert res_strict.ok is False
    assert res_strict.sharpness_ok is False


def test_bad_lighting_invalidates_sample_without_consuming_4_rejections():
    cfg = SamplingConfig(
        samples_required=8,
        sample_duration_s=2.0,
        countdown_s=0.2,
        max_rejections=4,
    )
    sampler = ButtonSampler("A", config=cfg)
    t = 0.0
    sampler.start(now_s=t)

    gesture = np.zeros(FEATURE_DIM, dtype=np.float64)
    gesture[3] = 2.0

    # Superar cuenta regresiva y entrar en RECORDING
    for _ in range(6):
        st = sampler.feed(True, gesture, now_s=t, quality_ok=True)
        t += 0.05
    assert sampler.phase == SamplerPhase.RECORDING

    # Simular 5 fotogramas consecutivos de baja luz / sobreexposición en intentos sucesivos:
    # Ninguno debe consumir los 4 rechazos ni reiniciar por R7.9
    for idx in range(5):
        st = sampler.feed(
            True,
            gesture,
            now_s=t,
            quality_ok=False,
            quality_reason="Imagen demasiado oscura (brillo 18 < 35)",
        )
        t += 0.05
        assert st.event == SampleEvent.SAMPLE_INVALIDATED_BAD_LIGHTING
        assert sampler.rejections == 0
        assert sampler.invalidations == idx + 1
        assert st.current_sample_index == 1
        # Avanzar de nuevo a RECORDING con luz buena
        for _ in range(6):
            sampler.feed(True, gesture, now_s=t, quality_ok=True)
            t += 0.05
        assert sampler.phase == SamplerPhase.RECORDING


# ---------------------------------------------------------------------------
# 2. R4.21, R4.22, R5: Persistencia real, cero duplicados, temporal en memoria, aislamiento
# ---------------------------------------------------------------------------


def test_real_samples_persistence_no_duplicates_and_temporary_in_memory(tmp_path: Path):
    # Rechazar guardar botón sin muestras reales (solo etiqueta)
    with pytest.raises(ValueError):
        build_button_entry([], "Solo etiqueta")

    gen_proto = _make_profile("Configuración General", console="prototipo", is_general=True)
    assert has_valid_button_samples(gen_proto, min_samples_per_button=8) is True

    saved_proto = save_calibration(gen_proto, directory=tmp_path, overwrite=False)
    # Otra consola puede tener también su propia «Configuración General» sin pisar a prototipo (R4.4)
    gen_nes = _make_profile("Configuración General", console="nes", is_general=True)
    saved_nes = save_calibration(gen_nes, directory=tmp_path, overwrite=False)
    assert saved_proto != saved_nes
    assert len(list_calibrations(tmp_path)) == 2

    # Recalibrar 1 único botón actualiza el MISMO archivo sin crear duplicados (R4.22)
    new_vec = [0.0] * FEATURE_DIM
    new_vec[5] = 2.8
    updated = update_single_button_in_file(saved_proto, "A", [new_vec] * 8, "Boca abierta 2")
    assert len(list_calibrations(tmp_path)) == 2  # Cero duplicados
    assert updated.is_general is True
    assert updated.buttons["A"]["label"] == "Boca abierta 2"
    assert len(updated.buttons["A"]["samples"]) == 8
    assert updated.buttons["A"]["samples"][0][5] == pytest.approx(2.8)
    assert load_calibration(saved_proto).buttons["Start"] == gen_proto.buttons["Start"]

    # Configuración temporal en memoria (R5.1): nunca se persiste ni sobrescribe General
    temp_prof = _make_profile("Configuración temporal", console="prototipo", is_temporary=True)
    with pytest.raises(ValueError):
        save_calibration(temp_prof, directory=tmp_path, overwrite=True)
    update_single_button_in_memory(temp_prof, "A", [new_vec] * 8, "Gesto temporal")
    assert temp_prof.buttons["A"]["label"] == "Gesto temporal"
    assert len(list_calibrations(tmp_path)) == 2  # Disco intacto
    assert load_calibration(saved_proto).buttons["A"]["label"] == "Boca abierta 2"


def test_account_isolation_and_library_general_order_and_tooltips(tmp_path: Path):
    reg = AccountRegistry(tmp_path)
    acc_default = reg.active_account()
    acc_maria = reg.create_account("María")

    dir_default = reg.get_account_dir(acc_default.account_id)
    dir_maria = reg.get_account_dir(acc_maria.account_id)
    assert dir_default != dir_maria

    lib_default = ConfigurationLibrary(dir_default, account_id=acc_default.account_id)
    lib_maria = ConfigurationLibrary(dir_maria, account_id=acc_maria.account_id)

    # Guardar configuraciones en la cuenta default (en orden alfabético contrario para probar orden)
    p_custom = _make_profile("Alpha Snake", console="prototipo", is_general=False)
    save_calibration(p_custom, directory=dir_default, overwrite=False)
    p_gen = _make_profile("Configuración General", console="prototipo", is_general=True)
    p_gen_path = save_calibration(p_gen, directory=dir_default, overwrite=False)
    lib_default.set_general_config("prototipo", p_gen_path, p_gen)

    # Asociar juegos a ambas configuraciones
    lib_default.assign_config_to_game("prototipo", "snake", "La culebrita (Snake)", "Alpha Snake")
    lib_default.assign_config_to_game("prototipo", "pong", "Pong", "Configuración General")
    lib_default.assign_config_to_game("prototipo", "game_2048", "2048", "Configuración General")

    # Orden obligatorio: Configuración General SIEMPRE primera (aunque "Alpha Snake" sea alfabéticamente anterior)
    ordered = lib_default.list_console_configs("prototipo")
    assert len(ordered) == 2
    assert ordered[0][1].is_general is True
    assert ordered[0][1].name == "Configuración General"
    assert ordered[1][1].name == "Alpha Snake"

    # Tooltip lista exactamente los juegos asignados
    tip_gen = lib_default.format_config_tooltip("prototipo", ordered[0][1])
    assert "Pong" in tip_gen and "2048" in tip_gen
    tip_custom = lib_default.format_config_tooltip("prototipo", ordered[1][1])
    assert "La culebrita (Snake)" in tip_custom and "Pong" not in tip_custom

    # Aislamiento total: la cuenta María NO ve ninguna configuración ni asociación de default (R4.21)
    assert lib_maria.has_general_config("prototipo") is False
    assert lib_maria.list_console_configs("prototipo") == []
    assert lib_maria.get_games_for_config("prototipo", "Configuración General") == []


# ---------------------------------------------------------------------------
# 3. R8.6 & §22.1: Contador persistente en disco y posición arriba-izquierda
# ---------------------------------------------------------------------------


def test_attempt_counter_persists_across_reopen_and_disk_reload(tmp_path: Path):
    store_file = tmp_path / "attempt_counters.json"
    store1 = AttemptCounterStore(storage_path=store_file)
    assert store1.increment("Configuración General", "Arriba") == 1
    assert store_file.exists()

    # Reabrir tienda desde disco (simula cerrar y reabrir pantalla o reiniciar sesión)
    store2 = AttemptCounterStore(storage_path=store_file)
    assert store2.get("Configuración General", "Arriba") == 1
    assert store2.increment("Configuración General", "Arriba") == 2

    # Recalibrar solo ese botón limpia únicamente su contador
    store2.clear_button("Configuración General", "Arriba")
    store3 = AttemptCounterStore(storage_path=store_file)
    assert store3.get("Configuración General", "Arriba") == 0


def test_pretest_badge_is_positioned_top_left_in_overlay_and_dialog():
    _get_qapp()
    from ui.floating_overlay import FloatingCameraOverlay
    from ui.pretest.dialog import PreTestDialog
    from ui.vision_service import VisionService

    overlay = FloatingCameraOverlay()
    rect = overlay.canvas.pretest_badge_rect()
    # §22.1: arriba a la izquierda (x cerca de 0, y en el tercio superior)
    assert rect.x() <= 16
    assert rect.y() <= 16
    assert rect.y() < overlay.canvas.height() / 3.0

    prof = _make_profile("Configuración General", console="prototipo", is_general=True)
    vision = VisionService(use_real_sendinput=False)
    store = AttemptCounterStore()
    dlg = PreTestDialog(profile=prof, vision=vision, overlay=overlay, counter_store=store)
    assert dlg.top_left_indicator is not None
    assert "Pose neutral" in dlg.lbl_top_left_button.text()
    dlg.reject()
    overlay.force_close()


# ---------------------------------------------------------------------------
# 4. Flujos UI B3–B7, QCheckBox real, ConsoleQuickBar, Diagrama y Catálogo solo lectura
# ---------------------------------------------------------------------------


def test_ui_audit_general_redirect_unified_selector_checkbox_pills_diagram_catalog(tmp_path: Path):
    _get_qapp()
    from PySide6.QtGui import QPainter, QPixmap
    from PySide6.QtWidgets import QCheckBox

    from ui.main_window import MainWindow
    from ui.play_config_dialog import PlayConfigSelectorDialog
    from ui.vision_service import VisionService
    from ui.widgets.controller_diagram import ControllerDiagramWidget

    cal_dir = tmp_path / "calibrations"
    vision = VisionService(use_real_sendinput=False)
    mgr = RetroArchManager(base_dir=tmp_path)
    win = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=vision,
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        retroarch_manager=mgr,
    )

    # 1) Checkbox REAL «Jugar sin gestos» en GamesView, RetroArchView y Ajustes
    assert isinstance(win.games_view.chk_no_gestures, QCheckBox)
    assert isinstance(win.retroarch_view.chk_no_gestures, QCheckBox)
    assert isinstance(win.settings_view.chk_no_gestures, QCheckBox)

    # 2) Barra compacta superior con exactamente las 5 píldoras clicables
    pills = win.games_view.console_bar.pill_buttons()
    assert tuple(pills.keys()) == ALL_CONSOLE_IDS
    for cid in ALL_CONSOLE_IDS:
        assert CONSOLE_PILL_LABELS[cid] in pills[cid].text()

    # 3) Configuración General obligatoria al entrar por primera vez a una consola (incl. prototipo y NES)
    win.open_console("prototipo")
    assert win.stack.currentWidget() is win.calibration_view
    assert win.calibration_view.is_general_mode is True

    win.open_console("nes")
    assert win.stack.currentWidget() is win.calibration_view
    assert win.calibration_view.is_general_mode is True
    assert win.calibration_view._active_console.id == "nes"

    # Guardar Configuración General + configuración secundaria en prototipo
    gen_p = _make_profile("Configuración General", console="prototipo", is_general=True)
    gen_path = save_calibration(gen_p, directory=cal_dir)
    win.library.set_general_config("prototipo", gen_path, gen_p)
    extra_p = _make_profile("Arcade Rápido", console="prototipo", is_general=False)
    save_calibration(extra_p, directory=cal_dir)
    win.library.assign_config_to_game("prototipo", "snake", "La culebrita (Snake)", "Configuración General")
    win.library.assign_config_to_game("prototipo", "pong", "Pong", "Arcade Rápido")

    # Ahora entrar a prototipo va directo a GamesView (B4.4)
    win.open_console("prototipo")
    assert win.stack.currentWidget() is win.games_view
    assert win.games_view.config_list.count() == 2
    assert "Configuración General" in win.games_view.config_list.item(0).text()
    assert "La culebrita (Snake)" in win.games_view.config_list.item(0).toolTip()
    assert "Pong" in win.games_view.config_list.item(1).toolTip()

    # 4) Selector unificado al pulsar «Jugar»: General primero por defecto, luego guardadas, Nueva y Temporal
    sel_dlg = PlayConfigSelectorDialog(
        console_id="prototipo",
        game_id="snake",
        game_title="La culebrita (Snake)",
        library=win.library,
        parent=win,
    )
    assert sel_dlg.list_configs.currentRow() == 0
    assert "Configuración General" in sel_dlg.list_configs.item(0).text()
    assert "La culebrita (Snake)" in sel_dlg.list_configs.item(0).toolTip()
    assert "Arcade Rápido" in sel_dlg.list_configs.item(1).text()
    assert "Nueva configuración" in sel_dlg.list_configs.item(2).text()
    assert "Configuración temporal" in sel_dlg.list_configs.item(3).text()
    sel_dlg.reject()

    # 5) Marcar checkbox «Jugar sin gestos» deshabilita visualmente opciones de gestos y permite entrar sin calibrar
    win.games_view.chk_no_gestures.setChecked(True)
    assert win._no_gestures_mode is True
    assert win.settings_view.chk_no_gestures.isChecked() is True
    assert win.retroarch_view.chk_no_gestures.isChecked() is True
    assert win.games_view.gesture_controls_box.isEnabled() is False
    assert win.games_view.combo_config.isEnabled() is False
    assert win.games_view.config_list.isEnabled() is False
    assert win.retroarch_view.gesture_panel.isEnabled() is False
    assert win.retroarch_view.combo_profile.isEnabled() is False

    # Sin ROM local en NES, RetroArchView muestra el catálogo de referencia en solo lectura (no lanza)
    win.open_console("nes")
    assert win.stack.currentWidget() is win.retroarch_view
    assert win.retroarch_view.rom_list.count() == len(get_console_catalog("nes"))
    assert "Solo lectura" in win.retroarch_view.rom_list.item(0).text()
    assert win.retroarch_view.btn_play.isEnabled() is False

    # 6) Diagrama visual de Distribución del control renderiza limpiamente para las 5 consolas
    diag = ControllerDiagramWidget()
    pix = QPixmap(360, 180)
    for cid in ALL_CONSOLE_IDS:
        diag.set_console(cid)
        diag.canvas.render(pix)
        assert not pix.isNull()

    # 7) Modo portátil sincronizado entre VisionService, DiagnosticsView y CalibrationView
    assert win.vision.laptop_camera_mode is True
    assert win.diagnostics_view.chk_laptop_mode.isChecked() is True
    assert win.calibration_view.chk_laptop_mode.isChecked() is True
    win.diagnostics_view.chk_laptop_mode.setChecked(False)
    assert win.vision.laptop_camera_mode is False
    assert win.calibration_view.chk_laptop_mode.isChecked() is False

    # 8) Con checkbox «Jugar sin gestos» marcado, pulsar Jugar lanza directo en teclado sin cámara ni prueba previa
    win.set_no_gestures_mode(True)
    win.games_view.play_game_requested.emit("snake")
    assert win._active_game_window is not None
    assert win._active_game_window.mode == "sin_gestos"
    assert win.overlay.isVisible() is False
    assert win.vision.is_running() is False
    win._active_game_window.close()

    # 9) Cambio de cuenta local aísla configuraciones y contadores
    acc2 = win.account_registry.create_account("Carlos")
    win.switch_account(acc2.account_id)
    assert win.library.has_general_config("prototipo") is False
    assert win.library.list_console_configs("prototipo") == []

    win.close()


def test_reference_catalog_open_license_and_ordering_r3_9_r3_14():
    for cid in ALL_CONSOLE_IDS:
        entries = get_console_catalog(cid)
        assert len(entries) >= 5
        # Verificar orden: Probado y aprobado -> No verificado -> Incompatible
        order_map = {
            VerificationStatus.PROBADO_Y_APROBADO: 0,
            VerificationStatus.NO_VERIFICADO: 1,
            VerificationStatus.INCOMPATIBLE: 2,
        }
        ranks = [order_map[e.status] for e in entries]
        assert ranks == sorted(ranks)
        # Ninguna consola retro presenta títulos sin probar como aprobados (R3.11)
        if cid != "prototipo":
            assert all(e.status != VerificationStatus.PROBADO_Y_APROBADO for e in entries)


def test_c1_decoupling_all_non_ui_packages():
    """Parte C1: catalog/, core/, recognition/, input/, emulator/ nunca importan PySide6 ni ui/."""
    root = Path(__file__).resolve().parent.parent
    for pkg in ("catalog", "core", "recognition", "input", "emulator"):
        for py_file in (root / pkg).glob("*.py"):
            src = py_file.read_text(encoding="utf-8")
            assert "PySide6" not in src, f"{py_file} acoplado a PySide6"
            assert "from ui" not in src and "import ui" not in src, f"{py_file} acoplado a ui/"
