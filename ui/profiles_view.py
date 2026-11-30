"""Vista Configuraciones con tarjetas desplegables (acordeón) conectada a CalibrationView real.

Incluye:
- Contenedor centrado de ancho máximo `1120 px`.
- Agrupación por consola con selector de configuración activa + `+ Nueva configuración`.
- Tarjetas desplegables tipo acordeón (SIN fechas de creación/modificación, R4.16):
  - Estado cerrado: fila limpia (>= 52 px) con icono de despliegue, nombre, insignias
    `ACTIVA` (verde) o `GENERAL` (azul), conteo de botones calibrados y acciones
    (`Usar`, `Recalibrar todo`, `Más ▾` con `Etiquetas`, `Renombrar`, `Eliminar`).
  - Estado abierto: tabla ordenada de 3 columnas (`Botón` → `Etiqueta del gesto` → `[Recalibrar]`)
    con altura clicable `>= 38 px` y foco accesible.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from catalog.catalogo import ALL_CONSOLE_IDS
from catalog.consolas import CONTROL_PROTOTIPO, get_controller_profile, validate_gesture_label
from recognition.library import ConfigurationLibrary
from recognition.storage import (
    DEFAULT_CALIBRATIONS_DIR,
    CalibrationProfile,
    delete_calibration,
    is_profile_feature_compatible,
    list_calibrations,
    load_calibration,
    rename_calibration,
    save_calibration,
    update_button_label_in_file,
)
from ui.theme.layout import (
    COLORS,
    CONSOLE_DISPLAY_TITLES,
    LAYOUT,
    SVG_ICONS,
    render_svg_icon,
    style_scroll_area,
    tag_stylesheet,
)
from ui.widgets.avatar_wireframe import AvatarWireframeWidget


class ProfilesView(QWidget):
    """Gestión de configuraciones agrupadas por consola con tarjetas desplegables tipo acordeón."""

    activate_profile_requested = Signal(object, object)          # (CalibrationProfile, Path)
    recalibrate_single_requested = Signal(object, object, str)   # (CalibrationProfile, Path, button_name)
    recalibrate_full_requested = Signal(str, str, object)        # (profile_name, console_id, existing_path_or_none)
    profile_deleted = Signal(object, str, str)                   # (Path, console_id, profile_name)
    profile_renamed = Signal(str, str, str)                      # (console_id, old_name, new_name)

    def __init__(
        self,
        calibrations_dir: Path = DEFAULT_CALIBRATIONS_DIR,
        library: Optional[ConfigurationLibrary] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.calibrations_dir = calibrations_dir
        self._library: ConfigurationLibrary = library or ConfigurationLibrary(calibrations_dir)
        self._entries: list[tuple[Path, CalibrationProfile, bool]] = []
        self._active_path: Optional[Path] = None
        self._active_by_console: dict[str, Path] = {}
        self._console_combos: dict[str, QComboBox] = {}
        self._expanded_keys: set[str] = set()
        self._user_toggled_keys: set[str] = set()
        self._build_ui()
        self.refresh()

    def set_library(self, library: ConfigurationLibrary) -> None:
        self._library = library
        self.calibrations_dir = library.calibrations_dir
        self._active_path = None
        self._active_by_console.clear()
        self._expanded_keys.clear()
        self._user_toggled_keys.clear()
        self.refresh()

    def set_active_path(self, path: Optional[Path]) -> None:
        self._active_path = path
        if path is not None and path.exists():
            try:
                prof = load_calibration(path)
                self._active_by_console[prof.console.strip().lower()] = path
            except Exception:
                pass
        self.refresh()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(scroll)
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

        # Cabecera
        hdr = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        lbl_h = QLabel("Configuraciones", container)
        lbl_h.setProperty("role", "hero")
        title_col.addWidget(lbl_h)
        lbl_sub = QLabel(
            "Gestos guardados por consola. Expande una tarjeta para revisar o recalibrar un botón puntual."
        )
        lbl_sub.setProperty("role", "subtitle")
        lbl_sub.setWordWrap(True)
        title_col.addWidget(lbl_sub)
        hdr.addLayout(title_col, stretch=1)

        self.btn_new_global = QPushButton("+ Nueva configuración", container)
        self.btn_new_global.setProperty("variant", "primary")
        self.btn_new_global.setCursor(Qt.PointingHandCursor)
        self.btn_new_global.clicked.connect(self._on_new_global_clicked)
        hdr.addWidget(self.btn_new_global, alignment=Qt.AlignTop)
        cv.addLayout(hdr)

        # Buscador (R4.18)
        self.search_input = QLineEdit(container)
        self.search_input.setPlaceholderText("Buscar configuración por nombre o consola…")
        self.search_input.setMaximumWidth(380)
        self.search_input.textChanged.connect(lambda _: self._rebuild_cards())
        cv.addWidget(self.search_input)

        self._sections_host = QWidget(container)
        self._sections_layout = QVBoxLayout(self._sections_host)
        self._sections_layout.setContentsMargins(0, 4, 0, 0)
        self._sections_layout.setSpacing(20)
        cv.addWidget(self._sections_host)

        center_row.addWidget(container, stretch=1000)
        center_row.addStretch(1)
        root.addLayout(center_row)
        root.addStretch(1)

        scroll.setWidget(content)
        style_scroll_area(scroll, content)
        outer.addWidget(scroll)

    def refresh(self) -> None:
        self._entries.clear()
        for fpath in list_calibrations(self.calibrations_dir):
            try:
                prof = load_calibration(fpath)
                compat = is_profile_feature_compatible(prof)
                self._entries.append((fpath, prof, compat))
            except Exception:
                continue
        self._entries.sort(
            key=lambda e: (e[1].console.lower(), 0 if e[1].is_general else 1, e[1].name.lower())
        )
        self._rebuild_cards()

    @staticmethod
    def _path_key(fpath: Path) -> str:
        try:
            return str(fpath.resolve())
        except Exception:
            return str(fpath)

    def _is_entry_active(self, fpath: Path, cid: str) -> bool:
        pkey = self._path_key(fpath)
        active_for_con = self._active_by_console.get(cid)
        if active_for_con is not None and self._path_key(active_for_con) == pkey:
            return True
        if self._active_path is not None and self._path_key(self._active_path) == pkey:
            return True
        return False

    def _on_new_global_clicked(self) -> None:
        labels = [CONSOLE_DISPLAY_TITLES[cid] for cid in ALL_CONSOLE_IDS]
        choice, ok = QInputDialog.getItem(
            self,
            "Nueva configuración",
            "Elige la consola para crear una nueva configuración:",
            labels,
            0,
            False,
        )
        if not ok or not choice:
            return
        idx = labels.index(choice)
        cid = ALL_CONSOLE_IDS[idx]
        self.recalibrate_full_requested.emit("", cid, None)

    def _rebuild_cards(self) -> None:
        while self._sections_layout.count():
            item = self._sections_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._console_combos.clear()

        q = self.search_input.text().strip().lower()
        grouped: dict[str, list[tuple[Path, CalibrationProfile, bool]]] = {}
        for fpath, prof, compat in self._entries:
            cid = prof.console.strip().lower()
            cname = CONSOLE_DISPLAY_TITLES.get(cid, cid)
            if q and q not in prof.name.lower() and q not in cid and q not in cname.lower():
                continue
            grouped.setdefault(cid, []).append((fpath, prof, compat))

        if not grouped:
            empty = QFrame(self._sections_host)
            empty.setProperty("panel", True)
            ev = QVBoxLayout(empty)
            ev.setContentsMargins(20, 18, 20, 18)
            lbl = QLabel(
                "Aún no hay configuraciones guardadas. Pulsa «+ Nueva configuración» o elige una consola para crear la primera."
            )
            lbl.setWordWrap(True)
            lbl.setProperty("role", "subtitle")
            ev.addWidget(lbl)
            self._sections_layout.addWidget(empty)
            return

        order = [c for c in ALL_CONSOLE_IDS if c in grouped] + [
            c for c in grouped if c not in ALL_CONSOLE_IDS
        ]
        for cid in order:
            entries = grouped[cid]
            sec = QWidget(self._sections_host)
            sv = QVBoxLayout(sec)
            sv.setContentsMargins(0, 0, 0, 0)
            sv.setSpacing(10)

            lbl_con = QLabel(CONSOLE_DISPLAY_TITLES.get(cid, cid), sec)
            lbl_con.setProperty("role", "section")
            sv.addWidget(lbl_con)

            # Selector rápido de configuración activa por consola
            sel_row = QHBoxLayout()
            sel_row.setSpacing(10)
            lbl_sel = QLabel("Configuración activa", sec)
            lbl_sel.setProperty("role", "muted")
            sel_row.addWidget(lbl_sel)

            combo = QComboBox(sec)
            combo.setMinimumWidth(230)
            selected_idx = 0
            for idx, (fpath, prof, compat) in enumerate(entries):
                suffix = " [GENERAL]" if prof.is_general else ""
                combo.addItem(f"{prof.name}{suffix}", (fpath, prof, compat))
                if self._is_entry_active(fpath, cid):
                    selected_idx = idx
            combo.setCurrentIndex(selected_idx)
            combo.currentIndexChanged.connect(
                lambda i, cb=combo, c=cid: self._on_console_active_changed(c, cb, i)
            )
            self._console_combos[cid] = combo
            sel_row.addWidget(combo)
            sel_row.addStretch()
            sv.addLayout(sel_row)

            # Tarjetas desplegables (acordeón) por configuración
            for fpath, prof, compat in entries:
                is_active = self._is_entry_active(fpath, cid)
                sv.addWidget(self._build_config_card(fpath, prof, compat, is_active=is_active))

            self._sections_layout.addWidget(sec)

    def _build_config_card(
        self,
        fpath: Path,
        prof: CalibrationProfile,
        compat: bool,
        *,
        is_active: bool = False,
    ) -> QFrame:
        pkey = self._path_key(fpath)
        if pkey not in self._user_toggled_keys:
            if is_active:
                self._expanded_keys.add(pkey)
            else:
                self._expanded_keys.discard(pkey)
        is_expanded = pkey in self._expanded_keys

        card = QFrame(self._sections_host)
        card.setProperty("panel", True)
        if is_active:
            card.setStyleSheet(
                f"QFrame[panel='true'] {{ background-color: {COLORS['bg_surface']}; "
                f"border: 1px solid {COLORS['success']}; border-radius: 14px; }}"
            )
        v = QVBoxLayout(card)
        v.setContentsMargins(18, 12, 18, 12)
        v.setSpacing(0)

        try:
            ctrl = get_controller_profile(prof.console)
        except KeyError:
            ctrl = CONTROL_PROTOTIPO

        total_btns = len(ctrl.buttons)
        calibrated_count = sum(
            1
            for btn in ctrl.buttons
            if isinstance(prof.buttons.get(btn.name), dict)
            and prof.buttons[btn.name].get("samples")
        )

        # Cabecera acordeón (>= 52 px)
        header_row_w = QWidget(card)
        header_row_w.setMinimumHeight(54)
        top = QHBoxLayout(header_row_w)
        top.setContentsMargins(0, 2, 0, 2)
        top.setSpacing(10)

        btn_toggle = QPushButton(f"  {prof.name}", header_row_w)
        btn_toggle.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        btn_toggle.setCursor(Qt.PointingHandCursor)
        btn_toggle.setMinimumHeight(44)
        btn_toggle.setIcon(
            render_svg_icon(
                SVG_ICONS["chevron_down"] if is_expanded else SVG_ICONS["chevron_right"],
                COLORS["text_primary"] if is_expanded else COLORS["text_muted"],
                18,
            )
        )
        btn_toggle.setIconSize(QSize(18, 18))
        btn_toggle.setStyleSheet(
            "QPushButton { background-color: transparent; "
            f"color: {COLORS['text_primary']}; border: 2px solid transparent; "
            "border-radius: 9px; padding: 6px 10px; font-size: 15.5px; font-weight: 700; "
            "text-align: left; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_elevated']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
        )
        top.addWidget(btn_toggle)

        if is_active:
            b_act = QLabel("ACTIVA", header_row_w)
            b_act.setFixedHeight(26)
            b_act.setAlignment(Qt.AlignCenter)
            b_act.setFocusPolicy(Qt.NoFocus)
            b_act.setStyleSheet(tag_stylesheet("ok"))
            top.addWidget(b_act)

        if prof.is_general:
            b_gen = QLabel("GENERAL", header_row_w)
            b_gen.setFixedHeight(26)
            b_gen.setAlignment(Qt.AlignCenter)
            b_gen.setFocusPolicy(Qt.NoFocus)
            b_gen.setStyleSheet(tag_stylesheet("ac"))
            top.addWidget(b_gen)

        if not compat:
            b_inc = QLabel("Requiere recalibrar", header_row_w)
            b_inc.setFixedHeight(26)
            b_inc.setAlignment(Qt.AlignCenter)
            b_inc.setFocusPolicy(Qt.NoFocus)
            b_inc.setStyleSheet(tag_stylesheet("no"))
            b_inc.setToolTip("Calibrada con una versión anterior; recalibra para activar")
            top.addWidget(b_inc)

        b_cnt = QLabel(f"{calibrated_count}/{total_btns} botones", header_row_w)
        b_cnt.setFixedHeight(26)
        b_cnt.setAlignment(Qt.AlignCenter)
        b_cnt.setFocusPolicy(Qt.NoFocus)
        b_cnt.setStyleSheet(tag_stylesheet("mu"))
        top.addWidget(b_cnt)

        assigned = self._library.get_games_for_config(prof.console, prof.name)
        if assigned:
            b_games = QLabel(
                f"{len(assigned)} juego{'s' if len(assigned) != 1 else ''}",
                header_row_w,
            )
            b_games.setFixedHeight(26)
            b_games.setAlignment(Qt.AlignCenter)
            b_games.setFocusPolicy(Qt.NoFocus)
            b_games.setStyleSheet(tag_stylesheet("mu"))
            b_games.setToolTip("Juegos asociados:\n• " + "\n• ".join(assigned))
            top.addWidget(b_games)

        top.addStretch(1)

        # Acciones principales: Usar / Recalibrar todo / Más ▾
        btn_use = QPushButton("En uso" if is_active else "Usar", header_row_w)
        btn_use.setProperty("variant", "primary" if ((not is_active) and compat) else "ghost")
        btn_use.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        btn_use.setEnabled((not is_active) and compat)
        if not compat:
            btn_use.setToolTip("Calibrada con una versión anterior; recalibra para activar")
        btn_use.setCursor(Qt.PointingHandCursor)
        btn_use.setMinimumHeight(40)
        btn_use.clicked.connect(
            lambda _chk, p=fpath, pr=prof, c=prof.console.strip().lower(): self._on_use_clicked(
                c, p, pr
            )
        )
        top.addWidget(btn_use)

        btn_full = QPushButton("Recalibrar todo", header_row_w)
        btn_full.setProperty("variant", "primary" if not compat else "ghost")
        btn_full.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        btn_full.setCursor(Qt.PointingHandCursor)
        btn_full.setMinimumHeight(40)
        btn_full.clicked.connect(
            lambda _chk, p=fpath, pr=prof: self._on_recal_full(p, pr)
        )
        top.addWidget(btn_full)

        btn_more = QPushButton("Más ▾", header_row_w)
        btn_more.setProperty("variant", "ghost")
        btn_more.setProperty("hideMenuIndicator", True)
        btn_more.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        btn_more.setCursor(Qt.PointingHandCursor)
        btn_more.setMinimumHeight(40)
        btn_more.setFixedWidth(86)
        btn_more.setStyleSheet(
            "QPushButton { background-color: transparent; "
            f"color: {COLORS['text_primary']}; border: 2px solid {COLORS['border']}; "
            "border-radius: 10px; padding: 6px 8px; font-size: 14px; font-weight: 600; } "
            f"QPushButton:hover {{ background-color: {COLORS['bg_elevated']}; "
            f"border-color: {COLORS['accent']}; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }} "
            "QPushButton::menu-indicator { image: none; width: 0px; height: 0px; }"
        )
        more_menu = QMenu(btn_more)
        act_lbl = QAction("Etiquetas", more_menu)
        act_lbl.triggered.connect(lambda _chk=False, p=fpath, pr=prof: self._on_edit_label(p, pr))
        more_menu.addAction(act_lbl)

        act_ren = QAction("Renombrar", more_menu)
        act_ren.triggered.connect(lambda _chk=False, p=fpath, pr=prof: self._on_rename(p, pr))
        more_menu.addAction(act_ren)

        more_menu.addSeparator()

        act_del = QAction("Eliminar", more_menu)
        act_del.triggered.connect(lambda _chk=False, p=fpath, pr=prof: self._on_delete(p, pr))
        more_menu.addAction(act_del)
        btn_more.setMenu(more_menu)
        top.addWidget(btn_more)

        v.addWidget(header_row_w)

        # Cuerpo desplegable: tabla ordenada de 3 columnas (izquierda) + vista previa del avatar (derecha)
        body = QWidget(card)
        bv = QVBoxLayout(body)
        bv.setContentsMargins(6, 8, 6, 6)
        bv.setSpacing(10)

        div = QFrame(body)
        div.setFixedHeight(1)
        div.setStyleSheet(f"background-color: {COLORS['border']}; border: none;")
        bv.addWidget(div)

        body_split = QHBoxLayout()
        body_split.setSpacing(16)

        table_host = QWidget(body)
        table = QGridLayout(table_host)
        table.setContentsMargins(6, 4, 6, 4)
        table.setHorizontalSpacing(14)
        table.setVerticalSpacing(6)
        table.setColumnStretch(0, 2)
        table.setColumnStretch(1, 5)
        table.setColumnStretch(2, 2)

        for col, htxt in enumerate(("BOTÓN", "ETIQUETA DEL GESTO", "ACCIÓN")):
            hl = QLabel(htxt, table_host)
            hl.setStyleSheet(
                f"color: {COLORS['text_muted']}; font-size: 11px; font-weight: 700; "
                "letter-spacing: 0.8px; border: none;"
            )
            align = Qt.AlignRight if col == 2 else Qt.AlignLeft
            table.addWidget(hl, 0, col, alignment=align)

        # Panel lateral compacto del avatar wireframe (sin encender cámara)
        preview_card = QFrame(body)
        preview_card.setMinimumWidth(220)
        preview_card.setMaximumWidth(260)
        preview_card.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
        )
        pc_v = QVBoxLayout(preview_card)
        pc_v.setContentsMargins(10, 10, 10, 10)
        pc_v.setSpacing(6)

        lbl_pv_hdr = QLabel("Vista previa del gesto", preview_card)
        lbl_pv_hdr.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 11.5px; font-weight: 700; border: none;"
        )
        pc_v.addWidget(lbl_pv_hdr)

        avatar_preview = AvatarWireframeWidget(preview_card, compact=True)
        avatar_preview.setMinimumHeight(200)
        pc_v.addWidget(avatar_preview, stretch=1)

        row_selector_btns: dict[str, QPushButton] = {}

        def _select_preview_row(bname: str, lbl_txt: str) -> None:
            for k, sb in row_selector_btns.items():
                sb.setChecked(k == bname)
            avatar_preview.set_profile_button_gesture(prof, bname, fallback_label=lbl_txt)

        first_preview: Optional[tuple[str, str]] = None
        for row_idx, btn in enumerate(ctrl.buttons, start=1):
            entry = prof.buttons.get(btn.name)
            has_samples = isinstance(entry, dict) and bool(entry.get("samples"))
            if has_samples:
                lbl_text = str(entry.get("label", "—")).strip() or "—"
                lbl_color = COLORS["text_primary"]
            else:
                lbl_text = "(pendiente de calibrar)"
                lbl_color = COLORS["warning_text"]
            if first_preview is None:
                first_preview = (btn.name, lbl_text if has_samples else "")

            btn_sel = QPushButton(btn.name, table_host)
            btn_sel.setCheckable(True)
            btn_sel.setCursor(Qt.PointingHandCursor)
            btn_sel.setMinimumHeight(38)
            btn_sel.setToolTip(f"Previsualizar el gesto de «{btn.name}» en el avatar")
            btn_sel.setStyleSheet(
                "QPushButton { background-color: transparent; "
                f"color: {COLORS['text_primary']}; border: 2px solid transparent; "
                "border-radius: 8px; padding: 4px 10px; font-size: 14px; font-weight: 700; "
                "text-align: left; min-height: 38px; } "
                f"QPushButton:hover {{ background-color: {COLORS['bg_elevated']}; }} "
                f"QPushButton:checked {{ background-color: {COLORS['accent_soft']}; color: {COLORS['accent']}; }} "
                f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }}"
            )
            btn_sel.clicked.connect(
                lambda _chk=False, bn=btn.name, lt=(lbl_text if has_samples else ""): _select_preview_row(bn, lt)
            )
            row_selector_btns[btn.name] = btn_sel
            table.addWidget(btn_sel, row_idx, 0, alignment=Qt.AlignVCenter | Qt.AlignLeft)

            lbl_gest = QLabel(lbl_text, table_host)
            lbl_gest.setWordWrap(True)
            lbl_gest.setStyleSheet(
                f"color: {lbl_color}; font-size: 14px; font-weight: 500; border: none;"
            )
            table.addWidget(lbl_gest, row_idx, 1, alignment=Qt.AlignVCenter | Qt.AlignLeft)

            rb = QPushButton("Recalibrar", table_host)
            rb.setProperty("variant", "ghost")
            rb.setEnabled(True)
            rb.setCursor(Qt.PointingHandCursor)
            rb.setMinimumHeight(38)
            rb.setToolTip(f"Recalibrar únicamente «{btn.name}» (8 muestras × 2 s)")
            rb.setStyleSheet(
                f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
                f"color: {COLORS['text_primary']}; border: 2px solid {COLORS['border']}; "
                "border-radius: 9px; padding: 6px 14px; font-size: 13px; font-weight: 600; "
                "min-height: 38px; } "
                f"QPushButton:hover {{ background-color: {COLORS['btn_hover_bg']}; "
                f"border-color: {COLORS['accent']}; color: {COLORS['accent']}; }} "
                f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; }} "
                f"QPushButton:disabled {{ background-color: {COLORS['disabled_bg']}; "
                f"border: 1px solid {COLORS['disabled_border']}; color: {COLORS['disabled_text']}; }}"
            )
            rb.clicked.connect(
                lambda _chk, p=fpath, pr=prof, bn=btn.name: self._on_recal_one(p, pr, bn)
            )
            table.addWidget(rb, row_idx, 2, alignment=Qt.AlignVCenter | Qt.AlignRight)

        if first_preview is not None:
            _select_preview_row(first_preview[0], first_preview[1])
        else:
            avatar_preview.set_neutral("Sin botones")

        body_split.addWidget(table_host, stretch=5)
        body_split.addWidget(preview_card, stretch=3, alignment=Qt.AlignTop)
        bv.addLayout(body_split)
        body.setVisible(is_expanded)
        if not is_expanded:
            avatar_preview.stop_animation()
        v.addWidget(body)

        def _toggle_card() -> None:
            now_open = not body.isVisible()
            body.setVisible(now_open)
            self._user_toggled_keys.add(pkey)
            if now_open:
                self._expanded_keys.add(pkey)
                avatar_preview.resume_animation()
            else:
                self._expanded_keys.discard(pkey)
                avatar_preview.stop_animation()
            btn_toggle.setIcon(
                render_svg_icon(
                    SVG_ICONS["chevron_down"] if now_open else SVG_ICONS["chevron_right"],
                    COLORS["text_primary"] if now_open else COLORS["text_muted"],
                    18,
                )
            )

        btn_toggle.clicked.connect(_toggle_card)
        return card

    # ------------------------------------------------------------------
    # Acciones
    # ------------------------------------------------------------------

    def _on_use_clicked(
        self, console_id: str, fpath: Path, prof: CalibrationProfile
    ) -> None:
        self._active_by_console[console_id] = fpath
        self._active_path = fpath
        self._expanded_keys.add(self._path_key(fpath))
        self.activate_profile_requested.emit(prof, fpath)
        self._rebuild_cards()

    def _on_console_active_changed(self, console_id: str, combo: QComboBox, index: int) -> None:
        if index < 0:
            return
        data = combo.itemData(index)
        if data is None:
            return
        fpath, prof, compat = data
        if not compat:
            return
        self._active_by_console[console_id] = fpath
        self._active_path = fpath
        self.activate_profile_requested.emit(prof, fpath)

    def _confirm_edit_scope_if_linked(self, prof: CalibrationProfile) -> Optional[str]:
        assigned = self._library.get_games_for_config(prof.console, prof.name)
        if not assigned:
            return "all"
        games_bullet = "\n".join(f"• {g}" for g in assigned)
        box = QMessageBox(self)
        box.setWindowTitle("Alcance de la modificación")
        box.setIcon(QMessageBox.Question)
        box.setText(
            f"La configuración «{prof.name}» está asignada a {len(assigned)} juego(s):\n{games_bullet}"
        )
        box.setInformativeText(
            "¿Deseas aplicar los cambios a todos los juegos vinculados (actualizar esta configuración) "
            "o crear una configuración independiente sin modificar la original?"
        )
        btn_all = box.addButton("Aplicar a todos los juegos vinculados", QMessageBox.AcceptRole)
        btn_new = box.addButton("Crear variante independiente", QMessageBox.ActionRole)
        btn_cancel = box.addButton("Cancelar", QMessageBox.RejectRole)
        box.setDefaultButton(btn_all)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_cancel:
            return None
        if clicked is btn_new:
            return "new"
        return "all"

    def _on_recal_one(self, fpath: Path, prof: CalibrationProfile, btn_name: str) -> None:
        scope = self._confirm_edit_scope_if_linked(prof)
        if scope is None:
            return
        if scope == "new":
            new_name, ok = QInputDialog.getText(
                self,
                "Nombre para la configuración independiente",
                "Nuevo nombre único en esta consola:",
                text=f"{prof.name}_variante",
            )
            if not ok or not new_name.strip():
                return
            cloned = prof.clone(name=new_name.strip(), is_general=False, is_temporary=False)
            try:
                new_path = save_calibration(
                    cloned, directory=self.calibrations_dir, overwrite=False
                )
            except FileExistsError as exc:
                QMessageBox.warning(self, "Nombre duplicado", str(exc))
                return
            self.refresh()
            self.recalibrate_single_requested.emit(cloned, new_path, btn_name)
            return
        self.recalibrate_single_requested.emit(prof, fpath, btn_name)

    def _on_recal_full(self, fpath: Path, prof: CalibrationProfile) -> None:
        scope = self._confirm_edit_scope_if_linked(prof)
        if scope is None:
            return
        if scope == "new":
            self.recalibrate_full_requested.emit("", prof.console, None)
        else:
            self.recalibrate_full_requested.emit(prof.name, prof.console, fpath)

    def _on_edit_label(self, fpath: Path, prof: CalibrationProfile) -> None:
        try:
            ctrl = get_controller_profile(prof.console)
            names = [b.name for b in ctrl.buttons if b.name in prof.buttons]
        except KeyError:
            names = list(prof.buttons.keys())
        if not names:
            return
        btn_name, ok = QInputDialog.getItem(
            self, "Editar etiqueta", "Elige el botón:", names, 0, False
        )
        if not ok or not btn_name:
            return
        cur = str(prof.buttons[btn_name].get("label", ""))
        new_lbl, ok2 = QInputDialog.getText(
            self,
            f"Editar etiqueta — {btn_name}",
            "Etiqueta recordatoria (máx. 30 caracteres, sin símbolos):",
            text=cur,
        )
        if not ok2:
            return
        valid, res = validate_gesture_label(new_lbl)
        if not valid:
            QMessageBox.warning(self, "Etiqueta inválida", res)
            return
        update_button_label_in_file(fpath, btn_name, res)
        self.refresh()

    def _on_rename(self, fpath: Path, prof: CalibrationProfile) -> None:
        old_name = prof.name
        new_name, ok = QInputDialog.getText(
            self, "Renombrar configuración", "Nuevo nombre único en esta consola:", text=old_name
        )
        if not ok or not new_name.strip():
            return
        try:
            rename_calibration(
                fpath, new_name.strip(), directory=self.calibrations_dir, overwrite=False
            )
            self._library.on_config_renamed(prof.console, old_name, new_name.strip())
            self.profile_renamed.emit(prof.console, old_name, new_name.strip())
            self.refresh()
        except FileExistsError as exc:
            QMessageBox.warning(self, "Nombre duplicado", str(exc))
        except ValueError as exc:
            QMessageBox.warning(self, "Nombre inválido", str(exc))

    def _on_delete(self, fpath: Path, prof: CalibrationProfile) -> None:
        affected = self._library.get_games_for_config(prof.console, prof.name)
        if affected:
            games_text = "\n".join(f"• {g}" for g in affected)
            warn_body = (
                f"¿Seguro que deseas eliminar «{prof.name}»?\n\n"
                f"{len(affected)} juego(s) quedarán sin configuración asignada:\n"
                f"{games_text}\n\nAl volver a iniciarlos, MOVA pedirá seleccionar o crear otra."
            )
        else:
            warn_body = f"¿Seguro que deseas eliminar la configuración «{prof.name}»?"
        reply = QMessageBox.warning(
            self,
            "Confirmar eliminación",
            warn_body,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        delete_calibration(fpath)
        self._library.on_config_deleted(prof.console, prof.name)
        self.profile_deleted.emit(fpath, prof.console, prof.name)
        self.refresh()
