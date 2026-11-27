"""Vista Configuraciones fiel a design_reference.html conectada a CalibrationView real.

Incluye:
- Agrupación por consola con selector de configuración activa + insignia azul + `+ Nueva configuración`.
- Tarjetas redondeadas por configuración (SIN fechas de creación/modificación, R4.16) con:
  Renombrar (unicidad por consola R4.4/R4.12), Eliminar (advertencia de juegos asociados R4.13),
  Editar etiqueta (B5.3), Recalibrar completo y botones rápidos de «Recalibrar 1 botón» (R4.22)
  conectados a `CalibrationView` real (`8 muestras × 2 s`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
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
from ui.theme.layout import COLORS, CONSOLE_DISPLAY_TITLES, tag_stylesheet


class ProfilesView(QWidget):
    """Gestión de configuraciones agrupadas por consola con selector activo y recalibrar 1 botón."""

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
        self._build_ui()
        self.refresh()

    def set_library(self, library: ConfigurationLibrary) -> None:
        self._library = library
        self.calibrations_dir = library.calibrations_dir
        self._active_path = None
        self._active_by_console.clear()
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
        root.setContentsMargins(32, 28, 32, 32)
        root.setSpacing(14)

        # Cabecera estilo design_reference.html
        hdr = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        lbl_h = QLabel("Configuraciones")
        lbl_h.setProperty("role", "hero")
        title_col.addWidget(lbl_h)
        lbl_sub = QLabel(
            "Gestos guardados por consola. Elige la activa y recalibra un botón suelto cuando quieras."
        )
        lbl_sub.setProperty("role", "subtitle")
        title_col.addWidget(lbl_sub)
        hdr.addLayout(title_col, stretch=1)

        self.btn_new_global = QPushButton("+ Nueva configuración")
        self.btn_new_global.setProperty("variant", "primary")
        self.btn_new_global.setCursor(Qt.PointingHandCursor)
        self.btn_new_global.clicked.connect(self._on_new_global_clicked)
        hdr.addWidget(self.btn_new_global, alignment=Qt.AlignTop)
        root.addLayout(hdr)

        # Buscador (R4.18)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Buscar configuración por nombre o consola…")
        self.search_input.setMaximumWidth(360)
        self.search_input.textChanged.connect(lambda _: self._rebuild_cards())
        root.addWidget(self.search_input)

        self._sections_host = QWidget(content)
        self._sections_layout = QVBoxLayout(self._sections_host)
        self._sections_layout.setContentsMargins(0, 4, 0, 0)
        self._sections_layout.setSpacing(18)
        root.addWidget(self._sections_host)
        root.addStretch(1)

        scroll.setWidget(content)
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

            lbl_con = QLabel(CONSOLE_DISPLAY_TITLES.get(cid, cid))
            lbl_con.setProperty("role", "section")
            sv.addWidget(lbl_con)

            # Selector de configuración activa (.cfgsel)
            sel_row = QHBoxLayout()
            sel_row.setSpacing(10)
            lbl_sel = QLabel("Configuración activa")
            lbl_sel.setProperty("role", "muted")
            sel_row.addWidget(lbl_sel)

            combo = QComboBox()
            combo.setMinimumWidth(220)
            selected_idx = 0
            active_for_con = self._active_by_console.get(cid)
            active_name = ""
            for idx, (fpath, prof, compat) in enumerate(entries):
                suffix = " [GENERAL]" if prof.is_general else ""
                combo.addItem(f"{prof.name}{suffix}", (fpath, prof, compat))
                if (
                    active_for_con is not None
                    and fpath.resolve() == active_for_con.resolve()
                ) or (
                    self._active_path is not None
                    and fpath.resolve() == self._active_path.resolve()
                ):
                    selected_idx = idx
                    active_name = prof.name
            if not active_name and entries:
                active_name = entries[0][1].name
            combo.setCurrentIndex(selected_idx)
            combo.currentIndexChanged.connect(
                lambda i, cb=combo, c=cid: self._on_console_active_changed(c, cb, i)
            )
            self._console_combos[cid] = combo
            sel_row.addWidget(combo)

            badge_active = QLabel(f"●  {active_name}")
            badge_active.setStyleSheet(tag_stylesheet("ac"))
            sel_row.addWidget(badge_active)

            btn_new_con = QPushButton("+ Nueva configuración")
            btn_new_con.setProperty("variant", "ghost")
            btn_new_con.setCursor(Qt.PointingHandCursor)
            btn_new_con.clicked.connect(
                lambda _chk, c=cid: self.recalibrate_full_requested.emit("", c, None)
            )
            sel_row.addWidget(btn_new_con)
            sel_row.addStretch()
            sv.addLayout(sel_row)

            # Tarjetas por configuración
            for fpath, prof, compat in entries:
                sv.addWidget(self._build_config_card(fpath, prof, compat))

            self._sections_layout.addWidget(sec)

    def _build_config_card(
        self, fpath: Path, prof: CalibrationProfile, compat: bool
    ) -> QFrame:
        card = QFrame(self._sections_host)
        card.setProperty("panel", True)
        v = QVBoxLayout(card)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(10)

        try:
            ctrl = get_controller_profile(prof.console)
        except KeyError:
            ctrl = CONTROL_PROTOTIPO

        # Fila superior: Nombre + badges + acciones (Editar etiqueta, Recalibrar completo, Renombrar, Eliminar)
        top = QHBoxLayout()
        top.setSpacing(8)

        lbl_name = QLabel(prof.name)
        lbl_name.setStyleSheet(
            f"font-size: 15.5px; font-weight: 700; color: {COLORS['text_primary']}; border: none;"
        )
        top.addWidget(lbl_name)

        if prof.is_general:
            b_gen = QLabel("GENERAL")
            b_gen.setStyleSheet(tag_stylesheet("ac"))
            top.addWidget(b_gen)

        if not compat:
            b_inc = QLabel("Requiere recalibrar")
            b_inc.setStyleSheet(tag_stylesheet("no"))
            top.addWidget(b_inc)

        assigned = self._library.get_games_for_config(prof.console, prof.name)
        if assigned:
            b_games = QLabel(f"{len(assigned)} juego{'s' if len(assigned) != 1 else ''}")
            b_games.setStyleSheet(tag_stylesheet("mu"))
            b_games.setToolTip("Juegos asociados:\n• " + "\n• ".join(assigned))
            top.addWidget(b_games)

        top.addStretch()

        btn_lbl = QPushButton("Etiquetas")
        btn_lbl.setProperty("variant", "ghost")
        btn_lbl.setCursor(Qt.PointingHandCursor)
        btn_lbl.clicked.connect(
            lambda _chk, p=fpath, pr=prof: self._on_edit_label(p, pr)
        )
        top.addWidget(btn_lbl)

        btn_full = QPushButton("Recalibrar todo")
        btn_full.setProperty("variant", "ghost")
        btn_full.setCursor(Qt.PointingHandCursor)
        btn_full.clicked.connect(
            lambda _chk, p=fpath, pr=prof: self._on_recal_full(p, pr)
        )
        top.addWidget(btn_full)

        btn_ren = QPushButton("Renombrar")
        btn_ren.setProperty("variant", "ghost")
        btn_ren.setCursor(Qt.PointingHandCursor)
        btn_ren.clicked.connect(
            lambda _chk, p=fpath, pr=prof: self._on_rename(p, pr)
        )
        top.addWidget(btn_ren)

        btn_del = QPushButton("Eliminar")
        btn_del.setProperty("variant", "danger")
        btn_del.setCursor(Qt.PointingHandCursor)
        btn_del.clicked.connect(
            lambda _chk, p=fpath, pr=prof: self._on_delete(p, pr)
        )
        top.addWidget(btn_del)
        v.addLayout(top)

        # Resumen compacto de etiquetas por botón (sin fechas R4.16)
        pairs: list[str] = []
        for btn in ctrl.buttons:
            entry = prof.buttons.get(btn.name)
            if isinstance(entry, dict) and entry.get("samples"):
                lbl = str(entry.get("label", "—")).strip() or "—"
                pairs.append(f"{btn.name}: {lbl}")
            else:
                pairs.append(f"{btn.name}: (pendiente)")
        lbl_map = QLabel(" · ".join(pairs))
        lbl_map.setWordWrap(True)
        lbl_map.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12.5px; border: none;")
        v.addWidget(lbl_map)

        # Fila rápida: Recalibrar 1 botón (.recal) — 1 botón por cada entrada lógica
        recal_row = QHBoxLayout()
        recal_row.setSpacing(7)
        lbl_r = QLabel("Recalibrar 1 botón")
        lbl_r.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 12px; font-weight: 600; border: none;")
        recal_row.addWidget(lbl_r)

        for btn in ctrl.buttons:
            rb = QPushButton(btn.name)
            rb.setEnabled(compat)
            rb.setCursor(Qt.PointingHandCursor)
            rb.setToolTip(f"Recalibrar únicamente «{btn.name}» (8 muestras × 2 s, R4.22)")
            rb.setStyleSheet(
                f"QPushButton {{ background-color: {COLORS['bg_elevated']}; "
                f"color: {COLORS['text_primary']}; border: 1px solid {COLORS['border']}; "
                "border-radius: 9px; padding: 6px 12px; font-size: 12.5px; font-weight: 600; } "
                f"QPushButton:hover {{ border-color: {COLORS['accent']}; color: {COLORS['accent']}; }}"
            )
            rb.clicked.connect(
                lambda _chk, p=fpath, pr=prof, bn=btn.name: self._on_recal_one(p, pr, bn)
            )
            recal_row.addWidget(rb)
        recal_row.addStretch()
        v.addLayout(recal_row)

        return card

    # ------------------------------------------------------------------
    # Acciones
    # ------------------------------------------------------------------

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
        box.setWindowTitle("Alcance de la modificación (R4.10, R4.11)")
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
                "Nombre para la configuración independiente (R4.10)",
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
            "Etiqueta recordatoria (B5.3, máx. 30 caracteres, sin símbolos):",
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
                f"{len(affected)} juego(s) quedarán sin configuración asignada (R4.13, R4.14):\n"
                f"{games_text}\n\nAl volver a iniciarlos, MOVA pedirá seleccionar o crear otra."
            )
        else:
            warn_body = f"¿Seguro que deseas eliminar la configuración «{prof.name}»?"
        reply = QMessageBox.warning(
            self,
            "Confirmar eliminación (R4.13)",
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
