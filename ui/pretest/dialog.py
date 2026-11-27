"""Diálogo interactivo de prueba previa obligatoria de 2 intentos (B7, R8.1–R8.10, §22.1).

Al fallar 2 intentos en un botón, pausa la prueba (sin bloquear al usuario ni obligarlo
a cambiar de configuración) y muestra la recomendación de recalibrar junto con las 4 opciones:
1. «Volver a intentar prueba»
2. «Recalibrar solo este botón (actualizar actual)» (indicando qué juegos la usan)
3. «Guardar cambio como una nueva versión» (p. ej. `[Nombre] (v2)` solo para el juego actual)
4. «Recalibrar configuración completa»
"""

from __future__ import annotations

import time
from typing import Optional, Sequence

import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from catalog.consolas import CONTROL_PROTOTIPO, get_controller_profile
from input.manager import ActionState
from recognition.interfaces import FaceObservation
from recognition.neutral import check_neutral_compatibility
from recognition.storage import CalibrationProfile
from ui.floating_overlay import FloatingCameraOverlay
from ui.pretest.controller import (
    AttemptCounterStore,
    PreTestConfig,
    PreTestController,
    PreTestFailureAction,
    PreTestPhase,
    PreTestStatus,
)
from ui.vision_service import VisionService


class PreTestDialog(QDialog):
    """Ejecuta la prueba previa obligatoria mostrando la ventana flotante de cámara (R10.5)."""

    recalibrate_button_chosen = Signal(str)              # Opción 2: actualizar actual (button_name)
    recalibrate_button_new_version_chosen = Signal(str)  # Opción 3: guardar nueva versión (button_name)
    recalibrate_full_profile_requested = Signal()        # Opción 4: recalibrar configuración completa
    choose_other_profile_requested = Signal()            # Recuperación por neutral incompatible (R6.9)
    recalibrate_new_profile_requested = Signal()         # Recuperación por neutral incompatible (R6.9)

    def __init__(
        self,
        profile: CalibrationProfile,
        vision: VisionService,
        overlay: FloatingCameraOverlay,
        counter_store: AttemptCounterStore,
        config: Optional[PreTestConfig] = None,
        assigned_games: Sequence[str] = (),
        game_title: str = "",
        suggested_version_name: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.profile = profile
        self.vision = vision
        self.overlay = overlay
        self.counter_store = counter_store
        self.assigned_games: tuple[str, ...] = tuple(assigned_games)
        self.game_title: str = game_title.strip()
        self.suggested_version_name: str = (
            suggested_version_name.strip() or f"{profile.name} (v2)"
        )

        self.approved: bool = False
        self.failed_button: Optional[str] = None
        self.selected_failure_action: Optional[PreTestFailureAction] = None
        self._keep_camera_alive: bool = False
        self._neutral_samples: list[np.ndarray] = []
        self._last_action_state: Optional[ActionState] = None
        self._vision_connected: bool = False

        # Ordenar botones según la consola del perfil (6 u 8 entradas)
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

        self.controller = PreTestController(
            profile_name=profile.name,
            buttons=ordered,
            counter_store=counter_store,
            config=config or PreTestConfig(),
            require_neutral_check=True,
        )

        self.setWindowTitle(f"MOVA — Prueba previa obligatoria ({profile.name})")
        self.setModal(True)
        self.setMinimumSize(820, 580)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 18)
        root.setSpacing(12)

        # Indicador superior izquierdo del botón evaluado y su etiqueta (§22.1, R8.3)
        top_row = QHBoxLayout()
        top_row.setAlignment(Qt.AlignLeft | Qt.AlignTop)

        self.top_left_indicator = QFrame(self)
        self.top_left_indicator.setStyleSheet(
            "QFrame { background-color: #161a22; border: 2px solid #0a84ff; border-radius: 12px; }"
        )
        tl_v = QVBoxLayout(self.top_left_indicator)
        tl_v.setContentsMargins(12, 8, 14, 8)
        tl_v.setSpacing(2)
        self.lbl_top_left_button = QLabel("Botón evaluado: Pose neutral")
        self.lbl_top_left_button.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.lbl_top_left_button.setStyleSheet(
            "font-size: 14px; font-weight: 800; color: #0a84ff; border: none;"
        )
        tl_v.addWidget(self.lbl_top_left_button)
        self.lbl_top_left_label = QLabel("Mira al frente en reposo (B7.3)")
        self.lbl_top_left_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.lbl_top_left_label.setStyleSheet("font-size: 12px; color: #eef0f5; font-weight: 600; border: none;")
        tl_v.addWidget(self.lbl_top_left_label)
        top_row.addWidget(self.top_left_indicator, stretch=0, alignment=Qt.AlignLeft | Qt.AlignTop)

        top_row.addStretch()

        title_box = QVBoxLayout()
        title_box.setAlignment(Qt.AlignRight | Qt.AlignTop)
        title = QLabel(f"Prueba previa — {profile.name}")
        title.setStyleSheet("font-size: 15px; font-weight: 700; color: #eef0f5;")
        title.setAlignment(Qt.AlignRight)
        title_box.addWidget(title)
        sub = QLabel("Pose neutral + 2 intentos máx. por botón (R8.4)")
        sub.setProperty("role", "muted")
        sub.setAlignment(Qt.AlignRight)
        title_box.addWidget(sub)
        top_row.addLayout(title_box)
        root.addLayout(top_row)

        # Cuerpo principal en dos columnas: izquierda (estado/objetivo), derecha (panel scrollable de recuperación)
        body = QHBoxLayout()
        body.setSpacing(14)

        left_col = QVBoxLayout()
        left_col.setSpacing(10)

        # Tarjeta destacada del botón evaluado
        self.target_card = QFrame(self)
        self.target_card.setProperty("card", True)
        tc_layout = QVBoxLayout(self.target_card)
        tc_layout.setContentsMargins(20, 16, 20, 16)
        tc_layout.setSpacing(8)

        self.lbl_step = QLabel("Paso 0/0 — Comprobando pose neutral")
        self.lbl_step.setStyleSheet("color: #8b93a4; font-weight: 700; font-size: 12px;")
        tc_layout.addWidget(self.lbl_step)

        self.lbl_target_button = QLabel("Pose neutral")
        self.lbl_target_button.setStyleSheet(
            "font-size: 26px; font-weight: 800; color: #0a84ff;"
        )
        tc_layout.addWidget(self.lbl_target_button)

        self.lbl_target_label = QLabel("Mira al frente en reposo...")
        self.lbl_target_label.setStyleSheet("font-size: 15px; color: #eef0f5; font-weight: 600;")
        self.lbl_target_label.setWordWrap(True)
        tc_layout.addWidget(self.lbl_target_label)

        self.lbl_attempts = QLabel("Intentos: 1/2  |  Activaciones exitosas: 0")
        self.lbl_attempts.setStyleSheet("color: #8b93a4; font-size: 12px;")
        tc_layout.addWidget(self.lbl_attempts)

        self.progress_time = QProgressBar()
        self.progress_time.setRange(0, 100)
        self.progress_time.setValue(100)
        self.progress_time.setFormat("Tiempo del intento")
        tc_layout.addWidget(self.progress_time)

        left_col.addWidget(self.target_card)

        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color: #8b93a4; font-size: 13px;")
        left_col.addWidget(self.lbl_status)

        # Panel de recuperación para Pose Neutral Incompatible (R6.9)
        self.neutral_recovery_panel = QFrame(self)
        self.neutral_recovery_panel.setProperty("panel", True)
        nr_l = QHBoxLayout(self.neutral_recovery_panel)
        nr_l.setContentsMargins(12, 10, 12, 10)
        self.btn_recal_new = QPushButton("Calibrar nueva configuración")
        self.btn_recal_new.setProperty("variant", "primary")
        self.btn_recal_new.setMinimumHeight(40)
        self.btn_recal_new.clicked.connect(self._on_recalibrate_new)
        nr_l.addWidget(self.btn_recal_new)

        self.btn_other_cfg = QPushButton("Elegir otra configuración")
        self.btn_other_cfg.setProperty("variant", "ghost")
        self.btn_other_cfg.setMinimumHeight(40)
        self.btn_other_cfg.clicked.connect(self._on_choose_other)
        nr_l.addWidget(self.btn_other_cfg)
        self.neutral_recovery_panel.hide()
        left_col.addWidget(self.neutral_recovery_panel)
        left_col.addStretch()

        body.addLayout(left_col, stretch=1)

        # Panel derecho envuelto en QScrollArea con las EXACTAS 4 opciones al fallar 2 intentos
        self.right_scroll = QScrollArea(self)
        self.right_scroll.setWidgetResizable(True)
        self.right_scroll.setFrameShape(QFrame.NoFrame)
        self.right_scroll.setMinimumWidth(390)

        self.failure_options_panel = QFrame(self.right_scroll)
        self.failure_options_panel.setStyleSheet(
            "QFrame { background-color: #161a22; border: 1.5px solid #ff9f0a; border-radius: 14px; }"
        )
        fp_v = QVBoxLayout(self.failure_options_panel)
        fp_v.setContentsMargins(16, 14, 16, 14)
        fp_v.setSpacing(10)

        self.lbl_failure_recommendation = QLabel("")
        self.lbl_failure_recommendation.setWordWrap(True)
        self.lbl_failure_recommendation.setStyleSheet(
            "color: #ff9f0a; font-size: 13px; font-weight: 700; border: none;"
        )
        fp_v.addWidget(self.lbl_failure_recommendation)

        self.lbl_failure_affected_games = QLabel("")
        self.lbl_failure_affected_games.setWordWrap(True)
        self.lbl_failure_affected_games.setStyleSheet(
            "color: #8b93a4; font-size: 12px; border: none;"
        )
        fp_v.addWidget(self.lbl_failure_affected_games)

        # Opción 1: Volver a intentar prueba (reinicia intentos con la configuración actual)
        self.btn_retry_test = QPushButton("1. Volver a intentar prueba")
        self.btn_retry_test.setProperty("variant", "success")
        self.btn_retry_test.setCursor(Qt.PointingHandCursor)
        self.btn_retry_test.setMinimumHeight(40)
        self.btn_retry_test.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_retry_test.clicked.connect(self._on_retry_test)
        fp_v.addWidget(self.btn_retry_test)

        # Opción 2: Recalibrar solo este botón (actualizar actual)
        self.btn_recal_single = QPushButton("2. Recalibrar solo este botón (actualizar actual)")
        self.btn_recal_single.setProperty("variant", "primary")
        self.btn_recal_single.setCursor(Qt.PointingHandCursor)
        self.btn_recal_single.setMinimumHeight(40)
        self.btn_recal_single.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_recal_single.clicked.connect(self._on_recalibrate_single)
        fp_v.addWidget(self.btn_recal_single)

        # Opción 3: Guardar cambio como una nueva versión
        self.btn_recal_new_version = QPushButton(
            f"3. Guardar cambio como una nueva versión ({self.suggested_version_name})"
        )
        self.btn_recal_new_version.setCursor(Qt.PointingHandCursor)
        self.btn_recal_new_version.setMinimumHeight(40)
        self.btn_recal_new_version.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_recal_new_version.clicked.connect(self._on_recalibrate_new_version)
        fp_v.addWidget(self.btn_recal_new_version)

        # Opción 4: Recalibrar configuración completa
        self.btn_recal_full = QPushButton("4. Recalibrar configuración completa")
        self.btn_recal_full.setProperty("variant", "warning")
        self.btn_recal_full.setCursor(Qt.PointingHandCursor)
        self.btn_recal_full.setMinimumHeight(40)
        self.btn_recal_full.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_recal_full.clicked.connect(self._on_recalibrate_full)
        fp_v.addWidget(self.btn_recal_full)
        fp_v.addStretch()

        self.right_scroll.setWidget(self.failure_options_panel)
        self.failure_options_panel.hide()
        self.right_scroll.hide()
        body.addWidget(self.right_scroll, stretch=1)

        root.addLayout(body, stretch=1)

        # Pie de control
        footer = QHBoxLayout()
        self.btn_skip_attempt = QPushButton("Registrar intento fallido")
        self.btn_skip_attempt.setToolTip("Cuenta un intento fallido en este botón.")
        self.btn_skip_attempt.clicked.connect(self._on_manual_fail_attempt)
        footer.addWidget(self.btn_skip_attempt)
        footer.addStretch()

        self.btn_cancel = QPushButton("Volver al menú")
        self.btn_cancel.clicked.connect(self.reject)
        footer.addWidget(self.btn_cancel)
        root.addLayout(footer)

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(50)
        self._tick_timer.timeout.connect(self._on_tick)

        self._connect_vision()

    def failure_option_buttons(self) -> tuple[QPushButton, QPushButton, QPushButton, QPushButton]:
        """Devuelve la tupla exacta de los 4 botones ofrecidos al fallar 2 intentos."""
        return (
            self.btn_retry_test,
            self.btn_recal_single,
            self.btn_recal_new_version,
            self.btn_recal_full,
        )

    def _connect_vision(self) -> None:
        self.vision.load_profile(self.profile, self.vision.active_profile_path)
        if not self._vision_connected:
            self.vision.raw_features_ready.connect(self._on_raw_features)
            self.vision.action_state_updated.connect(self._on_action_state)
            self.vision.observation_ready.connect(self._on_observation)
            self._vision_connected = True

        self.overlay.reset_position()
        self.overlay.set_sensitivity_value(self.profile.sensitivity)
        self.overlay.set_pretest_badge("Prueba previa: Pose neutral", recognized=False)
        self.overlay.show()
        # Nunca inyectar teclas al SO durante prueba previa; reutiliza la cámara si ya está activa
        self.vision.start(sendinput_enabled=False, recognition_enabled=True)
        self._tick_timer.start()
        self._render_status(self.controller.status(time.perf_counter()))
        # Garantizar entrega inmediata del primer frame activo al abrir tras calibración
        QTimer.singleShot(0, self.vision._poll_once)

    def _disconnect_vision(self) -> None:
        self._tick_timer.stop()
        if self._vision_connected:
            self._vision_connected = False
            try:
                self.vision.raw_features_ready.disconnect(self._on_raw_features)
            except Exception:
                pass
            try:
                self.vision.action_state_updated.disconnect(self._on_action_state)
            except Exception:
                pass
            try:
                self.vision.observation_ready.disconnect(self._on_observation)
            except Exception:
                pass
        self.overlay.set_pretest_badge("", recognized=False)

    def _on_observation(self, obs: FaceObservation) -> None:
        self.overlay.update_view(
            obs.frame_bgr,
            obs.landmarks,
            self._last_action_state,
            hold_target_ms=self.vision.manager.config.hold_confirm_ms,
        )

    def _on_raw_features(self, obs: FaceObservation, raw_vec: Optional[np.ndarray]) -> None:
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
        if self.controller.phase in (
            PreTestPhase.WAITING_GESTURE,
            PreTestPhase.RECOGNIZED_FLASH,
        ):
            st = self.controller.feed(state, time.perf_counter())
            self._render_status(st)

    def _on_tick(self) -> None:
        if self.controller.phase in (
            PreTestPhase.WAITING_GESTURE,
            PreTestPhase.RECOGNIZED_FLASH,
        ):
            dummy_state = self._last_action_state or ActionState(face_detected=False)
            st = self.controller.feed(dummy_state, time.perf_counter())
            self._render_status(st)

    def _on_manual_fail_attempt(self) -> None:
        st = self.controller.register_failed_attempt(time.perf_counter())
        self._render_status(st)

    def _render_status(self, st: PreTestStatus) -> None:
        self.lbl_status.setText(st.message)
        self.lbl_attempts.setText(
            f"Intentos usados: {st.attempts_used}/{st.max_attempts}  |  "
            f"Activaciones exitosas: {st.successful_activations}/{st.total_steps}"
        )

        if st.phase == PreTestPhase.CHECKING_NEUTRAL:
            self.failure_options_panel.hide()
            self.right_scroll.hide()
            self.neutral_recovery_panel.hide()
            self.btn_skip_attempt.show()
            self.top_left_indicator.setStyleSheet(
                "QFrame { background-color: #161a22; border: 2px solid #0a84ff; border-radius: 12px; }"
            )
            self.lbl_top_left_button.setText("Botón evaluado: Pose neutral")
            self.lbl_top_left_button.setStyleSheet(
                "font-size: 14px; font-weight: 800; color: #0a84ff; border: none;"
            )
            self.lbl_top_left_label.setText(
                f"Mira al frente en reposo ({len(self._neutral_samples)}/8)"
            )
            self.lbl_step.setText("Paso previo — Compatibilidad neutral (R6.7)")
            self.lbl_target_button.setText("Mira al frente en reposo")
            self.lbl_target_label.setText(
                f"Verificando referencia neutral ({len(self._neutral_samples)}/8)..."
            )
            self.progress_time.setValue(int(len(self._neutral_samples) * 100 / 8))
            self.overlay.set_pretest_badge("Pose neutral (verificando...)", recognized=False)
            return

        if st.phase == PreTestPhase.NEUTRAL_INCOMPATIBLE:
            self.failure_options_panel.hide()
            self.right_scroll.hide()
            self.neutral_recovery_panel.show()
            self.btn_skip_attempt.hide()
            self.top_left_indicator.setStyleSheet(
                "QFrame { background-color: #241b0c; border: 2px solid #ff9f0a; border-radius: 12px; }"
            )
            self.lbl_top_left_button.setText("Pose neutral: Incompatible")
            self.lbl_top_left_button.setStyleSheet(
                "font-size: 14px; font-weight: 800; color: #ff9f0a; border: none;"
            )
            self.lbl_top_left_label.setText("No se sobrescribió la configuración (R6.9)")
            self.target_card.setStyleSheet(
                "QFrame[card='true'] { background-color: #241b0c; border: 1.5px solid #ff9f0a; border-radius: 14px; }"
            )
            self.lbl_step.setText("Referencia neutral no compatible (R6.9)")
            self.lbl_target_button.setText("Ajuste requerido")
            self.lbl_target_button.setStyleSheet("font-size: 22px; font-weight: 800; color: #ff9f0a;")
            self.lbl_target_label.setText(
                "Tu postura o encuadre difiere de la referencia guardada. No se sobrescribió nada."
            )
            self.overlay.set_pretest_badge("Referencia neutral incompatible", recognized=False)
            return

        if st.phase == PreTestPhase.WAITING_GESTURE and st.current_button is not None:
            self.failure_options_panel.hide()
            self.right_scroll.hide()
            self.neutral_recovery_panel.hide()
            self.btn_skip_attempt.show()
            self.top_left_indicator.setStyleSheet(
                "QFrame { background-color: #161a22; border: 2px solid #0a84ff; border-radius: 12px; }"
            )
            self.lbl_top_left_button.setText(f"Botón: {st.current_button}")
            self.lbl_top_left_button.setStyleSheet(
                "font-size: 15px; font-weight: 800; color: #0a84ff; border: none;"
            )
            self.lbl_top_left_label.setText(f"Etiqueta: «{st.current_label}»")
            self.target_card.setStyleSheet("")
            self.lbl_step.setText(
                f"Botón {st.step_index + 1} de {st.total_steps} — Intento "
                f"{min(st.attempts_used + 1, st.max_attempts)}/{st.max_attempts}"
            )
            self.lbl_target_button.setText(st.current_button)
            self.lbl_target_button.setStyleSheet("font-size: 28px; font-weight: 800; color: #0a84ff;")
            self.lbl_target_label.setText(f"Tu gesto: «{st.current_label}»")
            pct = int(
                max(0.0, min(1.0, st.remaining_s / max(0.1, self.controller.config.attempt_timeout_s)))
                * 100
            )
            self.progress_time.setValue(pct)
            self.progress_time.setFormat(f"Tiempo restante: {st.remaining_s:.1f} s")
            self.overlay.set_pretest_badge(
                f"{st.current_button}: {st.current_label}", recognized=False
            )
            return

        if st.phase == PreTestPhase.RECOGNIZED_FLASH and st.current_button is not None:
            # R8.9 [C]: botón en verde + «¡Reconocido!»
            self.top_left_indicator.setStyleSheet(
                "QFrame { background-color: #0e2416; border: 2px solid #30d158; border-radius: 12px; }"
            )
            self.lbl_top_left_button.setText(f"¡Reconocido! — {st.current_button}")
            self.lbl_top_left_button.setStyleSheet(
                "font-size: 15px; font-weight: 800; color: #30d158; border: none;"
            )
            self.lbl_top_left_label.setText(f"Etiqueta: «{st.current_label}»")
            self.target_card.setStyleSheet(
                "QFrame[card='true'] { background-color: #0e2416; border: 1.5px solid #30d158; border-radius: 14px; }"
            )
            self.lbl_target_button.setText(f"¡Reconocido! — {st.current_button}")
            self.lbl_target_button.setStyleSheet("font-size: 26px; font-weight: 800; color: #30d158;")
            self.lbl_target_label.setText(f"Gesto «{st.current_label}» verificado correctamente.")
            self.progress_time.setValue(100)
            self.progress_time.setFormat("¡Reconocido!")
            self.overlay.set_pretest_badge(f"¡Reconocido! {st.current_button}", recognized=True)
            return

        if st.phase == PreTestPhase.APPROVED:
            # R8.7 [C]: Sin pantalla de resumen final -> aprobar e ir directo al juego
            self.approved = True
            self._disconnect_vision()
            self.accept()
            return

        if st.phase == PreTestPhase.FAILED:
            # Pausar la prueba sin bloquear al usuario ni obligarlo a cambiar de configuración
            self._tick_timer.stop()
            self.vision.set_recognition_enabled(False)

            self.failed_button = st.failed_button
            self.top_left_indicator.setStyleSheet(
                "QFrame { background-color: #291214; border: 2px solid #ff453a; border-radius: 12px; }"
            )
            self.lbl_top_left_button.setText(f"Prueba pausada — {st.failed_button}")
            self.lbl_top_left_button.setStyleSheet(
                "font-size: 15px; font-weight: 800; color: #ff453a; border: none;"
            )
            self.lbl_top_left_label.setText("2/2 intentos fallidos — Elige una opción")
            self.target_card.setStyleSheet(
                "QFrame[card='true'] { background-color: #291214; border: 1.5px solid #ff453a; border-radius: 14px; }"
            )
            self.lbl_step.setText("Prueba previa pausada (2/2 intentos fallidos)")
            self.lbl_target_button.setText(f"Fallo en: {st.failed_button}")
            self.lbl_target_button.setStyleSheet("font-size: 24px; font-weight: 800; color: #ff453a;")
            self.lbl_target_label.setText(
                f"No se pudo reconocer «{st.failed_button}» tras 2 intentos. "
                "Recomendamos recalibrar o volver a intentarlo."
            )
            self.progress_time.setValue(0)
            self.progress_time.setFormat("Prueba pausada")
            self.btn_skip_attempt.hide()
            self.neutral_recovery_panel.hide()

            # Actualizar textos de la recomendación y juegos afectados para las 4 opciones
            self.lbl_failure_recommendation.setText(
                f"Recomendación: recalibra «{st.failed_button}» o vuelve a intentar la prueba "
                f"con «{self.profile.name}»:"
            )
            if self.assigned_games:
                games_str = ", ".join(self.assigned_games)
                self.lbl_failure_affected_games.setText(
                    f"Juegos de esta consola que usan «{self.profile.name}»: {games_str}."
                )
            else:
                self.lbl_failure_affected_games.setText(
                    f"«{self.profile.name}» es la base actual de esta consola."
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
            self.overlay.set_pretest_badge(f"Pausada: {st.failed_button}", recognized=False)

    # ------------------------------------------------------------------
    # Handlers de las 4 opciones tras fallar 2 intentos + recuperación neutral
    # ------------------------------------------------------------------

    def _on_retry_test(self) -> None:
        """Opción 1: «Volver a intentar prueba» (reinicia intentos con la configuración actual)."""
        self.selected_failure_action = PreTestFailureAction.RETRY_TEST
        self.failed_button = None
        self.failure_options_panel.hide()
        self.right_scroll.hide()
        st = self.controller.retry_test(time.perf_counter())
        self.vision.set_recognition_enabled(True)
        self._tick_timer.start()
        self._render_status(st)

    @property
    def keep_camera_alive(self) -> bool:
        """True cuando el diálogo transfiere el stream activo de VisionService a Calibración."""
        return self._keep_camera_alive

    def _handoff_camera_to_calibration(self) -> None:
        """Cede la sesión activa de VisionService a CalibrationView sin llamar a stop_camera()."""
        self._keep_camera_alive = True
        self.vision.set_sendinput_enabled(False)
        self.vision.set_recognition_enabled(False)
        self._disconnect_vision()
        self.overlay.force_close()

    def _on_recalibrate_single(self) -> None:
        """Opción 2: «Recalibrar solo este botón (actualizar actual)»."""
        self.selected_failure_action = PreTestFailureAction.RECALIBRATE_BUTTON_UPDATE
        btn = self.failed_button
        self._handoff_camera_to_calibration()
        self.reject()
        if btn:
            self.recalibrate_button_chosen.emit(btn)

    def _on_recalibrate_new_version(self) -> None:
        """Opción 3: «Guardar cambio como una nueva versión»."""
        self.selected_failure_action = PreTestFailureAction.RECALIBRATE_BUTTON_NEW_VERSION
        btn = self.failed_button
        self._handoff_camera_to_calibration()
        self.reject()
        if btn:
            self.recalibrate_button_new_version_chosen.emit(btn)

    def _on_recalibrate_full(self) -> None:
        """Opción 4: «Recalibrar configuración completa»."""
        self.selected_failure_action = PreTestFailureAction.RECALIBRATE_FULL
        self._handoff_camera_to_calibration()
        self.reject()
        self.recalibrate_full_profile_requested.emit()

    def _on_recalibrate_new(self) -> None:
        self._handoff_camera_to_calibration()
        self.reject()
        self.recalibrate_new_profile_requested.emit()

    def _on_choose_other(self) -> None:
        self._disconnect_vision()
        self.overlay.force_close()
        self.reject()
        self.choose_other_profile_requested.emit()

    def reject(self) -> None:
        self._disconnect_vision()
        if not self.approved:
            self.overlay.force_close()
        super().reject()
