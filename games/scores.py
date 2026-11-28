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

DEFAULT_SCORES_PATH = get_scores_path()


class ScoreStore:
    """Almacén local JSON de récords y conteo de partidas por modo."""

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

    def get_high_score(self, score_key: str, profile_name: str = "default") -> int:
        data = self._load_raw()
        prof = data.get("profiles", {}).get(profile_name, {})
        entry = prof.get(score_key, {})
        return int(entry.get("best_score", 0))

    def record_session(
        self,
        score_key: str,
        score: int,
        mode: str = "gestos",
        profile_name: str = "default",
        duration_s: Optional[float] = None,
        gesture_counts: Optional[Mapping[str, int]] = None,
        played_at: Optional[str] = None,
    ) -> int:
        """Registra puntaje, modo, duración real (`duration_s`), gestos y `played_at` ISO."""
        normalized_mode = "sin_gestos" if mode == "sin_gestos" else "gestos"
        has_duration = duration_s is not None
        clean_duration: Optional[float] = None
        if has_duration:
            raw_dur = max(0.0, float(duration_s or 0.0))
            clean_duration = round(raw_dur, 2) if raw_dur >= 0.01 else round(raw_dur, 4)

        clean_gestures: dict[str, int] = {}
        if isinstance(gesture_counts, Mapping):
            for raw_label, raw_count in gesture_counts.items():
                lbl = str(raw_label or "").strip()
                try:
                    cnt = int(raw_count or 0)
                except (TypeError, ValueError):
                    cnt = 0
                if lbl and cnt > 0:
                    clean_gestures[lbl] = clean_gestures.get(lbl, 0) + cnt
        iso_ts = (
            played_at.strip()
            if isinstance(played_at, str) and played_at.strip()
            else datetime.now().astimezone().isoformat()
        )

        data = self._load_raw()
        prof = data.setdefault("profiles", {}).setdefault(profile_name, {})
        entry = prof.setdefault(
            score_key,
            {"best_score": 0, "sessions_gestos": 0, "sessions_sin_gestos": 0},
        )
        best = max(int(entry.get("best_score", 0)), int(score))
        entry["best_score"] = best
        key_count = f"sessions_{normalized_mode}"
        entry[key_count] = int(entry.get(key_count, 0)) + 1

        # Mantener compatibilidad con registros antiguos sin `duration_s`:
        # solo acumular/escribir duración cuando haya una duración real positiva.
        if clean_duration is not None and clean_duration > 0.0:
            raw_prev = entry.get("duration_s", entry.get("play_time_seconds"))
            prev_duration = float(raw_prev) if isinstance(raw_prev, (int, float)) and raw_prev > 0 else 0.0
            entry["duration_s"] = round(prev_duration + clean_duration, 2)

        prev_gestures_raw = entry.get("gesture_counts")
        merged_gestures: dict[str, int] = {}
        if isinstance(prev_gestures_raw, dict):
            for k, v in prev_gestures_raw.items():
                lbl = str(k or "").strip()
                try:
                    cnt = int(v or 0)
                except (TypeError, ValueError):
                    cnt = 0
                if lbl and cnt > 0:
                    merged_gestures[lbl] = merged_gestures.get(lbl, 0) + cnt
        for lbl, cnt in clean_gestures.items():
            merged_gestures[lbl] = merged_gestures.get(lbl, 0) + cnt
        if merged_gestures:
            entry["gesture_counts"] = merged_gestures
        elif "gesture_counts" not in entry:
            entry["gesture_counts"] = {}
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
            "gesture_counts": clean_gestures,
            "played_at": iso_ts,
        }
        if clean_duration is not None and clean_duration > 0.0:
            hist_item["duration_s"] = clean_duration
        history.append(hist_item)
        if len(history) > 500:
            del history[:-500]

        self._save_raw(data)
        return best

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

    def get_summary(self, profile_name: str = "default") -> dict[str, dict[str, Any]]:
        data = self._load_raw()
        return dict(data.get("profiles", {}).get(profile_name, {}))
