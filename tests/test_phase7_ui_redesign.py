"""Pruebas del rediseño visual PySide6 fiel a design_reference.html (Fase 7).

Cubre:
1. Navegación lateral izquierda fija (230 px) con los 8 ítems activos, tarjeta de usuario,
   indicador discreto de BD y coherencia de paleta oscura (`#0d0f14`, `#161a22`, `#0a84ff`, `#30d158`).
2. Persistencia de sesión: cuenta registrada entra automáticamente al reiniciar hasta pulsar
   «Cerrar sesión»; modo «Jugador invitado» NO persiste inicio automático pero conserva configuraciones.
3. Botón único inteligente `▶ Jugar` en Juegos y Consolas Retro:
   - Con «Jugar sin gestos» marcado: deshabilita el selector de configuración y abre directo en teclado.
   - Sin marcar: lanza directo `PreTestDialog` con la configuración elegida en el combo (sin diálogo intermedio).
4. Flujo Calibración -> PreTestDialog: garantiza entrega inmediata de frames activos en `VisionService`
   progresando de `0/8` a `1/8..8/8` sin quedarse congelado.
5. Vista `Activaciones` conectada directamente a señales reales de `VisionService` (cero simulación):
   barras en tiempo real + historial cronológico local + filtro por botón.
6. Vista `Configuraciones`: selector activo por consola y botones rápidos «Recalibrar 1 botón».
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import pytest

from catalog import CONSOLAS
from database import DatabaseManager, MovaRepository
from emulator import RetroArchManager
from games import ScoreStore
from input.manager import ActionState
from recognition import (
    FEATURE_DIM,
    CalibrationProfile,
    NeutralReference,
    build_button_entry,
    save_calibration,
)
from recognition.interfaces import FaceObservation, FaceProvider


def _get_qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    return app


class _NoOpFaceProvider(FaceProvider):
    def __init__(self) -> None:
        self._running = False

    def start(self) -> None:
        self._running = True

    def stop(self, wait_timeout_s: float = 1.5) -> None:
        self._running = False

    def is_running(self) -> bool:
        return self._running

    def get_latest(self, timeout_s=None):
        return None


def _make_full_landmarks() -> np.ndarray:
    pts = np.zeros((478, 3), dtype=np.float64)
    pts[33] = [0.42, 0.48, 0.0]
    pts[133] = [0.47, 0.48, 0.0]
    pts[362] = [0.53, 0.48, 0.0]
    pts[263] = [0.58, 0.48, 0.0]
    pts[159] = [0.445, 0.468, 0.0]
    pts[145] = [0.445, 0.492, 0.0]
    pts[160] = [0.435, 0.470, 0.0]
    pts[158] = [0.455, 0.470, 0.0]
    pts[153] = [0.455, 0.490, 0.0]
    pts[144] = [0.435, 0.490, 0.0]
    pts[386] = [0.555, 0.468, 0.0]
    pts[374] = [0.555, 0.492, 0.0]
    pts[385] = [0.545, 0.470, 0.0]
    pts[387] = [0.565, 0.470, 0.0]
    pts[373] = [0.565, 0.490, 0.0]
    pts[380] = [0.545, 0.490, 0.0]
    pts[168] = [0.50, 0.47, -0.02]
    pts[1] = [0.50, 0.54, -0.05]
    pts[10] = [0.50, 0.34, 0.01]
    pts[152] = [0.50, 0.68, 0.0]
    pts[234] = [0.36, 0.50, 0.04]
    pts[454] = [0.64, 0.50, 0.04]
    pts[61] = [0.46, 0.59, -0.01]
    pts[291] = [0.54, 0.59, -0.01]
    pts[13] = [0.50, 0.585, -0.02]
    pts[14] = [0.50, 0.595, -0.02]
    pts[0] = [0.50, 0.575, -0.02]
    pts[17] = [0.50, 0.605, -0.02]
    return pts


def _make_profile(
    name: str = "Configuración General",
    console: str = "prototipo",
    is_general: bool = True,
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
        buttons[btn.name] = build_button_entry([vec] * 8, f"Gesto {btn.name}", button_name=btn.name)
    return CalibrationProfile(
        name=name,
        console=console,
        neutral=neutral,
        buttons=buttons,
        is_general=is_general,
    )


# ---------------------------------------------------------------------------
# 1. Navegación lateral izquierda (230px, 8 secciones, paleta design_reference.html)
# ---------------------------------------------------------------------------


def test_sidebar_navigation_all_8_views_and_palette_tokens(tmp_path: Path):
    _get_qapp()
    from ui.main_window import MainWindow
    from ui.theme.layout import COLORS, CONSOLE_GRADIENTS, LAYOUT
    from ui.vision_service import VisionService

    # Verificar tokens exactos de paleta oscura y degradados de consolas
    assert COLORS["bg_root"] == "#0d0f14"
    assert COLORS["bg_surface"] == "#161a22"
    assert COLORS["bg_elevated"] == "#1f2430"
    assert COLORS["border"] == "#262c39"
    assert COLORS["accent"] == "#0a84ff"
    assert COLORS["success"] == "#30d158"
    assert COLORS["warning"] == "#ff9f0a"
    assert COLORS["danger"] == "#ff453a"
    assert LAYOUT.sidebar_width == 230
    assert CONSOLE_GRADIENTS["atari2600"] == ("#7c2d12", "#1c0f08")
    assert CONSOLE_GRADIENTS["nes"] == ("#6b7280", "#1f2937")
    assert CONSOLE_GRADIENTS["snes"] == ("#6d28d9", "#1e1b4b")
    assert CONSOLE_GRADIENTS["genesis"] == ("#1d4ed8", "#0b1330")
    assert CONSOLE_GRADIENTS["prototipo"] == ("#0f766e", "#052e2b")

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "nav.db", load_env=False)
    win = MainWindow(
        calibrations_dir=tmp_path / "calibs",
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False),
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )

    assert win.sidebar.width() == 230
    expected_keys = (
        "home",
        "consoles",
        "library",
        "configs",
        "favs",
        "stats",
        "activations",
        "settings",
    )
    nav_btns = win.sidebar.nav_buttons()
    assert tuple(nav_btns.keys()) == expected_keys

    # Arranca en Inicio («Mis consolas») con las 4 tarjetas de consolas + 5 minijuegos
    assert win.stack.currentWidget() is win.home_view
    assert set(win.home_view._console_cards.keys()) == {"atari2600", "nes", "snes", "genesis"}
    assert len(win.home_view._minigame_cards) == 5

    # Hacer clic en cada uno de los 8 botones navega a la vista real y activa el estado azul
    expected_widgets = {
        "home": win.home_view,
        "consoles": win.consoles_view,
        "library": win.library_view,
        "configs": win.profiles_view,
        "favs": win.favorites_view,
        "stats": win.stats_view,
        "activations": win.activations_view,
        "settings": win.settings_view,
    }
    for key, widget in expected_widgets.items():
        nav_btns[key].click()
        assert win.stack.currentWidget() is widget
        assert win.sidebar.active_nav == key
        assert nav_btns[key].isChecked() is True
        assert "#0a84ff" in nav_btns[key].styleSheet().lower()

    # Desde Ajustes abrir Diagnóstico navega a DiagnosticsView y marca Ajustes en el sidebar
    win.settings_view.btn_open_diag.click()
    assert win.stack.currentWidget() is win.diagnostics_view
    assert win.sidebar.active_nav == "settings"

    win.close()
    db.close()


# ---------------------------------------------------------------------------
# 2. Persistencia de sesión: cuenta registrada vs. modo invitado + cerrar sesión
# ---------------------------------------------------------------------------


def test_session_persistence_registered_vs_guest_and_logout(tmp_path: Path):
    _get_qapp()
    from ui.auth.login_dialog import LoginDialog
    from ui.main_window import MainWindow
    from ui.vision_service import VisionService

    sqlite_path = tmp_path / "session_persist.db"
    cal_dir = tmp_path / "calibs"
    db1 = DatabaseManager(database_url="", sqlite_path=sqlite_path, load_env=False)
    repo1 = MovaRepository(db1)

    # A) Usuario registrado inicia sesión vía LoginDialog -> sesión guardada automáticamente
    dlg_reg = LoginDialog(repository=repo1, allow_cancel=True)
    dlg_reg.tabs.setCurrentIndex(1)
    dlg_reg.input_reg_display.setText("Camila Torres")
    dlg_reg.input_reg_user.setText("camila")
    dlg_reg.input_reg_pass.setText("clave2026")
    dlg_reg.input_reg_confirm.setText("clave2026")
    dlg_reg.btn_register.click()
    assert dlg_reg.authenticated_user is not None
    assert dlg_reg.authenticated_user.is_guest is False
    camila_id = dlg_reg.authenticated_user.id

    # Guardar una calibración para Camila
    prof_cam = _make_profile("Configuración General", console="prototipo", is_general=True)
    repo1.upsert_calibration_profile(
        camila_id, prof_cam.name, "prototipo", prof_cam.to_dict(), is_general=True
    )
    db1.close()

    # B) Simular reinicio completo de MOVA -> entra directo a Camila sin pedir credenciales
    db2 = DatabaseManager(database_url="", sqlite_path=sqlite_path, load_env=False)
    repo2 = MovaRepository(db2)
    remembered = repo2.get_remembered_user()
    assert remembered is not None and remembered.username == "camila"

    win2 = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False),
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        repository=repo2,
    )
    assert win2.active_user.username == "camila"
    assert win2.sidebar.lbl_user_name.text() == "Camila Torres"
    assert win2.sidebar.lbl_avatar.text() == "C"

    # C) Pulsar «Cerrar sesión» borra la sesión persistida pero conserva configuraciones en BD
    assert win2.logout_current_user(confirm=False, prompt_login=False) is True
    assert repo2.get_remembered_user() is None
    assert repo2.get_calibration_profile(camila_id, "prototipo", "Configuración General") is not None
    win2.close()

    # D) Entrar como «Jugador invitado» (1 clic) NO persiste inicio automático al reiniciar
    dlg_guest = LoginDialog(repository=repo2, allow_cancel=True)
    assert dlg_guest.btn_guest_enter.isHidden() is False
    dlg_guest.btn_guest_enter.click()
    guest = dlg_guest.authenticated_user
    assert guest is not None and guest.is_guest is True
    assert repo2.get_remembered_user() is None

    # Incluso intentando recordar manualmente un invitado, repository bloquea auto-login de invitado
    repo2.set_remembered_user(guest.id)
    assert repo2.get_remembered_user() is None

    # Las configuraciones guardadas por el invitado sí se conservan en la BD
    guest_prof = _make_profile("Config Invitado", console="nes", is_general=True)
    repo2.upsert_calibration_profile(
        guest.id, guest_prof.name, "nes", guest_prof.to_dict(), is_general=True
    )
    db2.close()

    # Al reiniciar después de modo invitado: get_remembered_user() es None (pide elegir cuenta),
    # pero la config del invitado sigue intacta en la BD
    db3 = DatabaseManager(database_url="", sqlite_path=sqlite_path, load_env=False)
    repo3 = MovaRepository(db3)
    assert repo3.get_remembered_user() is None
    guest_again = repo3.ensure_default_guest()
    assert repo3.get_calibration_profile(guest_again.id, "nes", "Config Invitado") is not None
    db3.close()


# ---------------------------------------------------------------------------
# 3. Botón único inteligente `▶ Jugar` (teclado vs. Prueba Previa directa)
# ---------------------------------------------------------------------------


def test_single_smart_play_button_keyboard_vs_direct_pretest_and_combo_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _get_qapp()
    from ui.main_window import MainWindow
    from ui.vision_service import VisionService

    cal_dir = tmp_path / "calibs"
    gen_p = _make_profile("Configuración General", console="prototipo", is_general=True)
    gen_path = save_calibration(gen_p, directory=cal_dir)
    alt_p = _make_profile("Modo Rápido", console="prototipo", is_general=False)
    save_calibration(alt_p, directory=cal_dir)

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "play.db", load_env=False)
    win = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False),
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        retroarch_manager=RetroArchManager(base_dir=tmp_path),
        db_manager=db,
    )
    win.library.set_general_config("prototipo", gen_path, gen_p)
    win.games_view.refresh_console_configs()
    win._navigate("games")

    assert win.games_view.btn_play.text() == "▶ Jugar"

    # Caso 1: Jugar sin gestos marcado -> deshabilita combo y abre directo en teclado (sin PreTest)
    pretest_calls: list[str] = []
    monkeypatch.setattr(
        win,
        "_run_pretest_dialog",
        lambda *args, **kwargs: (pretest_calls.append("pretest"), False)[1],
    )

    win.games_view.chk_no_gestures.setChecked(True)
    assert win.games_view.combo_config.isEnabled() is False
    win.games_view.select_game("snake")
    win.games_view.btn_play.click()
    assert win._active_game_window is not None
    assert win._active_game_window.mode == "sin_gestos"
    assert pretest_calls == []
    win._active_game_window.close()

    # Caso 2: Jugar sin gestos desmarcado -> combo habilitado; elegir «Modo Rápido» y pulsar ▶ Jugar
    # lanza directo PreTestDialog con esa config (cero diálogos intermedios)
    win.games_view.chk_no_gestures.setChecked(False)
    assert win.games_view.combo_config.isEnabled() is True
    idx_alt = next(
        i
        for i in range(win.games_view.combo_config.count())
        if "Modo Rápido" in win.games_view.combo_config.itemText(i)
    )
    win.games_view.combo_config.setCurrentIndex(idx_alt)
    win.games_view.btn_play.click()
    assert len(pretest_calls) == 1
    assert win._active_profile is not None
    assert win._active_profile.name == "Modo Rápido"
    assert win.library.get_last_config_for_game("prototipo", "snake") == "Modo Rápido"

    # Caso 3: Elegir «+ Nueva configuración…» en el combo y pulsar ▶ Jugar -> abre CalibrationView
    idx_new = win.games_view.combo_config.findData("__new__")
    assert idx_new >= 0
    win.games_view.combo_config.setCurrentIndex(idx_new)
    win.games_view.btn_play.click()
    assert win.stack.currentWidget() is win.calibration_view

    win.close()
    db.close()


# ---------------------------------------------------------------------------
# 4. Calibración -> PreTestDialog: frames activos inmediatos (sin quedarse en 0/8)
# ---------------------------------------------------------------------------


def test_post_calibration_pretest_receives_active_frames_without_stalling_at_zero_of_eight(
    tmp_path: Path,
):
    app = _get_qapp()
    from ui.main_window import MainWindow
    from ui.pretest.dialog import PreTestDialog
    from ui.vision_service import VisionService

    seq = {"n": 0, "opens": 0, "stops": 0}
    lm = _make_full_landmarks()

    class _StreamingProvider(FaceProvider):
        def __init__(self) -> None:
            self._running = False

        def start(self) -> None:
            seq["opens"] += 1
            self._running = True

        def stop(self, wait_timeout_s: float = 1.5) -> None:
            if self._running:
                self._running = False
                seq["stops"] += 1

        def is_running(self) -> bool:
            return self._running

        def get_latest(self, timeout_s=None) -> Optional[FaceObservation]:
            if not self._running:
                return None
            seq["n"] += 1
            return FaceObservation(
                timestamp_ms=seq["n"] * 40,
                face_detected=True,
                landmarks=lm,
                frame_width=640,
                frame_height=480,
                frame_bgr=np.full((480, 640, 3), 125, dtype=np.uint8),
                capture_fps=20.0,
                inference_latency_ms=14.0,
            )

    vision = VisionService(provider_factory=_StreamingProvider, use_real_sendinput=False)
    cal_dir = tmp_path / "calibs"
    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "postcal.db", load_env=False)
    win = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=vision,
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )

    # 1) Abrir Calibración (inicia cámara una vez) y consumir frames
    win._open_full_calibration("", console_id="prototipo", is_general=True)
    vision._poll_once()
    assert vision.is_running() is True
    assert seq["opens"] == 1

    # 2) Simular salida de calibración hacia PreTestDialog con keep_camera_active=True
    prof = _make_profile("Configuración General", console="prototipo", is_general=True)
    prof_path = save_calibration(prof, directory=cal_dir)
    win._set_active_profile(prof, prof_path, require_pretest=True)
    win._navigate("games", keep_camera_active=True)
    assert vision.is_running() is True
    assert seq["stops"] == 0

    # 3) Abrir PreTestDialog -> debe recibir muestras neutrales de inmediato (1/8, 2/8... nunca 0/8)
    dlg = PreTestDialog(
        profile=prof,
        vision=vision,
        overlay=win.overlay,
        counter_store=win.attempt_counters,
        parent=win,
    )
    app.processEvents()
    vision._poll_once()
    vision._poll_once()
    assert len(dlg._neutral_samples) >= 2
    assert "(0/8)" not in dlg.lbl_target_label.text()
    assert f"({len(dlg._neutral_samples)}/8)" in dlg.lbl_target_label.text()
    assert seq["opens"] == 1
    assert seq["stops"] == 0

    dlg.reject()
    win.close()
    db.close()


# ---------------------------------------------------------------------------
# 5. Vista `Activaciones` conectada directamente a señales reales de VisionService
# ---------------------------------------------------------------------------


def test_activations_view_real_vision_service_bars_and_chronological_timeline(tmp_path: Path):
    _get_qapp()
    from ui.main_window import MainWindow
    from ui.vision_service import VisionService

    vision = VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False)
    cal_dir = tmp_path / "calibs"
    prof = _make_profile("Configuración General", console="prototipo", is_general=True)
    prof.sensitivity = 0.55
    prof_path = save_calibration(prof, directory=cal_dir)

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "act.db", load_env=False)
    win = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=vision,
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )
    win._set_active_profile(prof, prof_path, require_pretest=True)
    win._navigate("activations")

    # Cero simulación: arranca con historial completamente vacío
    assert len(win.activations_view.history) == 0
    assert set(win.activations_view.level_bars.keys()) == set(CONSOLAS["prototipo"].button_names)

    # Emitir señal real desde VisionService.action_state_updated: "Derecha" activa al 88%
    st1 = ActionState(
        active_buttons=("Derecha",),
        face_detected=True,
        in_deadzone=False,
        scores={"Derecha": 0.88, "A": 0.22, "Arriba": 0.10},
    )
    vision.action_state_updated.emit(st1)
    assert win.activations_view.level_bars["Derecha"].value() == 88
    assert win.activations_view.level_bars["A"].value() == 22
    assert "#30d158" in win.activations_view.level_bars["Derecha"].styleSheet().lower()
    assert len(win.activations_view.history) == 1
    assert win.activations_view.history[0].button == "Derecha"

    # Mantener "Derecha" activa NO duplica evento en historial (flanco ascendente)
    vision.action_state_updated.emit(st1)
    assert len(win.activations_view.history) == 1

    # Soltar "Derecha" y activar "A" -> agrega segundo evento al inicio (cronológico inverso)
    st2 = ActionState(
        active_buttons=("A",),
        face_detected=True,
        in_deadzone=False,
        scores={"Derecha": 0.08, "A": 0.91},
    )
    vision.action_state_updated.emit(st2)
    assert len(win.activations_view.history) == 2
    assert win.activations_view.history[0].button == "A"
    assert win.activations_view.history[1].button == "Derecha"

    # Filtrar por botón "A" actualiza el contador de eventos visibles
    win.activations_view.set_filter_button("A")
    assert "1 evento" in win.activations_view.lbl_event_count.text()

    win.activations_view.clear_history()
    assert len(win.activations_view.history) == 0

    win.close()
    db.close()


# ---------------------------------------------------------------------------
# 6. Vista `Configuraciones`: selector activo por consola y recalibrar 1 botón
# ---------------------------------------------------------------------------


def test_profiles_view_active_selector_and_quick_single_button_recalibration(tmp_path: Path):
    _get_qapp()
    from ui.main_window import MainWindow
    from ui.vision_service import VisionService

    cal_dir = tmp_path / "calibs"
    p1 = _make_profile("Configuración General", console="prototipo", is_general=True)
    p2 = _make_profile("Control Suave", console="prototipo", is_general=False)
    save_calibration(p1, directory=cal_dir)
    save_calibration(p2, directory=cal_dir)

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "cfgs.db", load_env=False)
    win = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False),
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )
    win._navigate("configs")

    assert "prototipo" in win.profiles_view._console_combos
    combo = win.profiles_view._console_combos["prototipo"]
    assert combo.count() == 2

    # Cambiar configuración activa desde el selector actualiza el perfil activo en MainWindow
    idx_suave = next(i for i in range(combo.count()) if "Control Suave" in combo.itemText(i))
    combo.setCurrentIndex(idx_suave)
    assert win._active_profile is not None
    assert win._active_profile.name == "Control Suave"

    # Invocar recalibración rápida de 1 botón abre CalibrationView en modo individual (8×2s)
    win.profiles_view.recalibrate_single_requested.emit(p2, win._active_profile_path, "A")
    assert win.stack.currentWidget() is win.calibration_view
    assert win.calibration_view._single_mode is True
    assert win.calibration_view._single_button == "A"

    win.close()
    db.close()


# ---------------------------------------------------------------------------
# 7. Correcciones finales UI: sincronización Activaciones, popover mando,
#    LoginDialog sin solapamientos, 0 errores QSS, 0 ventanas parpadeantes,
#    y texto completo en tarjeta Control cuadrado.
# ---------------------------------------------------------------------------


def test_activations_console_switch_syncs_vision_service_and_handles_uncalibrated(
    tmp_path: Path,
):
    _get_qapp()
    from ui.main_window import MainWindow
    from ui.vision_service import VisionService

    cal_dir = tmp_path / "calibs"
    prof_proto = _make_profile("Configuración General", console="prototipo", is_general=True)
    prof_proto.buttons["A"]["label"] = "Sonrisa Proto"
    save_calibration(prof_proto, directory=cal_dir)

    prof_nes = _make_profile("Configuración General", console="nes", is_general=True)
    prof_nes.buttons["A"]["label"] = "Parpadeo NES"
    prof_nes.buttons["Select"]["label"] = "Guiño Select"
    save_calibration(prof_nes, directory=cal_dir)

    vision = VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False)
    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "actsync.db", load_env=False)
    win = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=vision,
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )

    win._navigate("activations")
    assert win.activations_view.selected_console == "prototipo"
    assert vision.active_profile is not None
    assert vision.active_profile.console == "prototipo"
    assert win.activations_view.row_gesture_labels["A"] == "Sonrisa Proto"
    assert win.activations_view.btn_toggle_monitor.isEnabled() is True
    assert win.activations_view.lbl_no_profile_warning.isHidden() is True

    # Iniciar monitor en vivo sobre Control cuadrado
    win.activations_view.btn_toggle_monitor.click()
    assert win.activations_view.is_monitor_running is True
    assert vision._recognition_enabled is True

    # Cambiar a NES con el monitor ACTIVO -> VisionService cambia al perfil NES de inmediato
    win.activations_view._console_btns["nes"].click()
    assert win.activations_view.selected_console == "nes"
    assert vision.active_profile is not None
    assert vision.active_profile.console == "nes"
    assert "Select" in vision.classifier._models
    assert win.activations_view.row_gesture_labels["A"] == "Parpadeo NES"
    assert win.activations_view.row_gesture_labels["Select"] == "Guiño Select"
    assert win.activations_view.is_monitor_running is True
    assert vision._recognition_enabled is True

    # Cambiar a SNES (sin calibración) -> avisa claramente, detiene monitor y deshabilita botón
    win.activations_view._console_btns["snes"].click()
    assert win.activations_view.selected_console == "snes"
    assert vision.active_profile is None
    assert win.activations_view.is_monitor_running is False
    assert win.activations_view.btn_toggle_monitor.isEnabled() is False
    assert win.activations_view.lbl_no_profile_warning.isHidden() is False
    assert "sin calibración" in win.activations_view.lbl_no_profile_warning.text().lower()

    # Volver a NES con monitor DETENIDO -> carga el perfil NES de inmediato y rehabilita botón
    win.activations_view._console_btns["nes"].click()
    assert vision.active_profile is not None
    assert vision.active_profile.console == "nes"
    assert win.activations_view.btn_toggle_monitor.isEnabled() is True
    assert win.activations_view.lbl_no_profile_warning.isHidden() is True

    win.close()
    db.close()


def test_console_card_gamepad_hover_shows_controller_diagram_popover(tmp_path: Path):
    app = _get_qapp()
    from PySide6.QtCore import QEvent

    from ui.main_window import MainWindow
    from ui.vision_service import VisionService
    from ui.widgets.console_card import ControllerDiagramPopover
    from ui.widgets.controller_diagram import ControllerDiagramWidget

    cal_dir = tmp_path / "calibs"
    prof_nes = _make_profile("Configuración General", console="nes", is_general=True)
    prof_nes.buttons["A"]["label"] = "Cejas arriba NES"
    save_calibration(prof_nes, directory=cal_dir)

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "pop.db", load_env=False)
    win = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False),
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )
    win.show()
    app.processEvents()

    nes_card = win.home_view._console_cards["nes"]
    # Ya no usa tooltip de texto plano en el botón 🎮
    assert nes_card.btn_pad.toolTip() == ""
    assert nes_card.pad_popover is None

    # Hover (Enter) sobre 🎮 abre ControllerDiagramPopover incrustando ControllerDiagramWidget
    app.sendEvent(nes_card.btn_pad, QEvent(QEvent.Enter))
    app.processEvents()
    pop = nes_card.pad_popover
    assert isinstance(pop, ControllerDiagramPopover)
    assert pop.isVisible() is True
    assert isinstance(pop.diagram, ControllerDiagramWidget)
    assert pop.diagram._console_id == "nes"
    assert "Cejas arriba NES" in pop.diagram.lbl_legend.text()

    # Leave oculta el popover limpiamente
    app.sendEvent(nes_card.btn_pad, QEvent(QEvent.Leave))
    app.processEvents()
    assert pop.isVisible() is False

    win.close()
    db.close()


def test_login_dialog_no_overlapping_controls_on_both_tabs(tmp_path: Path):
    app = _get_qapp()
    from ui.auth.login_dialog import LoginDialog

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "login_geo.db", load_env=False)
    repo = MovaRepository(db)
    dlg = LoginDialog(repository=repo, allow_cancel=True)
    dlg.show()
    app.processEvents()

    # Pestaña 0: Iniciar sesión — ningún control vertical puede solaparse
    login_controls = [
        dlg.input_login_user,
        dlg.input_login_pass,
        dlg.chk_remember_login,
        dlg.btn_login,
    ]
    for prev_w, next_w in zip(login_controls, login_controls[1:]):
        g1 = prev_w.geometry()
        g2 = next_w.geometry()
        assert g1.height() > 0 and g2.height() > 0
        assert g1.bottom() < g2.top(), f"Solapamiento entre {prev_w} ({g1}) y {next_w} ({g2})"

    # Pestaña 1: Crear cuenta — ningún par de controles puede solaparse
    # (Contraseña y Repetir viven en dos columnas paralelas no solapadas)
    dlg.tabs.setCurrentIndex(1)
    app.processEvents()
    reg_controls = [
        dlg.input_reg_display,
        dlg.input_reg_user,
        dlg.input_reg_pass,
        dlg.input_reg_confirm,
        dlg.chk_remember_reg,
        dlg.btn_register,
    ]
    for i, w1 in enumerate(reg_controls):
        g1 = w1.geometry()
        assert g1.width() > 0 and g1.height() > 0
        for w2 in reg_controls[i + 1 :]:
            g2 = w2.geometry()
            assert not g1.intersects(g2), f"Solapamiento entre {w1} ({g1}) y {w2} ({g2})"

    dlg.close()
    db.close()


def test_zero_qss_parse_errors_and_no_stray_floating_windows(tmp_path: Path):
    app = _get_qapp()
    from PySide6.QtCore import qInstallMessageHandler

    from ui.auth.login_dialog import LoginDialog
    from ui.main_window import MainWindow
    from ui.theme.layout import APP_STYLESHEET
    from ui.vision_service import VisionService

    qt_messages: list[str] = []

    def _capture(_msg_type, _ctx, message: str) -> None:
        qt_messages.append(str(message))

    prev_handler = qInstallMessageHandler(_capture)
    try:
        app.setStyleSheet(APP_STYLESHEET)
        cal_dir = tmp_path / "calibs"
        prof = _make_profile("Configuración General", console="prototipo", is_general=True)
        save_calibration(prof, directory=cal_dir)

        db = DatabaseManager(database_url="", sqlite_path=tmp_path / "qss.db", load_env=False)
        win = MainWindow(
            calibrations_dir=cal_dir,
            run_startup_check=False,
            probe_camera_on_startup=False,
            vision_service=VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False),
            score_store=ScoreStore(path=tmp_path / "scores.json"),
            db_manager=db,
        )
        win.show()
        app.processEvents()

        # Recorrer todas las vistas y estados dinámicos (incluyendo gbox_* de Diagnóstico)
        for key in (
            "home",
            "consoles",
            "library",
            "configs",
            "favs",
            "stats",
            "activations",
            "settings",
            "diagnostics",
            "games",
            "retroarch",
        ):
            win._navigate(key)
            app.processEvents()
            stray_visible = [
                w
                for w in app.topLevelWidgets()
                if w.isVisible() and w is not win
            ]
            assert stray_visible == [], f"Ventana flotante inesperada al navegar a {key}: {stray_visible}"

        # Evaluar estados activo e inactivo de las barras gbox_* en DiagnosticsView
        win.diagnostics_view.set_active_profile(prof)
        win.diagnostics_view.update_live_scores(
            ActionState(active_buttons=("A",), face_detected=True, scores={"A": 0.9, "Arriba": 0.1})
        )
        win.diagnostics_view.update_live_scores(
            ActionState(active_buttons=(), face_detected=True, scores={"A": 0.05, "Arriba": 0.05})
        )

        # Abrir y cerrar LoginDialog
        dlg = LoginDialog(repository=win.repository, allow_cancel=True, parent=win)
        dlg.show()
        app.processEvents()
        dlg.close()

        win.close()
        db.close()
    finally:
        qInstallMessageHandler(prev_handler)

    qss_errors = [m for m in qt_messages if "Could not parse stylesheet" in m]
    assert qss_errors == [], f"Errores QSS detectados: {qss_errors}"


def test_home_view_proto_card_text_not_clipped(tmp_path: Path):
    app = _get_qapp()
    from ui.main_window import MainWindow
    from ui.theme.layout import APP_STYLESHEET
    from ui.vision_service import VisionService

    app.setStyleSheet(APP_STYLESHEET)
    cal_dir = tmp_path / "calibs"
    prof = _make_profile("Configuración General", console="prototipo", is_general=True)
    save_calibration(prof, directory=cal_dir)

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "proto.db", load_env=False)
    win = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False),
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )
    win.resize(1280, 800)
    win.show()
    app.processEvents()

    sub_lbl = win.home_view.lbl_proto_sub
    badge = win.home_view.badge_proto
    expected_text = "4 direcciones + A + Start · 5 minijuegos · configurada"
    assert sub_lbl.text() == expected_text
    assert sub_lbl.wordWrap() is True
    assert not sub_lbl.geometry().intersects(badge.geometry())
    assert sub_lbl.geometry().right() < badge.geometry().left()
    # Verificar que el texto completo cabe en el área visible del label (1 o 2 líneas sin recorte)
    needed_rect = sub_lbl.fontMetrics().boundingRect(
        0, 0, sub_lbl.width(), 200, int(sub_lbl.alignment()) | 0x1000, expected_text
    )
    assert sub_lbl.height() >= needed_rect.height(), (
        f"Texto recortado en Control cuadrado: alto {sub_lbl.height()}px < necesario {needed_rect.height()}px"
    )
    assert win.home_view.proto_card.width() >= 600

    win.close()
    db.close()


def test_app_logo_icon_and_splash_screen(tmp_path: Path):
    app = _get_qapp()
    from PySide6.QtWidgets import QSplashScreen

    import main as mova_main
    from ui.auth.login_dialog import LoginDialog
    from ui.main_window import MainWindow
    from ui.theme.layout import APP_LOGO_PATH, load_app_icon
    from ui.vision_service import VisionService

    assert APP_LOGO_PATH.exists()
    icon = load_app_icon()
    assert icon.isNull() is False

    splash = mova_main.create_splash_screen()
    assert isinstance(splash, QSplashScreen)
    pix = splash.pixmap()
    assert pix.isNull() is False
    assert pix.width() >= 340 and pix.height() >= 420
    # Fondo oscuro #0d0f14 en el borde interno del splash
    bg_pixel = pix.toImage().pixelColor(10, 10)
    assert bg_pixel.name().lower() == "#0d0f14"

    splash.show()
    app.processEvents()
    assert splash.isVisible() is True

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "splash.db", load_env=False)
    win = MainWindow(
        calibrations_dir=tmp_path / "calibs",
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False),
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )
    assert win.windowIcon().isNull() is False

    dlg = LoginDialog(repository=win.repository, allow_cancel=True, parent=win)
    assert dlg.windowIcon().isNull() is False
    dlg.close()

    win.show()
    splash.finish(win)
    app.processEvents()
    assert splash.isVisible() is False

    win.close()
    db.close()


def test_camera_backend_fallback_skips_broken_dshow_with_no_frames_and_clears_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    app = _get_qapp()
    import cv2

    import core.platform as platform_mod
    import recognition.pipeline as pipeline_mod
    from ui.main_window import MainWindow
    from ui.vision_service import VisionService

    monkeypatch.setattr(platform_mod.platform, "system", lambda: "Windows")
    monkeypatch.setattr(pipeline_mod.platform, "system", lambda: "Windows")

    released_backends: list[object] = []

    class _FakeCap:
        def __init__(self, idx: int, backend: object) -> None:
            self.idx = idx
            self.backend = backend
            self._opened = True

        def isOpened(self) -> bool:
            return self._opened

        def set(self, _prop, _val) -> bool:
            return True

        def get(self, prop) -> float:
            return 640.0 if prop == cv2.CAP_PROP_FRAME_WIDTH else 480.0

        def read(self):
            # Reproduce el fallo real en Windows: CAP_DSHOW abre pero no entrega frames
            if self.backend == cv2.CAP_DSHOW:
                return False, None
            return True, np.full((480, 640, 3), 120, dtype=np.uint8)

        def release(self) -> None:
            if self._opened:
                self._opened = False
                released_backends.append(self.backend)

    def _fake_vc(*args):
        idx = args[0]
        backend = args[1] if len(args) > 1 else None
        return _FakeCap(idx, backend)

    monkeypatch.setattr(platform_mod.cv2, "VideoCapture", _fake_vc)
    monkeypatch.setattr(pipeline_mod.cv2, "VideoCapture", _fake_vc)
    monkeypatch.setattr(platform_mod.time, "sleep", lambda _s: None)
    monkeypatch.setattr(pipeline_mod.time, "sleep", lambda _s: None)

    # 1) probe_camera_index descarta CAP_DSHOW sin frames y valida con CAP_MSMF liberando ambos
    ok, res, msg = platform_mod.probe_camera_index(0, retries=0, retry_delay_s=0.0)
    assert ok is True
    assert res == (640, 480)
    assert "640×480" in msg
    assert released_backends == [cv2.CAP_DSHOW, cv2.CAP_MSMF]

    # 2) MediaPipeFaceProvider._open_camera también descarta CAP_DSHOW sin frames y devuelve CAP_MSMF
    released_backends.clear()
    prov = pipeline_mod.MediaPipeFaceProvider(
        pipeline_mod.CaptureConfig(open_retries=0, open_retry_delay_s=0.0)
    )
    cap = prov._open_camera(0)
    assert cap is not None and cap.backend == cv2.CAP_MSMF
    assert released_backends == [cv2.CAP_DSHOW]
    cap.release()

    # 3) MainWindow limpia el banner amarillo cuando llegan frames reales tras un error de cámara
    vision = VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False)
    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "camwarn.db", load_env=False)
    win = MainWindow(
        calibrations_dir=tmp_path / "calibs",
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=vision,
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )
    win.show()
    app.processEvents()

    # Simular error inicial (banner amarillo visible)
    win._env_report = platform_mod.EnvironmentReport(
        os_supported=True, model_available=True, camera_available=False
    )
    vision.camera_error.emit("Sin señal de cámara")
    assert win.home_view.env_banner.isHidden() is False
    assert win.games_view.env_banner.isHidden() is False
    assert win._camera_error_active is True

    # En cuanto llega un fotograma real sin error, desaparece el banner amarillo
    vision.observation_ready.emit(
        FaceObservation(
            timestamp_ms=100,
            face_detected=True,
            frame_width=640,
            frame_height=480,
            frame_bgr=np.full((480, 640, 3), 120, dtype=np.uint8),
        )
    )
    assert win._camera_error_active is False
    assert win.home_view.env_banner.isHidden() is True
    assert win.games_view.env_banner.isHidden() is True

    win.close()
    db.close()


def test_logout_hides_main_window_stops_monitors_and_quits_on_login_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    app = _get_qapp()
    from PySide6.QtWidgets import QApplication

    import ui.main_window as mw_mod
    from ui.auth.login_dialog import LoginDialog
    from ui.main_window import MainWindow
    from ui.vision_service import VisionService

    cal_dir = tmp_path / "calibs"
    prof = _make_profile("Configuración General", console="prototipo", is_general=True)

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "logout.db", load_env=False)
    repo = MovaRepository(db)
    user = repo.create_user("sofia", "Sofía", "clave1234", is_guest=False)
    repo.upsert_calibration_profile(
        user.id, prof.name, "prototipo", prof.to_dict(), is_general=True
    )
    repo.set_remembered_user(user.id)

    vision = VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False)
    win = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=vision,
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        repository=repo,
    )
    win.show()
    app.processEvents()

    quit_calls: list[bool] = []
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: quit_calls.append(True)))

    # Caso 1: «Cambiar cuenta» sin cerrar sesión y cancelar -> MainWindow sigue visible y NO sale
    monkeypatch.setattr(LoginDialog, "exec", lambda self: LoginDialog.Rejected)
    res_switch = win.open_login_dialog(allow_cancel=True)
    assert res_switch is None
    assert win.isVisible() is True
    assert quit_calls == []

    # Caso 2: «Cerrar sesión» con monitor activo y volver a entrar -> oculta MainWindow y detiene monitor
    win._navigate("activations")
    win.activations_view.btn_toggle_monitor.click()
    assert win.activations_view.is_monitor_running is True

    observed_during_login: dict[str, bool] = {}

    def _accept_as_guest(dlg_self: LoginDialog) -> int:
        observed_during_login["main_visible"] = win.isVisible()
        observed_during_login["monitor_running"] = win.activations_view.is_monitor_running
        observed_during_login["has_parent"] = dlg_self.parent() is not None
        dlg_self.authenticated_user = repo.ensure_default_guest()
        return LoginDialog.Accepted

    monkeypatch.setattr(LoginDialog, "exec", _accept_as_guest)
    assert win.logout_current_user(confirm=False, prompt_login=True) is True
    assert observed_during_login == {
        "main_visible": False,
        "monitor_running": False,
        "has_parent": False,
    }
    assert win.isVisible() is True
    assert quit_calls == []

    # Caso 3: «Cerrar sesión» y cerrar LoginDialog (X / Escape / Salir) -> cierra la app limpiamente
    observed_cancel: dict[str, bool] = {}

    def _reject_after_logout(dlg_self: LoginDialog) -> int:
        observed_cancel["main_visible"] = win.isVisible()
        return LoginDialog.Rejected

    monkeypatch.setattr(LoginDialog, "exec", _reject_after_logout)
    assert win.logout_current_user(confirm=False, prompt_login=True) is True
    assert observed_cancel["main_visible"] is False
    assert win.isVisible() is False
    assert quit_calls == [True]

    db.close()
