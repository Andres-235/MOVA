"""Vista Inicio (`Mis consolas`) con tarjeta «Continuar jugando», siluetas SVG y backend real."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import time
from typing import Mapping, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from catalog.catalogo import get_console_catalog
from emulator.retroarch import RETRO_CONSOLE_IDS, RetroArchStatus, RomEntry
from games import MINIGAME_CATALOG, ScoreStore
from recognition.library import ConfigurationLibrary
from ui.theme.layout import (
    COLORS,
    CONSOLE_DISPLAY_TITLES,
    CONSOLE_ROM_EXTENSIONS,
    LAYOUT,
    format_rom_title,
    render_console_silhouette_pixmap,
    style_scroll_area,
    tag_stylesheet,
)
from ui.widgets.console_card import ConsoleCard, GameCoverCard


class _ClickablePanel(QFrame):
    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class HomeView(QWidget):
    """Pantalla de inicio: «Continuar jugando», 4 consolas + Control cuadrado, 5 Minijuegos y ROMs."""

    open_console_requested = Signal(str)       # console_id
    open_game_requested = Signal(str, str)     # (console_id, game_id)
    favorite_toggled = Signal(str, str)        # (console_id, game_id)

    def __init__(
        self,
        score_store: Optional[ScoreStore] = None,
        library: Optional[ConfigurationLibrary] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.score_store = score_store or ScoreStore()
        self._library = library
        self._account_id = "default"
        self._roms_by_console: dict[str, list[RomEntry]] = {cid: [] for cid in RETRO_CONSOLE_IDS}
        self._general_status: dict[str, bool] = {}
        self._gesture_labels_by_console: dict[str, dict[str, str]] = {}
        self._console_cards: dict[str, ConsoleCard] = {}
        self._minigame_cards: dict[str, GameCoverCard] = {}
        self._recent_played: Optional[tuple[float, str, str, str, str]] = None  # (ts, cid, gid, title, profile)
        self._continue_target: tuple[str, str] = (
            "prototipo",
            MINIGAME_CATALOG[0].id if MINIGAME_CATALOG else "snake",
        )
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
        root.setSpacing(14)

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
        cv.setSpacing(14)

        # Banner de diagnóstico de entorno (oculto si todo OK)
        self.env_banner = QFrame(container)
        eb_l = QHBoxLayout(self.env_banner)
        eb_l.setContentsMargins(14, 10, 14, 10)
        self.lbl_env_banner = QLabel("", self.env_banner)
        self.lbl_env_banner.setWordWrap(True)
        eb_l.addWidget(self.lbl_env_banner)
        self.env_banner.hide()
        cv.addWidget(self.env_banner)

        # 0. Tarjeta destacada «Continuar jugando»
        self.continue_card = QFrame(container)
        self.continue_card.setObjectName("continuePlayingCard")
        cc_lay = QHBoxLayout(self.continue_card)
        cc_lay.setContentsMargins(22, 18, 22, 18)
        cc_lay.setSpacing(18)

        self.lbl_continue_icon = QLabel(self.continue_card)
        self.lbl_continue_icon.setFixedSize(72, 48)
        self.lbl_continue_icon.setAlignment(Qt.AlignCenter)
        cc_lay.addWidget(self.lbl_continue_icon, alignment=Qt.AlignVCenter)

        cc_txt = QVBoxLayout()
        cc_txt.setSpacing(4)
        self.lbl_continue_eyebrow = QLabel("CONTINUAR JUGANDO", self.continue_card)
        cc_txt.addWidget(self.lbl_continue_eyebrow)

        self.lbl_continue_title = QLabel("", self.continue_card)
        cc_txt.addWidget(self.lbl_continue_title)

        self.lbl_continue_meta = QLabel("", self.continue_card)
        self.lbl_continue_meta.setWordWrap(True)
        cc_txt.addWidget(self.lbl_continue_meta)
        cc_lay.addLayout(cc_txt, stretch=1)

        self.btn_continue = QPushButton("▶  Continuar", self.continue_card)
        self.btn_continue.setProperty("variant", "primary")
        self.btn_continue.setProperty("actionBtn", True)
        self.btn_continue.setMinimumHeight(44)
        self.btn_continue.setMinimumWidth(156)
        self.btn_continue.setCursor(Qt.PointingHandCursor)
        self.btn_continue.clicked.connect(self._on_continue_clicked)
        cc_lay.addWidget(self.btn_continue, alignment=Qt.AlignVCenter)
        cv.addWidget(self.continue_card)

        # Cabecera «Mis consolas»
        lbl_hero = QLabel("Mis consolas", container)
        lbl_hero.setProperty("role", "hero")
        cv.addWidget(lbl_hero)

        lbl_sub = QLabel("Elige una consola para explorar sus juegos.", container)
        lbl_sub.setProperty("role", "subtitle")
        cv.addWidget(lbl_sub)

        # 1. Las 4 tarjetas de consolas con sus siluetas SVG y degradados identificativos
        con_grid = QGridLayout()
        con_grid.setSpacing(16)
        for idx, cid in enumerate(("atari2600", "nes", "snes", "genesis")):
            card = ConsoleCard(cid, configured=False, parent=container)
            card.clicked.connect(self.open_console_requested.emit)
            self._console_cards[cid] = card
            con_grid.addWidget(card, 0, idx)
        cv.addLayout(con_grid)

        # 2. Control de prueba — Control cuadrado (B3.2)
        lbl_proto_sec = QLabel("Control de prueba", container)
        lbl_proto_sec.setProperty("role", "section")
        lbl_proto_sec.setContentsMargins(0, 14, 0, 0)
        cv.addWidget(lbl_proto_sec)

        proto_row = QHBoxLayout()
        self.proto_card = _ClickablePanel(container)
        self.proto_card.setObjectName("protoCard")
        self.proto_card.setMinimumWidth(560)
        self.proto_card.setMaximumWidth(780)
        self.proto_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.proto_card.clicked.connect(lambda: self.open_console_requested.emit("prototipo"))
        pv = QHBoxLayout(self.proto_card)
        pv.setContentsMargins(18, 16, 18, 16)
        pv.setSpacing(14)

        self._lbl_proto_icon = QLabel(self.proto_card)
        self._lbl_proto_icon.setFixedSize(58, 36)
        self._lbl_proto_icon.setStyleSheet("background: transparent; border: none;")
        pv.addWidget(self._lbl_proto_icon, alignment=Qt.AlignVCenter)

        p_txt = QVBoxLayout()
        p_txt.setSpacing(3)
        self._lbl_proto_name = QLabel("Control cuadrado", self.proto_card)
        p_txt.addWidget(self._lbl_proto_name)
        self.lbl_proto_sub = QLabel("4 direcciones + A + Start · 5 minijuegos", self.proto_card)
        self.lbl_proto_sub.setWordWrap(True)
        self.lbl_proto_sub.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        p_txt.addWidget(self.lbl_proto_sub)
        pv.addLayout(p_txt, stretch=1)

        self.badge_proto = QLabel("Prototipo", self.proto_card)
        self.badge_proto.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.badge_proto.setFixedHeight(26)
        self.badge_proto.setAlignment(Qt.AlignCenter)
        self.badge_proto.setFocusPolicy(Qt.NoFocus)
        pv.addWidget(self.badge_proto, alignment=Qt.AlignVCenter)
        proto_row.addWidget(self.proto_card)
        proto_row.addStretch()
        cv.addLayout(proto_row)

        # 3. Minijuegos (cuadrícula de los 5 Minijuegos propios)
        lbl_mini_sec = QLabel("Minijuegos", container)
        lbl_mini_sec.setProperty("role", "section")
        lbl_mini_sec.setContentsMargins(0, 14, 0, 0)
        cv.addWidget(lbl_mini_sec)

        lbl_mini_sub = QLabel(
            "Los 5 juegos propios de MOVA. Se controlan con el control cuadrado y también con el teclado.",
            container,
        )
        lbl_mini_sub.setProperty("role", "subtitle")
        cv.addWidget(lbl_mini_sub)

        mini_grid = QGridLayout()
        mini_grid.setSpacing(14)
        for idx, desc in enumerate(MINIGAME_CATALOG):
            card = GameCoverCard(
                console_id="prototipo",
                game_id=desc.id,
                title=desc.title,
                status_label="Probado y aprobado",
                status_kind="ok",
                color_index=idx,
                is_favorite=False,
                parent=container,
            )
            card.clicked.connect(self.open_game_requested.emit)
            card.favorite_clicked.connect(self._on_fav_clicked)
            self._minigame_cards[desc.id] = card
            mini_grid.addWidget(card, 0, idx)
        cv.addLayout(mini_grid)

        # 4. Tus ROMs por consola (al final)
        lbl_roms_sec = QLabel("Tus ROMs por consola", container)
        lbl_roms_sec.setProperty("role", "section")
        lbl_roms_sec.setContentsMargins(0, 14, 0, 0)
        cv.addWidget(lbl_roms_sec)

        lbl_roms_sub = QLabel(
            "Lo que hay en tu carpeta de ROMs y en qué estado está cada título.",
            container,
        )
        lbl_roms_sub.setProperty("role", "subtitle")
        cv.addWidget(lbl_roms_sub)

        self.roms_grid = QGridLayout()
        self.roms_grid.setSpacing(16)
        cv.addLayout(self.roms_grid)

        lbl_tip = QLabel(
            "Usa «catálogo» para ver los juegos disponibles en cada consola y el icono 🎮 para inspeccionar sus entradas.",
            container,
        )
        lbl_tip.setProperty("role", "muted")
        lbl_tip.setContentsMargins(0, 8, 0, 0)
        cv.addWidget(lbl_tip)

        center_row.addWidget(container, stretch=1000)
        center_row.addStretch(1)
        root.addLayout(center_row)
        root.addStretch(1)

        scroll.setWidget(content)
        style_scroll_area(scroll, content)
        outer.addWidget(scroll)
        self._apply_inline_styles()
        self._rebuild_roms_summary()
        self._refresh_continue_card()

    def _apply_inline_styles(self) -> None:
        self.env_banner.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['warning_bg']}; "
            f"border: 1px solid {COLORS['warning']}; border-radius: 12px; }}"
        )
        self.lbl_env_banner.setStyleSheet(
            f"color: {COLORS['warning']}; font-weight: 600; font-size: 13px; border: none;"
        )
        self.continue_card.setStyleSheet(
            f"QFrame#continuePlayingCard {{ "
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            f"stop:0 {COLORS['continue_grad_0']}, stop:0.65 {COLORS['bg_surface']}, "
            f"stop:1 {COLORS['continue_grad_1']}); "
            f"border: 1px solid {COLORS['border_strong']}; border-radius: 16px; }}"
        )
        self.lbl_continue_icon.setStyleSheet(
            f"background-color: {COLORS['accent_soft']}; "
            f"border: 1px solid {COLORS['accent']}; border-radius: 12px;"
        )
        self.lbl_continue_eyebrow.setStyleSheet(
            f"color: {COLORS['accent']}; font-size: 11px; font-weight: 800; "
            "letter-spacing: 1px; border: none; background: transparent;"
        )
        self.lbl_continue_title.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 20px; font-weight: 800; "
            "border: none; background: transparent;"
        )
        self.lbl_continue_meta.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 13px; font-weight: 500; "
            "border: none; background: transparent;"
        )
        self.proto_card.setStyleSheet(
            f"QFrame#protoCard {{ background-color: {COLORS['bg_surface']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 14px; }} "
            f"QFrame#protoCard:hover {{ border-color: {COLORS['accent']}; }}"
        )
        self._lbl_proto_icon.setPixmap(
            render_console_silhouette_pixmap("prototipo", width=56, height=34, color=COLORS["success"])
        )
        self._lbl_proto_name.setStyleSheet(
            f"font-size: 16px; font-weight: 700; color: {COLORS['text_primary']}; border: none;"
        )
        self.lbl_proto_sub.setStyleSheet(
            f"font-family: 'Segoe UI', Arial, sans-serif; font-size: 13px; "
            f"color: {COLORS['text_muted']}; border: none;"
        )
        self.badge_proto.setStyleSheet(tag_stylesheet("ac"))

    def apply_theme(self) -> None:
        style_scroll_area(self._scroll, self._content)
        self._apply_inline_styles()
        self._rebuild_roms_summary()
        self._refresh_continue_card()

    def _on_continue_clicked(self) -> None:
        cid, gid = self._continue_target
        self.open_game_requested.emit(cid, gid)

    def _resolve_profile_name_for_game(self, console_id: str, game_id: str) -> str:
        if self._library is None:
            return "Sin perfil configurado"
        try:
            last_cfg = self._library.get_last_config_for_game(console_id, game_id)
            if last_cfg:
                return str(last_cfg)
        except Exception:
            pass
        try:
            gen = self._library.get_general_config(console_id)
            if gen is not None:
                return str(gen[1].name)
        except Exception:
            pass
        try:
            cfgs = self._library.list_console_configs(console_id)
            if cfgs:
                return str(cfgs[0][1].name)
        except Exception:
            pass
        return "Sin perfil calibrado aún"

    def record_recent_game(
        self,
        console_id: str,
        game_id: str,
        title: str = "",
        played_at: Optional[float] = None,
        profile_name: str = "",
        *,
        persist: bool = True,
    ) -> None:
        """Registra en memoria y persiste en disco el último juego lanzado o cerrado."""
        cid = (console_id or "prototipo").strip().lower()
        gid = str(game_id or "").strip()
        if not gid:
            return
        if played_at is None:
            now_dt = datetime.now().astimezone()
            ts = now_dt.timestamp()
            iso_ts = now_dt.isoformat()
        else:
            ts = float(played_at)
            iso_ts = datetime.fromtimestamp(ts).astimezone().isoformat()

        resolved_title = title.strip()
        if not resolved_title:
            _, _, resolved_title = self._decode_game_key(gid, default_console=cid)
        elif cid != "prototipo":
            resolved_title = format_rom_title(resolved_title)

        resolved_profile = (profile_name or "").strip() or self._resolve_profile_name_for_game(
            cid, gid
        )
        self._recent_played = (ts, cid, gid, resolved_title, resolved_profile)

        if persist:
            try:
                self.score_store.set_last_played(
                    game_id=gid,
                    title=resolved_title,
                    console_id=cid,
                    profile_name=resolved_profile,
                    account_id=self._account_id,
                    timestamp=iso_ts,
                )
            except Exception:
                pass
        self.refresh_continue_playing()

    def refresh_continue_playing(self) -> None:
        """Actualiza la tarjeta «Continuar jugando» comparando marcas de tiempo reales."""
        self._refresh_continue_card()

    @staticmethod
    def _parse_timestamp(value: object) -> Optional[float]:
        if isinstance(value, (int, float)) and value > 0:
            return float(value)
        if isinstance(value, str) and value.strip():
            raw = value.strip()
            try:
                return float(raw)
            except ValueError:
                pass
            try:
                return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
            except Exception:
                return None
        return None

    def _collect_last_played_candidates(self) -> list[tuple[float, int, str, str, str, str]]:
        """Lee el registro persistido `last_played` desde `ScoreStore` (`scores.json`)."""
        candidates: list[tuple[float, int, str, str, str, str]] = []
        try:
            getter = getattr(self.score_store, "get_last_played", None)
            rec = getter(self._account_id) if callable(getter) else None
        except Exception:
            rec = None
        if not isinstance(rec, dict) or not rec.get("game_id"):
            return candidates

        ts = None
        for tk in ("timestamp", "played_at", "last_played_at", "last_played_ts", "updated_at"):
            ts = self._parse_timestamp(rec.get(tk))
            if ts is not None:
                break
        if ts is None:
            ts = 1.0
        raw_cid = str(rec.get("console_id") or rec.get("console") or "").strip().lower()
        raw_gid = str(rec.get("game_id") or "").strip()
        raw_title = str(rec.get("title") or "").strip()
        prof_name = str(rec.get("profile_name") or "").strip()
        cid, gid, title = self._decode_game_key(
            raw_gid, default_console=raw_cid, explicit_title=raw_title
        )
        candidates.append((ts, 500, cid, gid, title, prof_name))
        return candidates

    def _collect_scores_candidates(self) -> list[tuple[float, int, str, str, str, str]]:
        """Lee `data/scores.json` (`ScoreStore`) incluyendo los 5 minijuegos y sesiones RetroArch."""
        candidates: list[tuple[float, int, str, str, str, str]] = []

        summary = self.score_store.get_summary(self._account_id)
        for idx, (gkey, info) in enumerate(summary.items()):
            if not isinstance(info, dict):
                continue
            sessions = int(info.get("sessions_gestos", 0)) + int(
                info.get("sessions_sin_gestos", 0)
            )
            best = int(info.get("best_score", 0))
            if sessions <= 0 and best <= 0:
                continue
            ts = None
            for tk in (
                "played_at",
                "last_played_ts",
                "last_played_at",
                "last_played",
                "updated_at",
                "timestamp",
            ):
                ts = self._parse_timestamp(info.get(tk))
                if ts is not None:
                    break
            if ts is None:
                # Registros heredados sin timestamp real no deben superar marcas ISO reales
                ts = float(idx + 1)
            cid, gid, title = self._decode_game_key(gkey)
            candidates.append((ts, sessions, cid, gid, title, ""))

        # Revisar también historial explícito de sesiones en scores.json si existe
        try:
            raw = self.score_store._load_raw()
            hist = raw.get("history") or raw.get("sessions") or []
            if isinstance(hist, list):
                for idx, item in enumerate(hist):
                    if not isinstance(item, dict):
                        continue
                    prof = str(item.get("profile_name") or item.get("profile") or "default")
                    if prof != self._account_id:
                        continue
                    gkey = str(item.get("game_key") or item.get("game_id") or "")
                    if not gkey:
                        continue
                    ts = None
                    for tk in ("played_at", "timestamp", "ended_at", "created_at"):
                        ts = self._parse_timestamp(item.get(tk))
                        if ts is not None:
                            break
                    if ts is None:
                        ts = float(idx + 1) * 0.5
                    cid, gid, title = self._decode_game_key(gkey)
                    candidates.append((ts, 1, cid, gid, title, ""))
        except Exception:
            pass
        return candidates

    def _collect_library_candidates(self) -> list[tuple[float, int, str, str, str, str]]:
        """Lee `library_state.json` en solo lectura para detectar la última ROM o juego asignado."""
        if self._library is None:
            return []
        candidates: list[tuple[float, int, str, str, str, str]] = []
        raw: Optional[dict] = None
        try:
            state_path = getattr(self._library, "state_path", None)
            if state_path is not None and Path(state_path).exists():
                with Path(state_path).open("r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
                    if isinstance(loaded, dict):
                        raw = loaded
            elif hasattr(self._library, "_load_raw"):
                loaded = self._library._load_raw()
                if isinstance(loaded, dict):
                    raw = loaded
        except Exception:
            raw = None

        if not isinstance(raw, dict):
            return candidates

        def _append_record(val: dict, fallback_key: str = "", fallback_console: str = "", idx: int = 0) -> None:
            ts = None
            for tk in (
                "timestamp",
                "played_at",
                "last_played_ts",
                "last_played_at",
                "last_played",
                "updated_at",
            ):
                ts = self._parse_timestamp(val.get(tk))
                if ts is not None:
                    break
            if ts is None:
                if not (str(fallback_key).startswith("rom:") or fallback_console in RETRO_CONSOLE_IDS):
                    return
                ts = float(idx + 1) * 0.25
            if ts <= 0.0:
                return

            raw_cid = str(val.get("console_id") or val.get("console") or fallback_console or "")
            raw_gid = str(val.get("game_id") or fallback_key)
            if not raw_gid:
                return
            raw_title = str(val.get("title") or val.get("game_title") or "")
            prof_name = str(val.get("profile_name") or "").strip()
            cid, gid, title = self._decode_game_key(
                raw_gid, default_console=raw_cid, explicit_title=raw_title
            )
            candidates.append((ts, 1, cid, gid, title, prof_name))

        # Buscar marcas de tiempo en estructuras de historial / asignaciones por juego
        def _scan_game_map(mapping: object, fallback_console: str = "") -> None:
            if not isinstance(mapping, dict):
                return
            # Si el nodo ya es un registro directo {game_id, title, console_id, timestamp}
            if mapping.get("game_id") and any(
                tk in mapping for tk in ("timestamp", "played_at", "last_played_at", "console_id")
            ):
                _append_record(mapping, fallback_key=str(mapping.get("game_id") or ""), fallback_console=fallback_console)
                return
            for idx, (k, val) in enumerate(mapping.items()):
                if not isinstance(val, dict):
                    continue
                if k in ("prototipo", "atari2600", "nes", "snes", "genesis") and not any(
                    tk in val
                    for tk in ("config_name", "last_config", "game_id", "timestamp", "updated_at")
                ):
                    _scan_game_map(val, fallback_console=k)
                    continue
                _append_record(val, fallback_key=str(k), fallback_console=fallback_console, idx=idx)

        for top_key in ("last_played", "recent_games", "game_configs", "assignments", "games"):
            node = raw.get(top_key)
            if isinstance(node, list):
                for idx, item in enumerate(node):
                    if isinstance(item, dict):
                        _append_record(item, fallback_key=str(item.get("game_id") or idx), idx=idx)
            elif isinstance(node, dict):
                _scan_game_map(node)
        return candidates

    def _refresh_continue_card(self) -> None:
        candidates: list[tuple[float, int, str, str, str, str]] = []
        if self._recent_played is not None:
            ts, cid, gid, title, prof_name = self._recent_played
            candidates.append((ts, 999, cid, gid, title, prof_name))
        candidates.extend(self._collect_last_played_candidates())
        candidates.extend(self._collect_scores_candidates())
        candidates.extend(self._collect_library_candidates())

        saved_profile = ""
        if candidates:
            candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
            _, _, cid, gid, title, saved_profile = candidates[0]
            eyebrow = "CONTINUAR JUGANDO"
        else:
            rec = MINIGAME_CATALOG[0]
            cid, gid, title = "prototipo", rec.id, rec.title
            eyebrow = "RECOMENDADO PARA EMPEZAR"

        self._continue_target = (cid, gid)
        cname = CONSOLE_DISPLAY_TITLES.get(cid, cid.upper())
        profile_name = self._resolve_profile_name_for_game(cid, gid)
        if saved_profile and profile_name in ("Sin perfil configurado", "Sin perfil calibrado aún"):
            profile_name = saved_profile

        self.lbl_continue_eyebrow.setText(eyebrow)
        self.lbl_continue_title.setText(title)
        self.lbl_continue_meta.setText(f"{cname}  ·  Perfil activo: {profile_name}")
        self.lbl_continue_icon.setPixmap(
            render_console_silhouette_pixmap(cid, width=54, height=34, color=COLORS["accent"])
        )

    def _decode_game_key(
        self,
        gkey: str,
        *,
        default_console: str = "",
        explicit_title: str = "",
    ) -> tuple[str, str, str]:
        raw = str(gkey or "").strip()
        low = raw.lower()
        for desc in MINIGAME_CATALOG:
            if desc.score_key.lower() == low or desc.id.lower() == low:
                return "prototipo", desc.id, desc.title
        if "::" in raw:
            cpart, gpart = raw.split("::", 1)
            return self._decode_game_key(
                gpart, default_console=cpart.strip().lower(), explicit_title=explicit_title
            )
        if low.startswith("retroarch_"):
            parts = raw.split("_", 2)
            if len(parts) == 3:
                cid = parts[1].lower()
                raw_title = parts[2]
                return cid, f"rom:{raw_title.lower()}", format_rom_title(explicit_title or raw_title)
        if low.startswith("rom:"):
            stem = raw[4:]
            if default_console in RETRO_CONSOLE_IDS:
                return default_console, f"rom:{stem.lower()}", format_rom_title(explicit_title or stem)
            for cid, roms in self._roms_by_console.items():
                for rom in roms:
                    if rom.title.lower() == stem.lower():
                        return cid, f"rom:{rom.title.lower()}", format_rom_title(rom.title)
            return "nes", f"rom:{stem.lower()}", format_rom_title(explicit_title or stem)
        if default_console in RETRO_CONSOLE_IDS:
            return default_console, f"rom:{low}", format_rom_title(explicit_title or raw)
        rec = MINIGAME_CATALOG[0]
        return "prototipo", rec.id, rec.title

    def set_library(self, library: ConfigurationLibrary, account_id: str = "default") -> None:
        if account_id != self._account_id:
            self._recent_played = None
        self._library = library
        self._account_id = account_id
        self.refresh_favorites()
        self._refresh_continue_card()

    def set_environment_warning(self, message: Optional[str]) -> None:
        if message:
            self.lbl_env_banner.setText(message)
            self.env_banner.show()
        else:
            self.env_banner.hide()

    def set_console_general_status(
        self,
        status_map: Mapping[str, bool],
        gesture_labels_by_console: Optional[Mapping[str, Mapping[str, str]]] = None,
    ) -> None:
        self._general_status = dict(status_map)
        if gesture_labels_by_console is not None:
            self._gesture_labels_by_console = {
                cid: dict(lbls) for cid, lbls in gesture_labels_by_console.items()
            }
        for cid, card in self._console_cards.items():
            card.update_status(
                configured=bool(status_map.get(cid, False)),
                local_roms=self._roms_by_console.get(cid, ()),
                gesture_labels=self._gesture_labels_by_console.get(cid, {}),
            )
        has_proto = bool(status_map.get("prototipo", False))
        self.lbl_proto_sub.setText(
            "4 direcciones + A + Start · 5 minijuegos"
            + (" · configurada" if has_proto else "")
        )
        self._refresh_continue_card()

    def update_retroarch_summary(
        self, _status: RetroArchStatus, roms_by_console: dict[str, list[RomEntry]]
    ) -> None:
        self._roms_by_console = {
            cid: list(roms_by_console.get(cid, [])) for cid in RETRO_CONSOLE_IDS
        }
        for cid, card in self._console_cards.items():
            card.update_status(
                configured=bool(self._general_status.get(cid, False)),
                local_roms=self._roms_by_console.get(cid, ()),
                gesture_labels=self._gesture_labels_by_console.get(cid, {}),
            )
        self._rebuild_roms_summary()
        self._refresh_continue_card()

    def refresh_favorites(self) -> None:
        if self._library is None:
            return
        for desc in MINIGAME_CATALOG:
            card = self._minigame_cards.get(desc.id)
            if card is not None:
                card.set_favorite(self._library.is_favorite("prototipo", desc.id))
        self._refresh_continue_card()

    def _on_fav_clicked(self, console_id: str, game_id: str) -> None:
        self.favorite_toggled.emit(console_id, game_id)
        self.refresh_favorites()

    def _rebuild_roms_summary(self) -> None:
        while self.roms_grid.count():
            item = self.roms_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

        for idx, cid in enumerate(("atari2600", "nes", "snes", "genesis")):
            panel = QFrame(self._container)
            panel.setProperty("panel", True)
            pv = QVBoxLayout(panel)
            pv.setContentsMargins(16, 14, 16, 14)
            pv.setSpacing(8)

            local_roms = self._roms_by_console.get(cid, [])
            ref_entries = get_console_catalog(cid)

            hdr = QHBoxLayout()
            lbl_name = QLabel(CONSOLE_DISPLAY_TITLES[cid], panel)
            lbl_name.setStyleSheet(
                f"font-size: 15px; font-weight: 700; color: {COLORS['text_primary']}; border: none;"
            )
            hdr.addWidget(lbl_name)
            hdr.addStretch()

            count_badge = QLabel(
                f"{len(local_roms)} ROM{'s' if len(local_roms) != 1 else ''} local{'es' if len(local_roms) != 1 else ''}",
                panel,
            )
            count_badge.setFixedHeight(26)
            count_badge.setAlignment(Qt.AlignCenter)
            count_badge.setFocusPolicy(Qt.NoFocus)
            count_badge.setStyleSheet(tag_stylesheet("ok" if local_roms else "no"))
            hdr.addWidget(count_badge)
            pv.addLayout(hdr)

            ext_label = CONSOLE_ROM_EXTENSIONS[cid]
            if local_roms:
                for rom in local_roms[:6]:
                    row_btn = QPushButton(f"  {format_rom_title(rom.title)}", panel)
                    row_btn.setCursor(Qt.PointingHandCursor)
                    row_btn.setStyleSheet(
                        f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
                        f"color: {COLORS['text_primary']}; border: 2px solid transparent; "
                        "border-radius: 10px; padding: 8px 12px; text-align: left; font-size: 13.5px; } "
                        f"QPushButton:hover {{ border-color: {COLORS['accent']}; }} "
                        f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
                    )
                    gid = f"rom:{rom.title.lower()}"
                    row_btn.setToolTip(f"{rom.path} · {rom.verification_status}")
                    row_btn.clicked.connect(
                        lambda _chk, c=cid, g=gid: self.open_game_requested.emit(c, g)
                    )
                    pv.addWidget(row_btn)
            else:
                empty = QLabel(
                    f"Sin ROMs .{ext_label.lower()} locales aún · {len(ref_entries)} títulos de referencia disponibles.",
                    panel,
                )
                empty.setWordWrap(True)
                empty.setStyleSheet(
                    f"color: {COLORS['text_muted']}; font-size: 13px; border: none;"
                )
                pv.addWidget(empty)

                btn_open = QPushButton(f"Explorar {CONSOLE_DISPLAY_TITLES[cid]} →", panel)
                btn_open.setProperty("variant", "ghost")
                btn_open.setCursor(Qt.PointingHandCursor)
                btn_open.clicked.connect(lambda _chk, c=cid: self.open_console_requested.emit(c))
                pv.addWidget(btn_open)

            pv.addStretch(1)
            self.roms_grid.addWidget(panel, idx // 2, idx % 2)
