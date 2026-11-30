"""Vista Biblioteca: tarjetas sobrias por consola, buscador, filtros y vista cuadrícula/lista."""

from __future__ import annotations

from datetime import datetime
import time
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from catalog.catalogo import VerificationStatus, get_console_catalog
from emulator.retroarch import RETRO_CONSOLE_IDS, RomEntry
from games import MINIGAME_CATALOG, ScoreStore
from recognition.library import ConfigurationLibrary
from ui.theme.layout import (
    COLORS,
    CONSOLE_DISPLAY_TITLES,
    LAYOUT,
    format_rom_title,
    style_scroll_area,
    tag_stylesheet,
)

# Mapa de color identificativo fijo por consola (sin rotar degradados por índice)
CONSOLE_FIXED_COLORS: dict[str, str] = {
    "prototipo": "#10B981",  # Control cuadrado
    "atari2600": "#F59E0B",  # Atari 2600
    "nes": "#EF4444",        # NES
    "snes": "#6366F1",       # Super Nintendo
    "genesis": "#3B82F6",    # Sega Genesis
}


def get_console_color(console_id: str) -> str:
    return CONSOLE_FIXED_COLORS.get(str(console_id or "").strip().lower(), "#6366F1")


def hex_to_rgba(hex_color: str, alpha: float) -> str:
    h = str(hex_color or "").lstrip("#")
    if len(h) != 6:
        return f"rgba(99, 102, 241, {alpha:.2f})"
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return f"rgba(99, 102, 241, {alpha:.2f})"
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


def parse_activity_timestamp(value: object) -> Optional[float]:
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    if isinstance(value, str) and value.strip():
        raw = value.strip()
        try:
            num = float(raw)
            return num if num > 0 else None
        except ValueError:
            pass
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
        except Exception:
            return None
    return None


def format_activity_metadata(last_ts: Optional[float], sessions: int = 0) -> str:
    """Devuelve un texto breve de actividad reciente para la tarjeta de juego."""
    if last_ts is not None and last_ts >= 1_000_000_000.0:
        now = time.time()
        delta = max(0.0, now - last_ts)
        if delta < 60:
            return "Última partida: hace un momento"
        if delta < 3600:
            mins = max(1, int(delta // 60))
            return f"Última partida: hace {mins} min"
        if delta < 86400:
            hours = max(1, int(delta // 3600))
            return f"Última partida: hace {hours} h"
        if delta < 172800:
            return "Última partida: ayer"
        if delta < 7 * 86400:
            days = max(2, int(delta // 86400))
            return f"Última partida: hace {days} días"
        try:
            dt = datetime.fromtimestamp(last_ts)
            return f"Última partida: {dt.strftime('%d/%m/%Y')}"
        except Exception:
            pass
    if sessions > 0:
        return f"{sessions} partida{'s' if sessions != 1 else ''}"
    return "Sin partidas aún"


def _decode_activity_key(
    gkey: str,
    *,
    default_console: str = "",
    explicit_title: str = "",
    roms_by_console: Optional[dict[str, list[RomEntry]]] = None,
) -> Optional[tuple[str, str, str]]:
    raw = str(gkey or "").strip()
    if not raw:
        return None
    low = raw.lower()
    for desc in MINIGAME_CATALOG:
        if desc.score_key.lower() == low or desc.id.lower() == low:
            return "prototipo", desc.id, desc.title
    if "::" in raw:
        cpart, gpart = raw.split("::", 1)
        return _decode_activity_key(
            gpart,
            default_console=cpart.strip().lower(),
            explicit_title=explicit_title,
            roms_by_console=roms_by_console,
        )
    if low.startswith("retroarch_"):
        parts = raw.split("_", 2)
        if len(parts) == 3:
            cid = parts[1].strip().lower()
            raw_title = parts[2]
            return cid, f"rom:{raw_title.lower()}", format_rom_title(explicit_title or raw_title)
    if low.startswith("rom:"):
        stem = raw[4:]
        if default_console in RETRO_CONSOLE_IDS:
            return default_console, f"rom:{stem.lower()}", format_rom_title(explicit_title or stem)
        if roms_by_console:
            for cid, roms in roms_by_console.items():
                for rom in roms:
                    if rom.title.lower() == stem.lower():
                        return cid, f"rom:{rom.title.lower()}", format_rom_title(rom.title)
        return "nes", f"rom:{stem.lower()}", format_rom_title(explicit_title or stem)
    if default_console in RETRO_CONSOLE_IDS:
        return default_console, f"rom:{low}", format_rom_title(explicit_title or raw)
    return None


def collect_activity_index(
    score_store: Optional[ScoreStore],
    account_id: str = "default",
    roms_by_console: Optional[dict[str, list[RomEntry]]] = None,
) -> tuple[dict[tuple[str, str], tuple[float, int]], list[tuple[float, str, str, str]]]:
    """Recopila actividad reciente desde `ScoreStore` sin fallar si no hay historial."""
    by_game: dict[tuple[str, str], tuple[float, int]] = {}
    titles: dict[tuple[str, str], str] = {}

    if score_store is None:
        return by_game, []

    def _merge(cid: str, gid: str, title: str, ts: float, sessions: int) -> None:
        key = (cid, gid)
        prev_ts, prev_sess = by_game.get(key, (0.0, 0))
        by_game[key] = (max(prev_ts, ts), max(prev_sess, sessions))
        if title and key not in titles:
            titles[key] = title

    # 1. Último juego registrado explícitamente (`last_played`)
    try:
        getter = getattr(score_store, "get_last_played", None)
        rec = getter(account_id) if callable(getter) else None
        if isinstance(rec, dict) and rec.get("game_id"):
            ts = None
            for tk in ("timestamp", "played_at", "last_played_at", "last_played_ts", "updated_at"):
                ts = parse_activity_timestamp(rec.get(tk))
                if ts is not None:
                    break
            decoded = _decode_activity_key(
                str(rec.get("game_id") or ""),
                default_console=str(rec.get("console_id") or rec.get("console") or "").strip().lower(),
                explicit_title=str(rec.get("title") or "").strip(),
                roms_by_console=roms_by_console,
            )
            if decoded is not None:
                cid, gid, title = decoded
                _merge(cid, gid, title, ts if ts is not None else 1.0, 1)
    except Exception:
        pass

    # 2. Resumen de partidas por juego (`get_summary`)
    try:
        summary = score_store.get_summary(account_id)
        if isinstance(summary, dict):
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
                    ts = parse_activity_timestamp(info.get(tk))
                    if ts is not None:
                        break
                decoded = _decode_activity_key(
                    str(gkey), roms_by_console=roms_by_console
                )
                if decoded is not None:
                    cid, gid, title = decoded
                    _merge(cid, gid, title, ts if ts is not None else float(idx + 1) * 0.5, max(1, sessions))
    except Exception:
        pass

    # 3. Historial explícito de sesiones en `scores.json`
    try:
        loader = getattr(score_store, "_load_raw", None)
        raw = loader() if callable(loader) else None
        if isinstance(raw, dict):
            hist = raw.get("history") or raw.get("sessions") or []
            if isinstance(hist, list):
                for idx, item in enumerate(hist):
                    if not isinstance(item, dict):
                        continue
                    prof = str(item.get("profile_name") or item.get("profile") or "default")
                    if prof != account_id:
                        continue
                    gkey = str(item.get("game_key") or item.get("game_id") or "")
                    if not gkey:
                        continue
                    ts = None
                    for tk in ("played_at", "timestamp", "ended_at", "created_at"):
                        ts = parse_activity_timestamp(item.get(tk))
                        if ts is not None:
                            break
                    decoded = _decode_activity_key(gkey, roms_by_console=roms_by_console)
                    if decoded is not None:
                        cid, gid, title = decoded
                        _merge(cid, gid, title, ts if ts is not None else float(idx + 1) * 0.25, 1)
    except Exception:
        pass

    recent_list: list[tuple[float, str, str, str]] = []
    for (cid, gid), (ts, sess) in by_game.items():
        if ts > 0 or sess > 0:
            recent_list.append((ts, cid, gid, titles.get((cid, gid), gid)))
    recent_list.sort(key=lambda item: item[0], reverse=True)
    return by_game, recent_list


def _rom_status_badge(verification_status: object) -> tuple[str, str]:
    """Devuelve `(etiqueta, kind)` con semántica estricta (`ok` verde, `no` ámbar, `in` rojo)."""
    raw = str(verification_status or "").strip().lower()
    if "incompat" in raw:
        return "Incompatible", "in"
    if "no verif" in raw or "sin probar" in raw:
        return "Sin probar", "no"
    return "Probado y aprobado", "ok"


def _title_initial(title: str) -> str:
    for ch in str(title or "").strip():
        if ch.isalnum():
            return ch.upper()
    return "M"


class GameLibraryCard(QFrame):
    """Tarjeta sobria y funcional (~120 px en cuadrícula o compacta en lista) con color fijo por consola."""

    clicked = Signal(str, str)           # (console_id, game_id)
    favorite_clicked = Signal(str, str)  # (console_id, game_id)

    def __init__(
        self,
        *,
        console_id: str,
        game_id: str,
        title: str,
        status_label: str,
        status_kind: str = "ok",
        activity_text: str = "Sin partidas aún",
        is_favorite: bool = False,
        view_mode: str = "grid",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.console_id = console_id
        self.game_id = game_id
        self.title = title
        self._status_label = status_label
        self._status_kind = status_kind
        self._activity_text = activity_text or "Sin partidas aún"
        self._is_favorite = bool(is_favorite)
        self._view_mode = "list" if view_mode == "list" else "grid"
        self._console_color = get_console_color(console_id)
        self._console_name = CONSOLE_DISPLAY_TITLES.get(console_id, console_id.upper())

        self.setObjectName("gameLibraryCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        if self._view_mode == "list":
            self.setMinimumHeight(84)
            self.setMaximumHeight(96)
        else:
            self.setMinimumHeight(120)
            self.setMaximumHeight(130)

        self._build_ui()
        self.apply_theme()

    def _build_ui(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Franja lateral izquierda con color fijo de la consola
        self._stripe = QFrame(self)
        self._stripe.setFixedWidth(5)
        self._stripe.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        outer.addWidget(self._stripe)

        body = QWidget(self)
        body.setStyleSheet("background: transparent; border: none;")
        outer.addWidget(body, stretch=1)

        # Recuadro con inicial grande del juego
        self._lbl_initial = QLabel(_title_initial(self.title), body)
        self._lbl_initial.setAlignment(Qt.AlignCenter)
        self._lbl_initial.setFixedSize(46, 46)

        # Título
        self._lbl_title = QLabel(self.title, body)
        self._lbl_title.setToolTip(self.title)
        self._lbl_title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        # Chip de consola
        self._lbl_console_chip = QLabel(self._console_name, body)
        self._lbl_console_chip.setFixedHeight(22)
        self._lbl_console_chip.setAlignment(Qt.AlignCenter)
        self._lbl_console_chip.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

        # Chip de estado
        self._lbl_status_chip = QLabel(self._status_label, body)
        self._lbl_status_chip.setFixedHeight(22)
        self._lbl_status_chip.setAlignment(Qt.AlignCenter)
        self._lbl_status_chip.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

        # Metadato útil de actividad
        self._lbl_activity = QLabel(self._activity_text, body)
        self._lbl_activity.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        # Botón de corazón (favorito)
        self.btn_favorite = QPushButton("♥" if self._is_favorite else "♡", body)
        self.btn_favorite.setCursor(Qt.PointingHandCursor)
        self.btn_favorite.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_favorite.setFixedSize(32, 32)
        self.btn_favorite.setToolTip(
            "Quitar de favoritos" if self._is_favorite else "Añadir a favoritos"
        )
        self.btn_favorite.clicked.connect(
            lambda: self.favorite_clicked.emit(self.console_id, self.game_id)
        )

        # Botón ▶ Jugar siempre visible (sin depender de :hover)
        self.btn_play = QPushButton("▶ Jugar", body)
        self.btn_play.setCursor(Qt.PointingHandCursor)
        self.btn_play.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.btn_play.setMinimumHeight(34)
        self.btn_play.setMinimumWidth(92)
        self.btn_play.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_play.clicked.connect(
            lambda: self.clicked.emit(self.console_id, self.game_id)
        )

        if self._view_mode == "list":
            row = QHBoxLayout(body)
            row.setContentsMargins(14, 10, 14, 10)
            row.setSpacing(12)
            row.addWidget(self._lbl_initial, alignment=Qt.AlignVCenter)

            mid = QVBoxLayout()
            mid.setContentsMargins(0, 0, 0, 0)
            mid.setSpacing(6)

            top_meta = QHBoxLayout()
            top_meta.setContentsMargins(0, 0, 0, 0)
            top_meta.setSpacing(8)
            top_meta.addWidget(self._lbl_title)
            top_meta.addWidget(self._lbl_console_chip)
            top_meta.addWidget(self._lbl_status_chip)
            top_meta.addStretch(1)
            mid.addLayout(top_meta)
            mid.addWidget(self._lbl_activity)
            row.addLayout(mid, stretch=1)

            row.addWidget(self.btn_favorite, alignment=Qt.AlignVCenter)
            row.addWidget(self.btn_play, alignment=Qt.AlignVCenter)
        else:
            row = QHBoxLayout(body)
            row.setContentsMargins(12, 10, 12, 10)
            row.setSpacing(12)
            row.addWidget(self._lbl_initial, alignment=Qt.AlignTop)

            col = QVBoxLayout()
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(6)

            # Fila 1: Título + Corazón arriba a la derecha
            r1 = QHBoxLayout()
            r1.setContentsMargins(0, 0, 0, 0)
            r1.setSpacing(8)
            r1.addWidget(self._lbl_title, stretch=1)
            r1.addWidget(self.btn_favorite, alignment=Qt.AlignTop | Qt.AlignRight)
            col.addLayout(r1)

            # Fila 2: Chip de consola + Chip de estado
            r2 = QHBoxLayout()
            r2.setContentsMargins(0, 0, 0, 0)
            r2.setSpacing(6)
            r2.addWidget(self._lbl_console_chip)
            r2.addWidget(self._lbl_status_chip)
            r2.addStretch(1)
            col.addLayout(r2)

            # Fila 3: Metadato de actividad + Botón ▶ Jugar siempre visible
            r3 = QHBoxLayout()
            r3.setContentsMargins(0, 0, 0, 0)
            r3.setSpacing(8)
            r3.addWidget(self._lbl_activity, stretch=1, alignment=Qt.AlignVCenter)
            r3.addWidget(self.btn_play, alignment=Qt.AlignVCenter | Qt.AlignRight)
            col.addLayout(r3)

            row.addLayout(col, stretch=1)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            child = self.childAt(event.position().toPoint())
            if not isinstance(child, QPushButton):
                self.clicked.emit(self.console_id, self.game_id)
        super().mouseReleaseEvent(event)

    def set_favorite(self, is_favorite: bool) -> None:
        self._is_favorite = bool(is_favorite)
        self.btn_favorite.setText("♥" if self._is_favorite else "♡")
        self.btn_favorite.setToolTip(
            "Quitar de favoritos" if self._is_favorite else "Añadir a favoritos"
        )
        self._apply_favorite_style()

    def _apply_favorite_style(self) -> None:
        if self._is_favorite:
            self.btn_favorite.setStyleSheet(
                f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
                f"color: {COLORS['danger']}; border: 1px solid {COLORS['border']}; "
                "border-radius: 8px; font-size: 16px; font-weight: 700; padding: 0px; } "
                f"QPushButton:hover {{ background-color: {COLORS['bg_card_hover']}; "
                f"border-color: {COLORS['danger']}; }} "
                f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
            )
        else:
            self.btn_favorite.setStyleSheet(
                "QPushButton { background-color: transparent; "
                f"color: {COLORS['text_muted']}; border: 1px solid transparent; "
                "border-radius: 8px; font-size: 16px; font-weight: 700; padding: 0px; } "
                f"QPushButton:hover {{ background-color: {COLORS['bg_elevated']}; "
                f"color: {COLORS['text_primary']}; border-color: {COLORS['border']}; }} "
                f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
            )

    def apply_theme(self) -> None:
        self.setStyleSheet(
            f"QFrame#gameLibraryCard {{ background-color: {COLORS['bg_surface']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }} "
            f"QFrame#gameLibraryCard:hover {{ border-color: {COLORS['border_strong']}; }}"
        )
        self._stripe.setStyleSheet(
            f"background-color: {self._console_color}; border: none; "
            "border-top-left-radius: 11px; border-bottom-left-radius: 11px;"
        )
        self._lbl_initial.setStyleSheet(
            f"background-color: {hex_to_rgba(self._console_color, 0.14)}; "
            f"color: {self._console_color}; "
            f"border: 1px solid {hex_to_rgba(self._console_color, 0.38)}; "
            "border-radius: 10px; font-size: 20px; font-weight: 800;"
        )
        self._lbl_title.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 14.5px; font-weight: 700; "
            "border: none; background: transparent;"
        )
        self._lbl_console_chip.setStyleSheet(
            f"background-color: {hex_to_rgba(self._console_color, 0.14)}; "
            f"color: {COLORS['text_primary']}; "
            f"border: 1px solid {hex_to_rgba(self._console_color, 0.42)}; "
            "border-radius: 99px; padding: 1px 9px; font-size: 11.5px; font-weight: 700;"
        )
        self._lbl_status_chip.setStyleSheet(tag_stylesheet(self._status_kind))
        self._lbl_activity.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 500; "
            "border: none; background: transparent;"
        )
        self.btn_play.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['accent']}; "
            f"color: {COLORS['text_on_accent']}; border: 2px solid {COLORS['accent']}; "
            "border-radius: 9px; padding: 5px 14px; font-size: 13px; font-weight: 700; "
            "min-height: 30px; } "
            f"QPushButton:hover {{ background-color: {COLORS['accent_hover']}; "
            f"border-color: {COLORS['accent_hover']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['primary_focus_border']}; }}"
        )
        self._apply_favorite_style()


class LibraryView(QWidget):
    """Biblioteca unificada de juegos jugables agrupados por consola con búsqueda, filtros y vista."""

    open_game_requested = Signal(str, str)     # (console_id, game_id)
    favorite_toggled = Signal(str, str)        # (console_id, game_id)

    def __init__(
        self,
        library: Optional[ConfigurationLibrary] = None,
        score_store: Optional[ScoreStore] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._library = library
        self._score_store = score_store
        self._account_id: str = "default"
        self._roms_by_console: dict[str, list[RomEntry]] = {cid: [] for cid in RETRO_CONSOLE_IDS}
        self._section_widgets: dict[str, QWidget] = {}
        self._console_jump_btns: dict[str, QPushButton] = {}
        self._status_filter_btns: dict[str, QPushButton] = {}
        self._view_mode_btns: dict[str, QPushButton] = {}
        self._selected_console: str = "prototipo"
        self._status_filter: str = "all"   # "all" | "ok" | "no"
        self._view_mode: str = "grid"      # "grid" | "list"
        self._section_title_labels: list[QLabel] = []
        self._section_badges: list[tuple[QLabel, str]] = []
        self._cards: list[GameLibraryCard] = []
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self._content = QWidget(self.scroll)
        root = QVBoxLayout(self._content)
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

        container = QWidget(self._content)
        self._container = container
        container.setMaximumWidth(LAYOUT.page_max_width)
        container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        cv = QVBoxLayout(container)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(14)

        lbl_h = QLabel("Biblioteca", container)
        lbl_h.setProperty("role", "hero")
        cv.addWidget(lbl_h)

        lbl_sub = QLabel(
            "Juegos jugables de todas las consolas, separados por plataforma.", container
        )
        lbl_sub.setProperty("role", "subtitle")
        cv.addWidget(lbl_sub)

        # Pestañas de salto rápido por consola (sin puntos decorativos)
        jump_row = QHBoxLayout()
        jump_row.setContentsMargins(0, 0, 0, 0)
        jump_row.setSpacing(8)
        for cid in ("prototipo", "atari2600", "nes", "snes", "genesis"):
            btn = QPushButton(CONSOLE_DISPLAY_TITLES[cid], container)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            btn.setMinimumHeight(36)
            btn.clicked.connect(lambda _chk, c=cid: self._scroll_to_console(c))
            self._console_jump_btns[cid] = btn
            jump_row.addWidget(btn)
        jump_row.addStretch(1)
        cv.addLayout(jump_row)

        # Barra de herramientas: buscador + filtro de estado + conmutador Cuadrícula / Lista
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 2, 0, 2)
        toolbar.setSpacing(10)

        self.search_input = QLineEdit(container)
        self.search_input.setPlaceholderText("Buscar juego o consola...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setMinimumHeight(40)
        self.search_input.setMinimumWidth(220)
        self.search_input.textChanged.connect(lambda _txt: self.refresh())
        toolbar.addWidget(self.search_input, stretch=1)

        # Filtro de estado: Todos / Probados / Sin probar
        status_wrap = QHBoxLayout()
        status_wrap.setContentsMargins(0, 0, 0, 0)
        status_wrap.setSpacing(6)
        for key, label in (("all", "Todos"), ("ok", "Probados"), ("no", "Sin probar")):
            btn = QPushButton(label, container)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            btn.setMinimumHeight(40)
            btn.clicked.connect(lambda _chk, k=key: self._set_status_filter(k))
            self._status_filter_btns[key] = btn
            status_wrap.addWidget(btn)
        toolbar.addLayout(status_wrap)

        # Conmutador de vista: Cuadrícula / Lista
        view_wrap = QHBoxLayout()
        view_wrap.setContentsMargins(0, 0, 0, 0)
        view_wrap.setSpacing(6)
        for mode_key, mode_lbl in (("grid", "Cuadrícula"), ("list", "Lista")):
            btn = QPushButton(mode_lbl, container)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            btn.setMinimumHeight(40)
            btn.clicked.connect(lambda _chk, m=mode_key: self._set_view_mode(m))
            self._view_mode_btns[mode_key] = btn
            view_wrap.addWidget(btn)
        toolbar.addLayout(view_wrap)

        cv.addLayout(toolbar)

        self._sections_layout = QVBoxLayout()
        self._sections_layout.setSpacing(22)
        cv.addLayout(self._sections_layout)

        self._empty_filter_label = QLabel(
            "No se encontraron juegos que coincidan con el buscador o filtro actual.",
            container,
        )
        self._empty_filter_label.setAlignment(Qt.AlignCenter)
        self._empty_filter_label.setWordWrap(True)
        self._empty_filter_label.hide()
        cv.addWidget(self._empty_filter_label)

        center_row.addWidget(container, stretch=1000)
        center_row.addStretch(1)
        root.addLayout(center_row)
        root.addStretch(1)

        self.scroll.setWidget(self._content)
        style_scroll_area(self.scroll, self._content)
        outer.addWidget(self.scroll)

        self._apply_controls_styles()
        self.refresh()

    def _pill_styles(self) -> tuple[str, str]:
        selected_css = (
            f"QPushButton {{ background-color: {COLORS['accent']}; "
            f"color: {COLORS['text_on_accent']}; border: 2px solid {COLORS['accent']}; "
            "border-radius: 99px; padding: 6px 14px; font-size: 13px; font-weight: 700; } "
            f"QPushButton:hover {{ background-color: {COLORS['accent_hover']}; "
            f"border-color: {COLORS['accent_hover']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['primary_focus_border']}; }}"
        )
        idle_css = (
            f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
            f"color: {COLORS['text_primary']}; border: 1px solid {COLORS['border']}; "
            "border-radius: 99px; padding: 6px 14px; font-size: 13px; font-weight: 600; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_card_hover']}; "
            f"border-color: {COLORS['accent']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        return selected_css, idle_css

    def _apply_controls_styles(self) -> None:
        selected_css, idle_css = self._pill_styles()
        for cid, btn in self._console_jump_btns.items():
            is_sel = cid == self._selected_console
            btn.setChecked(is_sel)
            btn.setStyleSheet(selected_css if is_sel else idle_css)

        for key, btn in self._status_filter_btns.items():
            is_sel = key == self._status_filter
            btn.setChecked(is_sel)
            btn.setStyleSheet(selected_css if is_sel else idle_css)

        for mode_key, btn in self._view_mode_btns.items():
            is_sel = mode_key == self._view_mode
            btn.setChecked(is_sel)
            btn.setStyleSheet(selected_css if is_sel else idle_css)

        self.search_input.setStyleSheet(
            f"QLineEdit {{ background-color: {COLORS['bg_surface']}; "
            f"color: {COLORS['text_primary']}; border: 1px solid {COLORS['border']}; "
            "border-radius: 10px; padding: 6px 12px; font-size: 13.5px; } "
            f"QLineEdit:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        self._empty_filter_label.setStyleSheet(
            f"background-color: {COLORS['bg_surface']}; color: {COLORS['text_muted']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; "
            "padding: 28px 18px; font-size: 14px; font-weight: 500;"
        )

    def _set_status_filter(self, key: str) -> None:
        if key not in ("all", "ok", "no"):
            return
        self._status_filter = key
        self._apply_controls_styles()
        self.refresh()

    def _set_view_mode(self, mode: str) -> None:
        if mode not in ("grid", "list"):
            return
        self._view_mode = mode
        self._apply_controls_styles()
        self.refresh()

    def apply_theme(self) -> None:
        style_scroll_area(self.scroll, self._content)
        self._apply_controls_styles()
        for lbl_c in self._section_title_labels:
            lbl_c.setStyleSheet(
                f"font-size: 16.5px; font-weight: 700; color: {COLORS['text_primary']};"
            )
        for badge, kind in self._section_badges:
            badge.setStyleSheet(tag_stylesheet(kind))
        for card in self._cards:
            card.apply_theme()

    def set_library(
        self, library: ConfigurationLibrary, account_id: str = "default"
    ) -> None:
        self._library = library
        self._account_id = account_id or "default"
        self.refresh()

    def update_roms(self, roms_by_console: dict[str, list[RomEntry]]) -> None:
        self._roms_by_console = {
            cid: list(roms_by_console.get(cid, [])) for cid in RETRO_CONSOLE_IDS
        }
        self.refresh()

    def _scroll_to_console(self, console_id: str) -> None:
        self._selected_console = console_id
        self._apply_controls_styles()
        w = self._section_widgets.get(console_id)
        if w is not None:
            self.scroll.ensureWidgetVisible(w, 0, 40)

    def _on_fav_clicked(self, console_id: str, game_id: str) -> None:
        self.favorite_toggled.emit(console_id, game_id)
        self.refresh()

    def refresh(self) -> None:
        while self._sections_layout.count():
            item = self._sections_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._section_widgets.clear()
        self._section_title_labels.clear()
        self._section_badges.clear()
        self._cards.clear()

        query = self.search_input.text().strip().lower() if hasattr(self, "search_input") else ""
        activity_by_game, _ = collect_activity_index(
            self._score_store, self._account_id, self._roms_by_console
        )
        total_visible = 0

        for cid in ("prototipo", "atari2600", "nes", "snes", "genesis"):
            items: list[tuple[str, str, str, str]] = []  # (game_id, title, status_label, status_kind)
            if cid == "prototipo":
                for d in MINIGAME_CATALOG:
                    items.append((d.id, d.title, "Probado y aprobado", "ok"))
            else:
                for rom in self._roms_by_console.get(cid, []):
                    lbl, kind = _rom_status_badge(rom.verification_status)
                    items.append((f"rom:{rom.title.lower()}", format_rom_title(rom.title), lbl, kind))
                for cat in get_console_catalog(cid):
                    if cat.status == VerificationStatus.PROBADO_Y_APROBADO:
                        items.append((cat.id, cat.title, "Probado y aprobado", "ok"))
                    elif cat.status == VerificationStatus.NO_VERIFICADO:
                        items.append((cat.id, cat.title, "Sin probar", "no"))

            cname = CONSOLE_DISPLAY_TITLES[cid]
            cname_low = cname.lower()

            filtered: list[tuple[str, str, str, str]] = []
            for gid, gtitle, slabel, skind in items:
                if self._status_filter == "ok" and skind != "ok":
                    continue
                if self._status_filter == "no" and skind != "no":
                    continue
                if query and (query not in gtitle.lower()) and (query not in cname_low):
                    continue
                filtered.append((gid, gtitle, slabel, skind))

            if (query or self._status_filter != "all") and not filtered:
                continue

            total_visible += len(filtered)
            sec = QWidget(self._container)
            sv = QVBoxLayout(sec)
            sv.setContentsMargins(0, 6, 0, 0)
            sv.setSpacing(12)

            hdr = QHBoxLayout()
            hdr.setSpacing(10)

            bar = QFrame(sec)
            bar.setFixedSize(4, 22)
            bar.setStyleSheet(
                f"background-color: {get_console_color(cid)}; border-radius: 2px; border: none;"
            )
            hdr.addWidget(bar)

            lbl_c = QLabel(cname, sec)
            lbl_c.setStyleSheet(
                f"font-size: 16.5px; font-weight: 700; color: {COLORS['text_primary']};"
            )
            self._section_title_labels.append(lbl_c)
            hdr.addWidget(lbl_c)

            ok_n = sum(1 for _, _, _, k in filtered if k == "ok")
            badge_kind = "ok" if ok_n else "no"
            badge = QLabel(f"{ok_n}/{len(filtered)} listos", sec)
            badge.setStyleSheet(tag_stylesheet(badge_kind))
            self._section_badges.append((badge, badge_kind))
            hdr.addWidget(badge)
            hdr.addStretch(1)

            lbl_n = QLabel(f"{len(filtered)} juego{'s' if len(filtered) != 1 else ''}", sec)
            lbl_n.setProperty("role", "muted")
            hdr.addWidget(lbl_n)
            sv.addLayout(hdr)

            if self._view_mode == "list":
                list_lay = QVBoxLayout()
                list_lay.setContentsMargins(0, 0, 0, 0)
                list_lay.setSpacing(10)
                for gid, gtitle, slabel, skind in filtered:
                    is_fav = (
                        self._library.is_favorite(cid, gid) if self._library is not None else False
                    )
                    last_ts, sess = activity_by_game.get((cid, gid), (0.0, 0))
                    act_text = format_activity_metadata(last_ts if last_ts > 0 else None, sess)
                    card = GameLibraryCard(
                        console_id=cid,
                        game_id=gid,
                        title=gtitle,
                        status_label=slabel,
                        status_kind=skind,
                        activity_text=act_text,
                        is_favorite=is_fav,
                        view_mode="list",
                        parent=sec,
                    )
                    card.clicked.connect(self.open_game_requested.emit)
                    card.favorite_clicked.connect(self._on_fav_clicked)
                    self._cards.append(card)
                    list_lay.addWidget(card)
                sv.addLayout(list_lay)
            else:
                grid = QGridLayout()
                grid.setContentsMargins(0, 0, 0, 0)
                grid.setSpacing(12)
                for col in range(2):
                    grid.setColumnStretch(col, 1)
                for idx, (gid, gtitle, slabel, skind) in enumerate(filtered):
                    is_fav = (
                        self._library.is_favorite(cid, gid) if self._library is not None else False
                    )
                    last_ts, sess = activity_by_game.get((cid, gid), (0.0, 0))
                    act_text = format_activity_metadata(last_ts if last_ts > 0 else None, sess)
                    card = GameLibraryCard(
                        console_id=cid,
                        game_id=gid,
                        title=gtitle,
                        status_label=slabel,
                        status_kind=skind,
                        activity_text=act_text,
                        is_favorite=is_fav,
                        view_mode="grid",
                        parent=sec,
                    )
                    card.clicked.connect(self.open_game_requested.emit)
                    card.favorite_clicked.connect(self._on_fav_clicked)
                    self._cards.append(card)
                    grid.addWidget(card, idx // 2, idx % 2)
                sv.addLayout(grid)

            self._sections_layout.addWidget(sec)
            self._section_widgets[cid] = sec

        self._empty_filter_label.setVisible(total_visible == 0)
