"""Pruebas automatizadas de la Fase 2 de MOVA:
- Validador automático de calidad de imagen (iluminación 45–225 y nitidez Laplaciana >= 25).
- Diagnóstico automático de entorno local (C4 #1).
- Protección de sobrescritura de perfiles, renombrado y eliminación.
- Prueba previa obligatoria de 2 intentos con anti-reinicio (R8.1–R8.10, DP-05).
- Lógica base de los 5 minijuegos propios (Snake, 2048, Pong, Sokoban y Tres en raya 600 ms).
- Verificación de widgets PySide6 (Ventana flotante always-on-top y MainWindow sin cámara).
"""

from __future__ import annotations

import os
import random
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from core.platform import PlatformRequirements, run_environment_check
from games import (
    MINIGAME_CATALOG,
    SOKOBAN_LEVELS,
    Game2048,
    GameEvent,
    PongGame,
    ScoreStore,
    SnakeGame,
    SokobanGame,
    TicTacToeGame,
)
from input.manager import ActionState
from recognition.features import FEATURE_DIM
from recognition.neutral import NeutralCompatibilityResult, NeutralReference
from recognition.quality import (
    ImageQualityConfig,
    QualityIssue,
    compute_brightness,
    compute_sharpness,
    evaluate_frame_quality,
    evaluate_frames_quality,
)
from recognition.storage import (
    CalibrationProfile,
    build_button_entry,
    calibration_exists,
    delete_calibration,
    rename_calibration,
    save_calibration,
    update_button_label_in_file,
)
from ui.pretest.controller import (
    AttemptCounterStore,
    PreTestConfig,
    PreTestController,
    PreTestPhase,
)


def _make_textured_frame(mean_level: int = 128, contrast: int = 45) -> np.ndarray:
    """Genera un fotograma BGR sintético con brillo y nitidez controlados."""
    h, w = 240, 320
    yy, xx = np.mgrid[0:h, 0:w]
    checker = (((xx // 8) + (yy // 8)) % 2).astype(np.float32) * 2.0 - 1.0
    gray = np.clip(mean_level + checker * contrast, 0, 255).astype(np.uint8)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def _make_dummy_profile(name: str = "perfil_test") -> CalibrationProfile:
    neutral = NeutralReference(
        raw_vector=[0.0] * FEATURE_DIM,
        spread=[0.01] * FEATURE_DIM,
        sample_count=40,
    )
    vec = [0.0] * FEATURE_DIM
    vec[3] = 2.0
    return CalibrationProfile(
        name=name,
        console="prototipo",
        neutral=neutral,
        buttons={
            "Arriba": build_button_entry([vec] * 8, "Subir cejas"),
            "A": build_button_entry([vec] * 8, "Abrir la boca"),
        },
    )


# ---------------------------------------------------------------------------
# 1. Validador de calidad de imagen: iluminación (45–225) y nitidez (>= 25)
# ---------------------------------------------------------------------------


def test_image_quality_rejects_dark_overexposed_and_blurry_frames():
    cfg = ImageQualityConfig(min_brightness=45.0, max_brightness=225.0, min_sharpness=25.0)

    # Demasiado oscuro (< 45)
    dark = _make_textured_frame(mean_level=20, contrast=10)
    res_dark = evaluate_frame_quality(dark, config=cfg)
    assert res_dark.ok is False
    assert res_dark.lighting_ok is False
    assert res_dark.brightness < 45.0
    assert QualityIssue.TOO_DARK in res_dark.issues

    # Sobreexpuesto / contraluz (> 225)
    bright = _make_textured_frame(mean_level=242, contrast=8)
    res_bright = evaluate_frame_quality(bright, config=cfg)
    assert res_bright.ok is False
    assert res_bright.lighting_ok is False
    assert res_bright.brightness > 225.0
    assert QualityIssue.OVEREXPOSED in res_bright.issues

    # Borroso / obstruido (varianza Laplaciana < 25, brillo correcto ~120)
    flat_blurry = np.full((240, 320, 3), 120, dtype=np.uint8)
    res_blur = evaluate_frame_quality(flat_blurry, config=cfg)
    assert res_blur.ok is False
    assert res_blur.lighting_ok is True
    assert res_blur.sharpness_ok is False
    assert res_blur.sharpness < 25.0
    assert QualityIssue.BLURRY in res_blur.issues

    # Imagen vacía / None
    res_none = evaluate_frame_quality(None, config=cfg)
    assert res_none.ok is False
    assert QualityIssue.INVALID_FRAME in res_none.issues


def test_image_quality_accepts_standard_webcam_and_crisp_frames():
    cfg = ImageQualityConfig(min_brightness=45.0, max_brightness=225.0, min_sharpness=25.0)

    # Fotograma bien iluminado y nítido
    crisp = _make_textured_frame(mean_level=130, contrast=40)
    res_crisp = evaluate_frame_quality(crisp, config=cfg)
    assert res_crisp.ok is True
    assert 45.0 <= res_crisp.brightness <= 225.0
    assert res_crisp.sharpness >= 25.0
    assert res_crisp.issues == ()

    # Cámara web integrada estándar con suavizado moderado (nitidez >= 25)
    soft_webcam = cv2.GaussianBlur(crisp, (5, 5), 1.0)
    sharp_val = compute_sharpness(soft_webcam)
    assert sharp_val >= 25.0
    assert 45.0 <= compute_brightness(soft_webcam) <= 225.0
    res_web = evaluate_frame_quality(soft_webcam, config=cfg)
    assert res_web.ok is True

    # Evaluación por ráfaga
    batch = evaluate_frames_quality([soft_webcam, crisp, soft_webcam], config=cfg)
    assert batch.ok is True


def test_environment_diagnostic_degrades_gracefully_without_camera_or_model(tmp_path: Path):
    missing_model = tmp_path / "missing_face_landmarker.task"
    report = run_environment_check(
        requirements=PlatformRequirements(model_path=missing_model),
        probe_camera=False,
    )
    assert report.model_available is False
    assert report.camera_available is False
    assert report.gestures_ready is False
    assert "Jugar sin gestos" in report.summary_banner()


# ---------------------------------------------------------------------------
# 2. Protección de nombres de perfil y operaciones CRUD (R4.4, R4.12, R4.13)
# ---------------------------------------------------------------------------


def test_profile_overwrite_protection_rename_and_delete(tmp_path: Path):
    prof = _make_dummy_profile("perfil_unico")
    assert calibration_exists("perfil_unico", directory=tmp_path) is False

    path = save_calibration(prof, directory=tmp_path, overwrite=False)
    assert path.exists()
    assert calibration_exists("perfil_unico", directory=tmp_path) is True

    # Con overwrite=False NO permite sobrescribir silenciosamente
    with pytest.raises(FileExistsError):
        save_calibration(prof, directory=tmp_path, overwrite=False)

    # Con overwrite=True (tras confirmación explícita del diálogo) sí sobrescribe
    prof.sensitivity = 0.70
    save_calibration(prof, directory=tmp_path, overwrite=True)

    # Crear segundo perfil y validar unicidad en renombrado
    prof2 = _make_dummy_profile("otro_perfil")
    path2 = save_calibration(prof2, directory=tmp_path, overwrite=False)
    with pytest.raises(FileExistsError):
        rename_calibration(path2, "perfil_unico", overwrite=False)

    renamed = rename_calibration(path2, "perfil_renombrado", overwrite=False)
    assert renamed.exists()
    assert not path2.exists()

    # Editar etiqueta B5.3 sin recalibrar
    updated = update_button_label_in_file(renamed, "A", "Sonrisa grande")
    assert updated.buttons["A"]["label"] == "Sonrisa grande"

    # Eliminar
    delete_calibration(renamed)
    assert not renamed.exists()


# ---------------------------------------------------------------------------
# 3. Prueba previa obligatoria de 2 intentos y anti-reinicio (R8.1–R8.10)
# ---------------------------------------------------------------------------


def test_pretest_requires_neutral_and_two_successful_activations():
    store = AttemptCounterStore()
    cfg = PreTestConfig(
        max_attempts_per_button=2,
        attempt_timeout_s=5.0,
        recognized_flash_s=0.5,
        min_successful_activations=2,
    )
    ctrl = PreTestController(
        profile_name="p1",
        buttons=[("Arriba", "Subir cejas"), ("A", "Abrir boca")],
        counter_store=store,
        config=cfg,
        require_neutral_check=True,
    )
    assert ctrl.phase == PreTestPhase.CHECKING_NEUTRAL

    # Referencia neutral incompatible -> se detiene sin sobrescribir (R6.9)
    bad_neutral = NeutralCompatibilityResult(False, 3.2, 1.8, "Incompatible")
    st_bad = ctrl.submit_neutral_check(bad_neutral, now_s=0.0)
    assert st_bad.phase == PreTestPhase.NEUTRAL_INCOMPATIBLE

    # Con referencia compatible avanza al botón 1
    ctrl2 = PreTestController(
        profile_name="p1",
        buttons=[("Arriba", "Subir cejas"), ("A", "Abrir boca")],
        counter_store=store,
        config=cfg,
        require_neutral_check=True,
    )
    ok_neutral = NeutralCompatibilityResult(True, 0.3, 1.8, "OK")
    st = ctrl2.submit_neutral_check(ok_neutral, now_s=1.0)
    assert st.phase == PreTestPhase.WAITING_GESTURE
    assert st.current_button == "Arriba"

    # Activación exitosa #1 ("Arriba") -> flash verde "¡Reconocido!" (R8.9)
    st = ctrl2.feed(ActionState(active_buttons=("Arriba",), face_detected=True), now_s=1.5)
    assert st.phase == PreTestPhase.RECOGNIZED_FLASH
    assert st.successful_activations == 1

    # Tras flash pasa al botón 2 ("A")
    st = ctrl2.feed(ActionState(active_buttons=(), face_detected=True), now_s=2.1)
    assert st.phase == PreTestPhase.WAITING_GESTURE
    assert st.current_button == "A"

    # Activación exitosa #2 ("A") -> flash -> APROBADO sin resumen (R8.7)
    st = ctrl2.feed(ActionState(active_buttons=("A",), face_detected=True), now_s=2.5)
    assert st.phase == PreTestPhase.RECOGNIZED_FLASH
    assert st.successful_activations == 2

    st = ctrl2.feed(ActionState(active_buttons=(), face_detected=True), now_s=3.2)
    assert st.phase == PreTestPhase.APPROVED


def test_pretest_two_attempt_limit_and_no_reset_on_reopen_r8_6():
    store = AttemptCounterStore()
    cfg = PreTestConfig(max_attempts_per_button=2, attempt_timeout_s=3.0, recognized_flash_s=0.2)

    # Sesión 1: falla 1 intento en "Arriba" por tiempo y el usuario cierra la prueba
    ctrl1 = PreTestController(
        profile_name="p2",
        buttons=[("Arriba", "Subir cejas"), ("A", "Abrir boca")],
        counter_store=store,
        config=cfg,
        require_neutral_check=False,
    )
    ctrl1.feed(ActionState(active_buttons=(), face_detected=True), now_s=0.0)
    st1 = ctrl1.feed(ActionState(active_buttons=(), face_detected=True), now_s=3.1)
    assert st1.phase == PreTestPhase.WAITING_GESTURE
    assert st1.attempts_used == 1

    # Sesión 2 (reabrir pantalla): el contador NO se reinició (R8.6), sigue en 1/2
    ctrl2 = PreTestController(
        profile_name="p2",
        buttons=[("Arriba", "Subir cejas"), ("A", "Abrir boca")],
        counter_store=store,
        config=cfg,
        require_neutral_check=False,
    )
    assert ctrl2.status(now_s=10.0).attempts_used == 1
    # Un solo fallo más completa 2/2 -> FAILED ofreciendo recalibrar "Arriba" (R8.10, DP-05)
    st2 = ctrl2.register_failed_attempt(now_s=11.0)
    assert st2.phase == PreTestPhase.FAILED
    assert st2.failed_button == "Arriba"
    assert "Arriba" in st2.message

    # Recalibrar "Arriba" limpia su contador
    store.clear_button("p2", "Arriba")
    assert store.get("p2", "Arriba") == 0


# ---------------------------------------------------------------------------
# 4. Lógica base de los 5 minijuegos propios (Parte F)
# ---------------------------------------------------------------------------


def test_minigame_catalog_has_exact_5_games():
    ids = [d.id for d in MINIGAME_CATALOG]
    assert ids == ["snake", "game_2048", "pong", "sokoban", "tictactoe"]


def test_snake_movement_eating_no_reverse_pause_and_gameover():
    game = SnakeGame(cols=10, rows=10, step_interval_s=0.2, rng=random.Random(7))
    hx, hy = game.snake[0]
    # Intentar giro ilegal de 180° hacia la izquierda (iba hacia derecha)
    game.handle_event(GameEvent("press", "Izquierda"))
    game.step()
    assert game.snake[0] == (hx + 1, hy)

    # Colocar comida justo delante y comerla
    nx, ny = game.snake[0]
    game.food = (nx + 1, ny)
    prev_len = len(game.snake)
    game.step()
    assert game.score == 10
    assert len(game.snake) == prev_len + 1

    # Pausa con Start bloquea avance
    game.handle_event(GameEvent("press", "Start"))
    assert game.paused is True
    pos_paused = game.snake[0]
    game.update(1.0)
    assert game.snake[0] == pos_paused
    game.handle_event(GameEvent("press", "Start"))
    assert game.paused is False

    # Avanzar hasta chocar con el borde derecho -> game_over
    for _ in range(15):
        game.step()
        if game.game_over:
            break
    assert game.game_over is True

    # A reinicia
    game.handle_event(GameEvent("press", "A"))
    assert game.game_over is False
    assert game.score == 0


def test_2048_merge_scoring_noop_and_gameover():
    game = Game2048(size=4, rng=random.Random(3))
    game.grid = [
        [2, 2, 2, 2],
        [4, 0, 4, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ]
    game.score = 0
    changed = game.move("Izquierda")
    assert changed is True
    # [2,2,2,2] -> [4,4,0,0] (+8) y [4,0,4,0] -> [8,0,0,0] (+8) => +16 puntos
    assert game.grid[0][:2] == [4, 4]
    assert game.grid[1][0] == 8
    assert game.score == 16

    # Tablero bloqueado -> game_over
    game.grid = [
        [2, 4, 2, 4],
        [4, 2, 4, 2],
        [2, 4, 2, 4],
        [4, 2, 4, 2],
    ]
    assert game.can_move() is False
    assert game.move("Arriba") is False


def test_pong_serve_paddle_movement_scoring_and_pause():
    game = PongGame(winning_score=2)
    assert game.waiting_serve is True
    game.handle_event(GameEvent("press", "A"))
    assert game.waiting_serve is False
    assert game.ball_vx != 0.0

    # Mover paleta hacia arriba sosteniendo Arriba
    y0 = game.player_y
    game.handle_event(GameEvent("press", "Arriba"))
    game.update(0.05)
    assert game.player_y < y0
    game.handle_event(GameEvent("release", "Arriba"))

    # Pausa con Start congela pelota
    bx0 = game.ball_x
    game.handle_event(GameEvent("press", "Start"))
    assert game.paused is True
    game.update(0.05)
    assert game.ball_x == bx0
    game.handle_event(GameEvent("press", "Start"))

    # Simular punto del jugador
    game.ball_x = 1.01
    game.ball_vx = 0.5
    game.update(0.05)
    assert game.player_score == 1
    assert game.score == 10


def test_sokoban_push_box_solve_level_and_reset():
    game = SokobanGame()
    assert game.level_index == 0
    # Nivel 1: "# @$. #" -> un paso a la derecha empuja caja sobre objetivo y supera nivel 1
    moved = game.move_player("Derecha")
    assert moved is True
    assert game.levels_completed == 1
    assert game.level_index == 1
    assert game.score == 100

    # Bloqueo por muro y reinicio de nivel con A
    start_pos = game.player
    game.handle_event(GameEvent("press", "Derecha"))
    assert game.player != start_pos
    game.handle_event(GameEvent("press", "A"))
    assert game.player == start_pos


def test_tictactoe_cursor_and_600ms_hold_confirmation_and_cpu():
    game = TicTacToeGame(hold_confirm_ms=600, cpu_delay_s=0.2, rng=random.Random(11))
    assert (game.cursor_row, game.cursor_col) == (1, 1)

    # Mover cursor con flechas NO coloca ninguna ficha (F.4)
    game.handle_event(GameEvent("press", "Arriba"))
    game.handle_event(GameEvent("press", "Izquierda"))
    assert (game.cursor_row, game.cursor_col) == (0, 0)
    assert game.board[0][0] == ""

    # Mantener A menos de 600 ms (400 ms) y soltar -> CANCELA sin colocar nada
    game.handle_event(GameEvent("press", "A"))
    game.update(0.40)
    assert 0.5 < game.hold_progress < 0.8
    game.handle_event(GameEvent("release", "A"))
    assert game.hold_progress == 0.0
    assert game.board[0][0] == ""

    # Mantener A durante >= 600 ms -> coloca 'X' sin mover el cursor (F.4)
    game.handle_event(GameEvent("press", "A"))
    game.update(0.30)
    assert game.board[0][0] == ""
    game.update(0.35)  # total 650 ms >= 600 ms
    assert game.board[0][0] == "X"
    assert (game.cursor_row, game.cursor_col) == (0, 0)
    assert game.turn == "O"

    # Tras pausa de turno, CPU básica coloca una ficha 'O' automáticamente (F.6.1)
    game.update(0.25)
    o_count = sum(cell == "O" for row in game.board for cell in row)
    assert o_count == 1
    assert game.turn == "X"


def test_score_store_separates_gestures_and_no_gestures_modes(tmp_path: Path):
    store = ScoreStore(path=tmp_path / "scores.json")
    assert store.record_session("snake", 40, mode="gestos", profile_name="ana") == 40
    assert store.record_session("snake", 90, mode="sin_gestos", profile_name="ana") == 90
    summary = store.get_summary("ana")["snake"]
    assert summary["best_score"] == 90
    assert summary["sessions_gestos"] == 1
    assert summary["sessions_sin_gestos"] == 1


# ---------------------------------------------------------------------------
# 5. Smoke tests de widgets PySide6 (Overlay always-on-top y MainWindow)
# ---------------------------------------------------------------------------


def _get_qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    return app


def test_floating_overlay_flags_lock_and_rendering():
    _get_qapp()
    from PySide6.QtCore import Qt

    from ui.floating_overlay import FloatingCameraOverlay
    from ui.theme.layout import LAYOUT

    overlay = FloatingCameraOverlay(initial_sensitivity=0.60)
    flags = overlay.windowFlags()
    assert bool(flags & Qt.WindowStaysOnTopHint)
    assert bool(flags & Qt.FramelessWindowHint)
    assert overlay.width() == LAYOUT.overlay_width
    assert overlay.height() == LAYOUT.overlay_height

    # R10.7: bloqueado durante partida no se cierra manualmente
    overlay.locked_for_game = True
    overlay.show()
    overlay.close()
    assert overlay.isVisible() is True

    # Actualización con 3 botones simultáneos + hold 600 ms + pérdida de rostro
    frame = _make_textured_frame()
    state = ActionState(
        active_buttons=("Arriba", "Derecha", "A"),
        hold_durations_ms={"A": 420},
        hold_progress={"A": 0.7},
        face_detected=True,
    )
    overlay.update_view(frame, None, state, hold_target_ms=600)
    overlay.update_view(frame, None, ActionState(face_detected=False), hold_target_ms=600)

    # Cierre controlado al terminar partida (R10.10)
    overlay.force_close()
    assert overlay.isVisible() is False


def test_main_window_auto_enables_no_gestures_when_camera_not_available(tmp_path: Path):
    _get_qapp()
    from ui.main_window import MainWindow
    from ui.vision_service import VisionService

    vision = VisionService(use_real_sendinput=False)
    win = MainWindow(
        calibrations_dir=tmp_path,
        run_startup_check=True,
        probe_camera_on_startup=False,
        vision_service=vision,
        score_store=ScoreStore(path=tmp_path / "scores.json"),
    )
    # Al no haber cámara disponible, activa automáticamente «Jugar sin gestos»
    assert win._no_gestures_mode is True
    assert win.games_view.chk_no_gestures.isChecked() is True
    assert win.settings_view.chk_no_gestures.isChecked() is True
    assert win.games_view.lbl_no_gestures_inline.isHidden() is False
    win.close()


def test_all_five_minigames_render_cleanly_with_qpainter():
    _get_qapp()
    from PySide6.QtGui import QPainter, QPixmap

    for desc in MINIGAME_CATALOG:
        game = desc.factory()
        pix = QPixmap(640, 480)
        painter = QPainter(pix)
        game.draw(painter, 640, 480)
        # También verificar dibujo en estado pausado
        game.paused = True
        game.draw(painter, 640, 480)
        painter.end()
        assert not pix.isNull()


def test_c1_layer_decoupling_no_ui_imports_in_core_engine():
    """Verifica Parte C1: `recognition/` e `input/` no importan UI; `games/` no importa `recognition`."""
    root = Path(__file__).resolve().parent.parent
    for pkg in ("recognition", "input"):
        for py_file in (root / pkg).glob("*.py"):
            src = py_file.read_text(encoding="utf-8")
            assert "PySide6" not in src, f"{py_file} acoplado a PySide6"
            assert "from ui" not in src and "import ui" not in src, f"{py_file} acoplado a ui/"

    for py_file in (root / "games").glob("*.py"):
        src = py_file.read_text(encoding="utf-8")
        assert "from recognition" not in src and "import recognition" not in src, (
            f"{py_file} violaría R9.8 importando recognition/"
        )


def test_mediapipe_lazy_import_resolution_with_pyside6():
    """Verifica que `concurrent.futures` y `FaceLandmarker` funcionen con PySide6 cargado."""
    _get_qapp()
    import concurrent.futures

    from mediapipe.tasks.python import BaseOptions, vision

    from recognition.pipeline import DEFAULT_MODEL_PATH, ensure_mediapipe_runtime_ready

    ensure_mediapipe_runtime_ready()
    assert callable(concurrent.futures.ThreadPoolExecutor)
    assert callable(concurrent.futures.ProcessPoolExecutor)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(lambda: 42).result(timeout=2.0) == 42

    # Verificar creación real de FaceLandmarker junto a PySide6 (donde ocurría SerialDispatcher lazy_import)
    if DEFAULT_MODEL_PATH.exists():
        opts = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_buffer=DEFAULT_MODEL_PATH.read_bytes()),
            running_mode=vision.RunningMode.IMAGE,
            num_faces=1,
        )
        lm = vision.FaceLandmarker.create_from_options(opts)
        lm.close()


def test_all_10_sokoban_levels_are_solvable_and_progressive():
    """Verifica con BFS que los 10 niveles de Sokoban tienen solución válida y progresiva."""
    from collections import deque

    assert len(SOKOBAN_LEVELS) == 10
    dirs = (
        ("Arriba", 0, -1),
        ("Abajo", 0, 1),
        ("Izquierda", -1, 0),
        ("Derecha", 1, 0),
    )

    def _solve_bfs(raw: tuple[str, ...]) -> list[str]:
        walls: set[tuple[int, int]] = set()
        goals: set[tuple[int, int]] = set()
        boxes: set[tuple[int, int]] = set()
        player: tuple[int, int] | None = None
        for y, row in enumerate(raw):
            for x, ch in enumerate(row):
                if ch == "#":
                    walls.add((x, y))
                elif ch == ".":
                    goals.add((x, y))
                elif ch == "$":
                    boxes.add((x, y))
                elif ch == "*":
                    boxes.add((x, y))
                    goals.add((x, y))
                elif ch == "@":
                    player = (x, y)
                elif ch == "+":
                    player = (x, y)
                    goals.add((x, y))
        assert player is not None and len(boxes) == len(goals) and len(boxes) >= 1

        def _corner_deadlock(bx: int, by: int) -> bool:
            if (bx, by) in goals:
                return False
            vert = (bx, by - 1) in walls or (bx, by + 1) in walls
            horiz = (bx - 1, by) in walls or (bx + 1, by) in walls
            return vert and horiz

        start = (player, frozenset(boxes))
        queue: deque[tuple[tuple[tuple[int, int], frozenset[tuple[int, int]]], list[str]]] = deque(
            [(start, [])]
        )
        visited = {start}
        while queue:
            (px, py), bset = queue[0][0]
            state, path = queue.popleft()
            (px, py), bset = state
            if goals.issubset(bset):
                return path
            for name, dx, dy in dirs:
                nx, ny = px + dx, py + dy
                if (nx, ny) in walls:
                    continue
                if (nx, ny) in bset:
                    bx, by = nx + dx, ny + dy
                    if (bx, by) in walls or (bx, by) in bset or _corner_deadlock(bx, by):
                        continue
                    nb = (bset - {(nx, ny)}) | {(bx, by)}
                else:
                    nb = bset
                nxt = ((nx, ny), nb)
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append((nxt, path + [name]))
        raise AssertionError("Nivel de Sokoban sin solución.")

    solutions = [_solve_bfs(lvl) for lvl in SOKOBAN_LEVELS]
    lengths = [len(sol) for sol in solutions]
    assert all(n >= 1 for n in lengths)
    # Dificultad progresiva: el nivel final exige sustancialmente más pasos que el inicial
    assert lengths[0] < lengths[4] < lengths[-1]

    # Reproducir las 10 soluciones en SokobanGame real y verificar victoria completa
    game = SokobanGame()
    for idx, sol in enumerate(solutions):
        assert game.level_index == idx
        for move_dir in sol:
            assert game.move_player(move_dir) is True
    assert game.levels_completed == 10
    assert game.game_over is True
    assert game.score == 1000


def test_pong_cpu_is_fair_with_reaction_delay_deadzone_and_beatable():
    """Verifica el balance de IA de Pong: velocidad reducida, retardo, zona muerta y ganable."""
    game = PongGame(winning_score=3, rng=random.Random(123))
    # CPU significativamente más lenta que el jugador
    assert game.cpu_speed < game.paddle_speed * 0.6

    # 1) Retardo de reacción al cambiar la pelota hacia la CPU
    game.waiting_serve = False
    game.cpu_y = 0.25
    game.ball_x = 0.35
    game.ball_y = 0.80
    game.ball_vx = 0.65
    game.ball_vy = 0.0
    game._ball_was_heading_to_cpu = False
    game.update(0.04)  # Primer frame tras cambio de dirección: retardo activo
    assert game.cpu_y == pytest.approx(0.25)

    # 2) Zona muerta: si la pelota está casi alineada con la paleta, la CPU no vibra
    game._cpu_reaction_timer_s = 0.0
    game._cpu_target_offset = 0.0
    game.cpu_y = 0.50
    game.ball_y = 0.53  # diferencia 0.03 < cpu_deadzone (0.065)
    game.update(0.05)
    assert game.cpu_y == pytest.approx(0.50)

    # 3) Un tiro rápido angulado hacia la esquina opuesta logra anotar contra la CPU
    game.cpu_y = 0.20
    game.ball_x = 0.45
    game.ball_y = 0.85
    game.ball_vx = 0.88
    game.ball_vy = 0.05
    game._ball_was_heading_to_cpu = False
    for _ in range(40):
        game.update(0.025)
        if game.player_score > 0:
            break
    assert game.player_score == 1


def test_snake_and_sokoban_upgraded_visual_rendering_all_directions():
    """Verifica el renderizado estilizado de Snake (4 direcciones + lengua) y Sokoban (retro)."""
    _get_qapp()
    from PySide6.QtGui import QPainter, QPixmap

    snake = SnakeGame(rng=random.Random(5))
    pix = QPixmap(640, 480)
    for d in ("Derecha", "Abajo", "Izquierda", "Arriba"):
        snake.handle_event(GameEvent("press", d))
        snake.update(0.25)
        p = QPainter(pix)
        snake.draw(p, 640, 480)
        p.end()
    snake.game_over = True
    p = QPainter(pix)
    snake.draw(p, 640, 480)
    p.end()

    soko = SokobanGame()
    soko.update(0.2)
    soko.handle_event(GameEvent("press", "Arriba"))
    assert soko.facing == (0, -1)
    # Colocar una caja sobre objetivo para ejercitar el render dorado/verde brillante
    goal_pos = next(iter(soko.goals))
    soko.boxes.add(goal_pos)
    p = QPainter(pix)
    soko.draw(p, 640, 480)
    p.end()
    assert not pix.isNull()



