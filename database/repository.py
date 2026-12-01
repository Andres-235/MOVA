"""Repositorio desacoplado de usuarios, calibraciones, asignaciones y récords (Parte C1).

Características:
- Hash seguro de contraseñas con `PBKDF2-HMAC-SHA256` (200 000 iteraciones + sal aleatoria).
- Aislamiento estricto por `user_id` en `calibration_profiles`, `game_assignments` y `game_scores`.
- Sincronización bidireccional transparente con los JSON locales en `data/calibrations/`.
- Cero dependencias de interfaz gráfica ni reconocimiento facial.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from recognition.storage import (
    CalibrationProfile,
    list_calibrations,
    load_calibration,
    save_calibration,
)

from .connection import DatabaseManager

_PBKDF2_ITERATIONS = 200_000
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{2,32}$")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_password(password: str) -> str:
    """Genera un hash seguro `pbkdf2_sha256$<iters>$<salt>$<digest>`."""
    if not isinstance(password, str) or len(password) < 4:
        raise ValueError("La contraseña debe tener al menos 4 caracteres.")
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("ascii"),
        _PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verifica una contraseña contra su hash `PBKDF2-HMAC-SHA256` en tiempo constante."""
    if not password or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iterations = int(parts[1])
        salt = parts[2]
        expected_hex = parts[3]
    except (ValueError, IndexError):
        return False
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("ascii"),
        iterations,
    )
    return hmac.compare_digest(dk.hex(), expected_hex)


def normalize_username(raw_username: str) -> str:
    cleaned = raw_username.strip().lower()
    if not _USERNAME_RE.match(cleaned):
        raise ValueError(
            "El usuario debe tener entre 2 y 32 caracteres (letras, números, '_', '.' o '-')."
        )
    return cleaned


@dataclass(frozen=True)
class UserRecord:
    id: int
    username: str
    display_name: str
    is_guest: bool
    created_at: str
    last_login: Optional[str] = None


@dataclass(frozen=True)
class CalibrationProfileRecord:
    id: int
    user_id: int
    name: str
    console: str
    is_general: bool
    config_json: dict[str, Any]
    updated_at: str


@dataclass(frozen=True)
class GameAssignmentRecord:
    id: int
    user_id: int
    console: str
    game_id: str
    profile_id: int
    profile_name: str = ""


@dataclass(frozen=True)
class GameScoreRecord:
    id: int
    user_id: int
    console: str
    game_id: str
    high_score: int
    play_count: int
    updated_at: str
    variant: str = "standard"


class MovaRepository:
    """Capa de acceso a datos de MOVA sobre PostgreSQL (`mova_db`) o respaldo local SQLite."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def status(self):
        return self.db.status

    # ------------------------------------------------------------------
    # Usuarios y autenticación
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_user(row: tuple[Any, ...]) -> UserRecord:
        return UserRecord(
            id=int(row[0]),
            username=str(row[1]),
            display_name=str(row[2]),
            is_guest=bool(row[4]),
            created_at=str(row[5]),
            last_login=str(row[6]) if row[6] is not None else None,
        )

    def ensure_default_guest(self) -> UserRecord:
        """Garantiza la existencia del perfil principal de acceso inmediato (`default`)."""
        existing = self.get_user_by_username("default")
        if existing is not None:
            return existing
        now = _utc_now_iso()
        uid = self.db.execute_insert(
            "INSERT INTO users (username, display_name, password_hash, is_guest, created_at, last_login) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("default", "Jugador principal", "", True if self.db.is_postgres else 1, now, now),
        )
        return UserRecord(
            id=uid,
            username="default",
            display_name="Jugador principal",
            is_guest=True,
            created_at=now,
            last_login=now,
        )

    def get_or_create_guest_user(
        self,
        username: str = "invitado",
        display_name: str = "Jugador invitado",
    ) -> UserRecord:
        """Acceso rápido de un clic sin contraseña para accesibilidad inmediata."""
        uname = normalize_username(username)
        existing = self.get_user_by_username(uname)
        now = _utc_now_iso()
        if existing is not None:
            self.db.execute(
                "UPDATE users SET last_login = ? WHERE id = ?",
                (now, existing.id),
            )
            return UserRecord(
                id=existing.id,
                username=existing.username,
                display_name=existing.display_name,
                is_guest=existing.is_guest,
                created_at=existing.created_at,
                last_login=now,
            )
        uid = self.db.execute_insert(
            "INSERT INTO users (username, display_name, password_hash, is_guest, created_at, last_login) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                uname,
                display_name.strip() or "Jugador invitado",
                "",
                True if self.db.is_postgres else 1,
                now,
                now,
            ),
        )
        return UserRecord(
            id=uid,
            username=uname,
            display_name=display_name.strip() or "Jugador invitado",
            is_guest=True,
            created_at=now,
            last_login=now,
        )

    def create_user(
        self,
        username: str,
        display_name: str,
        password: str = "",
        *,
        is_guest: bool = False,
    ) -> UserRecord:
        """Registra una cuenta nueva con usuario único y hash PBKDF2-HMAC-SHA256."""
        uname = normalize_username(username)
        dname = display_name.strip()
        if not dname:
            raise ValueError("El nombre visible es obligatorio.")
        if self.get_user_by_username(uname) is not None:
            raise ValueError(f"El usuario «{uname}» ya existe.")

        pw_hash = "" if is_guest else hash_password(password)
        now = _utc_now_iso()
        guest_val: Any = bool(is_guest) if self.db.is_postgres else (1 if is_guest else 0)
        uid = self.db.execute_insert(
            "INSERT INTO users (username, display_name, password_hash, is_guest, created_at, last_login) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (uname, dname, pw_hash, guest_val, now, now),
        )
        return UserRecord(
            id=uid,
            username=uname,
            display_name=dname,
            is_guest=bool(is_guest),
            created_at=now,
            last_login=now,
        )

    def authenticate_user(self, username: str, password: str) -> Optional[UserRecord]:
        """Valida credenciales de usuario y actualiza `last_login` si son correctas."""
        cleaned = username.strip().lower()
        if not cleaned:
            return None
        row = self.db.fetchone(
            "SELECT id, username, display_name, password_hash, is_guest, created_at, last_login "
            "FROM users WHERE username = ?",
            (cleaned,),
        )
        if row is None:
            return None
        stored_hash = str(row[3] or "")
        is_guest = bool(row[4])
        if is_guest:
            return None
        if not verify_password(password, stored_hash):
            return None
        now = _utc_now_iso()
        self.db.execute("UPDATE users SET last_login = ? WHERE id = ?", (now, int(row[0])))
        return UserRecord(
            id=int(row[0]),
            username=str(row[1]),
            display_name=str(row[2]),
            is_guest=False,
            created_at=str(row[5]),
            last_login=now,
        )

    def get_user_by_id(self, user_id: int) -> Optional[UserRecord]:
        row = self.db.fetchone(
            "SELECT id, username, display_name, password_hash, is_guest, created_at, last_login "
            "FROM users WHERE id = ?",
            (int(user_id),),
        )
        return self._row_to_user(row) if row is not None else None

    def get_user_by_username(self, username: str) -> Optional[UserRecord]:
        cleaned = username.strip().lower()
        if not cleaned:
            return None
        row = self.db.fetchone(
            "SELECT id, username, display_name, password_hash, is_guest, created_at, last_login "
            "FROM users WHERE username = ?",
            (cleaned,),
        )
        return self._row_to_user(row) if row is not None else None

    def list_users(self) -> list[UserRecord]:
        rows = self.db.fetchall(
            "SELECT id, username, display_name, password_hash, is_guest, created_at, last_login "
            "FROM users ORDER BY is_guest DESC, display_name ASC"
        )
        return [self._row_to_user(r) for r in rows]

    def delete_user(self, user_id: int) -> bool:
        user = self.get_user_by_id(user_id)
        if user is None:
            return False
        if user.username == "default":
            raise ValueError("El perfil principal no se puede eliminar.")
        rem = self.get_remembered_user()
        if rem is not None and rem.id == user.id:
            self.set_remembered_user(None)
        deleted = self.db.execute("DELETE FROM users WHERE id = ?", (int(user_id),))
        return deleted > 0

    def set_remembered_user(self, user_id: Optional[int]) -> None:
        if user_id is None:
            self.db.execute("DELETE FROM app_session WHERE key = ?", ("remembered_user_id",))
            return
        user = self.get_user_by_id(int(user_id))
        if user is None or user.is_guest:
            # Modo invitado nunca persiste inicio de sesión automático al reiniciar la app
            self.db.execute("DELETE FROM app_session WHERE key = ?", ("remembered_user_id",))
            return
        val = str(int(user_id))
        existing = self.db.fetchone(
            "SELECT value FROM app_session WHERE key = ?", ("remembered_user_id",)
        )
        if existing is None:
            self.db.execute(
                "INSERT INTO app_session (key, value) VALUES (?, ?)",
                ("remembered_user_id", val),
            )
        else:
            self.db.execute(
                "UPDATE app_session SET value = ? WHERE key = ?",
                (val, "remembered_user_id"),
            )

    def get_remembered_user(self) -> Optional[UserRecord]:
        row = self.db.fetchone(
            "SELECT value FROM app_session WHERE key = ?", ("remembered_user_id",)
        )
        if row is None:
            return None
        try:
            uid = int(row[0])
        except (ValueError, TypeError):
            return None
        user = self.get_user_by_id(uid)
        if user is None or user.is_guest:
            return None
        return user

    def get_app_setting(self, key: str, default: str = "") -> str:
        row = self.db.fetchone(
            "SELECT value FROM app_session WHERE key = ?", (f"setting:{key}",)
        )
        return str(row[0]) if row is not None else default

    def set_app_setting(self, key: str, value: str) -> None:
        full_key = f"setting:{key}"
        existing = self.db.fetchone(
            "SELECT value FROM app_session WHERE key = ?", (full_key,)
        )
        if existing is None:
            self.db.execute(
                "INSERT INTO app_session (key, value) VALUES (?, ?)",
                (full_key, str(value)),
            )
        else:
            self.db.execute(
                "UPDATE app_session SET value = ? WHERE key = ?",
                (str(value), full_key),
            )

    # ------------------------------------------------------------------
    # Perfiles de calibración (`calibration_profiles`)
    # ------------------------------------------------------------------

    @staticmethod
    def _decode_json_field(raw: Any) -> dict[str, Any]:
        if isinstance(raw, dict):
            return dict(raw)
        if isinstance(raw, str):
            return dict(json.loads(raw))
        return {}

    def _row_to_profile(self, row: tuple[Any, ...]) -> CalibrationProfileRecord:
        return CalibrationProfileRecord(
            id=int(row[0]),
            user_id=int(row[1]),
            name=str(row[2]),
            console=str(row[3]),
            is_general=bool(row[4]),
            config_json=self._decode_json_field(row[5]),
            updated_at=str(row[6]),
        )

    def upsert_calibration_profile(
        self,
        user_id: int,
        name: str,
        console: str,
        config_json: dict[str, Any],
        *,
        is_general: bool = False,
    ) -> CalibrationProfileRecord:
        """Inserta o actualiza una configuración calibrada aislada por `(user_id, console, name)`."""
        cid = console.strip().lower()
        cname = name.strip()
        if not cname:
            raise ValueError("El nombre de la configuración es obligatorio.")
        now = _utc_now_iso()
        serialized = json.dumps(config_json, ensure_ascii=False)
        gen_val: Any = bool(is_general) if self.db.is_postgres else (1 if is_general else 0)
        false_val: Any = False if self.db.is_postgres else 0

        if is_general:
            self.db.execute(
                "UPDATE calibration_profiles SET is_general = ? WHERE user_id = ? AND console = ?",
                (false_val, int(user_id), cid),
            )

        existing = self.db.fetchone(
            "SELECT id FROM calibration_profiles WHERE user_id = ? AND console = ? AND name = ?",
            (int(user_id), cid, cname),
        )
        if existing is not None:
            pid = int(existing[0])
            self.db.execute(
                "UPDATE calibration_profiles SET is_general = ?, config_json = ?, updated_at = ? "
                "WHERE id = ?",
                (gen_val, serialized, now, pid),
            )
        else:
            pid = self.db.execute_insert(
                "INSERT INTO calibration_profiles (user_id, name, console, is_general, config_json, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (int(user_id), cname, cid, gen_val, serialized, now),
            )
        return CalibrationProfileRecord(
            id=pid,
            user_id=int(user_id),
            name=cname,
            console=cid,
            is_general=bool(is_general),
            config_json=dict(config_json),
            updated_at=now,
        )

    def list_calibration_profiles(
        self, user_id: int, console: Optional[str] = None
    ) -> list[CalibrationProfileRecord]:
        if console is not None:
            rows = self.db.fetchall(
                "SELECT id, user_id, name, console, is_general, config_json, updated_at "
                "FROM calibration_profiles WHERE user_id = ? AND console = ? "
                "ORDER BY is_general DESC, LOWER(name) ASC",
                (int(user_id), console.strip().lower()),
            )
        else:
            rows = self.db.fetchall(
                "SELECT id, user_id, name, console, is_general, config_json, updated_at "
                "FROM calibration_profiles WHERE user_id = ? "
                "ORDER BY console ASC, is_general DESC, LOWER(name) ASC",
                (int(user_id),),
            )
        return [self._row_to_profile(r) for r in rows]

    def get_calibration_profile(
        self, user_id: int, console: str, name: str
    ) -> Optional[CalibrationProfileRecord]:
        row = self.db.fetchone(
            "SELECT id, user_id, name, console, is_general, config_json, updated_at "
            "FROM calibration_profiles WHERE user_id = ? AND console = ? AND name = ?",
            (int(user_id), console.strip().lower(), name.strip()),
        )
        return self._row_to_profile(row) if row is not None else None

    def rename_calibration_profile(
        self, user_id: int, console: str, old_name: str, new_name: str
    ) -> bool:
        rec = self.get_calibration_profile(user_id, console, old_name)
        if rec is None:
            return False
        updated_json = dict(rec.config_json)
        updated_json["name"] = new_name.strip()
        count = self.db.execute(
            "UPDATE calibration_profiles SET name = ?, config_json = ?, updated_at = ? WHERE id = ?",
            (new_name.strip(), json.dumps(updated_json, ensure_ascii=False), _utc_now_iso(), rec.id),
        )
        return count > 0

    def delete_calibration_profile(
        self, user_id: int, console: str, name: str
    ) -> bool:
        count = self.db.execute(
            "DELETE FROM calibration_profiles WHERE user_id = ? AND console = ? AND name = ?",
            (int(user_id), console.strip().lower(), name.strip()),
        )
        return count > 0

    def sync_json_directory_to_db(
        self, user_id: int, calibrations_dir: Path
    ) -> int:
        """Importa/sincroniza los JSON existentes en `calibrations_dir` hacia `calibration_profiles`."""
        synced = 0
        for fpath in list_calibrations(Path(calibrations_dir)):
            try:
                prof = load_calibration(fpath)
                if not prof.buttons:
                    continue
                self.upsert_calibration_profile(
                    user_id=user_id,
                    name=prof.name,
                    console=prof.console,
                    config_json=prof.to_dict(),
                    is_general=prof.is_general,
                )
                synced += 1
            except Exception:
                continue
        return synced

    def materialize_db_profiles_to_json(
        self, user_id: int, calibrations_dir: Path
    ) -> int:
        """Materializa en disco los perfiles guardados en BD que falten en la carpeta del usuario."""
        target_dir = Path(calibrations_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        existing_keys: set[tuple[str, str]] = set()
        for fpath in list_calibrations(target_dir):
            try:
                p = load_calibration(fpath)
                existing_keys.add((p.console.strip().lower(), p.name.strip().lower()))
            except Exception:
                continue

        written = 0
        for rec in self.list_calibration_profiles(user_id):
            key = (rec.console.strip().lower(), rec.name.strip().lower())
            if key in existing_keys:
                continue
            try:
                prof = CalibrationProfile.from_dict(rec.config_json)
                prof.is_general = rec.is_general
                if prof.buttons:
                    save_calibration(prof, directory=target_dir, overwrite=True)
                    written += 1
            except Exception:
                continue
        return written

    # ------------------------------------------------------------------
    # Asignaciones por juego (`game_assignments`)
    # ------------------------------------------------------------------

    def assign_game_profile(
        self,
        user_id: int,
        console: str,
        game_id: str,
        profile_id: int,
    ) -> GameAssignmentRecord:
        cid = console.strip().lower()
        gid = str(game_id).strip()
        existing = self.db.fetchone(
            "SELECT id FROM game_assignments WHERE user_id = ? AND console = ? AND game_id = ?",
            (int(user_id), cid, gid),
        )
        if existing is not None:
            aid = int(existing[0])
            self.db.execute(
                "UPDATE game_assignments SET profile_id = ? WHERE id = ?",
                (int(profile_id), aid),
            )
        else:
            aid = self.db.execute_insert(
                "INSERT INTO game_assignments (user_id, console, game_id, profile_id) "
                "VALUES (?, ?, ?, ?)",
                (int(user_id), cid, gid, int(profile_id)),
            )
        pname_row = self.db.fetchone(
            "SELECT name FROM calibration_profiles WHERE id = ?", (int(profile_id),)
        )
        pname = str(pname_row[0]) if pname_row is not None else ""
        return GameAssignmentRecord(
            id=aid,
            user_id=int(user_id),
            console=cid,
            game_id=gid,
            profile_id=int(profile_id),
            profile_name=pname,
        )

    def assign_game_profile_by_name(
        self,
        user_id: int,
        console: str,
        game_id: str,
        profile_name: str,
    ) -> Optional[GameAssignmentRecord]:
        rec = self.get_calibration_profile(user_id, console, profile_name)
        if rec is None:
            return None
        return self.assign_game_profile(user_id, console, game_id, rec.id)

    def get_game_assignment(
        self, user_id: int, console: str, game_id: str
    ) -> Optional[GameAssignmentRecord]:
        row = self.db.fetchone(
            "SELECT ga.id, ga.user_id, ga.console, ga.game_id, ga.profile_id, cp.name "
            "FROM game_assignments ga "
            "JOIN calibration_profiles cp ON cp.id = ga.profile_id "
            "WHERE ga.user_id = ? AND ga.console = ? AND ga.game_id = ?",
            (int(user_id), console.strip().lower(), str(game_id).strip()),
        )
        if row is None:
            return None
        return GameAssignmentRecord(
            id=int(row[0]),
            user_id=int(row[1]),
            console=str(row[2]),
            game_id=str(row[3]),
            profile_id=int(row[4]),
            profile_name=str(row[5]),
        )

    def list_game_assignments(
        self, user_id: int, console: Optional[str] = None
    ) -> list[GameAssignmentRecord]:
        if console is not None:
            rows = self.db.fetchall(
                "SELECT ga.id, ga.user_id, ga.console, ga.game_id, ga.profile_id, cp.name "
                "FROM game_assignments ga "
                "JOIN calibration_profiles cp ON cp.id = ga.profile_id "
                "WHERE ga.user_id = ? AND ga.console = ?",
                (int(user_id), console.strip().lower()),
            )
        else:
            rows = self.db.fetchall(
                "SELECT ga.id, ga.user_id, ga.console, ga.game_id, ga.profile_id, cp.name "
                "FROM game_assignments ga "
                "JOIN calibration_profiles cp ON cp.id = ga.profile_id "
                "WHERE ga.user_id = ?",
                (int(user_id),),
            )
        return [
            GameAssignmentRecord(
                id=int(r[0]),
                user_id=int(r[1]),
                console=str(r[2]),
                game_id=str(r[3]),
                profile_id=int(r[4]),
                profile_name=str(r[5]),
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Récords y conteo de partidas (`game_scores`)
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_variant(variant: Optional[str]) -> str:
        raw = str(variant or "").strip().lower()
        return "extended" if raw in ("extended", "extendido") else "standard"

    def record_game_score(
        self,
        user_id: int,
        console: str,
        game_id: str,
        score: int,
        variant: str = "standard",
    ) -> GameScoreRecord:
        cid = console.strip().lower()
        gid = str(game_id).strip()
        var = self._normalize_variant(variant)
        now = _utc_now_iso()
        existing = self.db.fetchone(
            "SELECT id, high_score, play_count FROM game_scores "
            "WHERE user_id = ? AND console = ? AND game_id = ? AND variant = ?",
            (int(user_id), cid, gid, var),
        )
        if existing is not None:
            sid = int(existing[0])
            new_high = max(int(existing[1]), int(score))
            new_count = int(existing[2]) + 1
            self.db.execute(
                "UPDATE game_scores SET high_score = ?, play_count = ?, updated_at = ? WHERE id = ?",
                (new_high, new_count, now, sid),
            )
        else:
            new_high = max(0, int(score))
            new_count = 1
            sid = self.db.execute_insert(
                "INSERT INTO game_scores (user_id, console, game_id, variant, high_score, play_count, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (int(user_id), cid, gid, var, new_high, new_count, now),
            )
        return GameScoreRecord(
            id=sid,
            user_id=int(user_id),
            console=cid,
            game_id=gid,
            high_score=new_high,
            play_count=new_count,
            updated_at=now,
            variant=var,
        )

    def get_game_score(
        self,
        user_id: int,
        console: str,
        game_id: str,
        variant: str = "standard",
    ) -> Optional[GameScoreRecord]:
        var = self._normalize_variant(variant)
        row = self.db.fetchone(
            "SELECT id, user_id, console, game_id, high_score, play_count, updated_at, variant "
            "FROM game_scores WHERE user_id = ? AND console = ? AND game_id = ? AND variant = ?",
            (int(user_id), console.strip().lower(), str(game_id).strip(), var),
        )
        if row is None:
            return None
        return GameScoreRecord(
            id=int(row[0]),
            user_id=int(row[1]),
            console=str(row[2]),
            game_id=str(row[3]),
            high_score=int(row[4]),
            play_count=int(row[5]),
            updated_at=str(row[6]),
            variant=self._normalize_variant(row[7]),
        )

    def list_game_scores(
        self,
        user_id: int,
        console: Optional[str] = None,
        variant: Optional[str] = None,
    ) -> list[GameScoreRecord]:
        clauses = ["user_id = ?"]
        params: list[Any] = [int(user_id)]
        if console is not None:
            clauses.append("console = ?")
            params.append(console.strip().lower())
        if variant is not None and str(variant).strip().lower() not in ("", "all", "todas", "todos"):
            clauses.append("variant = ?")
            params.append(self._normalize_variant(variant))
        where_sql = " AND ".join(clauses)
        rows = self.db.fetchall(
            "SELECT id, user_id, console, game_id, high_score, play_count, updated_at, variant "
            f"FROM game_scores WHERE {where_sql}",
            tuple(params),
        )
        return [
            GameScoreRecord(
                id=int(r[0]),
                user_id=int(r[1]),
                console=str(r[2]),
                game_id=str(r[3]),
                high_score=int(r[4]),
                play_count=int(r[5]),
                updated_at=str(r[6]),
                variant=self._normalize_variant(r[7]),
            )
            for r in rows
        ]
