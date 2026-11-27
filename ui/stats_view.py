"""Vista Estadísticas fiel a design_reference.html conectada a ScoreStore y MovaRepository."""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from database.repository import MovaRepository, UserRecord
from games import MINIGAME_CATALOG, ScoreStore
from ui.theme.layout import COLORS


class StatsView(QWidget):
    """Resumen local de partidas, récords y sesiones sin gestos del usuario activo."""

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
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
        self._content = content
        root = QVBoxLayout(content)
        root.setContentsMargins(32, 28, 32, 32)
        root.setSpacing(16)

        lbl_h = QLabel("Estadísticas")
        lbl_h.setProperty("role", "hero")
        root.addWidget(lbl_h)

        self.lbl_disabled_notice = QLabel(
            "La recopilación local está desactivada en Ajustes."
        )
        self.lbl_disabled_notice.setProperty("role", "subtitle")
        self.lbl_disabled_notice.hide()
        root.addWidget(self.lbl_disabled_notice)

        # 3 tarjetas KPI (.panel)
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(16)

        self.lbl_kpi_sessions, card_sessions = self._make_kpi_card("0", "partidas jugadas")
        self.lbl_kpi_games, card_games = self._make_kpi_card("0", "juegos jugados")
        self.lbl_kpi_nogest, card_nogest = self._make_kpi_card("0", "partidas sin gestos")

        kpi_row.addWidget(card_sessions)
        kpi_row.addWidget(card_games)
        kpi_row.addWidget(card_nogest)
        root.addLayout(kpi_row)

        lbl_sec = QLabel("Más jugados")
        lbl_sec.setProperty("role", "section")
        lbl_sec.setContentsMargins(0, 12, 0, 0)
        root.addWidget(lbl_sec)

        self._rows_panel = QFrame(content)
        self._rows_panel.setProperty("panel", True)
        self._rows_layout = QVBoxLayout(self._rows_panel)
        self._rows_layout.setContentsMargins(18, 12, 18, 12)
        self._rows_layout.setSpacing(0)
        root.addWidget(self._rows_panel)
        root.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll)

    def _make_kpi_card(self, value: str, caption: str) -> tuple[QLabel, QFrame]:
        card = QFrame(self._content)
        card.setProperty("panel", True)
        v = QVBoxLayout(card)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(4)
        lbl_val = QLabel(value)
        lbl_val.setStyleSheet(
            f"font-size: 32px; font-weight: 800; color: {COLORS['text_primary']}; border: none;"
        )
        v.addWidget(lbl_val)
        lbl_cap = QLabel(caption)
        lbl_cap.setStyleSheet(f"font-size: 13px; color: {COLORS['text_muted']}; border: none;")
        v.addWidget(lbl_cap)
        return lbl_val, card

    def set_context(
        self,
        account_id: str,
        repository: Optional[MovaRepository] = None,
        user: Optional[UserRecord] = None,
        stats_enabled: bool = True,
    ) -> None:
        self._account_id = account_id
        self._repository = repository
        self._user = user
        self._stats_enabled = bool(stats_enabled)
        self.refresh()

    def set_stats_enabled(self, enabled: bool) -> None:
        self._stats_enabled = bool(enabled)
        self.lbl_disabled_notice.setVisible(not self._stats_enabled)

    def _friendly_title(self, key: str) -> str:
        for d in MINIGAME_CATALOG:
            if d.score_key == key or d.id == key:
                return d.title
        if key.startswith("retroarch_"):
            parts = key.split("_", 2)
            if len(parts) == 3:
                return f"{parts[2]} ({parts[1].upper()})"
        if key.startswith("rom:"):
            return key[4:].title()
        return key

    def refresh(self) -> None:
        self.lbl_disabled_notice.setVisible(not self._stats_enabled)

        summary = self.score_store.get_summary(self._account_id)
        merged: dict[str, dict[str, int]] = {}
        for gkey, info in summary.items():
            merged[gkey] = {
                "best_score": int(info.get("best_score", 0)),
                "sessions_gestos": int(info.get("sessions_gestos", 0)),
                "sessions_sin_gestos": int(info.get("sessions_sin_gestos", 0)),
            }

        if self._repository is not None and self._user is not None:
            try:
                for rec in self._repository.list_game_scores(self._user.id):
                    entry = merged.setdefault(
                        rec.game_id,
                        {"best_score": 0, "sessions_gestos": 0, "sessions_sin_gestos": 0},
                    )
                    entry["best_score"] = max(entry["best_score"], int(rec.high_score))
                    total_local = entry["sessions_gestos"] + entry["sessions_sin_gestos"]
                    if rec.play_count > total_local:
                        entry["sessions_gestos"] += rec.play_count - total_local
            except Exception:
                pass

        total_sessions = sum(
            v["sessions_gestos"] + v["sessions_sin_gestos"] for v in merged.values()
        )
        total_nogest = sum(v["sessions_sin_gestos"] for v in merged.values())
        games_played = sum(
            1
            for v in merged.values()
            if (v["sessions_gestos"] + v["sessions_sin_gestos"]) > 0 or v["best_score"] > 0
        )

        self.lbl_kpi_sessions.setText(str(total_sessions))
        self.lbl_kpi_games.setText(str(games_played))
        self.lbl_kpi_nogest.setText(str(total_nogest))

        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

        ranked = sorted(
            merged.items(),
            key=lambda kv: (
                kv[1]["sessions_gestos"] + kv[1]["sessions_sin_gestos"],
                kv[1]["best_score"],
            ),
            reverse=True,
        )
        if not ranked:
            empty = QLabel("Todavía no hay partidas.")
            empty.setProperty("role", "subtitle")
            empty.setContentsMargins(0, 8, 0, 8)
            self._rows_layout.addWidget(empty)
            return

        for idx, (gkey, info) in enumerate(ranked):
            row = QFrame(self._rows_panel)
            border_bot = (
                f"border-bottom: 1px solid {COLORS['border']};"
                if idx < len(ranked) - 1
                else "border: none;"
            )
            row.setStyleSheet(f"QFrame {{ background: transparent; {border_bot} }}")
            rh = QHBoxLayout(row)
            rh.setContentsMargins(2, 10, 2, 10)

            lbl_n = QLabel(self._friendly_title(gkey))
            lbl_n.setStyleSheet(
                f"color: {COLORS['text_primary']}; font-size: 14px; font-weight: 600; border: none;"
            )
            rh.addWidget(lbl_n, stretch=1)

            sessions = info["sessions_gestos"] + info["sessions_sin_gestos"]
            detail = (
                f"Récord: {info['best_score']}  ·  "
                f"{sessions} partida{'s' if sessions != 1 else ''}"
            )
            lbl_v = QLabel(detail)
            lbl_v.setStyleSheet(
                f"color: {COLORS['text_muted']}; font-size: 13px; font-weight: 600; border: none;"
            )
            rh.addWidget(lbl_v)
            self._rows_layout.addWidget(row)
