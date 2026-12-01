"""Vista unificada de Prueba Previa obligatoria de 2 intentos (B7, R8.1–R8.10, §22.1).

Se integra directamente dentro del `QStackedWidget` de `MainWindow` en un layout de
3 paneles (ancho máximo 1200 px) con cámara en vivo embebida, evitando abrir una ventana
modal flotante doble. Mantiene el alias `PreTestDialog = PreTestView` y métodos
`accept()` / `reject()` / `exec()` para compatibilidad con tests existentes.
"""

from __future__ import annotations

import re
import time
from typing import Optional, Sequence

import numpy as np
from PySide6.QtCore import QEventLoop, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from catalog.consolas import CONTROL_PROTOTIPO, get_controller_profile
from input.manager import ActionState
from recognition.interfaces import FaceObservation
from recognition.neutral import check_neutral_compatibility
from recognition.storage import CalibrationProfile, load_sensitivity_from_file
from ui.floating_overlay import FloatingCameraOverlay
from ui.pretest.controller import (
    AttemptCounterStore,
    PreTestConfig,
    PreTestController,
    PreTestFailureAction,
    PreTestPhase,
    PreTestStatus,
)
from ui.theme.layout import (
    COLORS,
    LAYOUT,
    bgr_frame_to_qpixmap,
    style_scroll_area,
    tag_stylesheet,
)
from ui.vision_service import VisionService
from ui.widgets.avatar_wireframe import AvatarWireframeWidget

_RULE_CODE_RE = re.compile(
    r"\s*\(\s*[A-Z]{1,2}\d+(?:\.\d+)?(?:\s*[,;/–-]\s*[A-Z]{0,2}\d+(?:\.\d+)?)*\s*\)"
)


def _clean_status_message(message: str) -> str:
    """Elimina códigos internos de reglas (p. ej. `(B7.3)`) de textos visibles."""
    cleaned = _RULE_CODE_RE.sub("", str(message or ""))
    return re.sub(r"\s{2,}", " ", cleaned).strip()


class _AspectCameraLabel(QLabel):
    """Visor de cámara 4:3 compacto sin bandas negras excesivas."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setMinimumSize(320, 240)
        self.setMaximumHeight(315)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def sizeHint(self) -> QSize:
        return QSize(360, 270)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return max(240, min(315, int(round(width * 3 / 4))))


class PreTestView(QWidget):
    """Prueba previa obligatoria unificada en 3 paneles embebible en `MainWindow`."""

    Accepted = 1
    Rejected = 0

    approved_finished = Signal()                         # R8.7: prueba aprobada -> iniciar juego
    cancelled_requested = Signal()                       # R8.5: «← Volver al menú»
    no_gestures_requested = Signal()                     # R8.8: «Sin gestos»
    sensitivity_changed = Signal(float)                  # R6.13: ajuste rápido de sensibilidad
    recalibrate_button_chosen = Signal(str)              # Opción 2: actualizar actual (button_name)
    recalibrate_button_new_version_chosen = Signal(str)  # Opción 3: guardar nueva versión (button_name)
    recalibrate_full_profile_requested = Signal()        # Opción 4: recalibrar configuración completa
    choose_other_profile_requested = Signal()            # Recuperación por neutral incompatible (R6.9)
    recalibrate_new_profile_requested = Signal()         # Recuperación por neutral incompatible (R6.9)

    def __init__(
        self,
        profile: Optional[CalibrationProfile] = None,
        vision: Optional[VisionService] = None,
        overlay: Optional[FloatingCameraOverlay] = None,
        counter_store: Optional[AttemptCounterStore] = None,
        config: Optional[PreTestConfig] = None,
        assigned_games: Sequence[str] = (),
        game_title: str = "",
        suggested_version_name: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.profile: Optional[CalibrationProfile] = profile
        self.vision: Optional[VisionService] = vision
        self.overlay: Optional[FloatingCameraOverlay] = overlay
        self.counter_store: Optional[AttemptCounterStore] = counter_store
        self.assigned_games: tuple[str, ...] = tuple(assigned_games)
        self.game_title: str = game_title.strip()
        self.suggested_version_name: str = suggested_version_name.strip()

        self.approved: bool = False
        self.failed_button: Optional[str] = None
        self.selected_failure_action: Optional[PreTestFailureAction] = None
        self._keep_camera_alive: bool = False
        self._neutral_samples: list[np.ndarray] = []
        self._last_action_state: Optional[ActionState] = None
        self._vision_connected: bool = False
        self._result_code: int = self.Rejected
        self._modal_loop: Optional[QEventLoop] = None
        self._last_avatar_key: Optional[tuple] = None
        self._ordered_buttons: list[tuple[str, str]] = []
        self._progress_item_labels: list[QLabel] = []
        self._last_status: Optional[PreTestStatus] = None
        self._cam_status_kind: str = "idle"
        self.controller: Optional[PreTestController] = None

        self._build_ui()
        self.setMinimumSize(820, 580)

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(50)
        self._tick_timer.timeout.connect(self._on_tick)

        if profile is not None and vision is not None and counter_store is not None:
            self.start_session(
                profile=profile,
                vision=vision,
                counter_store=counter_store,
                config=config,
                assigned_games=assigned_games,
                game_title=game_title,
                suggested_version_name=suggested_version_name,
                overlay=overlay,
            )

    # ------------------------------------------------------------------
    # Construcción de la UI unificada en 3 paneles (max-width: 1200 px)
    # ------------------------------------------------------------------

    @staticmethod
    def _discreet_link_stylesheet() -> str:
        return (
            "QPushButton { background-color: transparent; "
            f"color: {COLORS['text_secondary']}; border: 2px solid transparent; "
            "border-radius: 10px; padding: 8px 12px; font-size: 13.5px; font-weight: 600; "
            "min-height: 44px; } "
            f"QPushButton:hover {{ color: {COLORS['accent']}; text-decoration: underline; }} "
            f"QPushButton:focus {{ border: 2px solid {COLORS['accent']}; color: {COLORS['accent']}; }}"
        )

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

        # Cabecera limpia
        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        hdr_txt = QVBoxLayout()
        hdr_txt.setSpacing(2)
        self.lbl_header_title = QLabel("Prueba previa obligatoria", container)
        self.lbl_header_title.setProperty("role", "hero")
        hdr_txt.addWidget(self.lbl_header_title)
        self.lbl_header_sub = QLabel(
            "Comprueba la pose neutral y valida cada botón en máximo 2 intentos antes de jugar.",
            container,
        )
        self.lbl_header_sub.setProperty("role", "subtitle")
        self.lbl_header_sub.setWordWrap(True)
        hdr_txt.addWidget(self.lbl_header_sub)
        hdr.addLayout(hdr_txt, stretch=1)

        self.lbl_game_badge = QLabel("", container)
        self.lbl_game_badge.setFixedHeight(26)
        self.lbl_game_badge.setAlignment(Qt.AlignCenter)
        self.lbl_game_badge.setFocusPolicy(Qt.NoFocus)
        self.lbl_game_badge.setStyleSheet(tag_stylesheet("ac"))
        self.lbl_game_badge.hide()
        hdr.addWidget(self.lbl_game_badge, alignment=Qt.AlignVCenter)
        cv.addLayout(hdr)

        # Cuerpo principal: 3 paneles limpios
        panels_row = QHBoxLayout()
        panels_row.setSpacing(14)

        # ==============================================================
        # PANEL IZQUIERDO: Cámara en vivo 4:3 + sensibilidad + botón actual + Sin gestos
        # ==============================================================
        left_panel = QFrame(container)
        left_panel.setProperty("panel", True)
        lp = QVBoxLayout(left_panel)
        lp.setContentsMargins(16, 14, 16, 14)
        lp.setSpacing(10)

        cam_hdr = QHBoxLayout()
        lbl_cam_title = QLabel("Cámara en vivo", left_panel)
        lbl_cam_title.setProperty("role", "section")
        cam_hdr.addWidget(lbl_cam_title)
        cam_hdr.addStretch()
        self.lbl_cam_status = QLabel("Conectando...", left_panel)
        self.lbl_cam_status.setProperty("role", "muted")
        cam_hdr.addWidget(self.lbl_cam_status)
        lp.addLayout(cam_hdr)

        self.lbl_camera_preview = _AspectCameraLabel(
            "Iniciando vista previa de cámara...", left_panel
        )
        self.lbl_camera_preview.setStyleSheet(
            f"background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 10px; "
            f"color: {COLORS['text_muted']}; font-size: 13px; font-weight: 600; padding: 0px;"
        )
        lp.addWidget(self.lbl_camera_preview)

        # Indicador del botón actual
        self.top_left_indicator = QFrame(left_panel)
        self.top_left_indicator.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 2px solid {COLORS['accent']}; border-radius: 12px; }}"
        )
        tl_v = QVBoxLayout(self.top_left_indicator)
        tl_v.setContentsMargins(12, 10, 12, 10)
        tl_v.setSpacing(2)
        self.lbl_top_left_button = QLabel("Botón: Pose neutral", self.top_left_indicator)
        self.lbl_top_left_button.setStyleSheet(
            f"font-size: 14px; font-weight: 800; color: {COLORS['accent']}; border: none; background: transparent;"
        )
        self.lbl_top_left_button.setWordWrap(True)
        tl_v.addWidget(self.lbl_top_left_button)

        self.lbl_top_left_label = QLabel("Mira al frente en reposo", self.top_left_indicator)
        self.lbl_top_left_label.setStyleSheet(
            f"font-size: 13px; color: {COLORS['text_primary']}; font-weight: 600; border: none; background: transparent;"
        )
        self.lbl_top_left_label.setWordWrap(True)
        tl_v.addWidget(self.lbl_top_left_label)
        lp.addWidget(self.top_left_indicator)

        # Slider de sensibilidad
        sens_box = QWidget(left_panel)
        sens_box.setProperty("optionRow", True)
        sens_box.setMinimumHeight(40)
        sens_l = QHBoxLayout(sens_box)
        sens_l.setContentsMargins(0, 2, 0, 2)
        sens_l.setSpacing(10)
        self._lbl_sensitivity = QLabel("Sensibilidad", sens_box)
        self._lbl_sensitivity.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 13.5px; font-weight: 600;"
        )
        sens_l.addWidget(self._lbl_sensitivity)

        self.slider_sensitivity = QSlider(Qt.Horizontal, sens_box)
        self.slider_sensitivity.setRange(20, 90)
        self.slider_sensitivity.setValue(55)
        self.slider_sensitivity.valueChanged.connect(self._on_sensitivity_slider_changed)
        sens_l.addWidget(self.slider_sensitivity, stretch=1)

        self.lbl_sensitivity_val = QLabel("55%", sens_box)
        self.lbl_sensitivity_val.setFixedWidth(40)
        self.lbl_sensitivity_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_sensitivity_val.setStyleSheet(
            f"color: {COLORS['accent']}; font-size: 13.5px; font-weight: 700;"
        )
        sens_l.addWidget(self.lbl_sensitivity_val)
        lp.addWidget(sens_box)

        lp.addStretch(1)

        # Enlace discreto «Sin gestos (jugar con teclado)» (min-height 44 px + foco visible)
        self.btn_no_gestures = QPushButton("Sin gestos (jugar con teclado)", left_panel)
        self.btn_no_gestures.setProperty("variant", "link")
        self.btn_no_gestures.setProperty("actionBtn", True)
        self.btn_no_gestures.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.btn_no_gestures.setMinimumHeight(44)
        self.btn_no_gestures.setCursor(Qt.PointingHandCursor)
        self.btn_no_gestures.setStyleSheet(self._discreet_link_stylesheet())
        self.btn_no_gestures.clicked.connect(self._on_no_gestures_clicked)
        lp.addWidget(self.btn_no_gestures)

        panels_row.addWidget(left_panel, stretch=5)

        # ==============================================================
        # PANEL CENTRAL: Progreso y evaluación (columna compacta)
        # ==============================================================
        center_panel = QFrame(container)
        center_panel.setProperty("panel", True)
        cp = QVBoxLayout(center_panel)
        cp.setContentsMargins(16, 14, 16, 14)
        cp.setSpacing(10)

        lbl_eval_title = QLabel("Progreso y evaluación", center_panel)
        lbl_eval_title.setProperty("role", "section")
        cp.addWidget(lbl_eval_title)

        self.target_card = QFrame(center_panel)
        self.target_card.setProperty("card", True)
        tc_layout = QVBoxLayout(self.target_card)
        tc_layout.setContentsMargins(16, 14, 16, 14)
        tc_layout.setSpacing(8)

        self.lbl_step = QLabel("Paso 0/0 — Comprobando pose neutral", self.target_card)
        self.lbl_step.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-weight: 700; font-size: 13px; border: none; background: transparent;"
        )
        tc_layout.addWidget(self.lbl_step)

        self.lbl_target_button = QLabel("Pose neutral", self.target_card)
        self.lbl_target_button.setStyleSheet(
            f"font-size: 26px; font-weight: 800; color: {COLORS['accent']}; border: none; background: transparent;"
        )
        self.lbl_target_button.setWordWrap(True)
        tc_layout.addWidget(self.lbl_target_button)

        self.lbl_target_label = QLabel("Mira al frente en reposo...", self.target_card)
        self.lbl_target_label.setStyleSheet(
            f"font-size: 15px; color: {COLORS['text_primary']}; font-weight: 600; border: none; background: transparent;"
        )
        self.lbl_target_label.setWordWrap(True)
        tc_layout.addWidget(self.lbl_target_label)

        self.lbl_attempts = QLabel(
            "Intentos usados: 0/2  |  Activaciones exitosas: 0/0", self.target_card
        )
        self.lbl_attempts.setWordWrap(True)
        self.lbl_attempts.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 13px; font-weight: 600; border: none; background: transparent;"
        )
        tc_layout.addWidget(self.lbl_attempts)

        self.lbl_time_remaining = QLabel("Tiempo del intento", self.target_card)
        self.lbl_time_remaining.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 13px; font-weight: 600; border: none; background: transparent;"
        )
        tc_layout.addWidget(self.lbl_time_remaining)

        self.progress_time = QProgressBar(self.target_card)
        self.progress_time.setRange(0, 100)
        self.progress_time.setValue(100)
        self.progress_time.setTextVisible(False)
        self.progress_time.setFixedHeight(10)
        tc_layout.addWidget(self.progress_time)

        cp.addWidget(self.target_card)

        self.lbl_status = QLabel("", center_panel)
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 13px;")
        cp.addWidget(self.lbl_status)

        # Lista de progreso de botones de la configuración (aprovecha la columna central)
        self.buttons_progress_card = QFrame(center_panel)
        self.buttons_progress_card.setObjectName("pretestButtonsProgressCard")
        self.buttons_progress_card.setStyleSheet(
            f"QFrame#pretestButtonsProgressCard {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
        )
        bpc_v = QVBoxLayout(self.buttons_progress_card)
        bpc_v.setContentsMargins(12, 10, 12, 10)
        bpc_v.setSpacing(6)

        self._lbl_progress_list_title = QLabel("Botones a verificar", self.buttons_progress_card)
        self._lbl_progress_list_title.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 11.5px; font-weight: 700; "
            "letter-spacing: 0.6px; border: none; background: transparent;"
        )
        bpc_v.addWidget(self._lbl_progress_list_title)

        self._progress_scroll = QScrollArea(self.buttons_progress_card)
        self._progress_scroll.setWidgetResizable(True)
        self._progress_scroll.setFrameShape(QFrame.NoFrame)
        self._progress_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._progress_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
        )
        if self._progress_scroll.viewport() is not None:
            self._progress_scroll.viewport().setStyleSheet("background: transparent; border: none;")

        self._progress_list_host = QWidget(self._progress_scroll)
        self._progress_list_host.setStyleSheet("background: transparent;")
        self._progress_list_layout = QVBoxLayout(self._progress_list_host)
        self._progress_list_layout.setContentsMargins(0, 0, 0, 0)
        self._progress_list_layout.setSpacing(4)
        self._progress_list_layout.addStretch(1)
        self._progress_scroll.setWidget(self._progress_list_host)
        bpc_v.addWidget(self._progress_scroll, stretch=1)
        cp.addWidget(self.buttons_progress_card, stretch=1)

        # Controles inferiores del panel central
        eval_footer = QVBoxLayout()
        eval_footer.setSpacing(8)
        self.btn_skip_attempt = QPushButton("Saltar intento", center_panel)
        self.btn_skip_attempt.setProperty("variant", "ghost")
        self.btn_skip_attempt.setProperty("actionBtn", True)
        self.btn_skip_attempt.setMinimumHeight(44)
        self.btn_skip_attempt.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.btn_skip_attempt.setCursor(Qt.PointingHandCursor)
        self.btn_skip_attempt.setToolTip("Salta este intento y lo cuenta como intento fallido.")
        self.btn_skip_attempt.clicked.connect(self._on_manual_fail_attempt)
        eval_footer.addWidget(self.btn_skip_attempt)

        self.btn_cancel = QPushButton("← Volver al menú", center_panel)
        self.btn_cancel.setProperty("variant", "link")
        self.btn_cancel.setProperty("actionBtn", True)
        self.btn_cancel.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.btn_cancel.setMinimumHeight(44)
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.setStyleSheet(self._discreet_link_stylesheet())
        self.btn_cancel.clicked.connect(self.reject)
        eval_footer.addWidget(self.btn_cancel)
        cp.addLayout(eval_footer)

        panels_row.addWidget(center_panel, stretch=3)

        # ==============================================================
        # PANEL DERECHO: Guía del gesto (preparado para avatar Fase 4) / Recuperación
        # ==============================================================
        right_panel = QFrame(container)
        right_panel.setProperty("panel", True)
        rp = QVBoxLayout(right_panel)
        rp.setContentsMargins(18, 16, 18, 16)
        rp.setSpacing(12)

        self.lbl_right_title = QLabel("Guía del gesto", right_panel)
        self.lbl_right_title.setProperty("role", "section")
        rp.addWidget(self.lbl_right_title)

        # Tarjeta de guía normal (con contenedor reservado para el avatar en Fase 4)
        self.guide_card = QFrame(right_panel)
        self.guide_card.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
        )
        gc_l = QVBoxLayout(self.guide_card)
        gc_l.setContentsMargins(16, 16, 16, 16)
        gc_l.setSpacing(10)

        self.avatar_slot = QFrame(self.guide_card)
        self.avatar_slot.setMinimumHeight(216)
        self.avatar_slot.setStyleSheet("QFrame { background: transparent; border: none; }")
        av_l = QVBoxLayout(self.avatar_slot)
        av_l.setContentsMargins(0, 0, 0, 0)
        av_l.setSpacing(6)

        self.avatar_widget = AvatarWireframeWidget(self.avatar_slot, compact=True)
        self.avatar_widget.setMinimumHeight(200)
        av_l.addWidget(self.avatar_widget, stretch=1)

        self.lbl_guide_cue = QLabel("Pose neutral", self.avatar_slot)
        self.lbl_guide_cue.setAlignment(Qt.AlignCenter)
        self.lbl_guide_cue.setStyleSheet(
            f"color: {COLORS['accent']}; font-size: 15px; font-weight: 800; border: none;"
        )
        av_l.addWidget(self.lbl_guide_cue)
        self.lbl_guide_subcue = QLabel("Mira al frente en reposo", self.avatar_slot)
        self.lbl_guide_subcue.setAlignment(Qt.AlignCenter)
        self.lbl_guide_subcue.setWordWrap(True)
        self.lbl_guide_subcue.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; border: none;"
        )
        av_l.addWidget(self.lbl_guide_subcue)
        gc_l.addWidget(self.avatar_slot)

        self.lbl_guide_instruction = QLabel(
            "Mantén una postura cómoda mirando hacia la cámara. Una vez verificada la pose neutral, "
            "te pediremos realizar cada gesto guardado uno por uno.",
            self.guide_card,
        )
        self.lbl_guide_instruction.setWordWrap(True)
        self.lbl_guide_instruction.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 13.5px; border: none;"
        )
        gc_l.addWidget(self.lbl_guide_instruction)
        rp.addWidget(self.guide_card)

        # Panel de recuperación para Pose Neutral Incompatible (R8.2 / R6.9)
        self.neutral_recovery_panel = QFrame(right_panel)
        self.neutral_recovery_panel.setObjectName("pretestNeutralRecovery")
        self.neutral_recovery_panel.setStyleSheet(
            f"QFrame#pretestNeutralRecovery {{ background-color: {COLORS['warning_bg']}; "
            f"border: 1.5px solid {COLORS['warning']}; border-radius: 12px; }}"
        )
        nr_l = QVBoxLayout(self.neutral_recovery_panel)
        nr_l.setContentsMargins(14, 14, 14, 14)
        nr_l.setSpacing(10)

        self._lbl_nr_title = QLabel("Referencia neutral incompatible", self.neutral_recovery_panel)
        self._lbl_nr_title.setStyleSheet(
            f"color: {COLORS['warning_text']}; font-size: 14px; font-weight: 700; border: none; background: transparent;"
        )
        nr_l.addWidget(self._lbl_nr_title)

        self._lbl_nr_desc = QLabel(
            "Tu postura o encuadre difiere de la referencia guardada. No se modificó ningún dato.",
            self.neutral_recovery_panel,
        )
        self._lbl_nr_desc.setWordWrap(True)
        self._lbl_nr_desc.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 13px; border: none; background: transparent;"
        )
        nr_l.addWidget(self._lbl_nr_desc)

        self.btn_recal_new = QPushButton("Calibrar nueva configuración", self.neutral_recovery_panel)
        self.btn_recal_new.setProperty("variant", "primary")
        self.btn_recal_new.setProperty("actionBtn", True)
        self.btn_recal_new.setCursor(Qt.PointingHandCursor)
        self.btn_recal_new.clicked.connect(self._on_recalibrate_new)
        nr_l.addWidget(self.btn_recal_new)

        self.btn_other_cfg = QPushButton("Elegir otra configuración", self.neutral_recovery_panel)
        self.btn_other_cfg.setProperty("variant", "ghost")
        self.btn_other_cfg.setProperty("actionBtn", True)
        self.btn_other_cfg.setCursor(Qt.PointingHandCursor)
        self.btn_other_cfg.clicked.connect(self._on_choose_other)
        nr_l.addWidget(self.btn_other_cfg)
        self.neutral_recovery_panel.hide()
        rp.addWidget(self.neutral_recovery_panel)

        # Panel de 4 opciones tras fallar 2 intentos (R8.5 / R8.10) dentro de scroll seguro
        self.right_scroll = QScrollArea(right_panel)
        self.right_scroll.setWidgetResizable(True)
        self.right_scroll.setFrameShape(QFrame.NoFrame)

        self.failure_options_panel = QFrame(self.right_scroll)
        self.failure_options_panel.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1.5px solid {COLORS['warning']}; border-radius: 12px; }}"
        )
        fp_v = QVBoxLayout(self.failure_options_panel)
        fp_v.setContentsMargins(14, 14, 14, 14)
        fp_v.setSpacing(10)

        self.lbl_failure_recommendation = QLabel("", self.failure_options_panel)
        self.lbl_failure_recommendation.setWordWrap(True)
        self.lbl_failure_recommendation.setStyleSheet(
            f"color: {COLORS['warning_text']}; font-size: 13.5px; font-weight: 700; border: none;"
        )
        fp_v.addWidget(self.lbl_failure_recommendation)

        self.lbl_failure_affected_games = QLabel("", self.failure_options_panel)
        self.lbl_failure_affected_games.setWordWrap(True)
        self.lbl_failure_affected_games.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 12.5px; border: none;"
        )
        fp_v.addWidget(self.lbl_failure_affected_games)

        # Opción 1
        self.btn_retry_test = QPushButton("1. Volver a intentar prueba", self.failure_options_panel)
        self.btn_retry_test.setProperty("variant", "success")
        self.btn_retry_test.setProperty("actionBtn", True)
        self.btn_retry_test.setMinimumHeight(44)
        self.btn_retry_test.setCursor(Qt.PointingHandCursor)
        self.btn_retry_test.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_retry_test.clicked.connect(self._on_retry_test)
        fp_v.addWidget(self.btn_retry_test)

        # Opción 2
        self.btn_recal_single = QPushButton(
            "2. Recalibrar solo este botón (actualizar actual)", self.failure_options_panel
        )
        self.btn_recal_single.setProperty("variant", "primary")
        self.btn_recal_single.setProperty("actionBtn", True)
        self.btn_recal_single.setMinimumHeight(44)
        self.btn_recal_single.setCursor(Qt.PointingHandCursor)
        self.btn_recal_single.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_recal_single.clicked.connect(self._on_recalibrate_single)
        fp_v.addWidget(self.btn_recal_single)

        # Opción 3
        self.btn_recal_new_version = QPushButton(
            "3. Guardar cambio como una nueva versión", self.failure_options_panel
        )
        self.btn_recal_new_version.setProperty("actionBtn", True)
        self.btn_recal_new_version.setMinimumHeight(44)
        self.btn_recal_new_version.setCursor(Qt.PointingHandCursor)
        self.btn_recal_new_version.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_recal_new_version.clicked.connect(self._on_recalibrate_new_version)
        fp_v.addWidget(self.btn_recal_new_version)

        # Opción 4
        self.btn_recal_full = QPushButton(
            "4. Recalibrar configuración completa", self.failure_options_panel
        )
        self.btn_recal_full.setProperty("variant", "warning")
        self.btn_recal_full.setProperty("actionBtn", True)
        self.btn_recal_full.setMinimumHeight(44)
        self.btn_recal_full.setCursor(Qt.PointingHandCursor)
        self.btn_recal_full.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_recal_full.clicked.connect(self._on_recalibrate_full)
        fp_v.addWidget(self.btn_recal_full)
        fp_v.addStretch()

        self.right_scroll.setWidget(self.failure_options_panel)
        style_scroll_area(self.right_scroll)
        self.failure_options_panel.hide()
        self.right_scroll.hide()
        rp.addWidget(self.right_scroll, stretch=1)
        rp.addStretch(0)

        panels_row.addWidget(right_panel, stretch=4)
        cv.addLayout(panels_row, stretch=1)

        center_row.addWidget(container, stretch=1000)
        center_row.addStretch(1)
        root.addLayout(center_row, stretch=1)

        scroll.setWidget(content)
        style_scroll_area(scroll, content)
        outer.addWidget(scroll)

    # ------------------------------------------------------------------
    # Ciclo de sesión embebida + compatibilidad QDialog (`exec`/`accept`/`reject`)
    # ------------------------------------------------------------------

    def start_session(
        self,
        profile: CalibrationProfile,
        vision: VisionService,
        counter_store: AttemptCounterStore,
        *,
        config: Optional[PreTestConfig] = None,
        assigned_games: Sequence[str] = (),
        game_title: str = "",
        suggested_version_name: str = "",
        overlay: Optional[FloatingCameraOverlay] = None,
    ) -> None:
        """Inicia una nueva sesión de prueba previa embebida con cámara integrada."""
        self._disconnect_vision()

        self.profile = profile
        self.vision = vision
        self.counter_store = counter_store
        if overlay is not None:
            self.overlay = overlay
        self.assigned_games = tuple(assigned_games)
        self.game_title = game_title.strip()
        self.suggested_version_name = (
            suggested_version_name.strip() or f"{profile.name} (v2)"
        )

        self.approved = False
        self.failed_button = None
        self.selected_failure_action = None
        self._keep_camera_alive = False
        self._neutral_samples = []
        self._last_action_state = None
        self._last_avatar_key = None
        self._result_code = self.Rejected

        try:
            ctrl_profile = get_controller_profile(profile.console)
        except KeyError:
            ctrl_profile = CONTROL_PROTOTIPO

        ordered: list[tuple[str, str]] = []
        for btn_name in ctrl_profile.button_names:
            if btn_name in profile.buttons and profile.buttons[btn_name].get("samples"):
                lbl = str(profile.buttons[btn_name].get("label", btn_name))
                ordered.append((btn_name, lbl))
        for btn_name, entry in profile.buttons.items():
            if btn_name not in {b for b, _ in ordered} and entry.get("samples"):
                ordered.append((btn_name, str(entry.get("label", btn_name))))

        self._ordered_buttons = list(ordered)
        self._rebuild_buttons_progress_list()

        self.controller = PreTestController(
            profile_name=profile.name,
            buttons=ordered,
            counter_store=counter_store,
            config=config or PreTestConfig(),
            require_neutral_check=True,
        )

        self.setWindowTitle(f"MOVA — Prueba previa obligatoria ({profile.name})")
        self.lbl_header_title.setText(f"Prueba previa — {profile.name}")
        if self.game_title:
            self.lbl_game_badge.setText(f"Siguiente juego: {self.game_title}")
            self.lbl_game_badge.show()
        else:
            self.lbl_game_badge.hide()

        if not profile.is_temporary and vision is not None and vision.active_profile_path is not None:
            profile.sensitivity = load_sensitivity_from_file(
                vision.active_profile_path, default=profile.sensitivity
            )
        self.set_sensitivity_value(profile.sensitivity)
        self.lbl_camera_preview.setPixmap(QPixmap())
        self.lbl_camera_preview.setText("Iniciando cámara en vivo...")
        self.lbl_cam_status.setText("Conectando...")
        self._connect_vision()

    def deactivate(self) -> None:
        """Detiene temporizadores y desconecta señales de visión al abandonar la vista."""
        self._disconnect_vision()

    def failure_option_buttons(self) -> tuple[QPushButton, QPushButton, QPushButton, QPushButton]:
        """Devuelve la tupla exacta de los 4 botones ofrecidos al fallar 2 intentos."""
        return (
            self.btn_retry_test,
            self.btn_recal_single,
            self.btn_recal_new_version,
            self.btn_recal_full,
        )

    def set_sensitivity_value(self, threshold: float) -> None:
        val = max(20, min(90, int(round(float(threshold) * 100))))
        self.slider_sensitivity.blockSignals(True)
        self.slider_sensitivity.setValue(val)
        self.lbl_sensitivity_val.setText(f"{val}%")
        self.slider_sensitivity.blockSignals(False)

    def _on_sensitivity_slider_changed(self, value: int) -> None:
        thr = round(value / 100.0, 2)
        self.lbl_sensitivity_val.setText(f"{value}%")
        if self.profile is not None:
            self.profile.sensitivity = thr
        if self.vision is not None:
            self.vision.set_sensitivity(thr)
        self.sensitivity_changed.emit(thr)

    def _on_no_gestures_clicked(self) -> None:
        self._disconnect_vision()
        self._finish_modal(self.Rejected)
        self.no_gestures_requested.emit()

    def _connect_vision(self) -> None:
        if self.vision is None or self.profile is None or self.controller is None:
            return
        # Limpiar cualquier estado residual de partida previa o modo sin gestos (pausa / foco / teclas)
        try:
            self.vision.manager.set_foreground_guard(None)
        except Exception:
            pass
        try:
            self.vision.set_game_paused(False)
        except Exception:
            pass
        try:
            self.vision.release_all_inputs()
        except Exception:
            pass
        self.vision.load_profile(self.profile, self.vision.active_profile_path)
        if not self._vision_connected:
            self.vision.raw_features_ready.connect(self._on_raw_features)
            self.vision.action_state_updated.connect(self._on_action_state)
            self.vision.observation_ready.connect(self._on_observation)
            self._vision_connected = True

        # Durante Prueba Previa la cámara vive embebida en esta vista; mantener el overlay cerrado
        if self.overlay is not None:
            self.overlay.set_pretest_badge("", recognized=False)
            self.overlay.force_close()

        self.vision.start(sendinput_enabled=False, recognition_enabled=True)
        try:
            self.vision.set_sendinput_enabled(False)
            self.vision.set_recognition_enabled(True)
        except Exception:
            pass
        self._tick_timer.start()
        self._render_status(self.controller.status(time.perf_counter()))
        QTimer.singleShot(0, self.vision._poll_once)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if (
            self.vision is not None
            and self.profile is not None
            and self.controller is not None
            and not self.approved
            and self.controller.phase not in (PreTestPhase.APPROVED, PreTestPhase.FAILED)
        ):
            self._connect_vision()

    def _disconnect_vision(self) -> None:
        if hasattr(self, "_tick_timer"):
            self._tick_timer.stop()
        if hasattr(self, "avatar_widget"):
            self.avatar_widget.stop_animation()
        if self._vision_connected and self.vision is not None:
            self._vision_connected = False
            for sig, slot in (
                (self.vision.raw_features_ready, self._on_raw_features),
                (self.vision.action_state_updated, self._on_action_state),
                (self.vision.observation_ready, self._on_observation),
            ):
                try:
                    sig.disconnect(slot)
                except Exception:
                    pass
        if self.overlay is not None:
            self.overlay.set_pretest_badge("", recognized=False)

    def _on_observation(self, obs: FaceObservation) -> None:
        if obs.frame_bgr is None or getattr(obs.frame_bgr, "size", 0) == 0:
            self.lbl_cam_status.setText("Sin señal de cámara")
            return
        sz = self.lbl_camera_preview.size()
        tw = max(320, sz.width() - 2) if sz.width() > 24 else 320
        th = max(240, sz.height() - 2) if sz.height() > 24 else 240
        raw_pix = bgr_frame_to_qpixmap(obs.frame_bgr, landmarks=obs.landmarks)
        if not raw_pix.isNull():
            scaled = raw_pix.scaled(
                tw, th, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
            )
            x_off = max(0, (scaled.width() - tw) // 2)
            y_off = max(0, (scaled.height() - th) // 2)
            pix = scaled.copy(x_off, y_off, min(tw, scaled.width()), min(th, scaled.height()))
            self.lbl_camera_preview.setText("")
            self.lbl_camera_preview.setPixmap(pix)
        if obs.face_detected:
            self._cam_status_kind = "ok"
            self.lbl_cam_status.setText("Rostro detectado")
            self.lbl_cam_status.setStyleSheet(
                f"color: {COLORS['success_text']}; font-size: 12.5px; font-weight: 700;"
            )
        else:
            self._cam_status_kind = "warn"
            self.lbl_cam_status.setText("Buscando rostro...")
            self.lbl_cam_status.setStyleSheet(
                f"color: {COLORS['warning_text']}; font-size: 12.5px; font-weight: 600;"
            )

    def _on_raw_features(self, obs: FaceObservation, raw_vec: Optional[np.ndarray]) -> None:
        if self.controller is None or self.profile is None:
            return
        if self.controller.phase != PreTestPhase.CHECKING_NEUTRAL:
            return
        if not obs.face_detected or raw_vec is None:
            return
        self._neutral_samples.append(raw_vec)
        if len(self._neutral_samples) >= 8:
            med = np.median(np.vstack(self._neutral_samples), axis=0)
            compat = check_neutral_compatibility(med, self.profile.neutral)
            st = self.controller.submit_neutral_check(compat, time.perf_counter())
            self._render_status(st)
        else:
            self._render_status(self.controller.status(time.perf_counter()))

    def _on_action_state(self, state: ActionState) -> None:
        self._last_action_state = state
        if self.controller is None:
            return
        if self.controller.phase in (
            PreTestPhase.WAITING_GESTURE,
            PreTestPhase.RECOGNIZED_FLASH,
        ):
            st = self.controller.feed(state, time.perf_counter())
            self._render_status(st)

    def _on_tick(self) -> None:
        if self.controller is None:
            return
        if self.controller.phase in (
            PreTestPhase.WAITING_GESTURE,
            PreTestPhase.RECOGNIZED_FLASH,
        ):
            dummy_state = self._last_action_state or ActionState(face_detected=False)
            st = self.controller.feed(dummy_state, time.perf_counter())
            self._render_status(st)

    def _on_manual_fail_attempt(self) -> None:
        if self.controller is None:
            return
        st = self.controller.register_failed_attempt(time.perf_counter())
        self._render_status(st)

    def _rebuild_buttons_progress_list(self) -> None:
        while self._progress_list_layout.count():
            item = self._progress_list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self._progress_item_labels.clear()

        for btn_name, btn_label in self._ordered_buttons:
            lbl = QLabel(f"○ {btn_name}", self._progress_list_host)
            lbl.setToolTip(f"{btn_name}: «{btn_label}»")
            lbl.setStyleSheet(
                f"color: {COLORS['text_muted']}; font-size: 13px; font-weight: 500; "
                "padding: 4px 8px; border-radius: 7px; border: none; background: transparent;"
            )
            self._progress_list_layout.addWidget(lbl)
            self._progress_item_labels.append(lbl)
        self._progress_list_layout.addStretch(1)

    def _update_buttons_progress_list(self, st: PreTestStatus) -> None:
        for idx, ((btn_name, _btn_label), lbl) in enumerate(
            zip(self._ordered_buttons, self._progress_item_labels)
        ):
            if st.phase == PreTestPhase.APPROVED:
                lbl.setText(f"✓ {btn_name}")
                lbl.setStyleSheet(
                    f"color: {COLORS['success_text']}; font-size: 13px; font-weight: 600; "
                    "padding: 4px 8px; border-radius: 7px; border: none; background: transparent;"
                )
            elif st.phase in (PreTestPhase.CHECKING_NEUTRAL, PreTestPhase.NEUTRAL_INCOMPATIBLE):
                lbl.setText(f"○ {btn_name}")
                lbl.setStyleSheet(
                    f"color: {COLORS['text_muted']}; font-size: 13px; font-weight: 500; "
                    "padding: 4px 8px; border-radius: 7px; border: none; background: transparent;"
                )
            elif idx < st.step_index:
                lbl.setText(f"✓ {btn_name}")
                lbl.setStyleSheet(
                    f"color: {COLORS['success_text']}; font-size: 13px; font-weight: 600; "
                    "padding: 4px 8px; border-radius: 7px; border: none; background: transparent;"
                )
            elif idx == st.step_index:
                if st.phase == PreTestPhase.RECOGNIZED_FLASH:
                    lbl.setText(f"✓ {btn_name}")
                    lbl.setStyleSheet(
                        f"color: {COLORS['success_text']}; background-color: {COLORS['success_bg']}; "
                        "font-size: 13px; font-weight: 700; padding: 4px 8px; border-radius: 7px; border: none;"
                    )
                elif st.phase == PreTestPhase.FAILED:
                    lbl.setText(f"✕ {btn_name}")
                    lbl.setStyleSheet(
                        f"color: {COLORS['danger_text']}; background-color: {COLORS['danger_bg']}; "
                        "font-size: 13px; font-weight: 700; padding: 4px 8px; border-radius: 7px; border: none;"
                    )
                else:
                    lbl.setText(f"● {btn_name}")
                    lbl.setStyleSheet(
                        f"color: {COLORS['accent']}; background-color: {COLORS['accent_soft']}; "
                        "font-size: 13px; font-weight: 700; padding: 4px 8px; border-radius: 7px; border: none;"
                    )
            else:
                lbl.setText(f"○ {btn_name}")
                lbl.setStyleSheet(
                    f"color: {COLORS['text_muted']}; font-size: 13px; font-weight: 500; "
                    "padding: 4px 8px; border-radius: 7px; border: none; background: transparent;"
                )

    def _style_target_card_texts(self, *, highlight_primary: bool = False) -> None:
        meta_color = COLORS["text_primary"] if highlight_primary else COLORS["text_secondary"]
        self.lbl_top_left_label.setStyleSheet(
            f"font-size: 13px; color: {COLORS['text_primary']}; font-weight: 600; border: none; background: transparent;"
        )
        self.lbl_step.setStyleSheet(
            f"color: {meta_color}; font-weight: 700; font-size: 13px; border: none; background: transparent;"
        )
        self.lbl_target_label.setStyleSheet(
            f"font-size: 15px; color: {COLORS['text_primary']}; font-weight: 600; border: none; background: transparent;"
        )
        self.lbl_attempts.setStyleSheet(
            f"color: {meta_color}; font-size: 13px; font-weight: 600; border: none; background: transparent;"
        )
        self.lbl_time_remaining.setStyleSheet(
            f"color: {meta_color}; font-size: 13px; font-weight: 600; border: none; background: transparent;"
        )

    def apply_theme(self) -> None:
        style_scroll_area(self._scroll, self._content)
        style_scroll_area(self.right_scroll)
        self.lbl_game_badge.setStyleSheet(tag_stylesheet("ac"))
        if self._cam_status_kind == "ok":
            self.lbl_cam_status.setStyleSheet(
                f"color: {COLORS['success_text']}; font-size: 12.5px; font-weight: 700;"
            )
        elif self._cam_status_kind == "warn":
            self.lbl_cam_status.setStyleSheet(
                f"color: {COLORS['warning_text']}; font-size: 12.5px; font-weight: 600;"
            )
        else:
            self.lbl_cam_status.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 12.5px; font-weight: 600;"
            )
        self.lbl_camera_preview.setStyleSheet(
            f"background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 10px; "
            f"color: {COLORS['text_secondary']}; font-size: 13px; font-weight: 600; padding: 0px;"
        )
        self._lbl_sensitivity.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 13.5px; font-weight: 600;"
        )
        self.lbl_sensitivity_val.setStyleSheet(
            f"color: {COLORS['accent']}; font-size: 13.5px; font-weight: 700;"
        )
        self.btn_no_gestures.setStyleSheet(self._discreet_link_stylesheet())
        self.btn_cancel.setStyleSheet(self._discreet_link_stylesheet())
        self.buttons_progress_card.setStyleSheet(
            f"QFrame#pretestButtonsProgressCard {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
        )
        self._lbl_progress_list_title.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 11.5px; font-weight: 700; "
            "letter-spacing: 0.6px; border: none; background: transparent;"
        )
        self._progress_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
        )
        if self._progress_scroll.viewport() is not None:
            self._progress_scroll.viewport().setStyleSheet("background: transparent; border: none;")
        self.guide_card.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 12px; }}"
        )
        self.lbl_guide_subcue.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; border: none; background: transparent;"
        )
        self.lbl_guide_instruction.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 13.5px; border: none; background: transparent;"
        )
        self.neutral_recovery_panel.setStyleSheet(
            f"QFrame#pretestNeutralRecovery {{ background-color: {COLORS['warning_bg']}; "
            f"border: 1.5px solid {COLORS['warning']}; border-radius: 12px; }}"
        )
        self._lbl_nr_title.setStyleSheet(
            f"color: {COLORS['warning_text']}; font-size: 14px; font-weight: 700; border: none; background: transparent;"
        )
        self._lbl_nr_desc.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 13px; border: none; background: transparent;"
        )
        self.failure_options_panel.setStyleSheet(
            f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
            f"border: 1.5px solid {COLORS['warning']}; border-radius: 12px; }}"
        )
        self.lbl_failure_recommendation.setStyleSheet(
            f"color: {COLORS['warning_text']}; font-size: 13.5px; font-weight: 700; border: none; background: transparent;"
        )
        self.lbl_failure_affected_games.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12.5px; border: none; background: transparent;"
        )
        self.lbl_status.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 13px;")
        if self._last_status is not None:
            self._render_status(self._last_status)
        else:
            self.top_left_indicator.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
                f"border: 2px solid {COLORS['accent']}; border-radius: 12px; }}"
            )
            self.lbl_top_left_button.setStyleSheet(
                f"font-size: 14px; font-weight: 800; color: {COLORS['accent']}; border: none; background: transparent;"
            )
            self.lbl_target_button.setStyleSheet(
                f"font-size: 26px; font-weight: 800; color: {COLORS['accent']}; border: none; background: transparent;"
            )
            self.lbl_guide_cue.setStyleSheet(
                f"color: {COLORS['accent']}; font-size: 15px; font-weight: 800; border: none; background: transparent;"
            )
            self._style_target_card_texts(highlight_primary=False)
        self.avatar_widget.update()

    def _render_status(self, st: PreTestStatus) -> None:
        self._last_status = st
        self._update_buttons_progress_list(st)
        self.lbl_status.setText(
            "" if st.phase == PreTestPhase.RECOGNIZED_FLASH else _clean_status_message(st.message)
        )
        self.lbl_attempts.setText(
            f"Intentos usados: {st.attempts_used}/{st.max_attempts}  |  "
            f"Activaciones exitosas: {st.successful_activations}/{st.total_steps}"
        )

        if st.phase == PreTestPhase.CHECKING_NEUTRAL:
            self.lbl_right_title.setText("Guía del gesto")
            self.guide_card.show()
            self.failure_options_panel.hide()
            self.right_scroll.hide()
            self.neutral_recovery_panel.hide()
            self.btn_skip_attempt.show()

            self.top_left_indicator.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
                f"border: 2px solid {COLORS['accent']}; border-radius: 12px; }}"
            )
            self.lbl_top_left_button.setText("Botón: Pose neutral")
            self.lbl_top_left_button.setStyleSheet(
                f"font-size: 14px; font-weight: 800; color: {COLORS['accent']}; border: none; background: transparent;"
            )
            self.lbl_top_left_label.setText(
                f"Mira al frente en reposo ({len(self._neutral_samples)}/8)"
            )
            self.target_card.setStyleSheet("")
            self._style_target_card_texts(highlight_primary=False)
            self.lbl_step.setText("Paso previo — Compatibilidad neutral")
            self.lbl_target_button.setText("Mira al frente en reposo")
            self.lbl_target_button.setStyleSheet(
                f"font-size: 24px; font-weight: 800; color: {COLORS['accent']}; border: none; background: transparent;"
            )
            self.lbl_target_label.setText(
                f"Verificando referencia neutral ({len(self._neutral_samples)}/8)..."
            )
            self.progress_time.setValue(int(len(self._neutral_samples) * 100 / 8))
            self.lbl_time_remaining.setText(
                f"Verificación neutral: {len(self._neutral_samples)}/8"
            )
            self.lbl_guide_cue.setText("Pose neutral")
            self.lbl_guide_cue.setStyleSheet(
                f"color: {COLORS['accent']}; font-size: 15px; font-weight: 800; border: none;"
            )
            self.lbl_guide_subcue.setText("Relaja el rostro y mira hacia la cámara")
            self.lbl_guide_instruction.setText(
                "Estamos comprobando que tu encuadre y expresión en reposo coincidan con la configuración guardada."
            )
            av_key = (st.phase, "", "")
            if av_key != self._last_avatar_key:
                self._last_avatar_key = av_key
                self.avatar_widget.set_neutral("Mira al frente en reposo")
            return

        if st.phase == PreTestPhase.NEUTRAL_INCOMPATIBLE:
            self.lbl_right_title.setText("Recuperación")
            self.guide_card.hide()
            self.failure_options_panel.hide()
            self.right_scroll.hide()
            self.neutral_recovery_panel.show()
            self.btn_skip_attempt.hide()

            self.top_left_indicator.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['warning_bg']}; "
                f"border: 2px solid {COLORS['warning']}; border-radius: 12px; }}"
            )
            self.lbl_top_left_button.setText("Pose neutral: Incompatible")
            self.lbl_top_left_button.setStyleSheet(
                f"font-size: 14px; font-weight: 800; color: {COLORS['warning_text']}; border: none; background: transparent;"
            )
            self.lbl_top_left_label.setText("No se sobrescribió la configuración")
            self.target_card.setStyleSheet(
                f"QFrame[card='true'] {{ background-color: {COLORS['warning_bg']}; "
                f"border: 1.5px solid {COLORS['warning']}; border-radius: 14px; }}"
            )
            self._style_target_card_texts(highlight_primary=True)
            self.lbl_step.setText("Referencia neutral no compatible")
            self.lbl_target_button.setText("Ajuste requerido")
            self.lbl_target_button.setStyleSheet(
                f"font-size: 24px; font-weight: 800; color: {COLORS['warning_text']}; border: none; background: transparent;"
            )
            self.lbl_target_label.setText(
                "Tu postura o encuadre difiere de la referencia guardada. Elige una opción en el panel derecho."
            )
            self.progress_time.setValue(0)
            self.lbl_time_remaining.setText("Ajuste requerido")
            self.avatar_widget.stop_animation()
            self._last_avatar_key = None
            return

        if st.phase == PreTestPhase.WAITING_GESTURE and st.current_button is not None:
            self.lbl_right_title.setText("Guía del gesto")
            self.guide_card.show()
            self.failure_options_panel.hide()
            self.right_scroll.hide()
            self.neutral_recovery_panel.hide()
            self.btn_skip_attempt.show()

            self.top_left_indicator.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['bg_elevated']}; "
                f"border: 2px solid {COLORS['accent']}; border-radius: 12px; }}"
            )
            self.lbl_top_left_button.setText(
                f"Botón: {st.current_button} · «{st.current_label}»"
            )
            self.lbl_top_left_button.setStyleSheet(
                f"font-size: 14px; font-weight: 800; color: {COLORS['accent']}; border: none; background: transparent;"
            )
            self.lbl_top_left_label.setText(f"Etiqueta: «{st.current_label}»")
            self.target_card.setStyleSheet("")
            self._style_target_card_texts(highlight_primary=False)
            self.lbl_step.setText(
                f"Botón {st.step_index + 1} de {st.total_steps} — Intento "
                f"{min(st.attempts_used + 1, st.max_attempts)}/{st.max_attempts}"
            )
            self.lbl_target_button.setText(st.current_button)
            self.lbl_target_button.setStyleSheet(
                f"font-size: 26px; font-weight: 800; color: {COLORS['accent']}; border: none; background: transparent;"
            )
            self.lbl_target_label.setText(f"Tu gesto: «{st.current_label}»")
            timeout_s = self.controller.config.attempt_timeout_s if self.controller else 8.0
            pct = int(max(0.0, min(1.0, st.remaining_s / max(0.1, timeout_s))) * 100)
            self.progress_time.setValue(pct)
            self.lbl_time_remaining.setText(f"Tiempo restante: {st.remaining_s:.1f} s")

            self.lbl_guide_cue.setText(st.current_button)
            self.lbl_guide_cue.setStyleSheet(
                f"color: {COLORS['accent']}; font-size: 15px; font-weight: 800; border: none;"
            )
            self.lbl_guide_subcue.setText(f"«{st.current_label}»")
            self.lbl_guide_instruction.setText(
                f"Realiza el gesto «{st.current_label}» para activar {st.current_button} y "
                "mantenlo un instante hasta completar la verificación."
            )
            av_key = ("gesture", st.current_button, st.current_label)
            if av_key != self._last_avatar_key:
                self._last_avatar_key = av_key
                self.avatar_widget.set_profile_button_gesture(
                    self.profile, st.current_button, fallback_label=st.current_label
                )
            return

        if st.phase == PreTestPhase.RECOGNIZED_FLASH and st.current_button is not None:
            # R8.9 [C]: único indicador claro de éxito «¡Reconocido!» y guía derecha actualizada
            self.top_left_indicator.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['success_bg']}; "
                f"border: 2px solid {COLORS['success']}; border-radius: 12px; }}"
            )
            self.lbl_top_left_button.setText(f"Botón: {st.current_button}")
            self.lbl_top_left_button.setStyleSheet(
                f"font-size: 14px; font-weight: 800; color: {COLORS['success_text']}; border: none; background: transparent;"
            )
            self.lbl_top_left_label.setText(f"Verificado · «{st.current_label}»")
            self.target_card.setStyleSheet(
                f"QFrame[card='true'] {{ background-color: {COLORS['success_bg']}; "
                f"border: 2px solid {COLORS['success']}; border-radius: 14px; }}"
            )
            self._style_target_card_texts(highlight_primary=True)
            self.lbl_target_button.setText(f"✓ ¡Reconocido! — {st.current_button}")
            self.lbl_target_button.setStyleSheet(
                f"font-size: 26px; font-weight: 800; color: {COLORS['success_text']}; border: none; background: transparent;"
            )
            self.lbl_target_label.setText(f"Gesto «{st.current_label}» verificado correctamente.")
            self.progress_time.setValue(100)
            self.lbl_time_remaining.setText("Pasando al siguiente botón...")
            self.lbl_guide_cue.setText(st.current_button)
            self.lbl_guide_cue.setStyleSheet(
                f"color: {COLORS['success_text']}; font-size: 15px; font-weight: 800; border: none;"
            )
            self.lbl_guide_subcue.setText(f"«{st.current_label}»")
            self.lbl_guide_instruction.setText(
                f"¡Bien hecho! El gesto de {st.current_button} ya fue verificado. "
                "Relaja el rostro y prepárate para el siguiente paso."
            )
            return

        if st.phase == PreTestPhase.APPROVED:
            # R8.7 [C]: Sin pantalla de resumen final -> aprobar e ir directo al juego
            self.approved = True
            self._disconnect_vision()
            self.accept()
            return

        if st.phase == PreTestPhase.FAILED:
            self._tick_timer.stop()
            if self.vision is not None:
                self.vision.set_recognition_enabled(False)

            self.failed_button = st.failed_button
            self.lbl_right_title.setText("Opciones de recuperación")
            self.guide_card.hide()
            self.neutral_recovery_panel.hide()
            self.btn_skip_attempt.hide()

            self.top_left_indicator.setStyleSheet(
                f"QFrame {{ background-color: {COLORS['danger_bg']}; "
                f"border: 2px solid {COLORS['danger']}; border-radius: 12px; }}"
            )
            self.lbl_top_left_button.setText(f"Prueba pausada — {st.failed_button}")
            self.lbl_top_left_button.setStyleSheet(
                f"font-size: 14px; font-weight: 800; color: {COLORS['danger_text']}; border: none; background: transparent;"
            )
            self.lbl_top_left_label.setText("2/2 intentos fallidos — Elige una opción")
            self.target_card.setStyleSheet(
                f"QFrame[card='true'] {{ background-color: {COLORS['danger_bg']}; "
                f"border: 1.5px solid {COLORS['danger']}; border-radius: 14px; }}"
            )
            self._style_target_card_texts(highlight_primary=True)
            self.lbl_step.setText("Prueba previa pausada (2/2 intentos fallidos)")
            self.lbl_target_button.setText(f"Fallo en: {st.failed_button}")
            self.lbl_target_button.setStyleSheet(
                f"font-size: 26px; font-weight: 800; color: {COLORS['danger_text']}; border: none; background: transparent;"
            )
            self.lbl_target_label.setText(
                f"No se pudo reconocer «{st.failed_button}» tras 2 intentos. "
                "Elige una opción en el panel derecho para continuar."
            )
            self.progress_time.setValue(0)
            self.lbl_time_remaining.setText("Prueba pausada")

            prof_name = self.profile.name if self.profile is not None else "la configuración"
            self.lbl_failure_recommendation.setText(
                f"Recomendación: recalibra «{st.failed_button}» o vuelve a intentar la prueba "
                f"con «{prof_name}»:"
            )
            if self.assigned_games:
                games_str = ", ".join(self.assigned_games)
                self.lbl_failure_affected_games.setText(
                    f"Juegos de esta consola que usan «{prof_name}»: {games_str}."
                )
            else:
                self.lbl_failure_affected_games.setText(
                    f"«{prof_name}» es la base actual de esta consola."
                )

            self.btn_recal_single.setText(
                f"2. Recalibrar solo «{st.failed_button}» (actualizar actual)"
            )
            game_note = f" solo para «{self.game_title}»" if self.game_title else ""
            self.btn_recal_new_version.setText(
                f"3. Guardar cambio como una nueva versión ({self.suggested_version_name}{game_note})"
            )
            self.right_scroll.show()
            self.failure_options_panel.show()
            self.avatar_widget.stop_animation()
            self._last_avatar_key = None

    # ------------------------------------------------------------------
    # Handlers de las 4 opciones tras fallar 2 intentos + recuperación neutral
    # ------------------------------------------------------------------

    def _on_retry_test(self) -> None:
        """Opción 1: «Volver a intentar prueba» (reinicia intentos con la configuración actual)."""
        if self.controller is None:
            return
        self.selected_failure_action = PreTestFailureAction.RETRY_TEST
        self.failed_button = None
        self.failure_options_panel.hide()
        self.right_scroll.hide()
        self.guide_card.show()
        st = self.controller.retry_test(time.perf_counter())
        if self.vision is not None:
            try:
                self.vision.manager.set_foreground_guard(None)
                self.vision.set_game_paused(False)
            except Exception:
                pass
            self.vision.start(sendinput_enabled=False, recognition_enabled=True)
            self.vision.set_recognition_enabled(True)
        self._tick_timer.start()
        self._render_status(st)

    @property
    def keep_camera_alive(self) -> bool:
        """True cuando la vista transfiere el stream activo de VisionService a Calibración."""
        return self._keep_camera_alive

    def _handoff_camera_to_calibration(self) -> None:
        """Cede la sesión activa de VisionService a CalibrationView sin llamar a stop_camera()."""
        self._keep_camera_alive = True
        if self.vision is not None:
            self.vision.set_sendinput_enabled(False)
            self.vision.set_recognition_enabled(False)
        self._disconnect_vision()
        if self.overlay is not None:
            self.overlay.force_close()

    def _on_recalibrate_single(self) -> None:
        """Opción 2: «Recalibrar solo este botón (actualizar actual)»."""
        self.selected_failure_action = PreTestFailureAction.RECALIBRATE_BUTTON_UPDATE
        btn = self.failed_button
        self._handoff_camera_to_calibration()
        self._finish_modal(self.Rejected)
        if btn:
            self.recalibrate_button_chosen.emit(btn)

    def _on_recalibrate_new_version(self) -> None:
        """Opción 3: «Guardar cambio como una nueva versión»."""
        self.selected_failure_action = PreTestFailureAction.RECALIBRATE_BUTTON_NEW_VERSION
        btn = self.failed_button
        self._handoff_camera_to_calibration()
        self._finish_modal(self.Rejected)
        if btn:
            self.recalibrate_button_new_version_chosen.emit(btn)

    def _on_recalibrate_full(self) -> None:
        """Opción 4: «Recalibrar configuración completa»."""
        self.selected_failure_action = PreTestFailureAction.RECALIBRATE_FULL
        self._handoff_camera_to_calibration()
        self._finish_modal(self.Rejected)
        self.recalibrate_full_profile_requested.emit()

    def _on_recalibrate_new(self) -> None:
        self._handoff_camera_to_calibration()
        self._finish_modal(self.Rejected)
        self.recalibrate_new_profile_requested.emit()

    def _on_choose_other(self) -> None:
        self._disconnect_vision()
        if self.overlay is not None:
            self.overlay.force_close()
        self._finish_modal(self.Rejected)
        self.choose_other_profile_requested.emit()

    # ------------------------------------------------------------------
    # Compatibilidad QDialog para tests unitarios (`exec`, `accept`, `reject`)
    # ------------------------------------------------------------------

    def _finish_modal(self, code: int) -> None:
        self._result_code = code
        if self._modal_loop is not None and self._modal_loop.isRunning():
            self._modal_loop.exit(code)

    def accept(self) -> None:
        self.approved = True
        self._disconnect_vision()
        self._finish_modal(self.Accepted)
        self.approved_finished.emit()

    def reject(self) -> None:
        self._disconnect_vision()
        if not self.approved and self.overlay is not None:
            self.overlay.force_close()
        self._finish_modal(self.Rejected)
        self.cancelled_requested.emit()

    def exec(self) -> int:
        """Compatibilidad con tests que invocan `PreTestDialog(...).exec()` de forma modal."""
        self._result_code = self.Rejected
        self.setWindowModality(Qt.ApplicationModal)
        self.show()
        loop = QEventLoop(self)
        self._modal_loop = loop
        code = loop.exec()
        self._modal_loop = None
        self.hide()
        return int(code)


# Alias de compatibilidad retroactiva
PreTestDialog = PreTestView
