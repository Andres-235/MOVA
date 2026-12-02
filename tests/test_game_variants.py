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

        # Selector accesible en Control cuadrado: contenedor >= 44 px (botones internos 40 px) y navegable con Tab
        assert win1.games_view.variant_segment.minimumHeight() >= 44
        assert win1.games_view.btn_variant_standard.minimumHeight() == 40
        assert win1.games_view.btn_variant_extended.minimumHeight() == 40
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
        assert "border-radius: 22px" in seg.styleSheet()
        assert "border-radius: 20px" in win.games_view.btn_variant_standard.styleSheet()
        assert "border-radius: 20px" in win.games_view.btn_variant_extended.styleSheet()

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

    # Probar opción "Reiniciar partida" desde pausa extendida con flanco + doble confirmación «¿Seguro?»
    game.handle_event(GameEvent("press", "Start"))
    game.handle_event(GameEvent("release", "Start"))
    game.handle_event(GameEvent("press", "Abajo"))  # 0 -> 1 (change_mode)
    game.handle_event(GameEvent("release", "Abajo"))
    game.update(0.45)
    game.handle_event(GameEvent("press", "Abajo"))  # 1 -> 2 (restart)
    game.handle_event(GameEvent("release", "Abajo"))
    assert game.get_active_menu_index() == 2
    game.handle_event(GameEvent("press", "Espacio"))
    game.handle_event(GameEvent("release", "Espacio"))
    assert game.is_restart_confirm_active() is True
    assert game.get_active_menu_index() == 0  # Foco inicial en "No"
    game.update(0.45)
    game.handle_event(GameEvent("press", "Abajo"))  # No (0) -> Sí (1)
    game.handle_event(GameEvent("release", "Abajo"))
    assert game.get_active_menu_index() == 1
    game.handle_event(GameEvent("press", "Espacio"))
    game.handle_event(GameEvent("release", "Espacio"))
    assert game.paused is False
    assert game.in_internal_menu is False
    assert game.is_restart_confirm_active() is False
    assert game.score == 0
    assert (game.cols, game.rows) == (32, 22)


# ---------------------------------------------------------------------------
# 9. Gestos en pausa extendida, enfriamiento 400 ms, guarda de A, confirmación
#    doble de reinicio y selector en píldora
# ---------------------------------------------------------------------------


def test_paused_gesture_routing_allows_extended_menu_and_blocks_standard(
    qapp, tmp_path: Path
):
    from input.manager import ActionManager, ActionManagerConfig
    from input.sendinput_sink import DryRunInputSink
    from recognition.interfaces import ClassificationResult

    def _run_gesture_frame(
        mgr: ActionManager,
        host: GameHostWindow,
        scores: dict[str, float],
        ts_ms: int,
    ):
        state = mgr.update(
            ClassificationResult(scores=scores, in_deadzone=False),
            face_detected=True,
            now_ms=ts_ms,
        )
        for btn in state.newly_pressed:
            host.canvas.dispatch_button("press", btn)
        for btn in state.newly_released:
            host.canvas.dispatch_button("release", btn)
        return state

    cfg = ActionManagerConfig(
        sensitivity_threshold=0.5,
        debounce_frames=1,
        release_debounce_frames=1,
        hold_confirm_ms=400,
    )

    # --- Variante Estándar: R10.17 intacto (pausa bloquea ↑, ↓ y A; solo pasa Start) ---
    sink_std = DryRunInputSink()
    mgr_std = ActionManager(sink=sink_std, config=cfg)
    game_std = SnakeGame(variant="standard")
    host_std = GameHostWindow(
        game=game_std,
        mode="gestos",
        score_store=ScoreStore(path=tmp_path / "scores_std.json"),
        hold_confirm_ms=400,
        on_pause_changed=mgr_std.set_paused,
        variant="standard",
    )
    try:
        # Pausar con Start
        _run_gesture_frame(mgr_std, host_std, {"Start": 0.9}, 100)
        _run_gesture_frame(mgr_std, host_std, {}, 150)
        assert game_std.paused is True
        assert game_std.is_pause_menu_active() is False
        assert mgr_std.paused is True

        # Intentar gestos ↑, ↓ y A estando pausado en estándar: descartados por ActionManager (R10.17)
        st_down = _run_gesture_frame(mgr_std, host_std, {"Abajo": 0.95}, 300)
        st_up = _run_gesture_frame(mgr_std, host_std, {"Arriba": 0.95}, 400)
        st_a = _run_gesture_frame(mgr_std, host_std, {"A": 0.95}, 500)
        assert st_down.newly_pressed == ()
        assert st_up.newly_pressed == ()
        assert st_a.newly_pressed == ()
        assert game_std.paused is True

        # Solo Start despausa
        st_start = _run_gesture_frame(mgr_std, host_std, {"Start": 0.95}, 700)
        assert "Start" in st_start.newly_pressed
        assert game_std.paused is False
        assert mgr_std.paused is False
    finally:
        host_std.close()
        host_std.deleteLater()
        qapp.processEvents()

    # --- Variante Extendido: el servicio de visión NO bloquea ↑, ↓ ni A en pausa navegable ---
    sink_ext = DryRunInputSink()
    mgr_ext = ActionManager(sink=sink_ext, config=cfg)
    game_ext = SnakeGame(variant="extended", hold_confirm_ms=400)
    # Salir del menú interno para entrar en partida activa
    game_ext.close_internal_menu()
    host_ext = GameHostWindow(
        game=game_ext,
        mode="gestos",
        score_store=ScoreStore(path=tmp_path / "scores_ext.json"),
        hold_confirm_ms=400,
        on_pause_changed=mgr_ext.set_paused,
        variant="extended",
    )
    try:
        # Pausar con Start
        _run_gesture_frame(mgr_ext, host_ext, {"Start": 0.9}, 100)
        _run_gesture_frame(mgr_ext, host_ext, {}, 150)
        assert game_ext.paused is True
        assert game_ext.is_pause_menu_active() is True
        assert mgr_ext.paused is False
        assert game_ext.get_active_menu_index() == 0

        # Gesto ↓ mueve la selección del menú de pausa (0 -> 1)
        st_down = _run_gesture_frame(mgr_ext, host_ext, {"Abajo": 0.95}, 300)
        assert "Abajo" in st_down.newly_pressed
        assert game_ext.get_active_menu_index() == 1
        _run_gesture_frame(mgr_ext, host_ext, {}, 350)

        # Esperar >= 400 ms y gesto ↑ vuelve a 0 (Continuar partida)
        game_ext.update(0.45)
        st_up = _run_gesture_frame(mgr_ext, host_ext, {"Arriba": 0.95}, 850)
        assert "Arriba" in st_up.newly_pressed
        assert game_ext.get_active_menu_index() == 0
        _run_gesture_frame(mgr_ext, host_ext, {}, 900)

        # Mantener gesto A confirma "Continuar partida"
        st_a = _run_gesture_frame(mgr_ext, host_ext, {"A": 0.95}, 1000)
        assert "A" in st_a.newly_pressed
        game_ext.update(0.45)
        assert game_ext.paused is False
        _run_gesture_frame(mgr_ext, host_ext, {}, 1500)

        # Start sigue reanudando directamente incluso estando sobre otra opción
        _run_gesture_frame(mgr_ext, host_ext, {"Start": 0.95}, 1600)
        _run_gesture_frame(mgr_ext, host_ext, {}, 1650)
        assert game_ext.paused is True
        _run_gesture_frame(mgr_ext, host_ext, {"Abajo": 0.95}, 1700)
        _run_gesture_frame(mgr_ext, host_ext, {}, 1750)
        assert game_ext.get_active_menu_index() == 1
        _run_gesture_frame(mgr_ext, host_ext, {"Start": 0.95}, 1850)
        assert game_ext.paused is False
        assert game_ext.in_internal_menu is False
    finally:
        host_ext.close()
        host_ext.deleteLater()
        qapp.processEvents()


def test_extended_pause_edge_navigation_and_400ms_cooldown():
    from games.base import GameEvent

    game = SnakeGame(variant="extended", hold_confirm_ms=500)
    game.close_internal_menu()
    game.handle_event(GameEvent("press", "Start"))
    assert game.is_pause_menu_active() is True
    assert game.get_active_menu_index() == 0

    # Gesto mantenido (múltiples press sin release) mueve SOLO una opción aunque pase tiempo
    game.handle_event(GameEvent("press", "Abajo"))
    assert game.get_active_menu_index() == 1
    game.update(0.50)
    game.handle_event(GameEvent("press", "Abajo"))
    game.handle_event(GameEvent("press", "Abajo"))
    assert game.get_active_menu_index() == 1

    # Soltar y volver a activar antes de 400 ms desde el último paso NO mueve
    game.handle_event(GameEvent("release", "Abajo"))
    # Nuevo paso tras >= 400 ms sí mueve (1 -> 2)
    game.handle_event(GameEvent("press", "Abajo"))
    assert game.get_active_menu_index() == 2
    game.handle_event(GameEvent("release", "Abajo"))

    # Intento a los 200 ms (< 400 ms): bloqueado por enfriamiento
    game.update(0.20)
    game.handle_event(GameEvent("press", "Abajo"))
    assert game.get_active_menu_index() == 2
    game.handle_event(GameEvent("release", "Abajo"))

    # Intento al completar 420 ms (>= 400 ms): avanza exactamente una opción (2 -> 0)
    game.update(0.22)
    game.handle_event(GameEvent("press", "Abajo"))
    assert game.get_active_menu_index() == 0
    game.handle_event(GameEvent("release", "Abajo"))

    # Igual con Arriba: < 400 ms bloqueado, >= 400 ms retrocede una opción (0 -> 2)
    game.update(0.30)
    game.handle_event(GameEvent("press", "Arriba"))
    assert game.get_active_menu_index() == 0
    game.handle_event(GameEvent("release", "Arriba"))
    game.update(0.15)
    game.handle_event(GameEvent("press", "Arriba"))
    assert game.get_active_menu_index() == 2


def test_extended_pause_a_guard_on_open_and_after_exit():
    from games.base import GameEvent
    from games.tictactoe import TicTacToeGame

    game = TicTacToeGame(variant="extended", hold_confirm_ms=500)
    game.close_internal_menu()
    assert game.paused is False

    # Mantener A ANTES de abrir el menú de pausa
    game.handle_event(GameEvent("press", "A"))
    game.handle_event(GameEvent("press", "Start"))
    assert game.is_pause_menu_active() is True
    assert game.get_active_menu_index() == 0  # Continuar partida

    # Aunque pase > hold_confirm_ms y lleguen ticks/set_hold_state, NO confirma sin soltar A
    game.update(0.80)
    game.set_hold_state("A", 900, hold_confirm_ms=500)
    assert game.paused is True
    assert game._menu_hold_progress == 0.0

    # Soltar A y volver a mantenerla ahora sí confirma "Continuar partida"
    game.handle_event(GameEvent("release", "A"))
    game.handle_event(GameEvent("press", "A"))
    game.update(0.25)
    assert game.paused is True
    game.update(0.30)
    assert game.paused is False

    # Al salir del menú mientras A sigue presionada, A queda ignorada dentro del juego hasta soltarla
    game.handle_event(GameEvent("press", "A"))
    game.set_hold_state("A", 900, hold_confirm_ms=500)
    game.update(0.80)
    assert all(cell == "" for row in game.board for cell in row)

    # Tras soltar A y volver a mantenerla, ya actúa con normalidad dentro del juego
    game.handle_event(GameEvent("release", "A"))
    game.handle_event(GameEvent("press", "A"))
    game.set_hold_state("A", 600, hold_confirm_ms=500)
    game.update(0.10)
    assert any(cell == "X" for row in game.board for cell in row)


def test_extended_pause_restart_requires_double_confirmation(qapp):
    from PySide6.QtGui import QImage, QPainter
    from games.base import GameEvent

    game = SnakeGame(variant="extended", hold_confirm_ms=400)
    game.close_internal_menu()
    game.score = 120

    # Abrir pausa y navegar hasta "Reiniciar partida" respetando flanco y >= 400 ms
    game.handle_event(GameEvent("press", "Start"))
    assert game.is_pause_menu_active() is True
    game.handle_event(GameEvent("press", "Abajo"))  # 0 -> 1 (change_mode)
    game.handle_event(GameEvent("release", "Abajo"))
    game.update(0.45)
    game.handle_event(GameEvent("press", "Abajo"))  # 1 -> 2 (restart)
    game.handle_event(GameEvent("release", "Abajo"))
    assert game.get_active_menu_index() == 2

    # Confirmar "Reiniciar partida" manteniendo A abre "¿Seguro?" (No / Sí, foco en No)
    game.handle_event(GameEvent("press", "A"))
    game.update(0.45)
    assert game.paused is True
    assert game.score == 120
    assert game.is_restart_confirm_active() is True
    confirm_opts = game.get_pause_menu_options()
    assert [(o.id, o.label) for o in confirm_opts] == [("no", "No"), ("yes", "Sí")]
    assert game.get_active_menu_index() == 0  # Foco inicial en No

    # Seguir manteniendo A al entrar en "¿Seguro?" NO confirma "No" hasta soltarla
    game.update(0.60)
    assert game.is_restart_confirm_active() is True

    # Dibujar la tarjeta "¿Seguro?" sin errores
    img = QImage(640, 480, QImage.Format_ARGB32)
    painter = QPainter(img)
    game.draw(painter, 640, 480)
    painter.end()

    # Confirmar "No" vuelve al menú de pausa sin reiniciar
    game.handle_event(GameEvent("release", "A"))
    game.handle_event(GameEvent("press", "A"))
    game.update(0.45)
    assert game.is_restart_confirm_active() is False
    assert game.paused is True
    assert game.score == 120

    # Volver a elegir "Reiniciar partida", mover a "Sí" y confirmar con A -> reinicia
    game.handle_event(GameEvent("release", "A"))
    game.handle_event(GameEvent("press", "A"))
    game.update(0.45)
    assert game.is_restart_confirm_active() is True
    assert game.get_active_menu_index() == 0
    game.handle_event(GameEvent("release", "A"))

    game.handle_event(GameEvent("press", "Abajo"))  # No (0) -> Sí (1)
    game.handle_event(GameEvent("release", "Abajo"))
    assert game.get_active_menu_index() == 1
    game.handle_event(GameEvent("press", "A"))
    game.update(0.45)
    assert game.paused is False
    assert game.is_restart_confirm_active() is False
    assert game.score == 0


def test_variant_pill_selector_geometry_focus_and_help_layout(qapp, tmp_path: Path):
    from PySide6.QtWidgets import QSizePolicy, QVBoxLayout

    win = _make_window(tmp_path)
    try:
        gv = win.games_view
        seg = gv.variant_segment
        assert seg.height() == 44 or seg.maximumHeight() == 44
        assert seg.sizePolicy().horizontalPolicy() in (
            QSizePolicy.Fixed,
            QSizePolicy.Maximum,
        )
        assert seg.layout().spacing() == 0
        margins = seg.layout().contentsMargins()
        assert (margins.left(), margins.top(), margins.right(), margins.bottom()) == (2, 2, 2, 2)
        assert "border-radius: 22px" in seg.styleSheet()

        seg.layout().activate()
        for btn in (gv.btn_variant_standard, gv.btn_variant_extended):
            assert btn.focusPolicy() == Qt.FocusPolicy.TabFocus
            assert btn.minimumHeight() == 40
            assert btn.maximumHeight() == 40
            assert "border-radius: 20px" in btn.styleSheet()
            top_gap = btn.geometry().top()
            bottom_gap = seg.height() - (btn.geometry().bottom() + 1)
            assert top_gap == bottom_gap

        # Texto de ayuda debajo del selector con wordWrap activado
        assert isinstance(gv.variant_bar.layout(), QVBoxLayout)
        assert gv.lbl_variant_help.wordWrap() is True

        # Verificar preservación en temas Claro y Oscuro usando COLORS[...]
        prev_colors = dict(COLORS)
        try:
            COLORS.update(LIGHT_COLORS)
            gv.apply_theme()
            assert LIGHT_COLORS["accent"] in gv.btn_variant_standard.styleSheet()
            assert "border-radius: 22px" in seg.styleSheet()
            COLORS.update(DARK_COLORS)
            gv.apply_theme()
            assert DARK_COLORS["accent"] in gv.btn_variant_standard.styleSheet()
            assert "border-radius: 22px" in seg.styleSheet()
        finally:
            COLORS.update(prev_colors)
    finally:
        _close_window(win, qapp)


def test_snake_extended_persists_peak_session_score_after_loss_restart_and_close(
    qapp, tmp_path: Path
):
    import random
    from games.base import GameEvent

    # 1) GameHostWindow + ScoreStore directo: anotar, perder/reiniciar y cerrar
    store = ScoreStore(path=tmp_path / "scores_peak.json")
    game = SnakeGame(variant="extended", rng=random.Random(11))
    game.close_internal_menu()
    host = GameHostWindow(
        game=game,
        mode="sin_gestos",
        profile_name="elena",
        score_store=store,
        variant="extended",
    )
    closed_events: list[tuple[str, int, str]] = []
    host.game_closed.connect(lambda k, s, m: closed_events.append((k, s, m)))
    try:
        # Comer 3 manzanas normales (+30) y 1 manzana dorada (+40) => 70 pts
        for _ in range(3):
            hx, hy = game.snake[0]
            game.food = (hx + 1, hy)
            game.direction = (1, 0)
            game.step()
        hx, hy = game.snake[0]
        game.golden_food = (hx + 1, hy)
        game.golden_food_timer_s = 5.0
        game.food = (0, 0)
        game.direction = (1, 0)
        game.step()
        assert game.score == 70
        assert game.best_session_score == 70

        # Chocar contra el borde derecho para provocar game_over
        game.direction = (1, 0)
        while not game.game_over:
            game.step()
        assert game.game_over is True

        # Reiniciar con A (pone game.score en 0) y anotar menos puntos (10) antes de reiniciar otra vez
        game.handle_event(GameEvent("press", "A"))
        assert game.game_over is False
        assert game.score == 0
        assert game.best_session_score == 70

        hx, hy = game.snake[0]
        game.food = (hx + 1, hy)
        game.direction = (1, 0)
        game.step()
        assert game.score == 10

        host._reset_game()
        assert game.score == 0
        assert host.best_session_score == 70
    finally:
        host.close()
        host.deleteLater()
        qapp.processEvents()

    assert closed_events == [("snake", 70, "sin_gestos")]
    assert store.get_high_score("snake", profile_name="elena", variant="extended") == 70
    assert store.get_high_score("snake", profile_name="elena", variant="standard") == 0
    hist_ext = store.get_history(profile_name="elena", variant="extended")
    assert len(hist_ext) == 1
    assert hist_ext[0]["score"] == 70

    # 2) Flujo completo con MainWindow (ScoreStore + SQLite)
    win = _make_window(tmp_path / "mw")
    try:
        win.set_no_gestures_mode(True)
        win.set_game_variant("extended")
        win._launch_minigame("snake", with_gestures=False)
        mw_host = win._active_game_window
        assert mw_host is not None
        mw_game = mw_host.game
        mw_game.close_internal_menu()

        for _ in range(5):
            hx, hy = mw_game.snake[0]
            mw_game.food = (hx + 1, hy)
            mw_game.direction = (1, 0)
            mw_game.step()
        assert mw_game.score == 50

        # Perder, reiniciar (score = 0) y cerrar la ventana
        mw_game.direction = (1, 0)
        while not mw_game.game_over:
            mw_game.step()
        mw_game.handle_event(GameEvent("press", "Start"))
        assert mw_game.score == 0

        mw_host.close()
        mw_host.deleteLater()
        qapp.processEvents()

        assert (
            win.score_store.get_high_score(
                "snake", profile_name=win._active_account.account_id, variant="extended"
            )
            == 50
        )
        rec_ext = win.repository.get_game_score(
            win._active_user.id, "prototipo", "snake", variant="extended"
        )
        assert rec_ext is not None and rec_ext.high_score == 50
        assert (
            win.repository.get_game_score(
                win._active_user.id, "prototipo", "snake", variant="standard"
            )
            is None
        )
    finally:
        _close_window(win, qapp)


# ---------------------------------------------------------------------------
# 10. Variantes Estándar vs. Extendido en Triqui, Pong y 2048
# ---------------------------------------------------------------------------


def test_tictactoe_standard_preserved_and_extended_three_levels(qapp):
    import random
    from PySide6.QtGui import QImage, QPainter
    from games.base import GameEvent
    from games.tictactoe import (
        DIFFICULTY_BEGINNER,
        DIFFICULTY_INTERMEDIATE,
        DIFFICULTY_MASTER,
        TicTacToeGame,
    )

    # --- Variante Estándar: sin menú previo, pausa simple y CPU básica ---
    g_std = TicTacToeGame(variant="standard", rng=random.Random(123))
    assert g_std.variant == GAME_VARIANT_STANDARD
    assert g_std.in_internal_menu is False
    assert g_std.get_internal_menu_options() == ()
    g_std.handle_event(GameEvent("press", "Start"))
    assert g_std.paused is True
    assert g_std.is_pause_menu_active() is False
    g_std.handle_event(GameEvent("press", "Start"))
    assert g_std.paused is False

    # En estándar, la CPU básica es aleatoria (no bloquea sistemáticamente amenazas de 2 en línea)
    non_blocking_found = False
    for seed in range(25):
        g_probe = TicTacToeGame(variant="standard", rng=random.Random(seed))
        g_probe.board = [
            ["X", "X", ""],
            ["O", "", ""],
            ["", "", ""],
        ]
        g_probe.turn = "O"
        g_probe._cpu_timer_s = 0.0
        g_probe.update(0.05)
        if g_probe.board[0][2] != "O":
            non_blocking_found = True
            break
    assert non_blocking_found is True

    # --- Variante Extendido: menú de 3 niveles + pausa navegable + metadatos ---
    g_ext = TicTacToeGame(
        variant="extended", hold_confirm_ms=400, rng=random.Random(42)
    )
    assert g_ext.variant == GAME_VARIANT_EXTENDED
    assert g_ext.in_internal_menu is True
    opts = g_ext.get_internal_menu_options()
    assert [o.id for o in opts] == [
        DIFFICULTY_BEGINNER,
        DIFFICULTY_INTERMEDIATE,
        DIFFICULTY_MASTER,
    ]

    # Elegir Nivel 2 — Intermedio mediante navegación ↑/↓ + Enter
    g_ext.handle_event(GameEvent("press", "Abajo"))
    g_ext.handle_event(GameEvent("release", "Abajo"))
    assert g_ext.get_active_menu_index() == 1
    g_ext.handle_event(GameEvent("press", "Enter"))
    assert g_ext.in_internal_menu is False
    assert g_ext.difficulty == DIFFICULTY_INTERMEDIATE
    assert g_ext.session_metadata["difficulty"] == DIFFICULTY_INTERMEDIATE
    assert g_ext.session_metadata["mode"] == "level_2_intermediate"

    # Nivel 2 bloquea amenaza directa de 2 en línea de X
    g_ext.board = [
        ["X", "X", ""],
        ["O", "", ""],
        ["", "", ""],
    ]
    g_ext.turn = "O"
    g_ext._cpu_timer_s = 0.0
    g_ext.update(0.05)
    assert g_ext.board[0][2] == "O"

    # Nivel 2 prioriza completar jugada ganadora evidente de O
    g_ext.new_round()
    g_ext.board = [
        ["X", "X", ""],
        ["O", "O", ""],
        ["", "", ""],
    ]
    g_ext.turn = "O"
    g_ext._cpu_timer_s = 0.0
    g_ext.update(0.05)
    assert g_ext.board[1][2] == "O"
    assert g_ext.winner == "O"

    # Desde pausa -> Cambiar modo / tamaño -> Nivel 3 Maestro (85 %) manteniendo A
    g_ext.new_round()
    g_ext.handle_event(GameEvent("press", "Start"))
    g_ext.handle_event(GameEvent("release", "Start"))
    assert g_ext.is_pause_menu_active() is True
    g_ext.handle_event(GameEvent("press", "Abajo"))  # 0 -> 1 (change_mode)
    g_ext.handle_event(GameEvent("release", "Abajo"))
    g_ext.handle_event(GameEvent("press", "A"))
    g_ext.update(0.45)
    g_ext.handle_event(GameEvent("release", "A"))
    assert g_ext.in_internal_menu is True
    assert g_ext.get_active_menu_index() == 1  # estaba en Intermedio
    g_ext.handle_event(GameEvent("press", "Abajo"))  # 1 -> 2 (Maestro)
    g_ext.handle_event(GameEvent("release", "Abajo"))
    g_ext.handle_event(GameEvent("press", "A"))
    g_ext.update(0.45)
    g_ext.handle_event(GameEvent("release", "A"))
    assert g_ext.in_internal_menu is False
    assert g_ext.difficulty == DIFFICULTY_MASTER
    assert g_ext.session_metadata["difficulty"] == DIFFICULTY_MASTER
    assert g_ext.session_metadata["mode"] == "level_3_master"

    # Verificar distribución ~85 % óptima / ~15 % segunda mejor en Maestro
    optimal_hits = 0
    second_hits = 0
    trials = 200
    for seed in range(trials):
        g_m = TicTacToeGame(variant="extended", rng=random.Random(1000 + seed))
        g_m.close_internal_menu()
        g_m.set_difficulty(DIFFICULTY_MASTER)
        # O puede ganar inmediatamente en (0, 2); (2, 0) bloquea a X (segunda mejor)
        g_m.board = [
            ["O", "O", ""],
            ["X", "X", "O"],
            ["", "", "X"],
        ]
        g_m.turn = "O"
        g_m._cpu_timer_s = 0.0
        g_m.update(0.05)
        if g_m.board[0][2] == "O":
            optimal_hits += 1
        elif g_m.board[2][0] == "O" or g_m.board[2][1] == "O":
            second_hits += 1
    assert optimal_hits + second_hits == trials
    assert 145 <= optimal_hits <= 190
    assert 10 <= second_hits <= 55

    # Renderizado sin errores en ambas variantes
    for g in (g_std, g_ext):
        img = QImage(640, 480, QImage.Format_ARGB32)
        painter = QPainter(img)
        g.draw(painter, 640, 480)
        painter.end()


def test_pong_standard_preserved_and_extended_three_modes(qapp):
    import random
    from PySide6.QtGui import QImage, QPainter
    from games.base import GameEvent
    from games.pong import (
        PONG_MODE_CHALLENGE,
        PONG_MODE_NORMAL,
        PONG_MODE_RELAXED,
        PongGame,
    )

    # --- Variante Estándar: velocidades, cancha y reglas base sin menú ---
    p_std = PongGame(variant="standard", rng=random.Random(5))
    assert p_std.variant == GAME_VARIANT_STANDARD
    assert p_std.in_internal_menu is False
    assert p_std.get_internal_menu_options() == ()
    assert p_std.paddle_h == pytest.approx(0.22)
    assert p_std.ball_serve_speed == pytest.approx(0.54)
    assert p_std.bumpers == []
    p_std.launch_ball()
    p_std.update(0.04)
    assert p_std.ball_trail == []
    assert p_std.particles == []

    # --- Variante Extendido: menú de 3 modos, bumpers, estela, partículas y best_session_score ---
    p_ext = PongGame(variant="extended", hold_confirm_ms=400, rng=random.Random(7))
    assert p_ext.in_internal_menu is True
    opts = p_ext.get_internal_menu_options()
    assert [o.id for o in opts] == [
        PONG_MODE_RELAXED,
        PONG_MODE_NORMAL,
        PONG_MODE_CHALLENGE,
    ]

    # 1) Modo Relajado (índice 0): pelota más lenta y paleta más amplia
    p_ext.handle_event(GameEvent("press", "Enter"))
    assert p_ext.in_internal_menu is False
    assert p_ext.mode == PONG_MODE_RELAXED
    assert p_ext.session_metadata["mode"] == PONG_MODE_RELAXED
    assert p_ext.paddle_h > p_std.paddle_h
    assert p_ext.ball_serve_speed < p_std.ball_serve_speed
    assert p_ext.bumpers == []

    # 2) Cambiar a Normal desde pausa
    p_ext.handle_event(GameEvent("press", "Start"))
    p_ext.handle_event(GameEvent("release", "Start"))
    p_ext.handle_event(GameEvent("press", "Abajo"))  # change_mode
    p_ext.handle_event(GameEvent("release", "Abajo"))
    p_ext.handle_event(GameEvent("press", "Espacio"))
    p_ext.handle_event(GameEvent("release", "Espacio"))
    assert p_ext.in_internal_menu is True
    p_ext.handle_event(GameEvent("press", "Abajo"))  # 0 -> 1 (normal)
    p_ext.handle_event(GameEvent("release", "Abajo"))
    p_ext.handle_event(GameEvent("press", "Enter"))
    assert p_ext.mode == PONG_MODE_NORMAL
    assert p_ext.session_metadata["mode"] == PONG_MODE_NORMAL
    assert p_ext.paddle_h == pytest.approx(p_std.paddle_h)
    assert p_ext.ball_serve_speed == pytest.approx(p_std.ball_serve_speed)
    assert p_ext.bumpers == []

    # 3) Modo Desafío: 2 parachoques centrales con rebote predecible y puntos extra al anotar
    p_ext.set_mode(PONG_MODE_CHALLENGE)
    p_ext.reset()
    assert p_ext.session_metadata["mode"] == PONG_MODE_CHALLENGE
    assert len(p_ext.bumpers) == 2

    # Verificar rebote determinista (misma trayectoria repetible sin ángulos aleatorios)
    b0 = p_ext.bumpers[0]
    p_det1 = PongGame(variant="extended", rng=random.Random(1))
    p_det1.close_internal_menu()
    p_det1.set_mode(PONG_MODE_CHALLENGE)
    p_det1.reset()
    p_det2 = PongGame(variant="extended", rng=random.Random(999))
    p_det2.close_internal_menu()
    p_det2.set_mode(PONG_MODE_CHALLENGE)
    p_det2.reset()
    for p_d in (p_det1, p_det2):
        p_d.waiting_serve = False
        p_d.ball_x = b0.x - (b0.radius + p_d.ball_radius) + 0.005
        p_d.ball_y = b0.y - 0.015
        p_d.ball_vx = 0.50
        p_d.ball_vy = 0.15
        p_d.update(0.02)
    assert p_det1.ball_vx == pytest.approx(p_det2.ball_vx)
    assert p_det1.ball_vy == pytest.approx(p_det2.ball_vy)
    assert p_det1.bumper_hits == 1
    assert p_det1._pending_bumper_bonus == p_det1.bumper_bonus_points
    assert len(p_det1.ball_trail) >= 1

    # Anotar después de golpear el parachoques suma puntos base (10) + bono extra y genera partículas
    p_det1.ball_x = 1.03
    p_det1.ball_y = 0.45
    p_det1.ball_vx = 0.50
    p_det1.update(0.01)
    assert p_det1.player_score == 1
    assert p_det1.score == 10 + p_det1.bumper_bonus_points
    assert p_det1.best_session_score == p_det1.score
    assert len(p_det1.particles) > 0

    # Reiniciar conserva best_session_score
    peak = p_det1.best_session_score
    p_det1.reset()
    assert p_det1.score == 0
    assert p_det1.best_session_score == peak

    # Renderizado sin errores (estándar y extendido con bumpers, estela y partículas)
    p_det1.waiting_serve = False
    p_det1.ball_trail = [(0.42, 0.42), (0.45, 0.44)]
    p_det1._spawn_particles(0.5, 0.5, "#38BDF8", count=10)
    for g in (p_std, p_det1):
        img = QImage(640, 480, QImage.Format_ARGB32)
        painter = QPainter(img)
        g.draw(painter, 640, 480)
        painter.end()


def test_game_2048_standard_preserved_and_extended_5x5_undo_infinite(qapp):
    import random
    from PySide6.QtGui import QImage, QPainter
    from games.base import GameEvent
    from games.game_2048 import (
        SIZE_CLASSIC_4X4,
        SIZE_WIDE_5X5,
        VICTORY_CONTINUE_INFINITE,
        VICTORY_FINISH_MATCH,
        Game2048,
    )

    # --- Variante Estándar: 4×4, sin menú, sin deshacer y sin modo infinito ---
    g_std = Game2048(variant="standard", rng=random.Random(10))
    assert g_std.variant == GAME_VARIANT_STANDARD
    assert g_std.size == 4
    assert g_std.in_internal_menu is False
    assert g_std.get_internal_menu_options() == ()
    assert g_std.max_undos == 0
    assert g_std.undos_remaining == 0

    g_std.grid = [
        [2, 2, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ]
    assert g_std.move("Izquierda") is True
    snap_after = [row[:] for row in g_std.grid]
    assert g_std.undo() is False
    g_std.handle_event(GameEvent("press", "U"))
    g_std.handle_event(GameEvent("press", "Backspace"))
    g_std.handle_event(GameEvent("press", "A"))
    g_std.update(0.8)
    assert g_std.grid == snap_after

    # Al llegar a 2048 en estándar no abre tarjeta de modo infinito
    g_std.grid = [
        [1024, 1024, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ]
    assert g_std.move("Izquierda") is True
    assert g_std.won is True
    assert g_std.in_internal_menu is False

    # --- Variante Extendido: menú 4×4 / 5×5, deshacer (máx. 3), pulso y modo infinito ---
    g_ext = Game2048(variant="extended", hold_confirm_ms=400, rng=random.Random(21))
    assert g_ext.in_internal_menu is True
    size_opts = g_ext.get_internal_menu_options()
    assert [o.id for o in size_opts] == [SIZE_CLASSIC_4X4, SIZE_WIDE_5X5]

    # Seleccionar Amplio (5×5) manteniendo A (y mantener A tras salir para probar guarda)
    g_ext.handle_event(GameEvent("press", "Abajo"))  # 0 -> 1 (5x5)
    g_ext.handle_event(GameEvent("release", "Abajo"))
    g_ext.handle_event(GameEvent("press", "A"))
    g_ext.update(0.45)
    assert g_ext.in_internal_menu is False
    assert g_ext.size == 5
    assert len(g_ext.grid) == 5 and len(g_ext.grid[0]) == 5
    assert g_ext.undos_remaining == 3
    assert g_ext.session_metadata["board_size"] == "5x5"
    assert g_ext.session_metadata["size"] == 5

    # Preparar jugada y verificar guarda de liberación de A tras cerrar menú
    g_ext.grid = [
        [2, 2, 0, 0, 0],
        [4, 4, 0, 0, 0],
        [8, 8, 0, 0, 0],
        [16, 16, 0, 0, 0],
        [0, 0, 0, 0, 0],
    ]
    g_ext.score = 0
    assert g_ext.move("Izquierda") is True
    assert len(g_ext._merge_pulses) > 0  # pulso visual al fusionar
    after_move1 = [row[:] for row in g_ext.grid]
    # A sigue mantenida desde el menú -> NO debe deshacer hasta soltarla
    g_ext.handle_event(GameEvent("press", "A"))
    g_ext.set_hold_state("A", 600, hold_confirm_ms=400)
    g_ext.update(0.60)
    assert g_ext.grid == after_move1
    assert g_ext.undos_remaining == 3
    assert g_ext._merge_pulses == {}  # el pulso ya decayó

    # Soltar A y volver a mantener A -> Deshacer #1
    g_ext.handle_event(GameEvent("release", "A"))
    g_ext.handle_event(GameEvent("press", "A"))
    g_ext.update(0.20)
    assert g_ext.undos_remaining == 3  # aún no cumple hold_confirm_ms
    g_ext.update(0.25)
    assert g_ext.undos_remaining == 2
    assert g_ext.grid[0][0] == 2 and g_ext.grid[0][1] == 2
    g_ext.handle_event(GameEvent("release", "A"))

    # Deshacer #2 con tecla U y Deshacer #3 con Backspace; 4.º intento bloqueado
    assert g_ext.move("Izquierda") is True
    g_ext.handle_event(GameEvent("press", "U"))
    assert g_ext.undos_remaining == 1

    assert g_ext.move("Izquierda") is True
    g_ext.handle_event(GameEvent("press", "Backspace"))
    assert g_ext.undos_remaining == 0

    assert g_ext.move("Izquierda") is True
    grid_no_undo = [row[:] for row in g_ext.grid]
    assert g_ext.undo() is False
    g_ext.handle_event(GameEvent("press", "U"))
    assert g_ext.grid == grid_no_undo
    assert g_ext.undos_remaining == 0

    # Modo infinito: formar 2048 muestra tarjeta de victoria navegable
    g_ext.grid = [
        [1024, 1024, 0, 0, 0],
        [0, 0, 0, 0, 0],
        [0, 0, 0, 0, 0],
        [0, 0, 0, 0, 0],
        [0, 0, 0, 0, 0],
    ]
    assert g_ext.move("Izquierda") is True
    assert g_ext.won is True
    assert g_ext.in_internal_menu is True
    assert g_ext.victory_prompt_active is True
    vic_opts = g_ext.get_internal_menu_options()
    assert [o.id for o in vic_opts] == [VICTORY_CONTINUE_INFINITE, VICTORY_FINISH_MATCH]
    assert g_ext.session_metadata["max_tile"] >= 2048
    assert g_ext.best_session_score >= 2048

    # Dibujar tarjeta de victoria sin errores
    img_v = QImage(640, 480, QImage.Format_ARGB32)
    p_v = QPainter(img_v)
    g_ext.draw(p_v, 640, 480)
    p_v.end()

    # Elegir "Continuar hacia 4096+" y formar 4096 sin interrupciones
    g_ext.handle_event(GameEvent("press", "Enter"))
    assert g_ext.in_internal_menu is False
    assert g_ext.infinite_mode is True
    assert g_ext.game_over is False

    g_ext.grid = [
        [2048, 2048, 0, 0, 0],
        [0, 0, 0, 0, 0],
        [0, 0, 0, 0, 0],
        [0, 0, 0, 0, 0],
        [0, 0, 0, 0, 0],
    ]
    assert g_ext.move("Izquierda") is True
    assert g_ext.max_tile >= 4096
    assert g_ext.session_metadata["max_tile"] >= 4096
    assert g_ext.in_internal_menu is False
    assert g_ext.game_over is False
    peak_2048 = g_ext.best_session_score
    assert peak_2048 >= 6144

    # Opción "Terminar partida" al llegar a 2048 finaliza y conserva best_session_score al reiniciar
    g_ext.reset()
    assert g_ext.best_session_score == peak_2048
    g_ext.grid = [
        [1024, 1024, 0, 0, 0],
        [0, 0, 0, 0, 0],
        [0, 0, 0, 0, 0],
        [0, 0, 0, 0, 0],
        [0, 0, 0, 0, 0],
    ]
    g_ext.move("Izquierda")
    assert g_ext.victory_prompt_active is True
    g_ext.handle_event(GameEvent("press", "Abajo"))  # 0 -> 1 (finish_match)
    g_ext.handle_event(GameEvent("release", "Abajo"))
    g_ext.handle_event(GameEvent("press", "Enter"))
    assert g_ext.game_over is True
    assert g_ext.in_internal_menu is False

    # Renderizado final en estándar y extendido (5×5)
    for g in (g_std, g_ext):
        img = QImage(640, 480, QImage.Format_ARGB32)
        painter = QPainter(img)
        g.draw(painter, 640, 480)
        painter.end()


# ---------------------------------------------------------------------------
# 11. Variante Estándar vs. Extendido en Sokoban + verificación matemática BFS
# ---------------------------------------------------------------------------


def _solve_sokoban_bfs(
    raw_level: tuple[str, ...], *, max_states: int = 200_000
) -> list[str] | None:
    """Solver de búsqueda en anchura (BFS) para Sokoban clásico y con baldosas de hielo ('I')."""
    from collections import deque

    dirs = (
        ("Arriba", 0, -1),
        ("Abajo", 0, 1),
        ("Izquierda", -1, 0),
        ("Derecha", 1, 0),
    )

    walls: set[tuple[int, int]] = set()
    goals: set[tuple[int, int]] = set()
    boxes0: set[tuple[int, int]] = set()
    ice: set[tuple[int, int]] = set()
    player0: tuple[int, int] | None = None
    grid_h = len(raw_level)
    grid_w = max(len(row) for row in raw_level)

    for y, row in enumerate(raw_level):
        for x, ch in enumerate(row):
            if ch == "#":
                walls.add((x, y))
            elif ch == ".":
                goals.add((x, y))
            elif ch == "$":
                boxes0.add((x, y))
            elif ch == "*":
                boxes0.add((x, y))
                goals.add((x, y))
            elif ch == "@":
                player0 = (x, y)
            elif ch == "+":
                player0 = (x, y)
                goals.add((x, y))
            elif ch == "I":
                ice.add((x, y))

    if player0 is None or not goals or len(boxes0) != len(goals):
        return None

    # Esquinas sin objetivo rodeadas por dos muros ortogonales son deadlocks irreversibles
    dead_corners: set[tuple[int, int]] = set()
    for y in range(grid_h):
        for x in range(grid_w):
            if (x, y) in walls or (x, y) in goals:
                continue
            up = (x, y - 1) in walls
            dn = (x, y + 1) in walls
            lt = (x - 1, y) in walls
            rt = (x + 1, y) in walls
            if (up or dn) and (lt or rt):
                dead_corners.add((x, y))

    def _slide(
        start: tuple[int, int],
        dx: int,
        dy: int,
        blocked_boxes: frozenset[tuple[int, int]],
    ) -> tuple[int, int]:
        cx, cy = start
        while (cx, cy) in ice:
            tx, ty = cx + dx, cy + dy
            if (
                not (0 <= tx < grid_w and 0 <= ty < grid_h)
                or (tx, ty) in walls
                or (tx, ty) in blocked_boxes
            ):
                break
            cx, cy = tx, ty
        return (cx, cy)

    initial_boxes = frozenset(boxes0)
    if goals.issubset(initial_boxes):
        return []

    start_state = (player0, initial_boxes)
    queue: deque[tuple[tuple[int, int], frozenset[tuple[int, int]]]] = deque(
        [start_state]
    )
    parents: dict[
        tuple[tuple[int, int], frozenset[tuple[int, int]]],
        tuple[tuple[tuple[int, int], frozenset[tuple[int, int]]], str] | None,
    ] = {start_state: None}

    while queue:
        state = queue.popleft()
        (px, py), boxes = state
        if len(parents) > max_states:
            return None

        for move_name, dx, dy in dirs:
            nx, ny = px + dx, py + dy
            if not (0 <= nx < grid_w and 0 <= ny < grid_h) or (nx, ny) in walls:
                continue

            if (nx, ny) in boxes:
                bx, by = nx + dx, ny + dy
                if (
                    not (0 <= bx < grid_w and 0 <= by < grid_h)
                    or (bx, by) in walls
                    or (bx, by) in boxes
                ):
                    continue
                remaining = boxes - {(nx, ny)}
                if (bx, by) in ice:
                    final_box = _slide((bx, by), dx, dy, remaining)
                    next_player = (px, py)
                else:
                    final_box = (bx, by)
                    next_player = (nx, ny)
                if final_box in dead_corners:
                    continue
                next_boxes = remaining | {final_box}
            else:
                if (nx, ny) in ice:
                    next_player = _slide((nx, ny), dx, dy, boxes)
                else:
                    next_player = (nx, ny)
                next_boxes = boxes

            if goals.issubset(next_boxes):
                solution = [move_name]
                cur = state
                while parents[cur] is not None:
                    prev_state, prev_move = parents[cur]  # type: ignore[misc]
                    solution.append(prev_move)
                    cur = prev_state
                solution.reverse()
                return solution

            next_state = (next_player, next_boxes)
            if next_state not in parents:
                parents[next_state] = (state, move_name)
                queue.append(next_state)

    return None


def test_sokoban_standard_keeps_10_levels_without_menu_or_ice(qapp):
    from PySide6.QtGui import QImage, QPainter
    from games.base import GameEvent
    from games.sokoban import SOKOBAN_LEVELS, SokobanGame

    game = SokobanGame(variant="standard")
    assert game.variant == GAME_VARIANT_STANDARD
    assert len(game.levels) == 10
    assert game.levels == SOKOBAN_LEVELS
    assert game.in_internal_menu is False
    assert game.is_menu_active() is False
    assert game.get_internal_menu_options() == ()
    assert game.ice == set()
    assert all("I" not in row for lvl in game.levels for row in lvl)

    # Pausa simple intacta
    game.handle_event(GameEvent("press", "Start"))
    assert game.paused is True
    assert game.is_pause_menu_active() is False
    game.handle_event(GameEvent("press", "Start"))
    assert game.paused is False

    # En estándar, pulsar A una sola vez reinicia el nivel actual inmediatamente
    start_pos = game.player
    assert game.move_player("Arriba") is True
    assert game.player != start_pos
    game.handle_event(GameEvent("press", "A"))
    assert game.player == start_pos
    assert game.moves == 0

    # Ninguno de los 10 niveles estándar activa hielo al cargarse
    for idx in range(10):
        game._load_level(idx)
        assert game.ice == set()

    img = QImage(640, 480, QImage.Format_ARGB32)
    painter = QPainter(img)
    game.draw(painter, 640, 480)
    painter.end()


def test_sokoban_extended_menu_ice_mechanics_hold_restart_and_metadata(qapp):
    from PySide6.QtGui import QImage, QPainter
    from games.base import GameEvent
    from games.sokoban import (
        SOKOBAN_EXTENDED_CLASSIC_LEVELS,
        SOKOBAN_EXTENDED_ICE_LEVELS,
        SOKOBAN_LEVELS,
        SOKOBAN_MODE_CLASSIC_15,
        SOKOBAN_MODE_ICE_15,
        SokobanGame,
    )

    game = SokobanGame(variant="extended", hold_confirm_ms=400)
    assert game.variant == GAME_VARIANT_EXTENDED
    assert game.in_internal_menu is True
    opts = game.get_internal_menu_options()
    assert [o.id for o in opts] == [SOKOBAN_MODE_CLASSIC_15, SOKOBAN_MODE_ICE_15]

    # 1) Elegir Clásico Extendido (15 niveles sin hielo) manteniendo A
    game.handle_event(GameEvent("press", "A"))
    game.update(0.45)
    assert game.in_internal_menu is False
    assert game.mode == SOKOBAN_MODE_CLASSIC_15
    assert len(game.levels) == 15
    assert game.levels[:10] == SOKOBAN_LEVELS
    assert game.levels == SOKOBAN_EXTENDED_CLASSIC_LEVELS
    assert all("I" not in row for lvl in game.levels for row in lvl)
    assert game.session_metadata["mode"] == SOKOBAN_MODE_CLASSIC_15
    assert game.session_metadata["ice_enabled"] is False

    # Guarda de liberación de A tras cerrar menú: mantener A sin soltar no reinicia el nivel
    assert game.move_player("Arriba") is True
    pos_after_move = game.player
    game.handle_event(GameEvent("press", "A"))
    game.set_hold_state("A", 600, hold_confirm_ms=400)
    game.update(0.60)
    assert game.player == pos_after_move
    game.handle_event(GameEvent("release", "A"))

    # Completar nivel 1 -> avanza a nivel 2, actualiza score, best_session_score y max_level_reached
    game.restart_current_level()
    assert game.move_player("Derecha") is True
    assert game.level_index == 1
    assert game.levels_completed == 1
    assert game.score == 100
    assert game.best_session_score == 100
    assert game.max_level_reached == 2
    assert game.session_metadata["max_level_reached"] == 2
    assert game.session_metadata["score"] == 100
    assert game.session_metadata["best_session_score"] == 100

    # Reiniciar nivel 2 manteniendo A durante hold_confirm_ms preserva progreso y best_session_score
    lvl2_start = game.player
    assert game.move_player("Arriba") is True
    assert game.player != lvl2_start
    game.handle_event(GameEvent("press", "A"))
    game.update(0.20)  # < 400 ms -> aún no reinicia
    assert game.player != lvl2_start
    assert game._restart_hold_progress > 0.0
    # Dibujar barra de progreso de reinicio sin errores
    img_hold = QImage(640, 480, QImage.Format_ARGB32)
    p_hold = QPainter(img_hold)
    game.draw(p_hold, 640, 480)
    p_hold.end()
    game.update(0.25)  # 450 ms >= 400 ms -> reinicia nivel 2 sin perder progreso
    assert game.player == lvl2_start
    assert game.level_index == 1
    assert game.levels_completed == 1
    assert game.score == 100
    assert game.best_session_score == 100
    game.handle_event(GameEvent("release", "A"))

    # Reinicio rápido de nivel actual con R y Espacio (también preserva progreso)
    assert game.move_player("Arriba") is True
    game.handle_event(GameEvent("press", "R"))
    assert game.player == lvl2_start
    assert game.levels_completed == 1
    assert game.best_session_score == 100

    assert game.move_player("Arriba") is True
    game.handle_event(GameEvent("press", "Espacio"))
    assert game.player == lvl2_start
    assert game.levels_completed == 1
    assert game.best_session_score == 100

    # 2) Desde pausa -> Cambiar modo / tamaño -> Desafío de Hielo (15 niveles)
    game.handle_event(GameEvent("press", "Start"))
    game.handle_event(GameEvent("release", "Start"))
    assert game.is_pause_menu_active() is True
    game.handle_event(GameEvent("press", "Abajo"))  # 0 -> 1 (change_mode)
    game.handle_event(GameEvent("release", "Abajo"))
    game.handle_event(GameEvent("press", "Espacio"))
    game.handle_event(GameEvent("release", "Espacio"))
    assert game.in_internal_menu is True
    assert game.get_active_menu_index() == 0

    game.handle_event(GameEvent("press", "Abajo"))  # 0 -> 1 (ice_15)
    game.handle_event(GameEvent("release", "Abajo"))
    game.handle_event(GameEvent("press", "Enter"))
    assert game.in_internal_menu is False
    assert game.mode == SOKOBAN_MODE_ICE_15
    assert game.levels == SOKOBAN_EXTENDED_ICE_LEVELS
    assert len(game.levels) == 15
    assert game.session_metadata["mode"] == SOKOBAN_MODE_ICE_15
    assert game.session_metadata["ice_enabled"] is True
    assert game.best_session_score == 100

    # Niveles 1–10 sin hielo; niveles 11–15 con hielo e idénticos al quitar 'I'
    for idx in range(10):
        assert all("I" not in row for row in game.levels[idx])
    for idx in range(10, 15):
        assert any("I" in row for row in game.levels[idx])
        stripped = tuple(row.replace("I", " ") for row in game.levels[idx])
        assert stripped == SOKOBAN_EXTENDED_CLASSIC_LEVELS[idx]

    # Renderizado de nivel con hielo (nivel 11) sin errores
    game.level_index = 10
    game._load_level(10)
    assert len(game.ice) > 0
    img_ice = QImage(640, 480, QImage.Format_ARGB32)
    p_ice = QPainter(img_ice)
    game.draw(p_ice, 640, 480)
    p_ice.end()

    # 3) Verificación determinista de mecánica de baldosa de hielo (jugador y caja)
    ice_probe = SokobanGame(
        levels=(
            (
                "#########",
                "#@ II   #",
                "#$ II . #",
                "#  II#  #",
                "#  $$   #",
                "#########",
            ),
        ),
        variant="extended",
    )
    # Jugador entra a hielo (3,1)->(4,1) y se detiene sobre suelo firme (5,1)
    assert ice_probe.move_player("Derecha") is True  # (1,1) -> (2,1) firme
    assert ice_probe.player == (2, 1)
    assert ice_probe.move_player("Derecha") is True  # entra a (3,1) 'I' -> desliza hasta (5,1) firme
    assert ice_probe.player == (5, 1)

    # Jugador empuja caja hacia hielo: la caja desliza hasta detenerse en suelo firme
    # y el jugador permanece en la casilla desde donde empujó
    ice_push = SokobanGame(
        levels=(
            (
                "##########",
                "# @$III .#",
                "#  $III# #",
                "##########",
            ),
        ),
        variant="extended",
    )
    assert ice_push.player == (2, 1)
    assert (3, 1) in ice_push.boxes
    assert ice_push.move_player("Derecha") is True
    assert (7, 1) in ice_push.boxes  # deslizó por (4,1),(5,1),(6,1) y paró en suelo firme (7,1)
    assert ice_push.player == (2, 1)  # jugador permanece en la casilla desde donde empujó

    # Caja empujada hacia hielo frente a un muro se detiene justo antes del muro (6,2)
    ice_push.player = (2, 2)
    assert ice_push.move_player("Derecha") is True
    assert (6, 2) in ice_push.boxes  # justo antes del muro '#' en (7,2)
    assert ice_push.player == (2, 2)


def test_sokoban_extended_all_15_levels_solvable_by_bfs_classic_and_ice():
    from games.sokoban import (
        SOKOBAN_MODE_CLASSIC_15,
        SOKOBAN_MODE_ICE_15,
        SokobanGame,
    )

    for mode in (SOKOBAN_MODE_CLASSIC_15, SOKOBAN_MODE_ICE_15):
        game = SokobanGame(variant="extended")
        game.close_internal_menu()
        game.set_mode(mode)
        game.reset()
        assert len(game.levels) == 15

        for idx, raw_level in enumerate(game.levels):
            solution = _solve_sokoban_bfs(raw_level)
            assert solution is not None and len(solution) > 0, (
                f"Nivel {idx + 1} sin solución BFS en modo {mode}"
            )
            if mode == SOKOBAN_MODE_ICE_15 and idx >= 10:
                assert any("I" in row for row in raw_level)

            # Reproducir la solución BFS directamente sobre SokobanGame para validar el motor
            game.level_index = idx
            game.levels_completed = idx
            game.game_over = False
            game._load_level(idx)
            for step_dir in solution:
                assert game.move_player(step_dir) is True, (
                    f"Movimiento inválido '{step_dir}' en nivel {idx + 1} ({mode})"
                )

            assert game.levels_completed == idx + 1
            if idx < 14:
                assert game.level_index == idx + 1
                assert game.game_over is False
            else:
                assert game.game_over is True

