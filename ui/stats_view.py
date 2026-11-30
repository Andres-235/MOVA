"""Vista Estadísticas completa (R11.2) conectada a ScoreStore y MovaRepository."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from database.repository import MovaRepository, UserRecord
from games import MINIGAME_CATALOG, ScoreStore
from ui.theme.layout import COLORS, LAYOUT, format_rom_title, style_scroll_area


def format_playtime(total_seconds: float) -> str:
    """Formatea tiempo total jugado (`0 min`, `< 1 min` para 1–59 s, `24 min`, `1 h 15 min`)."""
    raw = max(0.0, float(total_seconds or 0.0))
    if raw <= 0.0:
        return "0 min"
    if raw < 60.0:
        return "< 1 min"
    total_mins = int(raw) // 60
    hours, mins = divmod(total_mins, 60)
    if hours > 0:
        return f"{hours} h {mins} min" if mins > 0 else f"{hours} h"
    return f"{mins} min"


class StatsView(QWidget):
    """Resumen local de tiempo jugado, gesto más usado, partidas, récords y barras proporcionales."""

    def __init__(
        self,
        score_store: Optional[ScoreStore] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.score_store = score_store or ScoreStore()
        self._account_id: str = "default"
        self._repository: Optional[MovaRepository] = None
        self._user: Optional[UserRecord] = None
        self._stats_enabled: bool = True
        self._gesture_counts: dict[str, int] = {}
        self._top_gesture_override: Optional[str] = None
        self._kpi_items: list[tuple[QLabel, QLabel, bool, bool]] = []
        self._row_refs: list[tuple[QFrame, bool, QLabel, QProgressBar, QLabel]] = []
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        self._scroll = scroll
        content = QWidget(scroll)
        self._content = content
        root = QVBoxLayout(content)
        root.setContentsMargins(
            LAYOUT.page_margin_x,
            LAYOUT.page_margin_y,
            LAYOUT.page_margin_x,
            LAYOUT.page_margin_x,
        )
        root.setSpacing(16)

        center_row = QHBoxLayout()
        center_row.setContentsMargins(0, 0, 0, 0)
        center_row.setSpacing(0)
        center_row.addStretch(1)

        container = QWidget(content)
        self._container = container
        container.setMaximumWidth(LAYOUT.page_max_width)
        container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        cv = QVBoxLayout(container)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(16)

        lbl_h = QLabel("Estadísticas", container)
        lbl_h.setProperty("role", "hero")
        cv.addWidget(lbl_h)

        self.lbl_disabled_notice = QLabel(
            "La recopilación local está desactivada en Ajustes.", container
        )
        self.lbl_disabled_notice.setProperty("role", "subtitle")
        self.lbl_disabled_notice.hide()
        cv.addWidget(self.lbl_disabled_notice)

        # Fila superior de 5 KPIs (R11.2): Tiempo total, Gesto más usado, Partidas, Juegos, Sin gestos
        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(14)

        self.lbl_kpi_playtime, card_playtime = self._make_kpi_card(
            "0 min", "tiempo total jugado", accent=True
        )
        self.lbl_kpi_top_gesture, card_gesture = self._make_kpi_card(
            "Sin datos", "gesto más usado", compact_value=True
        )
        self.lbl_kpi_sessions, card_sessions = self._make_kpi_card("0", "partidas jugadas")
        self.lbl_kpi_games, card_games = self._make_kpi_card("0", "juegos jugados")
        self.lbl_kpi_nogest, card_nogest = self._make_kpi_card("0", "partidas sin gestos")

        for col, card in enumerate(
            (card_playtime, card_gesture, card_sessions, card_games, card_nogest)
        ):
            kpi_grid.addWidget(card, 0, col)
            kpi_grid.setColumnStretch(col, 1)
        cv.addLayout(kpi_grid)

        lbl_sec = QLabel("Más jugados", container)
        lbl_sec.setProperty("role", "section")
        lbl_sec.setContentsMargins(0, 10, 0, 0)
        cv.addWidget(lbl_sec)

        self._rows_panel = QFrame(container)
        self._rows_panel.setProperty("panel", True)
        self._rows_layout = QVBoxLayout(self._rows_panel)
        self._rows_layout.setContentsMargins(20, 14, 20, 14)
        self._rows_layout.setSpacing(0)
        cv.addWidget(self._rows_panel)

        center_row.addWidget(container, stretch=1000)
        center_row.addStretch(1)
        root.addLayout(center_row)
        root.addStretch(1)

        scroll.setWidget(content)
        style_scroll_area(scroll, content)
        outer.addWidget(scroll)

    def _style_kpi_item(
        self,
        lbl_val: QLabel,
        lbl_cap: QLabel,
        *,
        accent: bool,
        compact_value: bool,
    ) -> None:
        font_sz = "22px" if compact_value else "28px"
        val_color = COLORS["accent"] if accent else COLORS["text_primary"]
        lbl_val.setStyleSheet(
            f"font-size: {font_sz}; font-weight: 800; color: {val_color}; "
            "border: none; background: transparent;"
        )
        lbl_cap.setStyleSheet(
            f"font-size: 13px; color: {COLORS['text_secondary']}; "
            "border: none; background: transparent;"
        )

    @staticmethod
    def _style_row_item(
        row: QFrame,
        has_border: bool,
        lbl_n: QLabel,
        bar: QProgressBar,
        lbl_v: QLabel,
    ) -> None:
        border_bot = (
            f"border-bottom: 1px solid {COLORS['border']};"
            if has_border
            else "border: none;"
        )
        row.setStyleSheet(f"QFrame {{ background: transparent; {border_bot} }}")
        lbl_n.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 14.5px; font-weight: 700; "
            "border: none; background: transparent;"
        )
        bar.setStyleSheet(
            f"QProgressBar {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; "
            "border-radius: 5px; max-height: 10px; min-height: 10px; } "
            f"QProgressBar::chunk {{ background-color: {COLORS['accent']}; border-radius: 4px; }}"
        )
        lbl_v.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 13px; font-weight: 600; "
            "border: none; background: transparent;"
        )

    def apply_theme(self) -> None:
        style_scroll_area(self._scroll, self._content)
        for lbl_val, lbl_cap, accent, compact_value in self._kpi_items:
            self._style_kpi_item(
                lbl_val, lbl_cap, accent=accent, compact_value=compact_value
            )
        for row, has_border, lbl_n, bar, lbl_v in self._row_refs:
            self._style_row_item(row, has_border, lbl_n, bar, lbl_v)

    def _make_kpi_card(
        self,
        value: str,
        caption: str,
        *,
        accent: bool = False,
        compact_value: bool = False,
    ) -> tuple[QLabel, QFrame]:
        card = QFrame(self._container)
        card.setProperty("panel", True)
        v = QVBoxLayout(card)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(4)
        lbl_val = QLabel(value, card)
        lbl_val.setWordWrap(compact_value)
        v.addWidget(lbl_val)
        lbl_cap = QLabel(caption, card)
        v.addWidget(lbl_cap)
        v.addStretch(1)
        self._style_kpi_item(lbl_val, lbl_cap, accent=accent, compact_value=compact_value)
        self._kpi_items.append((lbl_val, lbl_cap, accent, compact_value))
        return lbl_val, card

    def set_context(
        self,
        account_id: str,
        repository: Optional[MovaRepository] = None,
        user: Optional[UserRecord] = None,
        stats_enabled: bool = True,
    ) -> None:
        if account_id != self._account_id:
            self._gesture_counts.clear()
            self._top_gesture_override = None
        self._account_id = account_id
        self._repository = repository
        self._user = user
        self._stats_enabled = bool(stats_enabled)
        self.refresh()

    def set_stats_enabled(self, enabled: bool) -> None:
        self._stats_enabled = bool(enabled)
        self.lbl_disabled_notice.setVisible(not self._stats_enabled)

    def record_gesture_activation(self, gesture_label: str) -> None:
        """Registra una activación local de gesto para enriquecer el KPI «Gesto más usado»."""
        clean = str(gesture_label or "").strip()
        if not clean:
            return
        self._gesture_counts[clean] = self._gesture_counts.get(clean, 0) + 1
        self._update_top_gesture_kpi()

    def set_top_gesture(self, gesture_label: Optional[str]) -> None:
        clean = str(gesture_label or "").strip()
        self._top_gesture_override = clean or None
        self._update_top_gesture_kpi()

    def _extract_seconds_from_info(self, info: dict) -> float:
        for key in (
            "duration_s",
            "play_time_seconds",
            "total_seconds",
            "duration_seconds",
            "play_time_s",
        ):
            val = info.get(key)
            if isinstance(val, (int, float)) and val > 0:
                return float(val)
        for key in ("play_time_minutes", "minutes_played", "total_minutes"):
            val = info.get(key)
            if isinstance(val, (int, float)) and val > 0:
                return float(val) * 60.0
        return 0.0

    def _resolve_top_gesture(self, summary: dict) -> str:
        if self._top_gesture_override:
            return self._top_gesture_override

        counts: dict[str, int] = dict(self._gesture_counts)
        for info in summary.values():
            if not isinstance(info, dict):
                continue
            gmap = info.get("gesture_counts") or info.get("button_counts")
            if isinstance(gmap, dict):
                for k, v in gmap.items():
                    clean_k = str(k or "").strip()
                    if clean_k and isinstance(v, (int, float)) and v > 0:
                        counts[clean_k] = counts.get(clean_k, 0) + int(v)
            top = info.get("most_used_gesture") or info.get("top_gesture")
            if isinstance(top, str) and top.strip():
                counts[top.strip()] = counts.get(top.strip(), 0) + 1

        # Revisar también conteo a nivel de perfil o historial en ScoreStore como respaldo
        try:
            raw = self.score_store._load_raw()
            prof_raw = raw.get("profiles", {}).get(self._account_id, {})
            if isinstance(prof_raw, dict):
                gmap = prof_raw.get("gesture_counts") or prof_raw.get("button_counts")
                if isinstance(gmap, dict):
                    for k, v in gmap.items():
                        clean_k = str(k or "").strip()
                        if clean_k and isinstance(v, (int, float)) and v > 0:
                            counts[clean_k] = counts.get(clean_k, 0) + int(v)
            if not counts:
                hist = raw.get("history") or raw.get("sessions") or []
                if isinstance(hist, list):
                    for item in hist:
                        if not isinstance(item, dict):
                            continue
                        prof = str(item.get("profile_name") or item.get("profile") or "default")
                        if prof != self._account_id:
                            continue
                        gmap = item.get("gesture_counts")
                        if isinstance(gmap, dict):
                            for k, v in gmap.items():
                                clean_k = str(k or "").strip()
                                if clean_k and isinstance(v, (int, float)) and v > 0:
                                    counts[clean_k] = counts.get(clean_k, 0) + int(v)
        except Exception:
            pass

        if not counts:
            return "Sin datos"
        best_label, _ = max(counts.items(), key=lambda kv: kv[1])
        return best_label

    def _update_top_gesture_kpi(self, summary: Optional[dict] = None) -> None:
        src = summary if summary is not None else self.score_store.get_summary(self._account_id)
        self.lbl_kpi_top_gesture.setText(self._resolve_top_gesture(src))

    @staticmethod
    def _normalize_game_key(raw_key: str) -> tuple[str, str]:
        """Normaliza claves de minijuegos y ROMs (`sheepitup_ntsc`, `rom:sheepitup_ntsc`,
        `retroarch_nes_sheepitup_ntsc`) para consolidarlas en una sola fila limpia."""
        key = str(raw_key or "").strip()
        if not key:
            return "", ""
        if "::" in key:
            _, key = key.split("::", 1)
            key = key.strip()
        low = key.lower()
        for d in MINIGAME_CATALOG:
            if d.score_key.lower() == low or d.id.lower() == low:
                return d.id, d.title
        stem = key
        if low.startswith("retroarch_"):
            parts = key.split("_", 2)
            if len(parts) == 3 and parts[2].strip():
                stem = parts[2].strip()
        elif low.startswith("rom:"):
            stem = key[4:].strip()
        disp = format_rom_title(stem)
        return f"rom:{disp.lower()}", disp

    def _friendly_title(self, key: str) -> str:
        _, title = self._normalize_game_key(key)
        return title or key

    def refresh(self) -> None:
        self.lbl_disabled_notice.setVisible(not self._stats_enabled)

        summary = self.score_store.get_summary(self._account_id)
        merged: dict[str, dict[str, float]] = {}
        display_titles: dict[str, str] = {}
        has_summary_duration: set[str] = set()
        for gkey, info in summary.items():
            if not isinstance(info, dict):
                continue
            canon_key, disp_title = self._normalize_game_key(gkey)
            if not canon_key:
                continue
            display_titles.setdefault(canon_key, disp_title)
            entry = merged.setdefault(
                canon_key,
                {
                    "best_score": 0.0,
                    "sessions_gestos": 0.0,
                    "sessions_sin_gestos": 0.0,
                    "play_seconds": 0.0,
                },
            )
            entry["best_score"] = max(entry["best_score"], float(int(info.get("best_score", 0))))
            entry["sessions_gestos"] += float(int(info.get("sessions_gestos", 0)))
            entry["sessions_sin_gestos"] += float(int(info.get("sessions_sin_gestos", 0)))
            secs = self._extract_seconds_from_info(info)
            if secs > 0.0:
                entry["play_seconds"] += secs
                has_summary_duration.add(canon_key)

        # Respaldo de historial solo para juegos sin `duration_s` ya acumulado en summary
        try:
            raw = self.score_store._load_raw()
            hist = raw.get("history") or raw.get("sessions") or []
            if isinstance(hist, list):
                for item in hist:
                    if not isinstance(item, dict):
                        continue
                    prof = str(item.get("profile_name") or item.get("profile") or "default")
                    if prof != self._account_id:
                        continue
                    gkey = str(item.get("game_key") or item.get("game_id") or "")
                    canon_key, disp_title = self._normalize_game_key(gkey)
                    if not canon_key or canon_key in has_summary_duration:
                        continue
                    secs = self._extract_seconds_from_info(item)
                    if secs <= 0.0:
                        continue
                    display_titles.setdefault(canon_key, disp_title)
                    entry = merged.setdefault(
                        canon_key,
                        {
                            "best_score": 0.0,
                            "sessions_gestos": 0.0,
                            "sessions_sin_gestos": 0.0,
                            "play_seconds": 0.0,
                        },
                    )
                    entry["play_seconds"] += secs
        except Exception:
            pass

        if self._repository is not None and self._user is not None:
            try:
                for rec in self._repository.list_game_scores(self._user.id):
                    canon_key, disp_title = self._normalize_game_key(rec.game_id)
                    if not canon_key:
                        continue
                    display_titles.setdefault(canon_key, disp_title)
                    entry = merged.setdefault(
                        canon_key,
                        {
                            "best_score": 0.0,
                            "sessions_gestos": 0.0,
                            "sessions_sin_gestos": 0.0,
                            "play_seconds": 0.0,
                        },
                    )
                    entry["best_score"] = max(entry["best_score"], float(int(rec.high_score)))
                    total_local = int(entry["sessions_gestos"] + entry["sessions_sin_gestos"])
                    if rec.play_count > total_local:
                        entry["sessions_gestos"] += float(rec.play_count - total_local)
                    rec_secs = float(
                        getattr(rec, "duration_s", 0.0)
                        or getattr(rec, "play_time_seconds", 0.0)
                        or getattr(rec, "total_seconds", 0.0)
                        or 0.0
                    )
                    if rec_secs > entry["play_seconds"]:
                        entry["play_seconds"] = rec_secs
            except Exception:
                pass

        total_sessions = int(
            sum(v["sessions_gestos"] + v["sessions_sin_gestos"] for v in merged.values())
        )
        total_nogest = int(sum(v["sessions_sin_gestos"] for v in merged.values()))
        total_seconds = sum(v["play_seconds"] for v in merged.values() if v["play_seconds"] > 0.0)
        games_played = sum(
            1
            for v in merged.values()
            if (v["sessions_gestos"] + v["sessions_sin_gestos"]) > 0 or v["best_score"] > 0
        )

        self.lbl_kpi_playtime.setText(format_playtime(total_seconds))
        self._update_top_gesture_kpi(summary)
        self.lbl_kpi_sessions.setText(str(total_sessions))
        self.lbl_kpi_games.setText(str(games_played))
        self.lbl_kpi_nogest.setText(str(total_nogest))

        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._row_refs.clear()

        ranked = sorted(
            merged.items(),
            key=lambda kv: (
                kv[1]["sessions_gestos"] + kv[1]["sessions_sin_gestos"],
                kv[1]["play_seconds"],
                kv[1]["best_score"],
            ),
            reverse=True,
        )
        if not ranked:
            empty = QLabel("Todavía no hay partidas.", self._rows_panel)
            empty.setProperty("role", "subtitle")
            empty.setContentsMargins(0, 8, 0, 8)
            self._rows_layout.addWidget(empty)
            return

        max_metric = max(
            max(
                (info["sessions_gestos"] + info["sessions_sin_gestos"])
                for _, info in ranked
            ),
            1.0,
        )

        for idx, (gkey, info) in enumerate(ranked):
            row = QFrame(self._rows_panel)
            has_border = idx < len(ranked) - 1
            rh = QHBoxLayout(row)
            rh.setContentsMargins(4, 12, 4, 12)
            rh.setSpacing(16)

            lbl_n = QLabel(display_titles.get(gkey) or self._friendly_title(gkey), row)
            lbl_n.setMinimumWidth(200)
            rh.addWidget(lbl_n, stretch=2)

            sessions = int(info["sessions_gestos"] + info["sessions_sin_gestos"])
            bar = QProgressBar(row)
            bar.setRange(0, 100)
            bar.setValue(max(4, int(round((sessions / max_metric) * 100.0))) if sessions > 0 else 0)
            bar.setTextVisible(False)
            bar.setFixedHeight(10)
            rh.addWidget(bar, stretch=3)

            best_score = int(info["best_score"])
            parts: list[str] = []
            if info["play_seconds"] > 0.0:
                parts.append(format_playtime(info["play_seconds"]))
            parts.append(f"Récord: {best_score}")
            parts.append(f"{sessions} partida{'s' if sessions != 1 else ''}")
            detail = "  ·  ".join(parts)
            lbl_v = QLabel(detail, row)
            lbl_v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lbl_v.setMinimumWidth(240)
            rh.addWidget(lbl_v, stretch=2)
            self._style_row_item(row, has_border, lbl_n, bar, lbl_v)
            self._row_refs.append((row, has_border, lbl_n, bar, lbl_v))
            self._rows_layout.addWidget(row)
