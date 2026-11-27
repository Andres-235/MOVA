"""Persistencia local de récords y registro de sesiones por modo (F.3.2, R15.4).

Guarda los récords locales en `data/scores.json` separando partidas jugadas con
gestos faciales (`gestos`) de las jugadas en modo «Jugar sin gestos» (`sin_gestos`).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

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
    ) -> int:
        """Registra el puntaje y modo (`gestos` o `sin_gestos`, R15.4) y devuelve el récord."""
        normalized_mode = "sin_gestos" if mode == "sin_gestos" else "gestos"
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
        self._save_raw(data)
        return best

    def get_summary(self, profile_name: str = "default") -> dict[str, dict[str, int]]:
        data = self._load_raw()
        return dict(data.get("profiles", {}).get(profile_name, {}))
