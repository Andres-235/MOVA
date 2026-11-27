"""Biblioteca por perfil/cuenta de Configuraciones Generales, asociaciones juego↔config y favoritos.

Reglas cubiertas (100 % desacoplado de la UI — Parte C1):
- R2.9 / R2.18 / R4.21 / B2.1–B2.3 [C]: Aislamiento completo por perfil/cuenta local.
- B3.5 / B4.3 / B4.4 [C]: Estado de «Configuración General» obligatoria por consola
  (incluyendo Control Cuadrado / Minijuegos).
- R4.5 / R4.6 / R4.7 / R4.10–R4.14 [C]: Asociación N:M juego↔configuración, última
  configuración usada por juego, listado de juegos asignados (tooltip y advertencias) y
  desvinculación limpia al eliminar.
- R3.16 / B16.1 [C]: Favoritos locales por consola y cuenta.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from .storage import (
    DEFAULT_CALIBRATIONS_DIR,
    CalibrationProfile,
    get_account_calibrations_dir,
    is_profile_feature_compatible,
    list_calibrations,
    load_calibration,
    set_general_flag_in_file,
)


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


@dataclass(frozen=True)
class LocalAccountInfo:
    """Metadatos de un perfil/cuenta local aislado."""

    account_id: str
    display_name: str


class AccountRegistry:
    """Gestiona perfiles/cuentas locales aislados en un mismo computador (R2.9, R2.18, B2)."""

    def __init__(self, base_calibrations_dir: Optional[Path] = None) -> None:
        self.base_dir = (
            Path(base_calibrations_dir)
            if base_calibrations_dir is not None
            else DEFAULT_CALIBRATIONS_DIR
        )
        self._meta_path = self.base_dir / ".meta" / "accounts.json"

    def _load_raw(self) -> dict[str, Any]:
        if not self._meta_path.exists():
            return {
                "active_account": "default",
                "accounts": {"default": "Jugador principal"},
            }
        try:
            with self._meta_path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                accounts = data.setdefault("accounts", {})
                if not accounts:
                    accounts["default"] = "Jugador principal"
                active = data.get("active_account", "default")
                if active not in accounts:
                    data["active_account"] = next(iter(accounts.keys()))
                return data
        except Exception:
            pass
        return {
            "active_account": "default",
            "accounts": {"default": "Jugador principal"},
        }

    def _save_raw(self, data: dict[str, Any]) -> None:
        _atomic_write(self._meta_path, data)

    def list_accounts(self) -> list[LocalAccountInfo]:
        data = self._load_raw()
        accounts: dict[str, str] = data["accounts"]
        result = [
            LocalAccountInfo(account_id=aid, display_name=name)
            for aid, name in accounts.items()
        ]
        result.sort(key=lambda a: (0 if a.account_id == "default" else 1, a.display_name.lower()))
        return result

    def active_account(self) -> LocalAccountInfo:
        data = self._load_raw()
        aid = data["active_account"]
        return LocalAccountInfo(account_id=aid, display_name=data["accounts"][aid])

    def set_active_account(self, account_id: str) -> LocalAccountInfo:
        data = self._load_raw()
        if account_id not in data["accounts"]:
            raise KeyError(f"Perfil local desconocido: '{account_id}'.")
        data["active_account"] = account_id
        self._save_raw(data)
        return LocalAccountInfo(
            account_id=account_id, display_name=data["accounts"][account_id]
        )

    def create_account(self, display_name: str) -> LocalAccountInfo:
        """Crea un perfil local nuevo con nombre obligatorio y único (B2.2)."""
        cleaned = display_name.strip()
        if not cleaned:
            raise ValueError("El nombre del perfil es obligatorio (B2.2).")
        data = self._load_raw()
        existing_lower = {v.strip().lower() for v in data["accounts"].values()}
        if cleaned.lower() in existing_lower:
            raise ValueError(f"Ya existe un perfil llamado '{cleaned}' (B2.2).")

        base_slug = cleaned.lower().replace(" ", "_")
        slug = "".join(ch for ch in base_slug if ch.isalnum() or ch in ("_", "-")) or "perfil"
        candidate = slug
        idx = 2
        while candidate in data["accounts"] or candidate == "default":
            candidate = f"{slug}_{idx}"
            idx += 1

        data["accounts"][candidate] = cleaned
        self._save_raw(data)
        acc_dir = self.get_account_dir(candidate)
        acc_dir.mkdir(parents=True, exist_ok=True)
        return LocalAccountInfo(account_id=candidate, display_name=cleaned)

    def delete_account(self, account_id: str) -> None:
        """Elimina un perfil local y sus configuraciones aisladas (B2.3, R2.23)."""
        if account_id == "default":
            raise ValueError("El perfil principal no se puede eliminar.")
        data = self._load_raw()
        if account_id not in data["accounts"]:
            return
        acc_dir = self.get_account_dir(account_id)
        if acc_dir.exists() and acc_dir != self.base_dir:
            shutil.rmtree(acc_dir, ignore_errors=True)
        data["accounts"].pop(account_id, None)
        if data["active_account"] == account_id:
            data["active_account"] = "default"
        self._save_raw(data)

    def get_account_dir(self, account_id: str) -> Path:
        return get_account_calibrations_dir(self.base_dir, account_id=account_id)


class ConfigurationLibrary:
    """Gestiona Configuraciones Generales, asociaciones juego↔config y favoritos de una cuenta."""

    def __init__(self, calibrations_dir: Path, account_id: str = "default") -> None:
        self.calibrations_dir = Path(calibrations_dir)
        self.account_id = account_id
        self._state_path = self.calibrations_dir / ".meta" / "library_state.json"

    @property
    def attempt_counters_path(self) -> Path:
        """Ruta aislada por cuenta para persistir contadores de intentos (R8.6)."""
        return self.calibrations_dir / ".meta" / "attempt_counters.json"

    def _load_state(self) -> dict[str, Any]:
        if not self._state_path.exists():
            return {
                "general_configs": {},      # console_id -> config_name
                "game_configs": {},         # console_id -> {game_id: [config_names]}
                "game_titles": {},          # f"{console_id}:{game_id}" -> display title
                "last_config_by_game": {},  # f"{console_id}:{game_id}" -> config_name
                "favorites": {},            # console_id -> [game_ids]
            }
        try:
            with self._state_path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                data.setdefault("general_configs", {})
                data.setdefault("game_configs", {})
                data.setdefault("game_titles", {})
                data.setdefault("last_config_by_game", {})
                data.setdefault("favorites", {})
                return data
        except Exception:
            pass
        return {
            "general_configs": {},
            "game_configs": {},
            "game_titles": {},
            "last_config_by_game": {},
            "favorites": {},
        }

    def _save_state(self, state: dict[str, Any]) -> None:
        _atomic_write(self._state_path, state)

    # ------------------------------------------------------------------
    # Configuraciones por consola (Configuración General SIEMPRE primera)
    # ------------------------------------------------------------------

    def list_console_configs(
        self, console_id: str, include_incompatible: bool = False
    ) -> list[tuple[Path, CalibrationProfile]]:
        """Lista las configuraciones de una consola con «Configuración General» primero."""
        cid = console_id.strip().lower()
        state = self._load_state()
        tracked_general = str(state["general_configs"].get(cid, "")).strip().lower()

        entries: list[tuple[Path, CalibrationProfile]] = []
        for fpath in list_calibrations(self.calibrations_dir):
            try:
                prof = load_calibration(fpath)
            except Exception:
                continue
            if prof.console.strip().lower() != cid:
                continue
            if not prof.buttons:
                continue
            if not include_incompatible and not is_profile_feature_compatible(prof):
                continue
            # Sincronizar bandera is_general si estaba registrada en el estado
            if not prof.is_general and tracked_general and prof.name.strip().lower() == tracked_general:
                prof.is_general = True
            entries.append((fpath, prof))

        entries.sort(
            key=lambda item: (
                0 if item[1].is_general else 1,
                item[1].name.strip().lower(),
            )
        )
        return entries

    def get_general_config(
        self, console_id: str
    ) -> Optional[tuple[Path, CalibrationProfile]]:
        """Devuelve la «Configuración General» vigente de `console_id`, o None si falta (B4)."""
        for fpath, prof in self.list_console_configs(console_id):
            if prof.is_general:
                return fpath, prof
        return None

    def has_general_config(self, console_id: str) -> bool:
        """Indica si `console_id` ya completó su primera «Configuración General» (B3.5, B4.4)."""
        return self.get_general_config(console_id) is not None

    def set_general_config(
        self, console_id: str, path: Path, profile: CalibrationProfile
    ) -> CalibrationProfile:
        """Establece una configuración como la «Configuración General» única de su consola."""
        cid = console_id.strip().lower()
        target_resolved = Path(path).resolve()

        # Quitar marca is_general de cualquier configuración general previa de la misma consola
        for fpath, other in self.list_console_configs(cid, include_incompatible=True):
            if fpath.resolve() != target_resolved and other.is_general:
                try:
                    set_general_flag_in_file(fpath, False)
                except Exception:
                    pass

        updated = set_general_flag_in_file(path, True)
        state = self._load_state()
        state["general_configs"][cid] = updated.name
        self._save_state(state)
        return updated

    # ------------------------------------------------------------------
    # Asociaciones Juego ↔ Configuración (R4.5, R4.7, R4.10–R4.14)
    # ------------------------------------------------------------------

    def assign_config_to_game(
        self,
        console_id: str,
        game_id: str,
        game_title: str,
        config_name: str,
        set_as_last: bool = True,
    ) -> None:
        """Asocia una configuración guardada con un juego de la consola (R4.5, R4.7)."""
        cid = console_id.strip().lower()
        gid = str(game_id)
        cname = config_name.strip()
        if not cid or not gid or not cname:
            return
        state = self._load_state()
        console_map = state["game_configs"].setdefault(cid, {})
        assigned: list[str] = console_map.setdefault(gid, [])
        if cname not in assigned:
            assigned.append(cname)
        state["game_titles"][f"{cid}:{gid}"] = game_title.strip() or gid
        if set_as_last:
            state["last_config_by_game"][f"{cid}:{gid}"] = cname
        self._save_state(state)

    def get_last_config_for_game(
        self, console_id: str, game_id: str
    ) -> Optional[str]:
        """Devuelve el nombre de la última configuración usada en este juego (R4.7)."""
        cid = console_id.strip().lower()
        state = self._load_state()
        return state["last_config_by_game"].get(f"{cid}:{game_id}")

    def get_games_for_config(
        self, console_id: str, config_name: str
    ) -> list[str]:
        """Lista los títulos de los juegos de esa consola asignados a `config_name`."""
        cid = console_id.strip().lower()
        target = config_name.strip().lower()
        state = self._load_state()
        console_map: dict[str, list[str]] = state["game_configs"].get(cid, {})
        titles: dict[str, str] = state["game_titles"]
        matched: list[str] = []
        for gid, cfg_list in console_map.items():
            if any(c.strip().lower() == target for c in cfg_list):
                matched.append(titles.get(f"{cid}:{gid}", gid))
        matched.sort(key=str.lower)
        return matched

    def format_config_tooltip(
        self, console_id: str, profile: CalibrationProfile
    ) -> str:
        """Construye el texto del tooltip (hover) con los juegos asignados a esta configuración."""
        games = self.get_games_for_config(console_id, profile.name)
        header = (
            f"{profile.name} (Configuración General)"
            if profile.is_general
            else profile.name
        )
        if games:
            bullets = "\n".join(f"• {g}" for g in games)
            return f"{header}\nJuegos asignados ({len(games)}):\n{bullets}"
        if profile.is_general:
            return (
                f"{header}\nSin juegos asignados explícitamente todavía.\n"
                "Se ofrece por defecto para todos los juegos de esta consola."
            )
        return f"{header}\nSin juegos asignados todavía."

    def on_config_renamed(
        self, console_id: str, old_name: str, new_name: str
    ) -> None:
        """Actualiza todas las asociaciones y referencias tras renombrar una configuración."""
        cid = console_id.strip().lower()
        old_l = old_name.strip().lower()
        state = self._load_state()

        if str(state["general_configs"].get(cid, "")).strip().lower() == old_l:
            state["general_configs"][cid] = new_name

        console_map: dict[str, list[str]] = state["game_configs"].get(cid, {})
        for gid, cfg_list in console_map.items():
            console_map[gid] = [
                new_name if c.strip().lower() == old_l else c for c in cfg_list
            ]

        prefix = f"{cid}:"
        for key, val in list(state["last_config_by_game"].items()):
            if key.startswith(prefix) and str(val).strip().lower() == old_l:
                state["last_config_by_game"][key] = new_name

        self._save_state(state)

    def on_config_deleted(self, console_id: str, config_name: str) -> list[str]:
        """Desvincula todos los juegos que usaban `config_name` y devuelve sus títulos (R4.14)."""
        cid = console_id.strip().lower()
        target = config_name.strip().lower()
        affected = self.get_games_for_config(cid, config_name)
        state = self._load_state()

        if str(state["general_configs"].get(cid, "")).strip().lower() == target:
            state["general_configs"].pop(cid, None)

        console_map: dict[str, list[str]] = state["game_configs"].get(cid, {})
        for gid in list(console_map.keys()):
            remaining = [c for c in console_map[gid] if c.strip().lower() != target]
            if remaining:
                console_map[gid] = remaining
            else:
                console_map.pop(gid, None)

        prefix = f"{cid}:"
        for key, val in list(state["last_config_by_game"].items()):
            if key.startswith(prefix) and str(val).strip().lower() == target:
                state["last_config_by_game"].pop(key, None)

        self._save_state(state)
        return affected

    # ------------------------------------------------------------------
    # Favoritos locales por consola (R3.16, B16.1)
    # ------------------------------------------------------------------

    def is_favorite(self, console_id: str, game_id: str) -> bool:
        cid = console_id.strip().lower()
        state = self._load_state()
        return str(game_id) in state["favorites"].get(cid, [])

    def toggle_favorite(self, console_id: str, game_id: str) -> bool:
        cid = console_id.strip().lower()
        gid = str(game_id)
        state = self._load_state()
        favs: list[str] = state["favorites"].setdefault(cid, [])
        if gid in favs:
            favs.remove(gid)
            is_fav = False
        else:
            favs.append(gid)
            is_fav = True
        self._save_state(state)
        return is_fav
