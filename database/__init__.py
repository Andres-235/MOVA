"""Capa de persistencia desacoplada de MOVA (PostgreSQL `mova_db` + respaldo SQLite local)."""

from .connection import (
    DEFAULT_SQLITE_PATH,
    POSTGRES_SCHEMA_STATEMENTS,
    SQLITE_SCHEMA_STATEMENTS,
    DatabaseBackend,
    DatabaseManager,
    DatabaseStatus,
)
from .repository import (
    CalibrationProfileRecord,
    GameAssignmentRecord,
    GameScoreRecord,
    MovaRepository,
    UserRecord,
    hash_password,
    normalize_username,
    verify_password,
)

__all__ = [
    "CalibrationProfileRecord",
    "DEFAULT_SQLITE_PATH",
    "DatabaseBackend",
    "DatabaseManager",
    "DatabaseStatus",
    "GameAssignmentRecord",
    "GameScoreRecord",
    "MovaRepository",
    "POSTGRES_SCHEMA_STATEMENTS",
    "SQLITE_SCHEMA_STATEMENTS",
    "UserRecord",
    "hash_password",
    "normalize_username",
    "verify_password",
]
