"""Selector unificado de configuración al pulsar «Jugar» y cierre de sesión temporal (B6.2, B9.2, R5).

Reglas cubiertas:
- B6.2 / R4.7–R4.9 [C]: Selector unificado para Minijuegos y Consolas Retro con:
  1. «Configuración General» de la consola POR DEFECTO DE PRIMERA.
  2. Demás configuraciones guardadas de esa consola (con tooltip al pasar el cursor
     listando los juegos asignados a cada configuración).
  3. «+ Nueva configuración…»
  4. «⚡ Configuración temporal (solo esta partida)» en memoria.
  5. Checkbox «Jugar sin gestos (teclado)» (A15).
- B9.2 / R5.2–R5.5 [C]: Al terminar una partida jugada con configuración temporal,
  ofrece: guardar para este juego (nombre único), asociar a varios juegos seleccionados,
  reemplazar la «Configuración General» (con confirmación explícita y juegos afectados),
  o descartar (eliminándola de memoria).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from catalog.consolas import get_controller_profile
from recognition.library import ConfigurationLibrary
from recognition.storage import CalibrationProfile, calibration_exists


@dataclass(frozen=True)
class PlayConfigSelection:
    """Decisión elegida por el jugador en el selector unificado al pulsar «Jugar»."""

    action: Literal["existing", "new", "temporary", "no_gestures", "cancel"]
    config_path: Optional[Path] = None
    profile: Optional[CalibrationProfile] = None


class PlayConfigSelectorDialog(QDialog):
    """Selector unificado de configuración para cualquier juego (Minijuegos y Retro)."""

    def __init__(
        self,
        console_id: str,
        game_id: str,
        game_title: str,
        library: ConfigurationLibrary,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.console_id = console_id.strip().lower()
        self.game_id = game_id
        self.game_title = game_title
        self.library = library
        self.selection: PlayConfigSelection = PlayConfigSelection(action="cancel")

        try:
            ctrl = get_controller_profile(self.console_id)
            console_name = ctrl.display_name
        except KeyError:
            console_name = console_id

        self.setWindowTitle(f"Seleccionar configuración — {game_title}")
        self.setModal(True)
        self.setMinimumSize(520, 430)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        lbl_title = QLabel(f"Preparar partida: {game_title}")
        lbl_title.setProperty("role", "title")
        root.addWidget(lbl_title)

        lbl_sub = QLabel(
            f"Consola: {console_name}. Elige la configuración de gestos "
            "(pasa el cursor sobre cada configuración para ver sus juegos asignados):"
        )
        lbl_sub.setWordWrap(True)
        lbl_sub.setProperty("role", "subtitle")
        root.addWidget(lbl_sub)

        # Lista unificada: General de primera, luego guardadas, luego Nueva y Temporal
        self.list_configs = QListWidget()
        self.list_configs.setMinimumHeight(210)
        self.list_configs.itemDoubleClicked.connect(lambda _item: self._on_confirm())
        root.addWidget(self.list_configs, stretch=1)

        self._populate_items()

        # Checkbox real «Jugar sin gestos» (A15)
        self.chk_no_gestures = QCheckBox(
            "Jugar sin gestos (teclado directo, sin cámara ni prueba previa)"
        )
        self.chk_no_gestures.setStyleSheet(
            "QCheckBox { color: #eef0f5; font-weight: 600; padding: 4px 2px; }"
        )
        self.chk_no_gestures.toggled.connect(self._on_no_gestures_toggled)
        root.addWidget(self.chk_no_gestures)

        self.lbl_no_gestures_inline = QLabel(
            "Se iniciará sin reconocimiento de gestos (teclado estándar)."
        )
        self.lbl_no_gestures_inline.setStyleSheet(
            "background-color: rgba(48, 209, 88, 0.14); color: #30d158; border-radius: 10px; "
            "padding: 7px 12px; font-weight: 600; font-size: 12px;"
        )
        self.lbl_no_gestures_inline.hide()
        root.addWidget(self.lbl_no_gestures_inline)

        # Pie de botones
        footer = QHBoxLayout()
        footer.addStretch()

        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.clicked.connect(self.reject)
        footer.addWidget(self.btn_cancel)

        self.btn_confirm = QPushButton("Continuar a Prueba Previa →")
        self.btn_confirm.setProperty("variant", "primary")
        self.btn_confirm.setDefault(True)
        self.btn_confirm.clicked.connect(self._on_confirm)
        footer.addWidget(self.btn_confirm)
        root.addLayout(footer)

    def _populate_items(self) -> None:
        self.list_configs.clear()
        saved = self.library.list_console_configs(self.console_id)
        last_used = (self.library.get_last_config_for_game(self.console_id, self.game_id) or "").lower()

        # 1) Configuración General SIEMPRE de primera (por defecto), seguida de las demás guardadas
        for fpath, prof in saved:
            badges: list[str] = []
            if prof.is_general:
                badges.append("GENERAL · POR DEFECTO")
            if last_used and prof.name.strip().lower() == last_used:
                badges.append("★ Última usada")
            suffix = f"   [{' | '.join(badges)}]" if badges else ""
            item = QListWidgetItem(f"{prof.name}{suffix}")
            item.setData(Qt.UserRole, ("existing", fpath, prof))
            item.setToolTip(self.library.format_config_tooltip(self.console_id, prof))
            self.list_configs.addItem(item)

        # 2) Nueva configuración…
        item_new = QListWidgetItem("+ Nueva configuración…")
        item_new.setData(Qt.UserRole, ("new", None, None))
        item_new.setToolTip(
            "Calibra una nueva configuración guardada con nombre único para esta consola."
        )
        self.list_configs.addItem(item_new)

        # 3) Configuración temporal (en memoria, sin sobrescribir ni guardar automáticamente)
        item_temp = QListWidgetItem("⚡ Configuración temporal (solo esta partida, en memoria)")
        item_temp.setData(Qt.UserRole, ("temporary", None, None))
        item_temp.setToolTip(
            "Se calibra únicamente en memoria para esta sesión sin sobrescribir ninguna "
            "configuración existente. Al cerrar el juego podrás guardarla o descartarla (R5)."
        )
        self.list_configs.addItem(item_temp)

        # Seleccionar por defecto la fila 0 («Configuración General» siempre primero)
        if self.list_configs.count() > 0:
            self.list_configs.setCurrentRow(0)

    def _on_no_gestures_toggled(self, checked: bool) -> None:
        self.list_configs.setEnabled(not checked)
        self.lbl_no_gestures_inline.setVisible(checked)
        self.btn_confirm.setText(
            "Jugar con teclado (sin gestos)"
            if checked
            else "Continuar a Prueba Previa →"
        )

    def _on_confirm(self) -> None:
        if self.chk_no_gestures.isChecked():
            self.selection = PlayConfigSelection(action="no_gestures")
            self.accept()
            return

        item = self.list_configs.currentItem()
        if item is None:
            return
        action, fpath, prof = item.data(Qt.UserRole)
        self.selection = PlayConfigSelection(
            action=action, config_path=fpath, profile=prof
        )
        self.accept()


@dataclass(frozen=True)
class TemporaryPostDecision:
    """Decisión tomada al cerrar una partida jugada con configuración temporal (B9.2, R5.2)."""

    action: Literal["discard", "save_current", "save_multiple", "replace_general"]
    config_name: str = ""
    selected_games: tuple[tuple[str, str], ...] = ()  # ((game_id, game_title), ...)


class TemporaryConfigPostDialog(QDialog):
    """Diálogo post-partida para decidir el destino de una configuración temporal (B9.2, R5.2–R5.5)."""

    def __init__(
        self,
        console_id: str,
        current_game_id: str,
        current_game_title: str,
        available_games: Sequence[tuple[str, str]],
        library: ConfigurationLibrary,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.console_id = console_id.strip().lower()
        self.current_game_id = current_game_id
        self.current_game_title = current_game_title
        self.library = library
        self.decision: TemporaryPostDecision = TemporaryPostDecision(action="discard")

        self.setWindowTitle("Configuración temporal — Final de partida (B9.2)")
        self.setModal(True)
        self.setMinimumSize(500, 440)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        lbl_title = QLabel("¿Qué deseas hacer con la configuración temporal?")
        lbl_title.setProperty("role", "title")
        root.addWidget(lbl_title)

        lbl_sub = QLabel(
            f"Acabas de jugar «{current_game_title}» con una configuración temporal en memoria. "
            "Si eliges descartarla, se eliminará sin modificar ninguna configuración guardada (R5.3)."
        )
        lbl_sub.setWordWrap(True)
        lbl_sub.setProperty("role", "subtitle")
        root.addWidget(lbl_sub)

        # Opciones B9.2 / R5.2
        self.rb_save_current = QRadioButton(
            f"Guardarla para «{current_game_title}»"
        )
        self.rb_save_multi = QRadioButton(
            "Guardarla y asociarla a varios juegos seleccionados de esta consola"
        )
        self.rb_replace_general = QRadioButton(
            "Reemplazar la «Configuración General» de esta consola"
        )
        self.rb_discard = QRadioButton(
            "Descartarla (eliminar de memoria sin guardar)"
        )
        self.rb_discard.setChecked(True)

        for rb in (
            self.rb_save_current,
            self.rb_save_multi,
            self.rb_replace_general,
            self.rb_discard,
        ):
            rb.toggled.connect(self._update_form_state)
            root.addWidget(rb)

        # Campo nombre único (R5.5)
        name_box = QFrame(self)
        name_box.setProperty("panel", True)
        nb_l = QVBoxLayout(name_box)
        nb_l.setContentsMargins(10, 8, 10, 8)
        nb_l.addWidget(QLabel("Nombre único de la configuración (obligatorio al guardar, R5.5):"))
        self.input_name = QLineEdit()
        self.input_name.setPlaceholderText(f"Ej: {current_game_title[:18]}_custom")
        nb_l.addWidget(self.input_name)
        self.name_box = name_box
        root.addWidget(name_box)

        # Lista de juegos para asociación múltiple
        self.games_list = QListWidget()
        self.games_list.setMaximumHeight(130)
        for gid, gtitle in available_games:
            it = QListWidgetItem(gtitle)
            it.setData(Qt.UserRole, (gid, gtitle))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(
                Qt.Checked if gid == current_game_id else Qt.Unchecked
            )
            self.games_list.addItem(it)
        root.addWidget(self.games_list)

        self.lbl_error = QLabel("")
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setStyleSheet("color: #F87171; font-weight: 700;")
        root.addWidget(self.lbl_error)

        footer = QHBoxLayout()
        footer.addStretch()
        self.btn_apply = QPushButton("Confirmar")
        self.btn_apply.setProperty("variant", "primary")
        self.btn_apply.clicked.connect(self._on_apply)
        footer.addWidget(self.btn_apply)
        root.addLayout(footer)

        self._update_form_state()

    def _update_form_state(self) -> None:
        needs_name = self.rb_save_current.isChecked() or self.rb_save_multi.isChecked()
        self.name_box.setVisible(needs_name)
        self.games_list.setVisible(self.rb_save_multi.isChecked())
        self.lbl_error.setText("")

    def _on_apply(self) -> None:
        self.lbl_error.setText("")
        if self.rb_discard.isChecked():
            self.decision = TemporaryPostDecision(action="discard")
            self.accept()
            return

        if self.rb_replace_general.isChecked():
            gen = self.library.get_general_config(self.console_id)
            gen_name = gen[1].name if gen is not None else "Configuración General"
            affected = (
                self.library.get_games_for_config(self.console_id, gen_name)
                if gen is not None
                else []
            )
            games_note = (
                "Juegos vinculados actualmente a la Configuración General:\n• "
                + "\n• ".join(affected)
                if affected
                else "Esta consola usará la nueva configuración como base por defecto."
            )
            reply = QMessageBox.warning(
                self,
                "Confirmar reemplazo de Configuración General (B9.2)",
                f"¿Seguro que deseas reemplazar la «{gen_name}» de esta consola?\n\n{games_note}",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return
            self.decision = TemporaryPostDecision(
                action="replace_general",
                config_name=gen_name,
            )
            self.accept()
            return

        # Guardar con nombre obligatorio y único en la consola (R5.5, R4.4)
        name = self.input_name.text().strip()
        if not name:
            self.lbl_error.setText("El nombre es obligatorio para guardar la configuración (R5.5).")
            self.input_name.setFocus()
            return
        if calibration_exists(
            name, directory=self.library.calibrations_dir, console=self.console_id
        ):
            self.lbl_error.setText(
                f"Ya existe una configuración llamada «{name}» en esta consola. Elige otro nombre (R4.4)."
            )
            self.input_name.setFocus()
            return

        if self.rb_save_current.isChecked():
            self.decision = TemporaryPostDecision(
                action="save_current",
                config_name=name,
                selected_games=((self.current_game_id, self.current_game_title),),
            )
            self.accept()
            return

        selected: list[tuple[str, str]] = []
        for idx in range(self.games_list.count()):
            it = self.games_list.item(idx)
            if it.checkState() == Qt.Checked:
                selected.append(it.data(Qt.UserRole))
        if not selected:
            self.lbl_error.setText("Selecciona al menos un juego para asociar esta configuración.")
            return
        self.decision = TemporaryPostDecision(
            action="save_multiple",
            config_name=name,
            selected_games=tuple(selected),
        )
        self.accept()
