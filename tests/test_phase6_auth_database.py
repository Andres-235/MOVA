"""Pruebas unitarias de Fase 6: PostgreSQL/SQLite fallback, cuentas, LoginDialog y cabecera responsive.

Cubre:
1. Creación automática de esquema (`users`, `calibration_profiles`, `game_assignments`, `game_scores`)
   y respaldo transparente a SQLite local cuando PostgreSQL no responde o falta contraseña en `.env`.
2. Registro de usuarios, hash/validación PBKDF2-HMAC-SHA256, acceso rápido invitado y recordar sesión.
3. Aislamiento estricto por `user_id` de configuraciones, asignaciones por juego, récords y sync JSON.
4. Diálogo `LoginDialog`, indicador de persistencia en `Diagnóstico`, cambio de cuenta en `MainWindow`
   y verificación responsive de que ningún texto de la barra superior aparece recortado en 1280×800 / 1366×768.
5. Desacoplamiento Parte C1: `database/` no importa PySide6 ni `ui/`.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from catalog import CONSOLAS
from database import (
    DatabaseBackend,
    DatabaseManager,
    MovaRepository,
    hash_password,
    verify_password,
)
from games import ScoreStore
from recognition import (
    FEATURE_DIM,
    CalibrationProfile,
    NeutralReference,
    build_button_entry,
    save_calibration,
)
from recognition.interfaces import FaceProvider


class _NoOpFaceProvider(FaceProvider):
    def __init__(self) -> None:
        self._running = False

    def start(self) -> None:
        self._running = True

    def stop(self) -> None:
        self._running = False

    def is_running(self) -> bool:
        return self._running

    def get_latest(self, timeout_s=None):
        return None


def _get_qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    return app


def _make_profile(name: str, console: str = "prototipo", is_general: bool = True) -> CalibrationProfile:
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
# 1. Esquema de base de datos y respaldo automático SQLite cuando PostgreSQL no responde
# ---------------------------------------------------------------------------


def test_database_schema_and_automatic_sqlite_fallback_when_postgres_unreachable(tmp_path: Path):
    # Caso A: URL con contraseña de ejemplo pendiente en .env
    db_placeholder = DatabaseManager(
        database_url="postgresql://postgres:TU_PASSWORD_POSTGRES@localhost:5432/mova_db",
        sqlite_path=tmp_path / "fallback_placeholder.db",
        load_env=False,
    )
    assert db_placeholder.backend == DatabaseBackend.SQLITE
    assert db_placeholder.status.connected_postgres is False
    assert db_placeholder.status.label == "Modo local SQLite (respaldo)"
    tables = db_placeholder.table_names()
    assert {"users", "calibration_profiles", "game_assignments", "game_scores"}.issubset(tables)
    db_placeholder.close()

    # Caso B: Servidor PostgreSQL inalcanzable (puerto cerrado) -> fallback sin lanzar excepción
    db_unreachable = DatabaseManager(
        database_url="postgresql://postgres:clave_falsa@127.0.0.1:59999/mova_db",
        sqlite_path=tmp_path / "fallback_offline.db",
        connect_timeout_s=1,
        load_env=False,
    )
    assert db_unreachable.backend == DatabaseBackend.SQLITE
    assert db_unreachable.status.connected_postgres is False
    assert db_unreachable.status.label == "Modo local SQLite (respaldo)"
    assert (tmp_path / "fallback_offline.db").exists()
    assert {"users", "calibration_profiles", "game_assignments", "game_scores"}.issubset(
        db_unreachable.table_names()
    )
    db_unreachable.close()


# ---------------------------------------------------------------------------
# 2. Hash PBKDF2-HMAC-SHA256, creación de usuario, login, invitado y recordar sesión
# ---------------------------------------------------------------------------


def test_password_hashing_user_registration_login_guest_and_remember_session(tmp_path: Path):
    h1 = hash_password("MiClaveSegura123")
    h2 = hash_password("MiClaveSegura123")
    assert h1.startswith("pbkdf2_sha256$")
    assert h1 != h2  # Sal aleatoria distinta cada vez
    assert verify_password("MiClaveSegura123", h1) is True
    assert verify_password("ClaveIncorrecta", h1) is False
    assert verify_password("", h1) is False

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "auth.db", load_env=False)
    repo = MovaRepository(db)

    default_guest = repo.ensure_default_guest()
    assert default_guest.username == "default"
    assert default_guest.is_guest is True

    ana = repo.create_user("Ana_Mova", "Ana Pérez", "Secreto2026")
    assert ana.username == "ana_mova"
    assert ana.display_name == "Ana Pérez"
    assert ana.is_guest is False

    # Usuario duplicado (insensible a mayúsculas) debe rechazarse
    with pytest.raises(ValueError):
        repo.create_user("ana_mova", "Otra Ana", "OtraClave123")

    # Autenticación correcta vs incorrecta
    assert repo.authenticate_user("ana_mova", "incorrecta") is None
    auth_ok = repo.authenticate_user("ANA_MOVA", "Secreto2026")
    assert auth_ok is not None
    assert auth_ok.id == ana.id
    assert auth_ok.last_login is not None

    # Recordar sesión
    repo.set_remembered_user(ana.id)
    rem = repo.get_remembered_user()
    assert rem is not None and rem.id == ana.id
    repo.set_remembered_user(None)
    assert repo.get_remembered_user() is None

    db.close()


# ---------------------------------------------------------------------------
# 3. Aislamiento estricto por cuenta (`user_id`) y sincronización JSON ↔ BD
# ---------------------------------------------------------------------------


def test_strict_isolation_of_profiles_assignments_scores_and_json_sync_by_user_id(tmp_path: Path):
    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "isolation.db", load_env=False)
    repo = MovaRepository(db)

    ana = repo.create_user("ana", "Ana", "pass1234")
    luis = repo.create_user("luis", "Luis", "pass5678")

    # Guardar perfiles para Ana (desde JSON y directo en BD)
    ana_dir = tmp_path / "ana_calibs"
    prof_ana = _make_profile("Configuración General", console="prototipo", is_general=True)
    save_calibration(prof_ana, directory=ana_dir)
    synced_count = repo.sync_json_directory_to_db(ana.id, ana_dir)
    assert synced_count == 1

    rec_ana = repo.get_calibration_profile(ana.id, "prototipo", "Configuración General")
    assert rec_ana is not None
    assert rec_ana.is_general is True

    # Asignación y récords para Ana
    repo.assign_game_profile(ana.id, "prototipo", "snake", rec_ana.id)
    s1 = repo.record_game_score(ana.id, "prototipo", "snake", 120)
    s2 = repo.record_game_score(ana.id, "prototipo", "snake", 85)
    assert s1.high_score == 120 and s1.play_count == 1
    assert s2.high_score == 120 and s2.play_count == 2

    # Luis tiene sus propios datos completamente aislados
    prof_luis = _make_profile("Perfil Luis NES", console="nes", is_general=True)
    repo.upsert_calibration_profile(
        luis.id, prof_luis.name, prof_luis.console, prof_luis.to_dict(), is_general=True
    )
    repo.record_game_score(luis.id, "prototipo", "snake", 45)

    assert len(repo.list_calibration_profiles(ana.id)) == 1
    assert len(repo.list_calibration_profiles(luis.id)) == 1
    assert repo.get_calibration_profile(luis.id, "prototipo", "Configuración General") is None
    assert repo.get_game_assignment(luis.id, "prototipo", "snake") is None
    assert repo.get_game_score(ana.id, "prototipo", "snake").high_score == 120  # type: ignore[union-attr]
    assert repo.get_game_score(luis.id, "prototipo", "snake").high_score == 45  # type: ignore[union-attr]

    # Materializar perfil de Luis desde BD hacia un directorio JSON vacío
    luis_dir = tmp_path / "luis_calibs"
    written = repo.materialize_db_profiles_to_json(luis.id, luis_dir)
    assert written == 1
    assert len(list(luis_dir.glob("*.json"))) == 1

    db.close()


# ---------------------------------------------------------------------------
# 4. LoginDialog + Diagnóstico DB badge + Cambio de cuenta en MainWindow
# ---------------------------------------------------------------------------


def test_login_dialog_and_mainwindow_account_switch_and_db_badge(tmp_path: Path):
    _get_qapp()
    from ui.auth.login_dialog import LoginDialog
    from ui.main_window import MainWindow
    from ui.vision_service import VisionService

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "ui_test.db", load_env=False)
    repo = MovaRepository(db)

    # 1) Probar LoginDialog: crear cuenta nueva
    dlg_reg = LoginDialog(repository=repo, allow_cancel=True)
    dlg_reg.tabs.setCurrentIndex(1)
    dlg_reg.input_reg_display.setText("Sofía Gómez")
    dlg_reg.input_reg_user.setText("sofia")
    dlg_reg.input_reg_pass.setText("clave2026")
    dlg_reg.input_reg_confirm.setText("clave2026")
    dlg_reg.chk_remember_reg.setChecked(True)
    dlg_reg.btn_register.click()
    assert dlg_reg.authenticated_user is not None
    assert dlg_reg.authenticated_user.username == "sofia"

    # 2) Probar LoginDialog: acceso rápido invitado (1 clic)
    dlg_guest = LoginDialog(repository=repo, allow_cancel=True)
    assert "Entrar sin contraseña" in dlg_guest.btn_guest_enter.text()
    dlg_guest.btn_guest_enter.click()
    assert dlg_guest.authenticated_user is not None
    assert dlg_guest.authenticated_user.is_guest is True

    # 3) Probar MainWindow con el repositorio: badge en Diagnóstico y cambio de cuenta
    sofia = repo.get_user_by_username("sofia")
    assert sofia is not None
    sofia_prof = _make_profile("Configuración General", console="prototipo", is_general=True)
    repo.upsert_calibration_profile(
        sofia.id, sofia_prof.name, "prototipo", sofia_prof.to_dict(), is_general=True
    )
    repo.record_game_score(sofia.id, "prototipo", "snake", 340)

    win = MainWindow(
        calibrations_dir=tmp_path / "calibrations",
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False),
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        repository=repo,
    )
    assert win.diagnostics_view.lbl_db_status.text() == "Modo local SQLite (respaldo)"
    assert win.sidebar.lbl_user_name.text() == "Jugador principal"
    assert win.sidebar.lbl_avatar.text() == "J"

    # Cambiar a Sofía -> recarga su configuración y su récord de Snake (340)
    win.switch_to_user(sofia)
    assert win.active_user.id == sofia.id
    assert "Sofía Gómez" in win.sidebar.lbl_user_name.text()
    assert win.sidebar.lbl_avatar.text() == "S"
    assert win.library.has_general_config("prototipo") is True
    assert win.score_store.get_high_score("snake", profile_name="sofia") == 340

    win.close()
    db.close()


# ---------------------------------------------------------------------------
# 5. Sidebar izquierdo fijo (230px) sin recortes en 1280×800 y 1366×768 + Desacoplamiento C1
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("size", [(1280, 800), (1366, 768)])
def test_header_bar_responsive_no_clipped_labels(tmp_path: Path, size: tuple[int, int]):
    app = _get_qapp()
    from ui.main_window import MainWindow
    from ui.vision_service import VisionService

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "resp.db", load_env=False)
    win = MainWindow(
        calibrations_dir=tmp_path / "calibs",
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False),
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )
    win.resize(*size)
    win.show()
    app.processEvents()

    assert win.sidebar.width() == 230
    for key, btn in win.sidebar.nav_buttons().items():
        assert btn.width() >= btn.sizeHint().width() - 2, (
            f"Botón lateral '{key}' recortado en {size}: width={btn.width()} < hint={btn.sizeHint().width()}"
        )
    assert win.sidebar.btn_logout.width() >= win.sidebar.btn_logout.sizeHint().width() - 2

    win.close()
    db.close()


def test_c1_decoupling_database_has_no_ui_or_pyside6_imports():
    root = Path(__file__).resolve().parent.parent / "database"
    py_files = list(root.glob("*.py"))
    assert len(py_files) >= 3
    for py_file in py_files:
        src = py_file.read_text(encoding="utf-8")
        assert "PySide6" not in src, f"{py_file} acoplado a PySide6"
        assert "from ui" not in src and "import ui" not in src, f"{py_file} acoplado a ui/"


# ---------------------------------------------------------------------------
# 6. Cierre síncrono del hilo daemon de cámara y transición PreTest -> Recalibrar
# ---------------------------------------------------------------------------


def test_camera_thread_is_daemon_and_close_event_releases_videocapture_synchronously(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import numpy as np
    import recognition.pipeline as pipeline_mod
    from ui.main_window import MainWindow
    from ui.vision_service import VisionService

    _get_qapp()

    class _FakeVideoCapture:
        def __init__(self) -> None:
            self.opened = True
            self.released = False

        def isOpened(self) -> bool:
            return self.opened and not self.released

        def set(self, _prop, _val) -> bool:
            return True

        def read(self):
            if self.released:
                return False, None
            return True, np.full((480, 640, 3), 120, dtype=np.uint8)

        def release(self) -> None:
            self.released = True
            self.opened = False

    class _FakeLandmarker:
        def __init__(self) -> None:
            self.closed = False

        def detect_async(self, _mp_image, _ts_ms: int) -> None:
            pass

        def close(self) -> None:
            self.closed = True

    fake_cap = _FakeVideoCapture()
    fake_lm = _FakeLandmarker()

    monkeypatch.setattr(
        pipeline_mod.MediaPipeFaceProvider,
        "_open_camera",
        lambda self, index: fake_cap,
    )
    monkeypatch.setattr(
        pipeline_mod.vision.FaceLandmarker,
        "create_from_options",
        staticmethod(lambda _opts: fake_lm),
    )

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "close_cam.db", load_env=False)
    vision = VisionService(use_real_sendinput=False)
    win = MainWindow(
        calibrations_dir=tmp_path / "calibs",
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=vision,
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )

    assert vision.start_camera() is True
    cap_thread = vision.capture_thread
    assert cap_thread is not None
    assert cap_thread.daemon is True
    assert cap_thread.is_alive() is True
    assert fake_cap.released is False

    # Al cerrar MainWindow, closeEvent llama síncronamente a stop_camera(wait_timeout_s=1.5)
    win.close()
    assert fake_cap.released is True
    assert fake_lm.closed is True
    assert cap_thread.is_alive() is False
    assert vision.is_running() is False
    db.close()


def test_pretest_to_recalibrate_single_and_full_keeps_vision_active_without_stop_or_errors(
    tmp_path: Path,
):
    import numpy as np
    from recognition.interfaces import FaceObservation
    from recognition.neutral import NeutralCompatibilityResult
    from ui.main_window import MainWindow
    from ui.pretest.dialog import PreTestDialog
    from ui.vision_service import VisionService

    app = _get_qapp()

    counters = {"opens": 0, "stops": 0, "seq": 0}

    class _TrackingProvider(FaceProvider):
        def __init__(self) -> None:
            self._running = False

        def start(self) -> None:
            counters["opens"] += 1
            self._running = True

        def stop(self, wait_timeout_s: float = 1.5) -> None:
            if self._running:
                self._running = False
                counters["stops"] += 1

        def is_running(self) -> bool:
            return self._running

        def get_latest(self, timeout_s=None):
            if not self._running:
                return None
            counters["seq"] += 1
            return FaceObservation(
                timestamp_ms=counters["seq"] * 40,
                face_detected=True,
                frame_width=640,
                frame_height=480,
                frame_bgr=np.full((480, 640, 3), 128, dtype=np.uint8),
            )

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "handoff.db", load_env=False)
    vision = VisionService(provider_factory=_TrackingProvider, use_real_sendinput=False)
    errors: list[str] = []
    vision.camera_error.connect(errors.append)

    cal_dir = tmp_path / "calibs"
    prof = _make_profile("Configuración General", console="prototipo", is_general=True)
    prof_path = save_calibration(prof, directory=cal_dir)

    win = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=vision,
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )
    win.library.set_general_config("prototipo", prof_path, prof)
    win._set_active_profile(prof, prof_path, require_pretest=True)

    # 1) Transición PreTestDialog -> Recalibrar 1 botón (Opción 2)
    dlg = PreTestDialog(
        profile=prof,
        vision=vision,
        overlay=win.overlay,
        counter_store=win.attempt_counters,
        parent=win,
    )
    dlg.recalibrate_button_chosen.connect(
        lambda btn: win._on_recalibrate_single_button(prof, prof_path, btn)
    )
    vision._poll_once()
    assert counters["opens"] == 1
    assert counters["stops"] == 0

    dlg._render_status(
        dlg.controller.submit_neutral_check(
            NeutralCompatibilityResult(True, 0.2, 1.8, "OK"), now_s=0.0
        )
    )
    dlg._on_manual_fail_attempt()
    dlg._on_manual_fail_attempt()
    dlg.btn_recal_single.click()
    app.processEvents()

    assert dlg.keep_camera_alive is True
    assert win.stack.currentWidget() is win.calibration_view
    assert vision.is_running() is True
    assert vision._recognition_enabled is False
    assert counters["opens"] == 1  # Nunca reabrió un segundo VideoCapture
    assert counters["stops"] == 0  # Nunca llamó stop_camera() en la transición
    assert errors == []

    # 2) Transición PreTestDialog -> Recalibrar configuración completa (Opción 4)
    dlg2 = PreTestDialog(
        profile=prof,
        vision=vision,
        overlay=win.overlay,
        counter_store=win.attempt_counters,
        parent=win,
    )
    dlg2.recalibrate_full_profile_requested.connect(
        lambda: win._open_full_calibration(
            preset_name=prof.name,
            console_id=prof.console,
            existing_path=prof_path,
            is_general=prof.is_general,
        )
    )
    vision._poll_once()
    dlg2._render_status(
        dlg2.controller.submit_neutral_check(
            NeutralCompatibilityResult(True, 0.2, 1.8, "OK"), now_s=0.0
        )
    )
    dlg2._on_manual_fail_attempt()
    dlg2._on_manual_fail_attempt()
    dlg2.btn_recal_full.click()
    app.processEvents()

    assert dlg2.keep_camera_alive is True
    assert win.stack.currentWidget() is win.calibration_view
    assert vision.is_running() is True
    assert vision._recognition_enabled is False
    assert counters["opens"] == 1
    assert counters["stops"] == 0
    assert errors == []

    # Al cerrar la ventana principal sí se detiene y libera síncronamente exactamente 1 vez
    win.close()
    assert counters["stops"] == 1
    assert vision.is_running() is False
    db.close()


# ---------------------------------------------------------------------------
# 7. Sesión única persistente de cámara y fallback CAP_DSHOW -> CAP_MSMF -> default
# ---------------------------------------------------------------------------


def test_single_persistent_camera_session_pretest_calibration_single_button_games_menu(
    tmp_path: Path,
):
    """Verifica que Prueba Previa -> Calibración -> Recalibrar 1 botón -> Menú Juegos
    abre el proveedor de cámara EXACTAMENTE 1 sola vez (cero cierres/reaperturas intermedias)."""
    import numpy as np
    from recognition.interfaces import FaceObservation
    from recognition.neutral import NeutralCompatibilityResult
    from ui.main_window import MainWindow
    from ui.pretest.dialog import PreTestDialog
    from ui.vision_service import VisionService

    app = _get_qapp()
    stats = {"opens": 0, "stops": 0, "seq": 0}

    class _SingleSessionProvider(FaceProvider):
        def __init__(self) -> None:
            self._running = False

        def start(self) -> None:
            stats["opens"] += 1
            self._running = True

        def stop(self, wait_timeout_s: float = 1.5) -> None:
            if self._running:
                self._running = False
                stats["stops"] += 1

        def is_running(self) -> bool:
            return self._running

        def get_latest(self, timeout_s=None):
            if not self._running:
                return None
            stats["seq"] += 1
            return FaceObservation(
                timestamp_ms=stats["seq"] * 40,
                face_detected=True,
                frame_width=640,
                frame_height=480,
                frame_bgr=np.full((480, 640, 3), 125, dtype=np.uint8),
            )

    db = DatabaseManager(database_url="", sqlite_path=tmp_path / "persist.db", load_env=False)
    vision = VisionService(provider_factory=_SingleSessionProvider, use_real_sendinput=False)
    errors: list[str] = []
    vision.camera_error.connect(errors.append)

    cal_dir = tmp_path / "calibs"
    prof = _make_profile("Configuración General", console="prototipo", is_general=True)
    prof_path = save_calibration(prof, directory=cal_dir)

    win = MainWindow(
        calibrations_dir=cal_dir,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=vision,
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        db_manager=db,
    )
    win.library.set_general_config("prototipo", prof_path, prof)
    win._set_active_profile(prof, prof_path, require_pretest=True)

    # 1) Prueba Previa -> abre la cámara por única vez
    dlg = PreTestDialog(
        profile=prof,
        vision=vision,
        overlay=win.overlay,
        counter_store=win.attempt_counters,
        parent=win,
    )
    dlg.recalibrate_full_profile_requested.connect(
        lambda: win._open_full_calibration(
            preset_name=prof.name,
            console_id=prof.console,
            existing_path=prof_path,
            is_general=prof.is_general,
        )
    )
    vision._poll_once()
    assert stats["opens"] == 1 and stats["stops"] == 0

    # 2) Prueba Previa -> Calibración completa
    dlg._render_status(
        dlg.controller.submit_neutral_check(
            NeutralCompatibilityResult(True, 0.2, 1.8, "OK"), now_s=0.0
        )
    )
    dlg._on_manual_fail_attempt()
    dlg._on_manual_fail_attempt()
    dlg.btn_recal_full.click()
    app.processEvents()
    assert win.stack.currentWidget() is win.calibration_view
    assert stats["opens"] == 1 and stats["stops"] == 0

    # 3) Calibración -> Recalibrar 1 botón
    win._on_recalibrate_single_button(prof, prof_path, "A")
    app.processEvents()
    assert win.stack.currentWidget() is win.calibration_view
    assert stats["opens"] == 1 and stats["stops"] == 0

    # 4) Recalibrar 1 botón -> Menú Juegos -> Diagnóstico -> Menú Juegos
    win._navigate("games")
    assert win.stack.currentWidget() is win.games_view
    assert vision.is_running() is True
    assert vision._recognition_enabled is False
    assert stats["opens"] == 1 and stats["stops"] == 0

    win._navigate("diagnostics")
    win._on_diagnostics_live_tester_toggled(True)
    win._navigate("games")
    assert stats["opens"] == 1 and stats["stops"] == 0
    assert errors == []

    # 5) Solo al cerrar la app se detiene la cámara (1 cierre total)
    win.close()
    assert stats["opens"] == 1
    assert stats["stops"] == 1
    assert vision.is_running() is False
    db.close()


def test_windows_camera_backend_fallback_dshow_msmf_default(monkeypatch: pytest.MonkeyPatch):
    """Verifica el orden exacto de fallback en Windows: CAP_DSHOW -> CAP_MSMF -> default."""
    import cv2
    import recognition.pipeline as pipeline_mod

    monkeypatch.setattr(pipeline_mod.platform, "system", lambda: "Windows")

    attempted: list[tuple[int, object]] = []
    released_handles: list[object] = []

    class _MockCap:
        def __init__(self, idx: int, backend: object, should_open: bool) -> None:
            self.idx = idx
            self.backend = backend
            self._opened = should_open

        def isOpened(self) -> bool:
            return self._opened

        def release(self) -> None:
            self._opened = False
            released_handles.append(self.backend)

    # Caso 1: CAP_DSHOW falla, CAP_MSMF falla -> abre correctamente con backend por defecto (None)
    def _fake_vc_default(*args):
        idx = args[0]
        backend = args[1] if len(args) > 1 else None
        attempted.append((idx, backend))
        return _MockCap(idx, backend, should_open=(backend is None))

    monkeypatch.setattr(pipeline_mod.cv2, "VideoCapture", _fake_vc_default)
    prov = pipeline_mod.MediaPipeFaceProvider(
        pipeline_mod.CaptureConfig(open_retries=0, open_retry_delay_s=0.0)
    )
    cap = prov._open_camera(0)
    assert cap is not None and cap.isOpened() is True
    assert attempted == [(0, cv2.CAP_DSHOW), (0, cv2.CAP_MSMF), (0, None)]
    assert released_handles == [cv2.CAP_DSHOW, cv2.CAP_MSMF]

    # Caso 2: CAP_DSHOW falla -> CAP_MSMF abre directamente sin llegar al default
    attempted.clear()
    released_handles.clear()

    def _fake_vc_msmf(*args):
        idx = args[0]
        backend = args[1] if len(args) > 1 else None
        attempted.append((idx, backend))
        return _MockCap(idx, backend, should_open=(backend == cv2.CAP_MSMF))

    monkeypatch.setattr(pipeline_mod.cv2, "VideoCapture", _fake_vc_msmf)
    cap2 = prov._open_camera(0)
    assert cap2 is not None and cap2.isOpened() is True
    assert attempted == [(0, cv2.CAP_DSHOW), (0, cv2.CAP_MSMF)]
    assert released_handles == [cv2.CAP_DSHOW]
