"""Gestión de conexión a PostgreSQL (`mova_db`) con respaldo automático a SQLite local.

Parte C1: Este módulo es 100 % independiente de la interfaz gráfica y del motor facial.
Al iniciar:
1. Carga `DATABASE_URL` desde `.env` (vía `python-dotenv`) o argumento explícito.
2. Si PostgreSQL responde, inicializa automáticamente el esquema (`users`,
   `calibration_profiles`, `game_assignments`, `game_scores`, `app_session`).
3. Si PostgreSQL no está disponible o mantiene la contraseña de ejemplo, cambia de forma
   transparente a SQLite local (`data/mova_local.db`) con el mismo esquema.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Optional, Sequence

from dotenv import load_dotenv

from core.paths import get_app_root

try:
    import psycopg
except Exception:  # pragma: no cover - psycopg instalado en .venv
    psycopg = None  # type: ignore[assignment]

DEFAULT_SQLITE_PATH = get_app_root() / "data" / "mova_local.db"
_PLACEHOLDER_MARKERS = ("TU_PASSWORD_POSTGRES", "YOUR_PASSWORD", "CAMBIAR_PASSWORD")


class DatabaseBackend(str, Enum):
    POSTGRESQL = "postgresql"
    SQLITE = "sqlite"


@dataclass(frozen=True)
class DatabaseStatus:
    """Estado legible de la capa de persistencia activa (para Diagnóstico y Login)."""

    backend: DatabaseBackend
    connected_postgres: bool
    label: str
    detail: str
    sqlite_path: Path
    database_url_configured: bool


POSTGRES_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS users (
        id SERIAL PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL,
        password_hash TEXT NOT NULL DEFAULT '',
        is_guest BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        last_login TIMESTAMPTZ
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS calibration_profiles (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        console TEXT NOT NULL,
        is_general BOOLEAN NOT NULL DEFAULT FALSE,
        config_json JSONB NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE (user_id, console, name)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS game_assignments (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        console TEXT NOT NULL,
        game_id TEXT NOT NULL,
        profile_id INTEGER NOT NULL REFERENCES calibration_profiles(id) ON DELETE CASCADE,
        UNIQUE (user_id, console, game_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS game_scores (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        console TEXT NOT NULL,
        game_id TEXT NOT NULL,
        variant TEXT NOT NULL DEFAULT 'standard',
        high_score INTEGER NOT NULL DEFAULT 0,
        play_count INTEGER NOT NULL DEFAULT 0,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE (user_id, console, game_id, variant)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS app_session (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
)

SQLITE_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL,
        password_hash TEXT NOT NULL DEFAULT '',
        is_guest INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        last_login TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS calibration_profiles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        console TEXT NOT NULL,
        is_general INTEGER NOT NULL DEFAULT 0,
        config_json TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (user_id, console, name)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS game_assignments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        console TEXT NOT NULL,
        game_id TEXT NOT NULL,
        profile_id INTEGER NOT NULL REFERENCES calibration_profiles(id) ON DELETE CASCADE,
        UNIQUE (user_id, console, game_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS game_scores (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        console TEXT NOT NULL,
        game_id TEXT NOT NULL,
        variant TEXT NOT NULL DEFAULT 'standard',
        high_score INTEGER NOT NULL DEFAULT 0,
        play_count INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL,
        UNIQUE (user_id, console, game_id, variant)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS app_session (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
)


def _is_placeholder_url(url: str) -> bool:
    upper = url.upper()
    return any(marker in upper for marker in _PLACEHOLDER_MARKERS)


class DatabaseManager:
    """Administra la conexión activa (PostgreSQL `mova_db` o SQLite local de respaldo)."""

    def __init__(
        self,
        database_url: Optional[str] = None,
        sqlite_path: Optional[Path] = None,
        env_path: Optional[Path] = None,
        connect_timeout_s: int = 2,
        load_env: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self._sqlite_path = Path(sqlite_path) if sqlite_path is not None else DEFAULT_SQLITE_PATH
        self._connect_timeout_s = max(1, int(connect_timeout_s))
        self._conn: Any = None
        self._backend: DatabaseBackend = DatabaseBackend.SQLITE
        self._status: DatabaseStatus

        if database_url is None and load_env:
            target_env = Path(env_path) if env_path is not None else (get_app_root() / ".env")
            if target_env.is_file():
                load_dotenv(target_env, override=False)
            resolved_url = os.environ.get("DATABASE_URL", "").strip()
        else:
            resolved_url = (database_url or "").strip()

        self._database_url = resolved_url
        self._initialize_connection()

    @property
    def backend(self) -> DatabaseBackend:
        return self._backend

    @property
    def is_postgres(self) -> bool:
        return self._backend == DatabaseBackend.POSTGRESQL

    @property
    def status(self) -> DatabaseStatus:
        return self._status

    @property
    def sqlite_path(self) -> Path:
        return self._sqlite_path

    def _initialize_connection(self) -> None:
        url = self._database_url
        has_real_url = bool(url) and not _is_placeholder_url(url)

        if has_real_url and psycopg is not None:
            try:
                pg_conn = psycopg.connect(url, connect_timeout=self._connect_timeout_s)
                pg_conn.autocommit = False
                self._conn = pg_conn
                self._backend = DatabaseBackend.POSTGRESQL
                self._ensure_schema()
                self._status = DatabaseStatus(
                    backend=DatabaseBackend.POSTGRESQL,
                    connected_postgres=True,
                    label="PostgreSQL (mova_db) conectado",
                    detail="Persistencia principal activa en PostgreSQL (mova_db).",
                    sqlite_path=self._sqlite_path,
                    database_url_configured=True,
                )
                return
            except Exception as exc:
                fallback_reason = f"PostgreSQL no disponible ({exc.__class__.__name__}); usando respaldo local SQLite."
        elif not url:
            fallback_reason = "DATABASE_URL no configurado; usando respaldo local SQLite."
        elif _is_placeholder_url(url):
            fallback_reason = (
                "Contraseña de PostgreSQL pendiente en .env (TU_PASSWORD_POSTGRES); "
                "usando respaldo local SQLite."
            )
        else:
            fallback_reason = "Controlador psycopg no disponible; usando respaldo local SQLite."

        self._connect_sqlite(fallback_reason, url_configured=has_real_url)

    def _connect_sqlite(self, reason: str, url_configured: bool) -> None:
        self._sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._sqlite_path), check_same_thread=False)
        conn.execute("PRAGMA foreign_keys = ON")
        self._conn = conn
        self._backend = DatabaseBackend.SQLITE
        self._ensure_schema()
        self._status = DatabaseStatus(
            backend=DatabaseBackend.SQLITE,
            connected_postgres=False,
            label="Modo local SQLite (respaldo)",
            detail=f"{reason} Archivo: {self._sqlite_path.name}",
            sqlite_path=self._sqlite_path,
            database_url_configured=url_configured,
        )

    def _ensure_schema(self) -> None:
        statements = (
            POSTGRES_SCHEMA_STATEMENTS
            if self._backend == DatabaseBackend.POSTGRESQL
            else SQLITE_SCHEMA_STATEMENTS
        )
        with self._lock:
            cur = self._conn.cursor()
            try:
                for stmt in statements:
                    cur.execute(stmt)
                self._migrate_game_scores_variant(cur)
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            finally:
                cur.close()

    def _migrate_game_scores_variant(self, cur: Any) -> None:
        """Garantiza columna `variant DEFAULT 'standard'` y clave única `(user_id, console, game_id, variant)`."""
        if self._backend == DatabaseBackend.POSTGRESQL:
            cur.execute(
                "ALTER TABLE game_scores ADD COLUMN IF NOT EXISTS variant TEXT NOT NULL DEFAULT 'standard'"
            )
            cur.execute(
                "UPDATE game_scores SET variant = 'standard' "
                "WHERE variant IS NULL OR TRIM(variant) = ''"
            )
            cur.execute(
                "ALTER TABLE game_scores DROP CONSTRAINT IF EXISTS game_scores_user_id_console_game_id_key"
            )
            cur.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_game_scores_user_console_game_variant "
                "ON game_scores (user_id, console, game_id, variant)"
            )
            return

        # SQLite: migrar sin pérdida tablas existentes sin columna `variant` o con UNIQUE antiguo
        cur.execute("PRAGMA table_info(game_scores)")
        cols = {str(row[1]).lower() for row in cur.fetchall()}
        cur.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'game_scores'"
        )
        row_sql = cur.fetchone()
        table_sql = str(row_sql[0] or "") if row_sql else ""
        has_variant_col = "variant" in cols
        has_variant_unique = bool(
            re.search(r"UNIQUE\s*\([^)]*\bvariant\b[^)]*\)", table_sql, re.IGNORECASE)
        )
        if has_variant_col and has_variant_unique:
            return

        cur.execute("DROP TABLE IF EXISTS game_scores__migrating")
        cur.execute(
            """
            CREATE TABLE game_scores__migrating (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                console TEXT NOT NULL,
                game_id TEXT NOT NULL,
                variant TEXT NOT NULL DEFAULT 'standard',
                high_score INTEGER NOT NULL DEFAULT 0,
                play_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                UNIQUE (user_id, console, game_id, variant)
            )
            """
        )
        variant_expr = (
            "COALESCE(NULLIF(TRIM(variant), ''), 'standard')"
            if has_variant_col
            else "'standard'"
        )
        cur.execute(
            f"""
            INSERT INTO game_scores__migrating (
                id, user_id, console, game_id, variant, high_score, play_count, updated_at
            )
            SELECT id, user_id, console, game_id, {variant_expr}, high_score, play_count, updated_at
            FROM game_scores
            """
        )
        cur.execute("DROP TABLE game_scores")
        cur.execute("ALTER TABLE game_scores__migrating RENAME TO game_scores")

    def _adapt_query(self, sql: str) -> str:
        if self._backend == DatabaseBackend.POSTGRESQL:
            return sql.replace("?", "%s")
        return sql

    def execute(
        self,
        sql: str,
        params: Sequence[Any] = (),
        *,
        commit: bool = True,
    ) -> int:
        """Ejecuta una sentencia de escritura y devuelve `rowcount`."""
        query = self._adapt_query(sql)
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute(query, tuple(params))
                count = int(cur.rowcount or 0)
                if commit:
                    self._conn.commit()
                return count
            except Exception:
                self._conn.rollback()
                raise
            finally:
                cur.close()

    def execute_insert(
        self,
        sql: str,
        params: Sequence[Any] = (),
        *,
        commit: bool = True,
    ) -> int:
        """Inserta una fila y devuelve su `id` primario tanto en PostgreSQL como en SQLite."""
        query = self._adapt_query(sql)
        if self._backend == DatabaseBackend.POSTGRESQL and "RETURNING" not in query.upper():
            query = f"{query.rstrip().rstrip(';')} RETURNING id"
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute(query, tuple(params))
                if self._backend == DatabaseBackend.POSTGRESQL:
                    row = cur.fetchone()
                    new_id = int(row[0]) if row else 0
                else:
                    new_id = int(cur.lastrowid or 0)
                if commit:
                    self._conn.commit()
                return new_id
            except Exception:
                self._conn.rollback()
                raise
            finally:
                cur.close()

    def fetchone(
        self, sql: str, params: Sequence[Any] = ()
    ) -> Optional[tuple[Any, ...]]:
        query = self._adapt_query(sql)
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute(query, tuple(params))
                row = cur.fetchone()
                return tuple(row) if row is not None else None
            finally:
                cur.close()

    def fetchall(
        self, sql: str, params: Sequence[Any] = ()
    ) -> list[tuple[Any, ...]]:
        query = self._adapt_query(sql)
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute(query, tuple(params))
                rows = cur.fetchall()
                return [tuple(r) for r in rows]
            finally:
                cur.close()

    def table_names(self) -> set[str]:
        """Devuelve los nombres de las tablas creadas en la base activa."""
        if self._backend == DatabaseBackend.POSTGRESQL:
            rows = self.fetchall(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
            )
        else:
            rows = self.fetchall(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        return {str(r[0]) for r in rows}

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None
