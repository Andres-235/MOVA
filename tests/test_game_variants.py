"""Pruebas de infraestructura de variantes de sesión («Estándar» / «Extendido»).

Cubre:
1. Variante inicial `"standard"` sin persistencia entre ejecuciones.
2. Interruptor accesible en Control cuadrado (`>= 44 px`, foco por Tab, sin modal).
3. Propagación global a `BaseMiniGame`, `GameHostWindow`/`GameHostWidget` y píldora
   `Extendido` en `GameLibraryCard`.
4. Compatibilidad hacia atrás con registros antiguos sin `variant` (JSON y SQLite/PostgreSQL).
5. Cálculo y consulta de récords separados por `(juego, variante)`.
6. Filtrado dinámico en `StatsView` (`Todas` | `Estándar` | `Extendido`).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel

from database.connection import (
    POSTGRES_SCHEMA_STATEMENTS,
    SQLITE_SCHEMA_STATEMENTS,
    DatabaseManager,
)
from database.repository import MovaRepository
from games import MINIGAME_CATALOG, ScoreStore, SnakeGame
from games.base import (
    GAME_VARIANT_EXTENDED,
    GAME_VARIANT_STANDARD,
    get_session_game_variant,
    reset_session_game_variant,
    set_session_game_variant,
)
from games.host_widget import GameHostWidget, GameHostWindow
from recognition.interfaces import FaceProvider
from ui.games_view import GamesView
from ui.library_view import GameLibraryCard
from ui.main_window import MainWindow
from ui.stats_view import StatsView
from ui.theme.layout import COLORS, DARK_COLORS, LIGHT_COLORS
from ui.vision_service import VisionService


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


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture(autouse=True)
def _reset_variant_between_tests():
    reset_session_game_variant()
    yield
    reset_session_game_variant()


def _close_window(win: MainWindow, qapp: QApplication) -> None:
    try:
        win.overlay.force_close()
        win.overlay.deleteLater()
    except Exception:
        pass
    win.close()
    win.deleteLater()
    win.db_manager.close()
    qapp.processEvents()


def _make_window(tmp_path: Path) -> MainWindow:
    db = DatabaseManager(
        database_url="",
        sqlite_path=tmp_path / "mova_variants.db",
        load_env=False,
    )
    repo = MovaRepository(db)
    win = MainWindow(
        calibrations_dir=tmp_path / "calibrations",
        score_store=ScoreStore(path=tmp_path / "scores.json"),
        vision_service=VisionService(
            provider_factory=_NoOpFaceProvider, use_real_sendinput=False
        ),
        db_manager=db,
        repository=repo,
        run_startup_check=False,
        probe_camera_on_startup=False,
    )
    return win


# ---------------------------------------------------------------------------
# 1. Variante inicial `"standard"` sin persistencia entre sesiones
# ---------------------------------------------------------------------------


def test_initial_variant_is_standard_and_not_persisted_between_sessions(
    qapp, tmp_path: Path
):
    win1 = _make_window(tmp_path)
    try:
        assert win1.get_game_variant() == GAME_VARIANT_STANDARD
        assert get_session_game_variant() == GAME_VARIANT_STANDARD
        assert win1.games_view.btn_variant_standard.isChecked()
        assert not win1.games_view.btn_variant_extended.isChecked()

        # Selector accesible en Control cuadrado: >= 44 px y navegable con Tab
        assert win1.games_view.btn_variant_standard.minimumHeight() >= 44
        assert win1.games_view.btn_variant_extended.minimumHeight() >= 44
        assert win1.games_view.btn_variant_standard.focusPolicy() & Qt.TabFocus
        assert win1.games_view.btn_variant_extended.focusPolicy() & Qt.TabFocus

        # Alternar a Extendido sin modal de confirmación
        win1.games_view.btn_variant_extended.click()
        assert win1.get_game_variant() == GAME_VARIANT_EXTENDED
        assert get_session_game_variant() == GAME_VARIANT_EXTENDED
        assert win1.games_view.btn_variant_extended.isChecked()
        assert not win1.games_view.btn_variant_standard.isChecked()

        # Verificar que NO se persistió ninguna clave de variante en app_session
        rows = win1.db_manager.fetchall("SELECT key, value FROM app_session")
        assert all("variant" not in str(k).lower() for k, _ in rows)
    finally:
        _close_window(win1, qapp)

    # Nueva sesión/instancia sobre los mismos archivos: siempre arranca en "standard"
    win2 = _make_window(tmp_path)
    try:
        assert win2.get_game_variant() == GAME_VARIANT_STANDARD
        assert get_session_game_variant() == GAME_VARIANT_STANDARD
        assert win2.games_view.btn_variant_standard.isChecked()
        assert not win2.games_view.btn_variant_extended.isChecked()
    finally:
        _close_window(win2, qapp)


# ---------------------------------------------------------------------------
# 2. Propagación a BaseMiniGame, GameHostWidget/GameHostWindow y MainWindow
# ---------------------------------------------------------------------------


def test_minigames_and_host_receive_variant_with_identical_rules(qapp, tmp_path: Path):
    assert GameHostWidget is GameHostWindow

    for desc in MINIGAME_CATALOG:
        g_std = desc.factory()
        g_ext = desc.factory(variant="extended")
        assert g_std.variant == GAME_VARIANT_STANDARD
        assert g_ext.variant == GAME_VARIANT_EXTENDED
        assert g_std.score_key == g_ext.score_key

    store = ScoreStore(path=tmp_path / "scores.json")
    store.record_session("snake", 80, profile_name="default", variant="standard")
    store.record_session("snake", 210, profile_name="default", variant="extended")

    host_std = GameHostWidget(
        game=SnakeGame(variant="standard"),
        mode="sin_gestos",
        profile_name="default",
        score_store=store,
        variant="standard",
    )
    assert host_std.variant == "standard"
    assert host_std.lbl_best.text() == "Récord: 80"
    host_std.close()
    host_std.deleteLater()

    host_ext = GameHostWidget(
        game=SnakeGame(variant="extended"),
        mode="sin_gestos",
        profile_name="default",
        score_store=store,
        variant="extended",
    )
    assert host_ext.variant == "extended"
    assert host_ext.lbl_best.text() == "Récord: 210"
    host_ext.game.score = 260
    host_ext.close()
    host_ext.deleteLater()
    qapp.processEvents()

    # Al cerrar en Extendido no sobrescribe el récord de Estándar
    assert store.get_high_score("snake", profile_name="default", variant="standard") == 80
    assert store.get_high_score("snake", profile_name="default", variant="extended") == 260


def test_main_window_launch_propagates_session_variant(qapp, tmp_path: Path):
    win = _make_window(tmp_path)
    try:
        win.set_no_gestures_mode(True)
        win.set_game_variant("extended")
        win._launch_minigame("snake", with_gestures=False)
        host = win._active_game_window
        assert host is not None
        assert host.variant == "extended"
        assert host.game.variant == "extended"
        host.game.score = 175
        host.close()
        host.deleteLater()
        qapp.processEvents()

        assert (
            win.score_store.get_high_score(
                "snake", profile_name=win._active_account.account_id, variant="extended"
            )
            == 175
        )
        assert (
            win.score_store.get_high_score(
                "snake", profile_name=win._active_account.account_id, variant="standard"
            )
            == 0
        )
        rec_ext = win.repository.get_game_score(
            win._active_user.id, "prototipo", "snake", variant="extended"
        )
        rec_std = win.repository.get_game_score(
            win._active_user.id, "prototipo", "snake", variant="standard"
        )
        assert rec_ext is not None and rec_ext.high_score == 175
        assert rec_std is None
    finally:
        _close_window(win, qapp)


# ---------------------------------------------------------------------------
# 3. Píldora «Extendido» en GameLibraryCard
# ---------------------------------------------------------------------------


def test_game_library_card_variant_chip_updates_dynamically(qapp):
    minigame_card = GameLibraryCard(
        console_id="prototipo",
        game_id="snake",
        title="La culebrita (Snake)",
        status_label="Probado y aprobado",
        status_kind="ok",
    )
    rom_card = GameLibraryCard(
        console_id="nes",
        game_id="rom:super_mario",
        title="Super Mario",
        status_label="Probado y aprobado",
        status_kind="ok",
    )

    assert minigame_card._lbl_variant_chip.text() == "Extendido"
    assert minigame_card._lbl_variant_chip.isHidden()
    assert rom_card._lbl_variant_chip.isHidden()

    set_session_game_variant("extended")
    assert not minigame_card._lbl_variant_chip.isHidden()
    assert rom_card._lbl_variant_chip.isHidden()

    # Verificar compatibilidad con ambos temas (Claro y Oscuro)
    prev_colors = dict(COLORS)
    try:
        COLORS.update(LIGHT_COLORS)
        minigame_card.apply_theme()
        assert LIGHT_COLORS["accent"] in minigame_card._lbl_variant_chip.styleSheet()
        COLORS.update(DARK_COLORS)
        minigame_card.apply_theme()
        assert DARK_COLORS["accent"] in minigame_card._lbl_variant_chip.styleSheet()
    finally:
        COLORS.update(prev_colors)

    set_session_game_variant("standard")
    assert minigame_card._lbl_variant_chip.isHidden()
    assert rom_card._lbl_variant_chip.isHidden()
    minigame_card.deleteLater()
    rom_card.deleteLater()
    qapp.processEvents()


# ---------------------------------------------------------------------------
# 4. Compatibilidad hacia atrás (JSON y SQLite / PostgreSQL)
# ---------------------------------------------------------------------------


def test_legacy_json_records_without_variant_default_to_standard(tmp_path: Path):
    scores_path = tmp_path / "scores.json"
    legacy_payload = {
        "profiles": {
            "ana": {
                "snake": {
                    "best_score": 120,
                    "sessions_gestos": 2,
                    "sessions_sin_gestos": 1,
                    "duration_s": 90.0,
                    "gesture_counts": {"Sonrisa": 4},
                    "played_at": "2026-01-10T10:00:00+00:00",
                }
            }
        },
        "history": [
            {
                "profile_name": "ana",
                "game_key": "snake",
                "score": 120,
                "mode": "gestos",
                "duration_s": 90.0,
                "gesture_counts": {"Sonrisa": 4},
                "played_at": "2026-01-10T10:00:00+00:00",
            }
        ],
    }
    scores_path.write_text(json.dumps(legacy_payload), encoding="utf-8")

    store = ScoreStore(path=scores_path)
    assert store.get_high_score("snake", profile_name="ana") == 120
    assert store.get_high_score("snake", profile_name="ana", variant="standard") == 120
    assert store.get_high_score("snake", profile_name="ana", variant="extended") == 0

    hist_std = store.get_history(profile_name="ana", variant="standard")
    assert len(hist_std) == 1
    assert hist_std[0]["variant"] == "standard"
    assert store.get_history(profile_name="ana", variant="extended") == []

    # Registrar una partida en Extendido NO altera el récord heredado de Estándar
    best_ext = store.record_session(
        "snake",
        350,
        mode="gestos",
        profile_name="ana",
        duration_s=150.0,
        gesture_counts={"Guiño": 7},
        variant="extended",
    )
    assert best_ext == 350
    assert store.get_high_score("snake", profile_name="ana", variant="standard") == 120
    assert store.get_high_score("snake", profile_name="ana", variant="extended") == 350


def test_legacy_sqlite_migration_and_sql_schema_defaults_to_standard(tmp_path: Path):
    # Esquemas SQLite y PostgreSQL declaran la columna variant DEFAULT 'standard'
    pg_ddl = "\n".join(POSTGRES_SCHEMA_STATEMENTS)
    sq_ddl = "\n".join(SQLITE_SCHEMA_STATEMENTS)
    assert "variant TEXT NOT NULL DEFAULT 'standard'" in pg_ddl
    assert "variant TEXT NOT NULL DEFAULT 'standard'" in sq_ddl

    # Crear BD SQLite antigua sin columna `variant` y con UNIQUE(user_id, console, game_id)
    legacy_db = tmp_path / "legacy_mova.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            display_name TEXT NOT NULL,
            password_hash TEXT NOT NULL DEFAULT '',
            is_guest INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            last_login TEXT
        );
        CREATE TABLE game_scores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            console TEXT NOT NULL,
            game_id TEXT NOT NULL,
            high_score INTEGER NOT NULL DEFAULT 0,
            play_count INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            UNIQUE (user_id, console, game_id)
        );
        INSERT INTO users (id, username, display_name, password_hash, is_guest, created_at)
        VALUES (1, 'ana', 'Ana', '', 1, '2026-01-01T00:00:00Z');
        INSERT INTO game_scores (user_id, console, game_id, high_score, play_count, updated_at)
        VALUES (1, 'prototipo', 'snake', 150, 3, '2026-01-01T00:00:00Z');
        """
    )
    conn.commit()
    conn.close()

    # Al abrir con DatabaseManager, migra automáticamente sin pérdida
    db = DatabaseManager(database_url="", sqlite_path=legacy_db, load_env=False)
    try:
        repo = MovaRepository(db)
        std_rec = repo.get_game_score(1, "prototipo", "snake", variant="standard")
        assert std_rec is not None
        assert std_rec.variant == "standard"
        assert std_rec.high_score == 150
        assert std_rec.play_count == 3

        assert repo.get_game_score(1, "prototipo", "snake", variant="extended") is None

        # Guardar Extendido para el mismo (user_id, console, game_id) sin sobrescribir Estándar
        ext_rec = repo.record_game_score(1, "prototipo", "snake", 420, variant="extended")
        assert ext_rec.variant == "extended"
        assert ext_rec.high_score == 420
        assert ext_rec.play_count == 1

        std_after = repo.get_game_score(1, "prototipo", "snake", variant="standard")
        assert std_after is not None
        assert std_after.high_score == 150
        assert std_after.play_count == 3

        assert len(repo.list_game_scores(1)) == 2
        assert len(repo.list_game_scores(1, variant="standard")) == 1
        assert len(repo.list_game_scores(1, variant="extended")) == 1
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 5. Récords separados por (juego, variante)
# ---------------------------------------------------------------------------


def test_records_are_separated_by_game_and_variant(tmp_path: Path):
    store = ScoreStore(path=tmp_path / "scores.json")

    store.record_session("snake", 100, profile_name="luis", variant="standard")
    store.record_session("snake", 500, profile_name="luis", variant="extended")
    store.record_session("snake", 90, profile_name="luis", variant="standard")
    store.record_session("pong", 5, profile_name="luis", variant="standard")
    store.record_session("pong", 9, profile_name="luis", variant="extended")

    assert store.get_high_score("snake", profile_name="luis", variant="standard") == 100
    assert store.get_high_score("snake", profile_name="luis", variant="extended") == 500
    assert store.get_high_score("pong", profile_name="luis", variant="standard") == 5
    assert store.get_high_score("pong", profile_name="luis", variant="extended") == 9

    # El historial guarda explícitamente `variant` en cada partida
    hist = store.get_history(profile_name="luis")
    assert [h["variant"] for h in hist] == [
        "standard",
        "extended",
        "standard",
        "standard",
        "extended",
    ]


# ---------------------------------------------------------------------------
# 6. Filtrado dinámico en Estadísticas (Todas | Estándar | Extendido)
# ---------------------------------------------------------------------------


def _collect_most_played_rows(stats_view: StatsView) -> list[tuple[str, str, str]]:
    """Devuelve lista de `(titulo, subtitulo, tiempo)` en la sección «Más jugados»."""
    out: list[tuple[str, str, str]] = []
    for _row, _border, lbl_title, lbl_sub, lbl_time, _has_dur in stats_view._row_refs:
        out.append((lbl_title.text(), lbl_sub.text(), lbl_time.text()))
    return out


def test_stats_view_filters_all_metrics_by_variant(qapp, tmp_path: Path):
    store = ScoreStore(path=tmp_path / "scores.json")

    # Estándar: Snake 2 partidas (1 gestos, 1 sin gestos), 120 s (2 min), récord 100
    store.record_session(
        "snake",
        100,
        mode="gestos",
        profile_name="sofia",
        duration_s=60.0,
        gesture_counts={"Sonrisa": 6},
        variant="standard",
    )
    store.record_session(
        "snake",
        70,
        mode="sin_gestos",
        profile_name="sofia",
        duration_s=60.0,
        variant="standard",
    )

    # Extendido: Snake 1 partida (300 s = 5 min, récord 450) + Pong 1 partida (60 s = 1 min, récord 5)
    store.record_session(
        "snake",
        450,
        mode="gestos",
        profile_name="sofia",
        duration_s=300.0,
        gesture_counts={"Guiño": 9},
        variant="extended",
    )
    store.record_session(
        "pong",
        5,
        mode="gestos",
        profile_name="sofia",
        duration_s=60.0,
        gesture_counts={"Guiño": 2},
        variant="extended",
    )

    view = StatsView(score_store=store)
    view.set_context("sofia")

    # Por defecto: Todas
    assert view.get_variant_filter() == "all"
    assert view.btn_filter_all.isChecked()
    assert view.lbl_kpi_playtime.text() == "8 min"
    assert view.lbl_kpi_sessions.text() == "4"
    assert view.lbl_kpi_games.text() == "2"
    assert view.lbl_kpi_nogest.text() == "1"
    rows_all = _collect_most_played_rows(view)
    assert len(rows_all) == 2
    assert rows_all[0][0] == "La culebrita (Snake)"
    assert "3 partidas" in rows_all[0][1]
    assert "Récord: 450" in rows_all[0][1]
    assert rows_all[0][2] == "7 min"

    # Filtro Estándar
    view.btn_filter_standard.click()
    assert view.get_variant_filter() == "standard"
    assert view.lbl_kpi_playtime.text() == "2 min"
    assert view.lbl_kpi_sessions.text() == "2"
    assert view.lbl_kpi_games.text() == "1"
    assert view.lbl_kpi_nogest.text() == "1"
    assert view.lbl_kpi_top_gesture.text() == "Sonrisa"
    rows_std = _collect_most_played_rows(view)
    assert len(rows_std) == 1
    assert rows_std[0][0] == "La culebrita (Snake)"
    assert "2 partidas" in rows_std[0][1]
    assert "Récord: 100" in rows_std[0][1]
    assert rows_std[0][2] == "2 min"

    # Filtro Extendido
    view.btn_filter_extended.click()
    assert view.get_variant_filter() == "extended"
    assert view.lbl_kpi_playtime.text() == "6 min"
    assert view.lbl_kpi_sessions.text() == "2"
    assert view.lbl_kpi_games.text() == "2"
    assert view.lbl_kpi_nogest.text() == "0"
    assert view.lbl_kpi_top_gesture.text() == "Guiño"
    rows_ext = _collect_most_played_rows(view)
    assert len(rows_ext) == 2
    assert rows_ext[0][0] == "La culebrita (Snake)"
    assert "1 partida" in rows_ext[0][1]
    assert "Récord: 450" in rows_ext[0][1]
    assert rows_ext[0][2] == "5 min"
    assert rows_ext[1][0] == "Pong"
    assert "Récord: 5" in rows_ext[1][1]
    assert rows_ext[1][2] == "1 min"

    # Cambio de tema Claro/Oscuro preserva el filtro y estilos COLORS[...]
    prev_colors = dict(COLORS)
    try:
        COLORS.update(LIGHT_COLORS)
        view.apply_theme()
        assert LIGHT_COLORS["accent"] in view.btn_filter_extended.styleSheet()
        COLORS.update(DARK_COLORS)
        view.apply_theme()
        assert DARK_COLORS["accent"] in view.btn_filter_extended.styleSheet()
    finally:
        COLORS.update(prev_colors)
    assert view.get_variant_filter() == "extended"
    view.deleteLater()
    qapp.processEvents()


# ---------------------------------------------------------------------------
# 7. Refinamiento visual del selector y cambio de tema instantáneo (< 200 ms)
# ---------------------------------------------------------------------------


def test_segmented_selectors_compact_proportions_and_radii(qapp, tmp_path: Path):
    win = _make_window(tmp_path)
    try:
        seg = win.games_view.variant_segment
        assert 40 <= seg.height() <= 44 or 40 <= seg.maximumHeight() <= 44
        assert "border-radius: 10px" in seg.styleSheet()
        assert "border-radius: 8px" in win.games_view.btn_variant_standard.styleSheet()
        assert "border-radius: 8px" in win.games_view.btn_variant_extended.styleSheet()

        sf = win.stats_view._variant_filter_frame
        assert 40 <= sf.maximumHeight() <= 44
        assert "border-radius: 10px" in sf.styleSheet()
        assert "border-radius: 8px" in win.stats_view.btn_filter_all.styleSheet()
        assert "border-radius: 8px" in win.stats_view.btn_filter_standard.styleSheet()
        assert "border-radius: 8px" in win.stats_view.btn_filter_extended.styleSheet()
    finally:
        _close_window(win, qapp)


def test_lazy_theme_switching_marks_background_views_dirty_and_applies_on_entry(
    qapp, tmp_path: Path
):
    import time

    win = _make_window(tmp_path)
    try:
        # Asegurar vista activa en Ajustes
        win._navigate("settings")
        assert win.stack.currentWidget() is win.settings_view

        # Medir cambio de tema a claro y luego a oscuro
        t0 = time.perf_counter()
        win.apply_theme_mode("light", persist=False)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert elapsed_ms < 200.0

        # La vista activa queda limpia; las vistas en segundo plano quedan marcadas dirty
        assert getattr(win.settings_view, "_theme_dirty", False) is False
        assert getattr(win.games_view, "_theme_dirty", False) is True
        assert getattr(win.stats_view, "_theme_dirty", False) is True
        assert getattr(win.home_view, "_theme_dirty", False) is True

        # Al entrar a Control cuadrado, ejecuta apply_theme() y limpia _theme_dirty
        win._navigate("games")
        assert getattr(win.games_view, "_theme_dirty", False) is False
        assert LIGHT_COLORS["accent"] in win.games_view.btn_variant_standard.styleSheet()
        # Estadísticas sigue dirty hasta que el usuario entre en ella
        assert getattr(win.stats_view, "_theme_dirty", False) is True

        win._navigate("stats")
        assert getattr(win.stats_view, "_theme_dirty", False) is False
        assert LIGHT_COLORS["accent"] in win.stats_view.btn_filter_all.styleSheet()
    finally:
        win.apply_theme_mode("dark", persist=False)
        _close_window(win, qapp)


# ---------------------------------------------------------------------------
# 8. Piloto Snake Estándar vs. Extendido (menú interno, pausa y manzana dorada)
# ---------------------------------------------------------------------------


def test_snake_standard_keeps_classic_board_direct_start_and_simple_pause():
    import random
    from games.base import GameEvent

    rng = random.Random(42)
    game = SnakeGame(variant="standard", rng=rng)
    assert game.variant == GAME_VARIANT_STANDARD
    assert (game.cols, game.rows) == (20, 15)
    assert game.in_internal_menu is False
    assert game.is_menu_active() is False
    assert game.paused is False
    assert game.golden_food is None

    # Pausa simple: Start pausa y Start despausa (R10.17), flechas no abren menú
    game.handle_event(GameEvent("press", "Start"))
    assert game.paused is True
    assert game.is_pause_menu_active() is False
    game.handle_event(GameEvent("press", "Abajo"))
    game.handle_event(GameEvent("press", "Start"))
    assert game.paused is False
    assert game.in_internal_menu is False

    # Comer 6 manzanas normales en estándar: siempre +10 y nunca genera manzana dorada
    for i in range(6):
        hx, hy = game.snake[0]
        dx, dy = game.direction
        nx, ny = hx + dx, hy + dy
        if not (0 <= nx < game.cols and 0 <= ny < game.rows):
            game.direction = (-dx, -dy)
            nx, ny = hx - dx, hy - dy
        game.food = (nx, ny)
        game.step()
        assert game.score == (i + 1) * 10
        assert game.golden_food is None


def test_snake_extended_menu_navigation_pause_and_golden_apple(qapp):
    import random
    from PySide6.QtGui import QImage, QPainter
    from games.base import GameEvent

    rng = random.Random(7)
    game = SnakeGame(variant="extended", rng=rng, hold_confirm_ms=500)
    assert game.variant == GAME_VARIANT_EXTENDED
    assert game.in_internal_menu is True
    assert game.is_menu_active() is True
    opts = game.get_internal_menu_options()
    assert [o.id for o in opts] == ["classic", "wide", "large"]

    # Navegar con flechas y confirmar "Amplio (26×18)" con teclado (Enter)
    assert game.get_active_menu_index() == 0
    game.handle_event(GameEvent("press", "Abajo"))
    assert game.get_active_menu_index() == 1
    game.handle_event(GameEvent("press", "Enter"))
    assert game.in_internal_menu is False
    assert (game.cols, game.rows) == (26, 18)
    assert game.session_metadata["board_size"] == "26x18"
    assert game.session_metadata["mode"] == "wide_26x18"

    # Abrir pausa extendida (3 opciones), elegir "Cambiar modo / tamaño" manteniendo A
    game.handle_event(GameEvent("press", "Start"))
    assert game.paused is True
    assert game.is_pause_menu_active() is True
    pause_opts = game.get_pause_menu_options()
    assert [o.id for o in pause_opts] == ["resume", "change_mode", "restart"]
    game.handle_event(GameEvent("press", "Abajo"))  # -> change_mode
    assert game.get_active_menu_index() == 1
    game.handle_event(GameEvent("press", "A"))
    game.update(0.25)  # 250 ms < 500 ms -> todavía no confirma
    assert game.paused is True
    assert game.in_internal_menu is False
    game.update(0.30)  # 550 ms >= 500 ms -> confirma y vuelve al menú de tamaños
    assert game.paused is False
    assert game.in_internal_menu is True
    game.handle_event(GameEvent("release", "A"))

    # Elegir "Grande (32×22)" confirmando con set_hold_state (gesto mantenido A)
    game.handle_event(GameEvent("press", "Abajo"))  # 1 -> 2 (large)
    assert game.get_active_menu_index() == 2
    game.set_hold_state("A", 250, hold_confirm_ms=500)
    assert game.in_internal_menu is True
    game.set_hold_state("A", 500, hold_confirm_ms=500)
    assert game.in_internal_menu is False
    assert (game.cols, game.rows) == (32, 22)
    assert game.session_metadata["board_size"] == "32x22"
    assert game.session_metadata["mode"] == "large_32x22"

    # Comer 4–5 manzanas normales hasta que aparezca la manzana dorada
    for _ in range(5):
        hx, hy = game.snake[0]
        game.food = (hx + 1, hy)
        game.direction = (1, 0)
        game.step()
        if game.golden_food is not None:
            break
    assert game.golden_food is not None
    assert 8.5 <= game.golden_food_timer_s <= 9.5

    # Dibujar tablero con manzana dorada + anillo sin errores
    img = QImage(640, 480, QImage.Format_ARGB32)
    painter = QPainter(img)
    game.draw(painter, 640, 480)
    painter.end()

    # Comer la manzana dorada suma +40 puntos y crece +2 segmentos
    score_before = game.score
    len_before = len(game.snake)
    hx, hy = game.snake[0]
    game.golden_food = (hx + 1, hy)
    game.food = (0, 0)
    game.direction = (1, 0)
    game.step()
    assert game.score == score_before + 40
    assert len(game.snake) == len_before + 2
    assert game.golden_food is None

    # Verificar que si una manzana dorada expira, desaparece sin penalizar
    game.golden_food = (2, 2)
    game.golden_food_timer_s = 0.2
    score_pre_exp = game.score
    game.update(0.25)
    assert game.golden_food is None
    assert game.score == score_pre_exp
    assert game.game_over is False

    # Probar opción "Reiniciar partida" desde pausa extendida con Espacio
    game.handle_event(GameEvent("press", "Start"))
    game.handle_event(GameEvent("press", "Abajo"))  # change_mode
    game.handle_event(GameEvent("press", "Abajo"))  # restart
    game.handle_event(GameEvent("press", "Espacio"))
    assert game.paused is False
    assert game.in_internal_menu is False
    assert game.score == 0
    assert (game.cols, game.rows) == (32, 22)
