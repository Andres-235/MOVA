"""Vista de Calibración Guiada en PySide6 (B4, B5, R4.22, R5.1, R6.11, R7.1–R7.10).

Características implementadas:
- Validación automática de calidad de imagen (`recognition/quality.py`) con modo portátil
  (nitidez mín. 5.0 por defecto) para no bloquear webcams integradas de laptop (R6.11).
- Durante la captura, los fotogramas con baja iluminación o sobreexposición invalidan la
  muestra pidiéndola de nuevo SIN consumir los 4 rechazos (R6.11 + R7.6).
- 4 modos explícitos:
  1. Configuración General obligatoria de consola (B4.3, `is_general=True`).
  2. Calibración nueva o recalibración completa in-place (sin crear duplicados).
  3. Configuración temporal en memoria (R5.1, `is_temporary=True`, nunca toca disco).
  4. Recalibración individual de 1 botón (R4.22, actualiza solo esa clave en disco o en memoria).
- Protección de nombres de perfil por consola (R4.4, R5.4) y etiquetas B5.3 validadas en vivo.
"""

from __future__ import annotations

import time
from enum import Enum
from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from catalog.consolas import (
    CONSOLAS,
    CONTROL_PROTOTIPO,
    ControllerProfile,
    get_controller_profile,
    validate_gesture_label,
)
from recognition.interfaces import FaceObservation
from recognition.neutral import (
    NeutralCalibrator,
    NeutralCaptureConfig,
    NeutralCapturePhase,
    NeutralReference,
)
from recognition.quality import ImageQualityResult, make_quality_config
from recognition.sampling import (
    ButtonSampler,
    SampleEvent,
    SamplerPhase,
    SamplerStatus,
    SamplingConfig,
)
from recognition.storage import (
    DEFAULT_CALIBRATIONS_DIR,
    CalibrationProfile,
    align_raw_sample_to_base_neutral,
    build_button_entry,
    calibration_exists,
    next_version_name,
    save_calibration,
    save_single_button_as_new_version,
    update_single_button_in_file,
    update_single_button_in_memory,
)
from ui.theme.layout import bgr_frame_to_qpixmap
from ui.vision_service import VisionService

_DEFAULT_SUGGESTIONS: dict[str, str] = {
    "Arriba": "Subir cejas",
    "Abajo": "Bajar mirada",
    "Izquierda": "Girar cabeza izquierda",
    "Derecha": "Girar cabeza derecha",
    "A": "Abrir la boca",
    "B": "Fruncir cejas",
    "Y": "Guino ojo derecho",
    "C": "Guino ojo derecho",
    "Fuego": "Abrir la boca",
    "Start": "Sonreir amplio",
    "Select": "Guino ojo izquierdo",
    "Pausa/Select": "Sonreir amplio",
}


class _CalStage(str, Enum):
    SETUP = "setup"
    NEUTRAL = "neutral"
    BUTTONS = "buttons"
    DONE = "done"


def confirm_overwrite_if_exists(
    name: str,
    directory: Path = DEFAULT_CALIBRATIONS_DIR,
    parent: Optional[QWidget] = None,
    console: Optional[str] = None,
) -> tuple[bool, bool]:
    """Comprueba si `name` ya existe (en la consola) y pregunta «Sobrescribir» vs. «Cambiar nombre»."""
    if not calibration_exists(name, directory=directory, console=console):
        return True, False

    box = QMessageBox(parent)
    box.setWindowTitle("Configuración existente")
    box.setIcon(QMessageBox.Warning)
    box.setText(f"Ya existe una configuración guardada llamada «{name}» en esta consola.")
    box.setInformativeText(
        "¿Deseas sobrescribir la configuración existente o cambiar el nombre?"
    )
    btn_overwrite = box.addButton("Sobrescribir", QMessageBox.DestructiveRole)
    btn_rename = box.addButton("Cambiar nombre", QMessageBox.RejectRole)
    box.setDefaultButton(btn_rename)
    box.exec()

    if box.clickedButton() is btn_overwrite:
        return True, True
    return False, False


class CalibrationView(QWidget):
    """Asistente completo de calibración guiada, general, temporal y de 1 botón."""

    calibration_completed = Signal(object, object)                      # (CalibrationProfile, Path)
    temporary_calibration_completed = Signal(object)                    # CalibrationProfile (en memoria)
    single_button_recalibrated = Signal(object, object, str, float)     # (profile, path_or_none, btn, reload_ms)
    single_button_new_version_created = Signal(object, object, str, float)  # (new_profile, new_path, btn, reload_ms)
    laptop_mode_toggled = Signal(bool)
    cancelled = Signal()

    def __init__(
        self,
        vision: VisionService,
        calibrations_dir: Path = DEFAULT_CALIBRATIONS_DIR,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.vision = vision
        self.calibrations_dir = calibrations_dir
        self.setFocusPolicy(Qt.StrongFocus)

        self._stage: _CalStage = _CalStage.SETUP
        self._single_mode: bool = False
        self._single_save_as_new_version: bool = False
        self._single_new_version_name: Optional[str] = None
        self._is_general_mode: bool = False
        self._is_temporary_mode: bool = False
        self._existing_target_path: Optional[Path] = None

        self._single_profile: Optional[CalibrationProfile] = None
        self._single_path: Optional[Path] = None
        self._single_button: Optional[str] = None
        self._overwrite_approved: bool = False

        self._config_name: str = ""
        self._active_console: ControllerProfile = CONTROL_PROTOTIPO
        self._labels: dict[str, str] = {}
        self._button_queue: list[str] = []
        self._button_idx: int = 0
        self._neutral_ref: Optional[NeutralReference] = None
        self._session_neutral_ref: Optional[NeutralReference] = None
        self._profile_in_progress: Optional[CalibrationProfile] = None
        self._saved_path: Optional[Path] = None

        self._neutral_cal: Optional[NeutralCalibrator] = None
        self._sampler: Optional[ButtonSampler] = None
        self._last_quality: Optional[ImageQualityResult] = None
        self._vision_connected: bool = False
        self._laptop_mode: bool = vision.laptop_camera_mode

        self._build_ui()

    def set_calibrations_dir(self, directory: Path) -> None:
        """Actualiza el directorio aislado al cambiar de cuenta/perfil local (R4.21)."""
        self.calibrations_dir = Path(directory)

    def set_laptop_mode(self, enabled: bool, emit_signal: bool = False) -> None:
        self._laptop_mode = bool(enabled)
        if not emit_signal:
            self.chk_laptop_mode.blockSignals(True)
        self.chk_laptop_mode.setChecked(self._laptop_mode)
        if not emit_signal:
            self.chk_laptop_mode.blockSignals(False)
        self._update_quality_threshold_labels()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        # Cabecera
        hdr = QHBoxLayout()
        self.lbl_title = QLabel("Calibración Guiada — Control Prototipo (6 entradas)")
        self.lbl_title.setProperty("role", "title")
        hdr.addWidget(self.lbl_title)
        hdr.addStretch()

        self.chk_laptop_mode = QCheckBox("Modo portátil (nitidez mín. 5.0)")
        self.chk_laptop_mode.setChecked(self._laptop_mode)
        self.chk_laptop_mode.setCursor(Qt.PointingHandCursor)
        self.chk_laptop_mode.setToolTip(
            "Desbloquea webcams integradas de laptop con umbral de nitidez 5.0 (R6.11)."
        )
        self.chk_laptop_mode.toggled.connect(self._on_laptop_mode_toggled)
        hdr.addWidget(self.chk_laptop_mode)

        self.btn_cancel_flow = QPushButton("Cancelar / Volver")
        self.btn_cancel_flow.clicked.connect(self._on_cancel_clicked)
        hdr.addWidget(self.btn_cancel_flow)
        root.addLayout(hdr)

        # Aviso de modo (General / Temporal / Recalibración 1 botón)
        self.mode_banner = QLabel("")
        self.mode_banner.setWordWrap(True)
        self.mode_banner.setStyleSheet(
            "background-color: rgba(10, 132, 255, 0.14); color: #eef0f5; border: 1px solid #0a84ff; "
            "border-radius: 12px; padding: 10px 14px; font-weight: 600; font-size: 12.5px;"
        )
        self.mode_banner.hide()
        root.addWidget(self.mode_banner)

        # Cuerpo en 2 columnas: izquierda (cámara + calidad + progreso), derecha (formulario / captura)
        body = QHBoxLayout()
        body.setSpacing(16)

        # --- Columna Izquierda: Cámara + Calidad de Imagen ---
        left_card = QFrame(self)
        left_card.setProperty("card", True)
        left_v = QVBoxLayout(left_card)
        left_v.setContentsMargins(16, 16, 16, 16)
        left_v.setSpacing(10)

        self.lbl_camera = QLabel("Vista previa de cámara", left_card)
        self.lbl_camera.setAlignment(Qt.AlignCenter)
        self.lbl_camera.setFixedSize(480, 360)
        self.lbl_camera.setStyleSheet(
            "background-color: #0d0f14; border: 1px solid #262c39; border-radius: 14px; color: #8b93a4;"
        )
        left_v.addWidget(self.lbl_camera, alignment=Qt.AlignCenter)

        # Panel de validación automática de calidad de imagen (R6.11)
        self.quality_box = QFrame(left_card)
        self.quality_box.setProperty("panel", True)
        qv = QVBoxLayout(self.quality_box)
        qv.setContentsMargins(12, 8, 12, 8)
        qv.setSpacing(4)

        q_row = QHBoxLayout()
        self.lbl_brightness = QLabel("Iluminación: -- / 255")
        self.lbl_brightness.setStyleSheet("font-size: 12px; font-weight: 600; color: #eef0f5;")
        q_row.addWidget(self.lbl_brightness)
        q_row.addStretch()
        self.lbl_sharpness = QLabel("Nitidez: -- (mín. 5.0)")
        self.lbl_sharpness.setStyleSheet("font-size: 12px; font-weight: 600; color: #eef0f5;")
        q_row.addWidget(self.lbl_sharpness)
        qv.addLayout(q_row)

        self.lbl_quality_alert = QLabel("Esperando señal de cámara...")
        self.lbl_quality_alert.setWordWrap(True)
        self.lbl_quality_alert.setStyleSheet("font-size: 12px; color: #8b93a4;")
        qv.addWidget(self.lbl_quality_alert)
        left_v.addWidget(self.quality_box)

        # Barra de progreso + 8 círculos de muestras
        self.progress_capture = QProgressBar()
        self.progress_capture.setRange(0, 100)
        self.progress_capture.setValue(0)
        self.progress_capture.setFormat("En espera")
        left_v.addWidget(self.progress_capture)

        circles_row = QHBoxLayout()
        circles_row.setSpacing(8)
        circles_row.addStretch()
        self._sample_circles: list[QLabel] = []
        for idx in range(8):
            c = QLabel(str(idx + 1))
            c.setFixedSize(34, 34)
            c.setAlignment(Qt.AlignCenter)
            self._sample_circles.append(c)
            circles_row.addWidget(c)
        circles_row.addStretch()
        left_v.addLayout(circles_row)
        self._update_sample_circles(0, recording=False)

        # Contadores de rechazos 0/4 e invalidaciones rostro/luz (R6.11, R7.6, R7.9)
        counters_row = QHBoxLayout()
        self.lbl_rejections = QLabel("Rechazos: 0 / 4")
        self.lbl_rejections.setStyleSheet("color: #ff9f0a; font-weight: 700; font-size: 12px;")
        counters_row.addWidget(self.lbl_rejections)
        counters_row.addStretch()
        self.lbl_invalidations = QLabel("Invalidaciones rostro/luz (no rechazan): 0")
        self.lbl_invalidations.setStyleSheet("color: #8b93a4; font-size: 12px;")
        counters_row.addWidget(self.lbl_invalidations)
        left_v.addLayout(counters_row)

        body.addWidget(left_card, stretch=0)

        # --- Columna Derecha: Configuración de Perfil y Etiquetas / Panel «Listo para empezar» ---
        right_card = QFrame(self)
        right_card.setProperty("card", True)
        right_v = QVBoxLayout(right_card)
        right_v.setContentsMargins(16, 16, 16, 16)
        right_v.setSpacing(10)

        # Subpanel A: Setup de nombre y etiquetas B5.3
        self.setup_panel = QWidget(right_card)
        setup_v = QVBoxLayout(self.setup_panel)
        setup_v.setContentsMargins(0, 0, 0, 0)
        setup_v.setSpacing(10)

        setup_v.addWidget(QLabel("1. Consola / tipo de control (6 u 8 entradas, A3.1):"))
        self.combo_console = QComboBox()
        for cid in ("prototipo", "atari2600", "nes", "snes", "genesis"):
            cprof = CONSOLAS[cid]
            self.combo_console.addItem(
                f"{cprof.display_name} ({len(cprof.buttons)} entradas)", cid
            )
        self.combo_console.currentIndexChanged.connect(self._on_console_changed)
        setup_v.addWidget(self.combo_console)

        self.lbl_name_prompt = QLabel("2. Nombre de la configuración (obligatorio, único por consola):")
        setup_v.addWidget(self.lbl_name_prompt)
        self.input_name = QLineEdit()
        self.input_name.setPlaceholderText("Ej: Configuración General o mi_perfil_nes")
        setup_v.addWidget(self.input_name)

        setup_v.addWidget(
            QLabel("3. Etiquetas recordatorias por botón (B5.3: máx. 30 caracteres, sin símbolos):")
        )
        scroll = QScrollArea(self.setup_panel)
        scroll.setWidgetResizable(True)
        self._labels_host = QWidget(scroll)
        self._labels_grid = QGridLayout(self._labels_host)
        self._labels_grid.setSpacing(8)
        self._label_inputs: dict[str, QLineEdit] = {}
        self._label_rows: dict[str, tuple[QLabel, QLineEdit]] = {}
        self._rebuild_label_rows(CONTROL_PROTOTIPO)
        scroll.setWidget(self._labels_host)
        setup_v.addWidget(scroll, stretch=1)

        # Nota offline de guías visuales (B4.2)
        lbl_guide = QLabel(
            "Guías visuales (B4.2): opcionales con Internet; la calibración local siempre "
            "captura las 8 muestras × 2 s por botón sin requerir conexión."
        )
        lbl_guide.setWordWrap(True)
        lbl_guide.setStyleSheet("color: #94A3B8; font-size: 11px;")
        setup_v.addWidget(lbl_guide)

        self.lbl_setup_error = QLabel("")
        self.lbl_setup_error.setWordWrap(True)
        self.lbl_setup_error.setStyleSheet("color: #F87171; font-weight: 600;")
        setup_v.addWidget(self.lbl_setup_error)

        self.btn_begin_wizard = QPushButton("Continuar a calibración de cámara")
        self.btn_begin_wizard.setProperty("variant", "primary")
        self.btn_begin_wizard.clicked.connect(self._on_begin_wizard)
        setup_v.addWidget(self.btn_begin_wizard)
        right_v.addWidget(self.setup_panel, stretch=1)

        # Subpanel B: Estado «Listo para empezar» y progreso guiado
        self.capture_panel = QWidget(right_card)
        cap_v = QVBoxLayout(self.capture_panel)
        cap_v.setContentsMargins(0, 0, 0, 0)
        cap_v.setSpacing(12)

        self.lbl_stage_badge = QLabel("PASO 1: POSE NEUTRAL")
        self.lbl_stage_badge.setStyleSheet(
            "background-color: #0a84ff; color: #ffffff; padding: 6px 12px; "
            "border-radius: 10px; font-weight: 800; font-size: 13px;"
        )
        cap_v.addWidget(self.lbl_stage_badge)

        self.lbl_stage_heading = QLabel("Listo para empezar")
        self.lbl_stage_heading.setStyleSheet("font-size: 22px; font-weight: 700; color: #eef0f5;")
        self.lbl_stage_heading.setWordWrap(True)
        cap_v.addWidget(self.lbl_stage_heading)

        self.lbl_stage_instruction = QLabel(
            "Acomódate frente a la cámara. Cuando estés listo, haz clic en EMPEZAR o pulsa [ESPACIO]."
        )
        self.lbl_stage_instruction.setWordWrap(True)
        self.lbl_stage_instruction.setStyleSheet("font-size: 14px; color: #8b93a4;")
        cap_v.addWidget(self.lbl_stage_instruction)

        self.lbl_event_feedback = QLabel("")
        self.lbl_event_feedback.setWordWrap(True)
        self.lbl_event_feedback.setStyleSheet(
            "background-color: #0d0f14; border: 1px solid #262c39; border-radius: 10px; "
            "padding: 12px; color: #eef0f5; font-size: 13px;"
        )
        cap_v.addWidget(self.lbl_event_feedback)

        cap_v.addStretch()

        self.btn_start_ready = QPushButton("EMPEZAR  [ESPACIO]")
        self.btn_start_ready.setProperty("variant", "success")
        self.btn_start_ready.setMinimumHeight(48)
        self.btn_start_ready.setStyleSheet("font-size: 16px; font-weight: 800;")
        self.btn_start_ready.clicked.connect(self.trigger_ready_start)
        cap_v.addWidget(self.btn_start_ready)

        self.capture_panel.hide()
        right_v.addWidget(self.capture_panel, stretch=1)

        body.addWidget(right_card, stretch=1)
        root.addLayout(body, stretch=1)
        self._update_quality_threshold_labels()

    # ------------------------------------------------------------------
    # API pública para iniciar los 4 modos de calibración
    # ------------------------------------------------------------------

    @property
    def is_general_mode(self) -> bool:
        return self._is_general_mode

    @property
    def is_temporary_mode(self) -> bool:
        return self._is_temporary_mode

    def _rebuild_label_rows(self, ctrl: ControllerProfile) -> None:
        while self._labels_grid.count():
            item = self._labels_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._label_inputs.clear()
        self._label_rows.clear()
        for r, btn in enumerate(ctrl.buttons):
            lbl = QLabel(f"{btn.name} ({btn.symbol}):")
            lbl.setStyleSheet("font-weight: 700; color: #0a84ff;")
            edit = QLineEdit(_DEFAULT_SUGGESTIONS.get(btn.name, f"Gesto {btn.name}"))
            edit.setMaxLength(30)
            self._labels_grid.addWidget(lbl, r, 0)
            self._labels_grid.addWidget(edit, r, 1)
            self._label_inputs[btn.name] = edit
            self._label_rows[btn.name] = (lbl, edit)

    def _on_console_changed(self, _index: int) -> None:
        if self._single_mode or self._is_general_mode or self._is_temporary_mode:
            return
        cid = str(self.combo_console.currentData() or CONTROL_PROTOTIPO.id)
        try:
            ctrl = get_controller_profile(cid)
        except KeyError:
            ctrl = CONTROL_PROTOTIPO
        self._active_console = ctrl
        self.lbl_title.setText(
            f"Calibración Guiada — {ctrl.display_name} ({len(ctrl.buttons)} entradas)"
        )
        self._rebuild_label_rows(ctrl)

    def _on_laptop_mode_toggled(self, checked: bool) -> None:
        self._laptop_mode = bool(checked)
        self._update_quality_threshold_labels()
        self.laptop_mode_toggled.emit(self._laptop_mode)

    def _update_quality_threshold_labels(self) -> None:
        cfg = make_quality_config(laptop_mode=self._laptop_mode)
        if self._last_quality is None:
            self.lbl_brightness.setText(
                f"Iluminación: -- / 255 (óptimo {cfg.min_brightness:.0f}–{cfg.max_brightness:.0f})"
            )
            self.lbl_sharpness.setText(f"Nitidez: -- (mín. {cfg.min_sharpness:.1f})")

    def start_general_mode(self, console_id: str) -> None:
        """Primera configuración obligatoria: «Configuración general de la consola [nombre]» (B4.3)."""
        self.start_full_mode(
            preset_name="Configuración General",
            console_id=console_id,
            existing_path=None,
            is_general=True,
        )

    def start_temporary_mode(self, console_id: str = "prototipo") -> None:
        """Calibración temporal en memoria para una única partida (R5.1 — nunca guarda en disco)."""
        self._reset_internal_state()
        self._single_mode = False
        self._is_general_mode = False
        self._is_temporary_mode = True
        self._existing_target_path = None
        try:
            ctrl = get_controller_profile(console_id)
        except KeyError:
            ctrl = CONTROL_PROTOTIPO
        self._active_console = ctrl

        idx = self.combo_console.findData(ctrl.id)
        self.combo_console.blockSignals(True)
        if idx >= 0:
            self.combo_console.setCurrentIndex(idx)
        self.combo_console.setEnabled(False)
        self.combo_console.blockSignals(False)

        self.lbl_title.setText(
            f"Configuración temporal (en memoria) — {ctrl.display_name}"
        )
        self.mode_banner.setText(
            "MODO TEMPORAL (R5.1): Esta configuración se almacena solo en memoria para esta partida "
            "sin sobrescribir ninguna configuración guardada. Al cerrar el juego podrás guardarla o descartarla."
        )
        self.mode_banner.setStyleSheet(
            "background-color: #78350F; color: #FEF3C7; border: 1px solid #F59E0B; "
            "border-radius: 8px; padding: 8px 12px; font-weight: 700; font-size: 12px;"
        )
        self.mode_banner.show()

        self.input_name.setText("Configuración temporal")
        self.input_name.setEnabled(False)
        self._rebuild_label_rows(ctrl)
        self.setup_panel.show()
        self.capture_panel.hide()
        self._ensure_camera_preview()

    def start_full_mode(
        self,
        preset_name: str = "",
        console_id: str = "prototipo",
        existing_path: Optional[Path] = None,
        is_general: bool = False,
    ) -> None:
        """Prepara el formulario para calibrar pose neutral + todos los botones de la consola."""
        self._reset_internal_state()
        self._single_mode = False
        self._is_general_mode = bool(is_general)
        self._is_temporary_mode = False
        self._existing_target_path = Path(existing_path) if existing_path is not None else None
        try:
            ctrl = get_controller_profile(console_id)
        except KeyError:
            ctrl = CONTROL_PROTOTIPO
        self._active_console = ctrl

        idx = self.combo_console.findData(ctrl.id)
        self.combo_console.blockSignals(True)
        if idx >= 0:
            self.combo_console.setCurrentIndex(idx)
        self.combo_console.setEnabled(not is_general and existing_path is None)
        self.combo_console.blockSignals(False)

        if is_general:
            self.lbl_title.setText(
                f"Configuración general de la consola {ctrl.display_name} ({len(ctrl.buttons)} entradas)"
            )
            self.mode_banner.setText(
                f"PRIMERA CONFIGURACIÓN OBLIGATORIA (B4.3): Crea la «Configuración General» de "
                f"{ctrl.display_name} antes de habilitar partidas con gestos. Servirá como base por defecto."
            )
            self.mode_banner.setStyleSheet(
                "background-color: #0C4A6E; color: #E0F2FE; border: 1px solid #38BDF8; "
                "border-radius: 8px; padding: 8px 12px; font-weight: 700; font-size: 12px;"
            )
            self.mode_banner.show()
        elif existing_path is not None:
            self.lbl_title.setText(
                f"Recalibrar configuración — «{preset_name}» ({ctrl.display_name})"
            )
            self.mode_banner.setText(
                f"RECALIBRACIÓN IN-PLACE (R4.22): Se actualizará el archivo existente «{existing_path.name}» "
                "sin crear duplicados."
            )
            self.mode_banner.setStyleSheet(
                "background-color: #1E293B; color: #CBD5E1; border: 1px solid #38BDF8; "
                "border-radius: 8px; padding: 8px 12px; font-weight: 700; font-size: 12px;"
            )
            self.mode_banner.show()
        else:
            self.lbl_title.setText(
                f"Calibración Guiada — {ctrl.display_name} ({len(ctrl.buttons)} entradas)"
            )
            self.mode_banner.hide()

        self.input_name.setEnabled(existing_path is None)
        self.input_name.setText(preset_name)
        self._rebuild_label_rows(ctrl)
        self.setup_panel.show()
        self.capture_panel.hide()
        self._ensure_camera_preview()

    def start_single_button_mode(
        self,
        profile: CalibrationProfile,
        path: Optional[Path],
        button_name: str,
        save_as_new_version: bool = False,
        new_version_name: Optional[str] = None,
    ) -> None:
        """Recalibra UN SOLO BOTÓN (R4.22) con etiqueta editable y pose neutral de sesión (2 s).

        - Desbloquea explícitamente el campo de etiqueta recordatoria del botón (validada B5.3).
        - Captura una pose neutral rápida de 2 s de la sesión actual para normalizar el delta
          de las 8 muestras nuevas sin alterar `profile.neutral` ni romper los demás botones.
        - Si `save_as_new_version=True`, guarda el cambio en una nueva versión aparte
          (ej. `[Nombre] (v2)`) sin alterar la configuración original.
        """
        self._reset_internal_state()
        self._single_mode = True
        self._single_save_as_new_version = bool(save_as_new_version)
        self._is_general_mode = profile.is_general and not save_as_new_version
        self._is_temporary_mode = (profile.is_temporary or (path is None)) and not save_as_new_version
        self._existing_target_path = Path(path) if path is not None else None
        self._single_profile = profile
        self._single_path = Path(path) if path is not None else None
        self._single_button = button_name
        self._neutral_ref = profile.neutral
        self._session_neutral_ref = None

        if self._single_save_as_new_version:
            self._single_new_version_name = (
                new_version_name.strip()
                if new_version_name and new_version_name.strip()
                else next_version_name(
                    profile.name, directory=self.calibrations_dir, console=profile.console
                )
            )
        else:
            self._single_new_version_name = None

        try:
            ctrl = get_controller_profile(profile.console)
        except KeyError:
            ctrl = CONTROL_PROTOTIPO
        self._active_console = ctrl

        idx = self.combo_console.findData(ctrl.id)
        self.combo_console.blockSignals(True)
        if idx >= 0:
            self.combo_console.setCurrentIndex(idx)
        self.combo_console.setEnabled(False)
        self.combo_console.blockSignals(False)

        self._rebuild_label_rows(ctrl)

        if self._single_save_as_new_version:
            self.lbl_title.setText(
                f"Guardar nueva versión «{self._single_new_version_name}» — Botón {button_name}"
            )
            self.mode_banner.setText(
                f"NUEVA VERSIÓN (R4.10, R4.22): Se creará «{self._single_new_version_name}» "
                f"recalibrando solo «{button_name}» (con pose neutral de sesión de 2 s). "
                "La configuración original y los demás juegos quedarán intactos."
            )
            self.mode_banner.setStyleSheet(
                "background-color: #0C4A6E; color: #E0F2FE; border: 1px solid #38BDF8; "
                "border-radius: 8px; padding: 8px 12px; font-weight: 700; font-size: 12px;"
            )
            self.input_name.setText(self._single_new_version_name or "")
            self.input_name.setEnabled(True)
        else:
            self.lbl_title.setText(
                f"Recalibrar 1 botón — «{profile.name}» → {button_name} (R4.22)"
            )
            self.mode_banner.setText(
                f"RECALIBRACIÓN INDIVIDUAL (R4.22): Puedes editar la etiqueta de «{button_name}». "
                "Capturaremos una pose neutral rápida de sesión (2 s) para normalizar las 8 nuevas muestras "
                "sin alterar los demás botones ni crear duplicados."
            )
            self.mode_banner.setStyleSheet(
                "background-color: #14532D; color: #DCFCE7; border: 1px solid #22C55E; "
                "border-radius: 8px; padding: 8px 12px; font-weight: 700; font-size: 12px;"
            )
            self.input_name.setText(profile.name)
            self.input_name.setEnabled(False)
        self.mode_banner.show()

        cur_label = profile.buttons.get(button_name, {}).get(
            "label", _DEFAULT_SUGGESTIONS.get(button_name, f"Gesto {button_name}")
        )
        if button_name not in self._label_rows:
            lbl = QLabel(f"{button_name}:")
            lbl.setStyleSheet("font-weight: 700; color: #38BDF8;")
            edit = QLineEdit(str(cur_label))
            edit.setMaxLength(30)
            row = len(self._label_rows)
            self._labels_grid.addWidget(lbl, row, 0)
            self._labels_grid.addWidget(edit, row, 1)
            self._label_inputs[button_name] = edit
            self._label_rows[button_name] = (lbl, edit)

        for bname, (lbl, edit) in self._label_rows.items():
            visible = bname == button_name
            lbl.setVisible(visible)
            edit.setVisible(visible)
            if visible:
                # Desbloquear explícitamente el campo de etiqueta recordatoria para su edición (B5.3)
                edit.setEnabled(True)
                edit.setReadOnly(False)
                edit.setText(str(cur_label))
                edit.textChanged.connect(self._on_single_label_live_validate)
                edit.setFocus()
                edit.selectAll()

        self.setup_panel.show()
        self.capture_panel.hide()
        self._ensure_camera_preview()

    def _on_single_label_live_validate(self, text: str) -> None:
        ok, msg = validate_gesture_label(text)
        if not ok:
            self.lbl_setup_error.setText(f"Etiqueta inválida (B5.3): {msg}")
        else:
            self.lbl_setup_error.setText("")

    def deactivate(self) -> None:
        """Desconecta señales de cámara al salir de esta pestaña."""
        if self._vision_connected:
            try:
                self.vision.raw_features_ready.disconnect(self._on_raw_features)
            except Exception:
                pass
            try:
                self.vision.quality_updated.disconnect(self._on_quality_updated)
            except Exception:
                pass
            self._vision_connected = False

    # ------------------------------------------------------------------
    # Flujo interno
    # ------------------------------------------------------------------

    def _reset_internal_state(self) -> None:
        self._stage = _CalStage.SETUP
        self._overwrite_approved = False
        self._neutral_cal = None
        self._sampler = None
        self._button_queue = []
        self._button_idx = 0
        self._profile_in_progress = None
        self._saved_path = None
        self.lbl_setup_error.setText("")
        self.progress_capture.setValue(0)
        self.progress_capture.setFormat("En espera")
        self.lbl_rejections.setText("Rechazos: 0 / 4")
        self.lbl_invalidations.setText("Invalidaciones rostro/luz (no rechazan): 0")
        self._update_sample_circles(0, recording=False)

    def _ensure_camera_preview(self) -> None:
        if not self._vision_connected:
            self.vision.raw_features_ready.connect(self._on_raw_features)
            self.vision.quality_updated.connect(self._on_quality_updated)
            self._vision_connected = True
        ok = self.vision.start(sendinput_enabled=False, recognition_enabled=False)
        if not ok:
            self.lbl_quality_alert.setText(
                "No se pudo iniciar la cámara. Verifica permisos o activa «Jugar sin gestos»."
            )
            self.lbl_quality_alert.setStyleSheet("color: #F87171; font-weight: 700;")

    def _on_begin_wizard(self) -> None:
        self.lbl_setup_error.setText("")
        name = self.input_name.text().strip()
        if not self._is_temporary_mode and not name:
            self.lbl_setup_error.setText("El nombre de la configuración es obligatorio (R4.3).")
            self.input_name.setFocus()
            return

        # Validar etiquetas B5.3
        target_buttons = (
            [self._single_button]
            if self._single_mode and self._single_button
            else list(self._active_console.button_names)
        )
        labels: dict[str, str] = {}
        for btn in target_buttons:
            raw_lbl = self._label_inputs[btn].text()
            ok, res = validate_gesture_label(raw_lbl)
            if not ok:
                self.lbl_setup_error.setText(f"Etiqueta inválida para «{btn}»: {res}")
                self._label_inputs[btn].setFocus()
                return
            labels[btn] = res

        # Validar unicidad del nombre si se guarda como nueva versión
        if self._single_mode and self._single_save_as_new_version:
            if calibration_exists(
                name, directory=self.calibrations_dir, console=self._active_console.id
            ):
                self.lbl_setup_error.setText(
                    f"Ya existe una configuración llamada «{name}» en esta consola (R4.4)."
                )
                self.input_name.setFocus()
                return
            self._single_new_version_name = name

        # Protección contra sobrescritura silenciosa por consola (R4.4, R5.4)
        if not self._single_mode and not self._is_temporary_mode:
            if self._existing_target_path is not None:
                self._overwrite_approved = True
                self._saved_path = self._existing_target_path
            else:
                can_go, overwrite = confirm_overwrite_if_exists(
                    name,
                    directory=self.calibrations_dir,
                    parent=self,
                    console=self._active_console.id,
                )
                if not can_go:
                    self.lbl_setup_error.setText(
                        "Elige un nombre distinto para no sobrescribir la configuración existente."
                    )
                    self.input_name.setFocus()
                    self.input_name.selectAll()
                    return
                self._overwrite_approved = overwrite

        # Validar calidad de imagen ANTES de entrar a Pose Neutral / calibración
        if self._last_quality is not None and not self._last_quality.ok:
            self.lbl_setup_error.setText(
                f"Calidad de imagen insuficiente: {self._last_quality.summary}"
            )
            return

        self._config_name = "Configuración temporal" if self._is_temporary_mode else name
        self._labels = labels
        self._button_queue = target_buttons
        self._button_idx = 0

        self.setup_panel.hide()
        self.capture_panel.show()
        self.setFocus()

        # Siempre capturamos pose neutral de sesión (2 s), incluso al recalibrar 1 botón,
        # para normalizar las nuevas muestras contra la distancia/ángulo actuales sin afectar
        # los demás botones ya guardados en el archivo.
        self._enter_neutral_ready()

    def _enter_neutral_ready(self) -> None:
        self._stage = _CalStage.NEUTRAL
        self._neutral_cal = NeutralCalibrator(NeutralCaptureConfig(duration_s=2.0))
        st = self._neutral_cal.prepare()
        if self._single_mode:
            self.lbl_stage_badge.setText("PASO 1 DE 2 — POSE NEUTRAL DE SESIÓN (2 s)")
            self.lbl_stage_heading.setText("Pose neutral rápida de sesión")
            self.lbl_stage_instruction.setText(
                "Mira al frente en reposo durante 2 s para calibrar tu postura actual "
                "sin alterar la referencia ni los otros botones guardados. "
                "Pulsa [ESPACIO] o haz clic en EMPEZAR."
            )
        else:
            self.lbl_stage_badge.setText("PASO 1 DE 2 — POSE NEUTRAL (2 s)")
            self.lbl_stage_heading.setText("Listo para empezar — Pose neutral")
            self.lbl_stage_instruction.setText(
                "Mira al frente en reposo sin hacer gestos. "
                "Cuando estés cómodo, pulsa [ESPACIO] o haz clic en EMPEZAR."
            )
        self.lbl_event_feedback.setText(st.message)
        self.progress_capture.setValue(0)
        self.progress_capture.setFormat("Esperando confirmación...")
        self._update_sample_circles(0, recording=False)
        self._refresh_ready_button_enabled()

    def _enter_current_button_ready(self) -> None:
        self._stage = _CalStage.BUTTONS
        btn = self._button_queue[self._button_idx]
        lbl = self._labels[btn]
        self._sampler = ButtonSampler(btn, config=SamplingConfig())
        st = self._sampler.prepare(label=lbl)

        self.lbl_stage_badge.setText(
            f"BOTÓN {self._button_idx + 1} DE {len(self._button_queue)} — {btn.upper()}"
        )
        self.lbl_stage_heading.setText(f"Listo para empezar — {btn} ({lbl})")
        self.lbl_stage_instruction.setText(
            f"Se tomarán 8 muestras de 2 segundos (pausa rápida de {self._sampler.config.countdown_s:.1f} s) "
            f"para «{btn} ({lbl})». Cuando estés listo, pulsa [ESPACIO] o haz clic en EMPEZAR."
        )
        self.lbl_event_feedback.setText(st.message)
        self.lbl_rejections.setText("Rechazos: 0 / 4")
        self.lbl_invalidations.setText("Invalidaciones rostro/luz (no rechazan): 0")
        self.progress_capture.setValue(0)
        self.progress_capture.setFormat("Esperando confirmación...")
        self._update_sample_circles(0, recording=False)
        self._refresh_ready_button_enabled()

    def _refresh_ready_button_enabled(self) -> None:
        waiting = (
            (self._stage == _CalStage.NEUTRAL
             and self._neutral_cal is not None
             and self._neutral_cal.phase == NeutralCapturePhase.WAITING_READY)
            or (self._stage == _CalStage.BUTTONS
                and self._sampler is not None
                and self._sampler.phase == SamplerPhase.WAITING_READY)
        )
        quality_ok = self._last_quality is None or self._last_quality.ok
        self.btn_start_ready.setVisible(waiting)
        self.btn_start_ready.setEnabled(waiting and quality_ok)
        if waiting and not quality_ok:
            self.btn_start_ready.setText("AJUSTA LUZ / NITIDEZ PARA EMPEZAR")
        else:
            self.btn_start_ready.setText("EMPEZAR  [ESPACIO]")

    def trigger_ready_start(self) -> None:
        """Confirma el inicio desde `WAITING_READY` (botón en pantalla o tecla ESPACIO)."""
        if self._last_quality is not None and not self._last_quality.ok:
            self.lbl_event_feedback.setText(
                f"Captura detenida por calidad de imagen: {self._last_quality.summary}"
            )
            return

        if (
            self._stage == _CalStage.NEUTRAL
            and self._neutral_cal is not None
            and self._neutral_cal.phase == NeutralCapturePhase.WAITING_READY
        ):
            self._neutral_cal.start()
            self.lbl_stage_heading.setText("Capturando pose neutral (2.0 s)...")
            self.btn_start_ready.hide()
        elif (
            self._stage == _CalStage.BUTTONS
            and self._sampler is not None
            and self._sampler.phase == SamplerPhase.WAITING_READY
        ):
            btn = self._button_queue[self._button_idx]
            lbl = self._labels[btn]
            self._sampler.start(time.perf_counter())
            self.lbl_stage_heading.setText(f"Calibrando «{btn}» ({lbl})")
            self.btn_start_ready.hide()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            if self.capture_panel.isVisible() and self.btn_start_ready.isVisible():
                self.trigger_ready_start()
                event.accept()
                return
        super().keyPressEvent(event)

    def _on_quality_updated(self, qres: ImageQualityResult) -> None:
        self._last_quality = qres
        cfg = self.vision.quality_config
        b_col = "#30d158" if qres.lighting_ok else "#ff453a"
        s_col = "#30d158" if qres.sharpness_ok else "#ff453a"
        self.lbl_brightness.setText(
            f"Iluminación: {qres.brightness:.0f} / 255 ({cfg.min_brightness:.0f}–{cfg.max_brightness:.0f})"
        )
        self.lbl_brightness.setStyleSheet(f"color: {b_col}; font-size: 12px; font-weight: 700;")
        self.lbl_sharpness.setText(
            f"Nitidez: {qres.sharpness:.1f} (mín. {cfg.min_sharpness:.1f})"
        )
        self.lbl_sharpness.setStyleSheet(f"color: {s_col}; font-size: 12px; font-weight: 700;")

        if qres.ok:
            self.lbl_quality_alert.setText("Calidad de cámara óptima para calibrar.")
            self.lbl_quality_alert.setStyleSheet("color: #30d158; font-size: 12px; font-weight: 600;")
            self.quality_box.setStyleSheet(
                "QFrame[panel='true'] { background-color: #161a22; border: 1px solid #30d158; border-radius: 12px; }"
            )
        else:
            self.lbl_quality_alert.setText(f"⚠ {qres.summary}")
            self.lbl_quality_alert.setStyleSheet("color: #ff453a; font-size: 12px; font-weight: 700;")
            self.quality_box.setStyleSheet(
                "QFrame[panel='true'] { background-color: #291214; border: 1.5px solid #ff453a; border-radius: 12px; }"
            )

        self._refresh_ready_button_enabled()

    def _on_raw_features(
        self, obs: FaceObservation, raw_vec: Optional[np.ndarray]
    ) -> None:
        if obs.frame_bgr is not None:
            pix = bgr_frame_to_qpixmap(
                obs.frame_bgr,
                landmarks=obs.landmarks if obs.face_detected else None,
                target_size=(self.lbl_camera.width(), self.lbl_camera.height()),
            )
            self.lbl_camera.setPixmap(pix)

        now_s = time.perf_counter()
        q_ok = self._last_quality is None or self._last_quality.ok
        q_reason = "" if q_ok or self._last_quality is None else self._last_quality.summary

        if self._stage == _CalStage.NEUTRAL and self._neutral_cal is not None:
            st = self._neutral_cal.feed(
                face_detected=obs.face_detected and raw_vec is not None,
                raw_features=raw_vec,
                now_s=now_s,
                quality_ok=q_ok,
                quality_reason=q_reason,
            )
            if st.phase != NeutralCapturePhase.WAITING_READY:
                self.progress_capture.setValue(int(st.progress * 100))
                self.progress_capture.setFormat(
                    f"Pose neutral: {st.elapsed_s:.1f} / {self._neutral_cal.config.duration_s:.1f} s"
                )
                self.lbl_event_feedback.setText(st.message)

            if st.phase == NeutralCapturePhase.COMPLETED and st.reference is not None:
                # En modo 1 botón guardamos `st.reference` como pose neutral de sesión para
                # alinear cada muestra al espacio neutral base (`sample - session + base`)
                # sin modificar `profile.neutral` ni desplazar los demás botones guardados.
                self._session_neutral_ref = st.reference
                if self._single_mode and self._single_profile is not None:
                    self._neutral_ref = self._single_profile.neutral
                else:
                    self._neutral_ref = st.reference
                    self._profile_in_progress = CalibrationProfile(
                        name=self._config_name,
                        console=self._active_console.id,
                        neutral=st.reference,
                        buttons={},
                        is_general=self._is_general_mode,
                        is_temporary=self._is_temporary_mode,
                    )
                self._enter_current_button_ready()
            return

        if (
            self._stage == _CalStage.BUTTONS
            and self._sampler is not None
            and self._neutral_ref is not None
        ):
            norm_vec: Optional[np.ndarray] = None
            if obs.face_detected and raw_vec is not None:
                base_neutral_arr = self._neutral_ref.as_array()
                if (
                    self._single_mode
                    and self._single_profile is not None
                    and self._session_neutral_ref is not None
                ):
                    aligned_raw = align_raw_sample_to_base_neutral(
                        raw_vec,
                        self._session_neutral_ref.as_array(),
                        base_neutral_arr,
                    )
                    norm_vec = self.vision.extractor.normalize_against_neutral(
                        aligned_raw, base_neutral_arr
                    )
                else:
                    norm_vec = self.vision.extractor.normalize_against_neutral(
                        raw_vec, base_neutral_arr
                    )
            st = self._sampler.feed(
                face_detected=obs.face_detected and norm_vec is not None,
                normalized_features=norm_vec,
                now_s=now_s,
                quality_ok=q_ok,
                quality_reason=q_reason,
            )
            self._render_sampler_status(st)

    def _render_sampler_status(self, st: SamplerStatus) -> None:
        if st.phase == SamplerPhase.WAITING_READY:
            return

        self.lbl_rejections.setText(f"Rechazos: {st.rejections} / {st.max_rejections}")
        self.lbl_invalidations.setText(
            f"Invalidaciones rostro/luz (no rechazan): {st.invalidations}"
        )
        self._update_sample_circles(
            accepted=st.samples_accepted,
            recording=(st.phase == SamplerPhase.RECORDING),
        )

        if st.phase == SamplerPhase.COUNTDOWN:
            self.progress_capture.setValue(int(st.phase_progress * 100))
            self.progress_capture.setFormat(
                f"Cuenta regresiva — Muestra {st.current_sample_index}/8 ({st.remaining_s:.1f} s)"
            )
        elif st.phase == SamplerPhase.RECORDING:
            self.progress_capture.setValue(int(st.phase_progress * 100))
            self.progress_capture.setFormat(
                f"Grabando muestra {st.current_sample_index}/8 — Mantén el gesto ({st.remaining_s:.1f} s)"
            )
        else:
            self.progress_capture.setValue(100)
            self.progress_capture.setFormat("8 / 8 muestras completadas")

        if st.event != SampleEvent.NONE or st.phase in (
            SamplerPhase.COUNTDOWN,
            SamplerPhase.RECORDING,
        ):
            self.lbl_event_feedback.setText(st.message)

        if st.phase == SamplerPhase.COMPLETED and st.completed_samples is not None:
            self._on_button_completed(st.button_name, st.completed_samples)

    def _on_button_completed(
        self, button_name: str, samples: list[list[float]]
    ) -> None:
        label = self._labels[button_name]

        if self._single_mode:
            if self._single_save_as_new_version and self._single_profile is not None:
                # Opción 3 de Prueba Previa: guardar cambio como nueva versión aparte ([Nombre] (v2))
                new_prof, new_path = save_single_button_as_new_version(
                    source_profile=self._single_profile,
                    button_name=button_name,
                    samples=samples,
                    label=label,
                    directory=self.calibrations_dir,
                    new_name=self._single_new_version_name,
                )
                t0 = time.perf_counter()
                self.vision.load_profile(new_prof, new_path)
                reload_ms = (time.perf_counter() - t0) * 1000.0
                self._stage = _CalStage.DONE
                self.deactivate()
                self.single_button_new_version_created.emit(
                    new_prof, new_path, button_name, reload_ms
                )
                return

            if self._single_path is not None and not self._is_temporary_mode:
                # R4.22: sobrescribir únicamente esa clave en el archivo existente (cero duplicados,
                # preservando intactos `profile.neutral` y todos los demás botones).
                updated = update_single_button_in_file(
                    self._single_path, button_name, samples, label
                )
            else:
                assert self._single_profile is not None
                updated = update_single_button_in_memory(
                    self._single_profile, button_name, samples, label
                )
            reload_ms = self.vision.reload_single_button(button_name, samples, label)
            self._stage = _CalStage.DONE
            self.deactivate()
            self.single_button_recalibrated.emit(
                updated, self._single_path, button_name, reload_ms
            )
            return

        # Calibración completa (guardada o temporal en memoria)
        assert self._profile_in_progress is not None
        self._profile_in_progress.buttons[button_name] = build_button_entry(
            samples, label, button_name=button_name
        )

        if not self._is_temporary_mode:
            allow_overwrite = (
                self._overwrite_approved
                or (self._saved_path is not None)
                or (self._existing_target_path is not None)
            )
            self._saved_path = save_calibration(
                self._profile_in_progress,
                path=self._saved_path or self._existing_target_path,
                directory=self.calibrations_dir,
                overwrite=allow_overwrite,
            )

        self._button_idx += 1
        if self._button_idx < len(self._button_queue):
            self._enter_current_button_ready()
        else:
            self._stage = _CalStage.DONE
            self.deactivate()
            if self._is_temporary_mode:
                self.temporary_calibration_completed.emit(self._profile_in_progress)
            else:
                self.calibration_completed.emit(
                    self._profile_in_progress, self._saved_path
                )

    def _update_sample_circles(self, accepted: int, recording: bool) -> None:
        for idx, circle in enumerate(self._sample_circles):
            if idx < accepted:
                style = (
                    "background-color: #30d158; color: #07190d; border: 2px solid #30d158; "
                    "border-radius: 17px; font-weight: 800;"
                )
            elif idx == accepted and recording:
                style = (
                    "background-color: #0a84ff; color: #ffffff; border: 2px solid #66b2ff; "
                    "border-radius: 17px; font-weight: 800;"
                )
            else:
                style = (
                    "background-color: #1f2430; color: #8b93a4; border: 1px solid #262c39; "
                    "border-radius: 17px; font-weight: 700;"
                )
            circle.setStyleSheet(style)

    def _on_cancel_clicked(self) -> None:
        self.deactivate()
        self._reset_internal_state()
        self.cancelled.emit()
