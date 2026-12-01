"""Persistencia local de récords y registro de sesiones por modo (F.3.2, R15.4).

Guarda los récords locales en `data/scores.json` separando partidas jugadas con
gestos faciales (`gestos`) de las jugadas en modo «Jugar sin gestos» (`sin_gestos`).
"""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
from typing import Any, Mapping, Optional

from core.paths import get_scores_path
from .base import (
    GAME_VARIANT_EXTENDED,
    GAME_VARIANT_STANDARD,
    GAME_VARIANT_VALUES,
    normalize_game_variant,
)

DEFAULT_SCORES_PATH = get_scores_path()


def _clean_gesture_map(raw: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    if isinstance(raw, Mapping):
        for raw_label, raw_count in raw.items():
            lbl = str(raw_label or "").strip()
            try:
                cnt = int(raw_count or 0)
            except (TypeError, ValueError):
                cnt = 0
            if lbl and cnt > 0:
                out[lbl] = out.get(lbl, 0) + cnt
    return out


def _clean_duration(raw: Any) -> float:
    if isinstance(raw, (int, float)) and raw > 0:
        return float(raw)
    return 0.0


def _is_all_variants(variant: Optional[str]) -> bool:
    if variant is None:
        return True
    return str(variant).strip().lower() in ("", "all", "todas", "todos")


class ScoreStore:
    """Almacén local JSON de récords y conteo de partidas por modo y variante."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path is not None else DEFAULT_SCORES_PATH

    def _load_raw(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"profiles": {}}
        try:
            with self.path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                data.setdefault("profiles", {})
                return data
        except Exception:
            pass
        return {"profiles": {}}

    def _save_raw(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    @staticmethod
    def _extract_variants_map(entry: Any) -> dict[str, dict[str, Any]]:
        """Extrae el mapa de variantes (`standard` / `extended`); entradas antiguas van a `standard`."""
        if not isinstance(entry, dict):
            return {}
        raw_variants = entry.get("variants")
        if isinstance(raw_variants, dict) and raw_variants:
            out: dict[str, dict[str, Any]] = {}
            for raw_k, raw_bucket in raw_variants.items():
                if not isinstance(raw_bucket, dict):
                    continue
                vkey = normalize_game_variant(raw_bucket.get("variant") or raw_k)
                bucket = dict(raw_bucket)
                bucket["variant"] = vkey
                bucket["best_score"] = int(bucket.get("best_score", 0))
                bucket["sessions_gestos"] = int(bucket.get("sessions_gestos", 0))
                bucket["sessions_sin_gestos"] = int(bucket.get("sessions_sin_gestos", 0))
                bucket["gesture_counts"] = _clean_gesture_map(bucket.get("gesture_counts"))
                out[vkey] = bucket
            if out:
                return out

        legacy_variant = normalize_game_variant(entry.get("variant"))
        bucket: dict[str, Any] = {
            "variant": legacy_variant,
            "best_score": int(entry.get("best_score", 0)),
            "sessions_gestos": int(entry.get("sessions_gestos", 0)),
            "sessions_sin_gestos": int(entry.get("sessions_sin_gestos", 0)),
            "gesture_counts": _clean_gesture_map(entry.get("gesture_counts")),
        }
        dur = _clean_duration(entry.get("duration_s", entry.get("play_time_seconds")))
        if dur > 0.0:
            bucket["duration_s"] = round(dur, 2)
        if entry.get("played_at"):
            bucket["played_at"] = str(entry["played_at"])
        has_any = (
            bucket["best_score"] > 0
            or bucket["sessions_gestos"] > 0
            or bucket["sessions_sin_gestos"] > 0
            or dur > 0.0
            or bool(bucket["gesture_counts"])
        )
        return {legacy_variant: bucket} if has_any else {}

    @staticmethod
    def _recompute_entry_aggregates(entry: dict[str, Any]) -> None:
        variants = entry.get("variants")
        if not isinstance(variants, dict):
            return
        best = 0
        sess_g = 0
        sess_ng = 0
        total_dur = 0.0
        merged_gestures: dict[str, int] = {}
        latest_played = str(entry.get("played_at") or "")
        for vkey in GAME_VARIANT_VALUES:
            bucket = variants.get(vkey)
            if not isinstance(bucket, dict):
                continue
            best = max(best, int(bucket.get("best_score", 0)))
            sess_g += int(bucket.get("sessions_gestos", 0))
            sess_ng += int(bucket.get("sessions_sin_gestos", 0))
            total_dur += _clean_duration(bucket.get("duration_s"))
            for lbl, cnt in _clean_gesture_map(bucket.get("gesture_counts")).items():
                merged_gestures[lbl] = merged_gestures.get(lbl, 0) + cnt
            b_ts = str(bucket.get("played_at") or "")
            if b_ts and b_ts > latest_played:
                latest_played = b_ts
        entry["best_score"] = best
        entry["sessions_gestos"] = sess_g
        entry["sessions_sin_gestos"] = sess_ng
        if total_dur > 0.0:
            entry["duration_s"] = round(total_dur, 2)
        entry["gesture_counts"] = merged_gestures
        if latest_played:
            entry["played_at"] = latest_played

    def get_high_score(
        self,
        score_key: str,
        profile_name: str = "default",
        variant: Optional[str] = GAME_VARIANT_STANDARD,
    ) -> int:
        data = self._load_raw()
        prof = data.get("profiles", {}).get(profile_name, {})
        entry = prof.get(score_key, {})
        if not isinstance(entry, dict) or not entry:
            return 0
        if _is_all_variants(variant):
            vmap = self._extract_variants_map(entry)
            if vmap:
                return max(int(b.get("best_score", 0)) for b in vmap.values())
            return int(entry.get("best_score", 0))
        target = normalize_game_variant(variant)
        vmap = self._extract_variants_map(entry)
        bucket = vmap.get(target)
        return int(bucket.get("best_score", 0)) if isinstance(bucket, dict) else 0

    def sync_high_score(
        self,
        score_key: str,
        high_score: int,
        profile_name: str = "default",
        variant: str = GAME_VARIANT_STANDARD,
    ) -> int:
        """Sincroniza un récord remoto/SQL para `(score_key, variant)` sin mezclar variantes."""
        target = normalize_game_variant(variant)
        score_val = max(0, int(high_score))
        data = self._load_raw()
        prof = data.setdefault("profiles", {}).setdefault(profile_name, {})
        entry = prof.get(score_key)
        if not isinstance(entry, dict):
            entry = {
                "best_score": 0,
                "sessions_gestos": 0,
                "sessions_sin_gestos": 0,
                "variants": {},
            }
            prof[score_key] = entry
        variants = self._extract_variants_map(entry)
        bucket = variants.setdefault(
            target,
            {
                "variant": target,
                "best_score": 0,
                "sessions_gestos": 0,
                "sessions_sin_gestos": 0,
                "gesture_counts": {},
            },
        )
        prev = int(bucket.get("best_score", 0))
        new_best = max(prev, score_val)
        if new_best > prev or "variants" not in entry:
            bucket["best_score"] = new_best
            entry["variants"] = variants
            self._recompute_entry_aggregates(entry)
            self._save_raw(data)
        return new_best

    def record_session(
        self,
        score_key: str,
        score: int,
        mode: str = "gestos",
        profile_name: str = "default",
        duration_s: Optional[float] = None,
        gesture_counts: Optional[Mapping[str, int]] = None,
        played_at: Optional[str] = None,
        variant: str = GAME_VARIANT_STANDARD,
    ) -> int:
        """Registra puntaje, modo, variante, duración real (`duration_s`), gestos y `played_at` ISO."""
        normalized_mode = "sin_gestos" if mode == "sin_gestos" else "gestos"
        normalized_variant = normalize_game_variant(variant)
        has_duration = duration_s is not None
        clean_duration: Optional[float] = None
        if has_duration:
            raw_dur = max(0.0, float(duration_s or 0.0))
            clean_duration = round(raw_dur, 2) if raw_dur >= 0.01 else round(raw_dur, 4)

        clean_gestures = _clean_gesture_map(gesture_counts)
        iso_ts = (
            played_at.strip()
            if isinstance(played_at, str) and played_at.strip()
            else datetime.now().astimezone().isoformat()
        )

        data = self._load_raw()
        prof = data.setdefault("profiles", {}).setdefault(profile_name, {})
        entry = prof.get(score_key)
        if not isinstance(entry, dict):
            entry = {
                "best_score": 0,
                "sessions_gestos": 0,
                "sessions_sin_gestos": 0,
            }
            prof[score_key] = entry

        # Migrar sin pérdida entradas antiguas sin `variants` al bucket correspondiente (default: standard)
        variants = self._extract_variants_map(entry)
        bucket = variants.setdefault(
            normalized_variant,
            {
                "variant": normalized_variant,
                "best_score": 0,
                "sessions_gestos": 0,
                "sessions_sin_gestos": 0,
                "gesture_counts": {},
            },
        )
        variant_best = max(int(bucket.get("best_score", 0)), int(score))
        bucket["best_score"] = variant_best
        bucket["variant"] = normalized_variant
        key_count = f"sessions_{normalized_mode}"
        bucket[key_count] = int(bucket.get(key_count, 0)) + 1

        # Mantener compatibilidad con registros antiguos sin `duration_s`:
        # solo acumular/escribir duración cuando haya una duración real positiva.
        if clean_duration is not None and clean_duration > 0.0:
            prev_duration = _clean_duration(bucket.get("duration_s"))
            bucket["duration_s"] = round(prev_duration + clean_duration, 2)

        merged_bucket_gestures = _clean_gesture_map(bucket.get("gesture_counts"))
        for lbl, cnt in clean_gestures.items():
            merged_bucket_gestures[lbl] = merged_bucket_gestures.get(lbl, 0) + cnt
        bucket["gesture_counts"] = merged_bucket_gestures
        bucket["played_at"] = iso_ts

        entry["variants"] = variants
        self._recompute_entry_aggregates(entry)
        entry["played_at"] = iso_ts

        history = data.get("history")
        if not isinstance(history, list):
            history = []
            data["history"] = history
        hist_item: dict[str, Any] = {
            "profile_name": profile_name,
            "game_key": score_key,
            "score": int(score),
            "mode": normalized_mode,
            "variant": normalized_variant,
            "gesture_counts": clean_gestures,
            "played_at": iso_ts,
        }
        if clean_duration is not None and clean_duration > 0.0:
            hist_item["duration_s"] = clean_duration
        history.append(hist_item)
        if len(history) > 500:
            del history[:-500]

        self._save_raw(data)
        return variant_best

    def set_last_played(
        self,
        game_id: str,
        title: str,
        console_id: str,
        profile_name: str = "",
        account_id: str = "default",
        timestamp: Optional[str] = None,
    ) -> dict[str, Any]:
        """Persiste el último minijuego o ROM jugado en `scores.json`."""
        gid = str(game_id or "").strip()
        cid = str(console_id or "prototipo").strip().lower()
        acc = str(account_id or "default").strip() or "default"
        iso_ts = (
            timestamp.strip()
            if isinstance(timestamp, str) and timestamp.strip()
            else datetime.now().astimezone().isoformat()
        )
        record = {
            "game_id": gid,
            "title": str(title or "").strip() or gid,
            "console_id": cid,
            "profile_name": str(profile_name or "").strip(),
            "timestamp": iso_ts,
        }
        data = self._load_raw()
        lp_map = data.get("last_played")
        if not isinstance(lp_map, dict):
            lp_map = {}
            data["last_played"] = lp_map
        lp_map[acc] = record
        self._save_raw(data)
        return dict(record)

    def get_last_played(self, account_id: str = "default") -> Optional[dict[str, Any]]:
        """Devuelve el último registro `last_played` persistido para la cuenta indicada."""
        acc = str(account_id or "default").strip() or "default"
        data = self._load_raw()
        lp_map = data.get("last_played")
        if not isinstance(lp_map, dict):
            return None
        rec = lp_map.get(acc)
        if isinstance(rec, dict) and rec.get("game_id"):
            return dict(rec)
        if lp_map.get("game_id") and acc == "default":
            return dict(lp_map)
        return None

    def get_summary(
        self,
        profile_name: str = "default",
        variant: Optional[str] = None,
    ) -> dict[str, dict[str, Any]]:
        data = self._load_raw()
        prof = data.get("profiles", {}).get(profile_name, {})
        if not isinstance(prof, dict):
            return {}
        if _is_all_variants(variant):
            return dict(prof)
        target = normalize_game_variant(variant)
        filtered: dict[str, dict[str, Any]] = {}
        for gkey, entry in prof.items():
            vmap = self._extract_variants_map(entry)
            bucket = vmap.get(target)
            if not isinstance(bucket, dict):
                continue
            has_data = (
                int(bucket.get("sessions_gestos", 0)) > 0
                or int(bucket.get("sessions_sin_gestos", 0)) > 0
                or int(bucket.get("best_score", 0)) > 0
                or _clean_duration(bucket.get("duration_s")) > 0.0
            )
            if has_data:
                filtered[gkey] = dict(bucket)
        return filtered

    def get_history(
        self,
        profile_name: Optional[str] = None,
        variant: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Devuelve sesiones registradas con `variant` normalizado (`standard` por defecto)."""
        data = self._load_raw()
        raw_hist = data.get("history") or data.get("sessions") or []
        if not isinstance(raw_hist, list):
            return []
        filter_all = _is_all_variants(variant)
        target_variant = None if filter_all else normalize_game_variant(variant)
        result: list[dict[str, Any]] = []
        for item in raw_hist:
            if not isinstance(item, dict):
                continue
            prof = str(item.get("profile_name") or item.get("profile") or "default")
            if profile_name is not None and prof != profile_name:
                continue
            item_var = normalize_game_variant(item.get("variant"))
            if target_variant is not None and item_var != target_variant:
                continue
            copy_item = dict(item)
            copy_item["variant"] = item_var
            result.append(copy_item)
        return result
