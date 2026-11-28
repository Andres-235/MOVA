"""Puente de UI hacia el motor desacoplado de reconocimiento e inyección (Parte C1).

Reglas de desacoplamiento:
- `recognition/` e `input/` NO importan nada de PySide6 ni `ui/`.
- El hilo de captura/MediaPipe corre dentro de `MediaPipeFaceProvider` con cola acotada.
- Este servicio únicamente consume `FaceObservation` mediante `QTimer` sin bloquear la UI.
"""

from __future__ import annotations

import platform
import time
from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

from catalog.consolas import CONTROL_PROTOTIPO, get_controller_profile
from input.interfaces import InputSink
from input.manager import ActionManager, ActionManagerConfig, ActionState
from input.sendinput_sink import DEFAULT_BUTTON_KEY_MAP, DryRunInputSink, SendInputSink
from recognition.classifier import ClassifierConfig, IndependentButtonKNN
from recognition.features import GeometricFeatureExtractor
from recognition.interfaces import FaceObservation, FaceProvider
from recognition.pipeline import (
    CaptureConfig,
    MediaPipeFaceProvider,
    ensure_mediapipe_runtime_ready,
)
from recognition.quality import (
    ImageQualityConfig,
    ImageQualityResult,
    evaluate_frame_quality,
    make_quality_config,
)
from recognition.storage import (
    CalibrationProfile,
    build_button_entry,
    is_profile_feature_compatible,
)


class VisionService(QObject):
    """Gestiona la cámara, el clasificador KNN por botón y el ActionManager para la UI."""

    observation_ready = Signal(object)       # FaceObservation
    quality_updated = Signal(object)         # ImageQualityResult
    action_state_updated = Signal(object)    # ActionState
    raw_features_ready = Signal(object, object)  # (FaceObservation, Optional[np.ndarray])
    camera_ready = Signal()
    camera_error = Signal(str)

    def __init__(
        self,
        camera_index: int = 0,
        fps: int = 20,
        provider_factory=None,
        use_real_sendinput: bool = True,
        open_retries: int = 3,
        open_retry_delay_s: float = 0.15,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.camera_index = camera_index
        self.fps = fps
        self._provider_factory = provider_factory
        self._open_retries = max(0, int(open_retries))
        self._open_retry_delay_s = max(0.0, float(open_retry_delay_s))
        self._provider: Optional[FaceProvider] = None
        self._extractor = GeometricFeatureExtractor()
        self._classifier = IndependentButtonKNN()

        key_map = dict(DEFAULT_BUTTON_KEY_MAP)
        key_map.update(CONTROL_PROTOTIPO.default_key_map)
        if use_real_sendinput and platform.system() == "Windows":
            self._sink: InputSink = SendInputSink(key_map=key_map, enabled=False)
        else:
            self._sink = DryRunInputSink(key_map=key_map)

        self._manager = ActionManager(
            sink=self._sink,
            config=ActionManagerConfig(
                sensitivity_threshold=0.55,
                debounce_frames=3,
                hold_confirm_ms=600,
                max_simultaneous=3,
                pause_button=CONTROL_PROTOTIPO.pause_button,
            ),
        )

        self._profile: Optional[CalibrationProfile] = None
        self._profile_path: Optional[Path] = None
        self._neutral_arr: Optional[np.ndarray] = None
        self._recognition_enabled: bool = False
        self._last_ts: int = -1
        self._last_frame_perf: float = 0.0
        self._camera_started_perf: float = 0.0
        self._last_frame_resolution: tuple[int, int] = (640, 480)
        self._last_quality: Optional[ImageQualityResult] = None
        self._last_camera_error: Optional[str] = None
        self._laptop_camera_mode: bool = True
        self._quality_config: ImageQualityConfig = make_quality_config(laptop_mode=True)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(25)  # ~40 Hz polling sobre cola non-blocking
        self._poll_timer.timeout.connect(self._poll_once)

    @property
    def manager(self) -> ActionManager:
        return self._manager

    @property
    def sink(self) -> InputSink:
        return self._sink

    @property
    def classifier(self) -> IndependentButtonKNN:
        return self._classifier

    @property
    def extractor(self) -> GeometricFeatureExtractor:
        return self._extractor

    @property
    def active_profile(self) -> Optional[CalibrationProfile]:
        return self._profile

    @property
    def active_profile_path(self) -> Optional[Path]:
        return self._profile_path

    @property
    def last_quality(self) -> Optional[ImageQualityResult]:
        return self._last_quality

    @property
    def laptop_camera_mode(self) -> bool:
        return self._laptop_camera_mode

    @property
    def quality_config(self) -> ImageQualityConfig:
        return self._quality_config

    def set_laptop_camera_mode(self, enabled: bool) -> ImageQualityConfig:
        """Alterna entre modo portátil (nitidez mín. 5.0) y modo estricto (25.0) (R6.11)."""
        self._laptop_camera_mode = bool(enabled)
        self._quality_config = make_quality_config(laptop_mode=self._laptop_camera_mode)
        return self._quality_config

    def set_quality_config(self, config: ImageQualityConfig) -> None:
        self._quality_config = config

    def is_running(self) -> bool:
        return self._provider is not None and self._provider.is_running()

    @property
    def capture_thread(self):
        """Hilo daemon de captura del proveedor activo (si aplica)."""
        return getattr(self._provider, "capture_thread", None) if self._provider is not None else None

    def has_recent_frames(self, max_age_s: float = 1.0) -> bool:
        """Indica si el hilo de cámara está activo y entregando frames recientes (< 1.0 s)."""
        if not self.is_running():
            return False
        now = time.perf_counter()
        if self._last_frame_perf > 0.0:
            return (now - self._last_frame_perf) < max_age_s
        return self._camera_started_perf > 0.0 and (now - self._camera_started_perf) < max_age_s

    @property
    def last_frame_resolution(self) -> tuple[int, int]:
        return self._last_frame_resolution

    def load_profile(
        self, profile: CalibrationProfile, path: Optional[Path] = None
    ) -> None:
        """Carga un perfil de calibración en el clasificador y ActionManager."""
        if not is_profile_feature_compatible(profile):
            raise ValueError(
                f"El perfil '{profile.name}' tiene un formato antiguo de características "
                "y necesita recalibrarse."
            )
        self._profile = profile
        self._profile_path = path
        self._neutral_arr = profile.neutral.as_array()
        self._classifier = IndependentButtonKNN(
            ClassifierConfig(deadzone_radius=profile.deadzone_radius)
        )
        self._classifier.load_configuration(profile.buttons)
        self._manager.config.sensitivity_threshold = profile.sensitivity
        self._manager.config.debounce_frames = profile.debounce_frames
        self._manager.config.hold_confirm_ms = profile.hold_confirm_ms
        try:
            ctrl = get_controller_profile(profile.console)
            self._manager.config.pause_button = ctrl.pause_button
            self.set_console_key_map(ctrl.id)
        except KeyError:
            self._manager.config.pause_button = CONTROL_PROTOTIPO.pause_button
        self._manager.release_all()

    def clear_profile(self) -> None:
        """Descarga el perfil activo del clasificador para evitar evaluar botones de otra consola."""
        self._profile = None
        self._profile_path = None
        self._neutral_arr = None
        self._classifier = IndependentButtonKNN()
        self._recognition_enabled = False
        self._manager.release_all()

    def set_console_key_map(self, console_id: str) -> None:
        """Ajusta el mapa lógico -> tecla del `InputSink` para la consola activa."""
        try:
            ctrl = get_controller_profile(console_id)
            merged = dict(DEFAULT_BUTTON_KEY_MAP)
            merged.update(ctrl.default_key_map)
            if hasattr(self._sink, "set_key_map"):
                self._sink.set_key_map(merged)  # type: ignore[attr-defined]
        except KeyError:
            pass

    def reload_single_button(
        self, button_name: str, samples: list[list[float]], label: str
    ) -> float:
        """Recarga inmediatamente un único botón en el clasificador (R4.22, C4 #7)."""
        t0 = time.perf_counter()
        self._classifier.update_button(button_name, samples, label=label)
        if self._profile is not None:
            self._profile.buttons[button_name] = build_button_entry(
                samples, label, button_name=button_name
            )
        return (time.perf_counter() - t0) * 1000.0

    def set_sensitivity(self, threshold: float) -> None:
        clamped = max(0.15, min(0.95, float(threshold)))
        self._manager.config.sensitivity_threshold = clamped
        if self._profile is not None:
            self._profile.sensitivity = clamped

    def set_recognition_enabled(self, enabled: bool) -> None:
        self._recognition_enabled = bool(enabled)
        if not self._recognition_enabled:
            self._manager.release_all()

    def set_sendinput_enabled(self, enabled: bool) -> None:
        """Activa o desactiva la inyección real al SO (al desactivar libera teclas)."""
        if not enabled:
            self._manager.release_all()
        if isinstance(self._sink, SendInputSink):
            self._sink.set_enabled(bool(enabled))

    def set_game_paused(self, paused: bool) -> None:
        """Notifica pausa de partida al ActionManager (R10.17: solo Start actúa)."""
        self._manager.set_paused(paused)

    def release_all_inputs(self) -> None:
        self._manager.release_all()

    def _stop_provider_only(self, wait_timeout_s: float = 1.5) -> None:
        """Detiene el proveedor actual de forma síncrona garantizando la liberación de VideoCapture."""
        provider = self._provider
        self._provider = None
        if provider is not None:
            try:
                provider.stop(wait_timeout_s=wait_timeout_s)  # type: ignore[call-arg]
            except TypeError:
                try:
                    provider.stop()
                except Exception:
                    pass
            except Exception:
                pass
        self._last_frame_perf = 0.0
        self._camera_started_perf = 0.0

    def enter_standby(self, *, release_camera: bool = False) -> None:
        """Pausa reconocimiento e inyección sin abrir la cámara si está apagada.

        Si `release_camera=True` (p. ej. al navegar a pestañas pasivas sin cámara),
        libera `VideoCapture` cuando estaba abierto para apagar el LED.
        """
        self.set_sendinput_enabled(False)
        self.set_recognition_enabled(False)
        self._manager.release_all()
        if not self.is_running():
            self._poll_timer.stop()
            return
        if release_camera:
            self.stop_camera(wait_timeout_s=1.0)

    def release_for_passive_view(self, wait_timeout_s: float = 1.0) -> None:
        """Asegura que `VideoCapture` permanezca cerrado en pestañas pasivas (sin LED fantasma)."""
        self.set_sendinput_enabled(False)
        self.set_recognition_enabled(False)
        self._manager.release_all()
        if self.is_running():
            self.stop_camera(wait_timeout_s=wait_timeout_s)
        else:
            self._poll_timer.stop()

    def start_camera(
        self,
        sendinput_enabled: Optional[bool] = None,
        recognition_enabled: Optional[bool] = None,
    ) -> bool:
        """Inicia o reutiliza la sesión única persistente de cámara sin cerrar ni reabrir VideoCapture.

        - Si `self.is_running()` ya es True, NUNCA detiene ni recrea `MediaPipeFaceProvider`:
          únicamente actualiza los flags `sendinput_enabled` y `recognition_enabled` en caliente
          y emite `camera_ready`.
        - Si el dispositivo estuvo ocupado brevemente tras un `stop_camera()` explícito, aplica
          3 reintentos cortos (150 ms) antes de reportar `"Sin señal de cámara"`.
        """
        if sendinput_enabled is not None:
            self.set_sendinput_enabled(sendinput_enabled)
        if recognition_enabled is not None:
            self.set_recognition_enabled(recognition_enabled)

        # Limpiar cualquier error de cámara previo al iniciar o reactivar la sesión
        self._last_camera_error = None

        # Sesión única persistente: jamás reabrir ni recrear si el proveedor ya está activo
        if self.is_running():
            # Reiniciar _last_ts para que nuevos suscriptores (p. ej. PreTestDialog) reciban frames de inmediato
            self._last_ts = -1
            if not self._poll_timer.isActive():
                self._poll_timer.start()
            self.camera_ready.emit()
            return True

        # Solo limpiar si existiera un proveedor ya detenido (not is_running())
        if self._provider is not None:
            self._poll_timer.stop()
            self._stop_provider_only()

        last_error: Optional[Exception] = None
        for attempt in range(self._open_retries + 1):
            provider: Optional[FaceProvider] = None
            try:
                # Resolver posibles lazy_imports en el hilo principal antes de iniciar MediaPipe
                ensure_mediapipe_runtime_ready()
                if self._provider_factory is not None:
                    provider = self._provider_factory()
                else:
                    cfg = CaptureConfig(
                        camera_index=self.camera_index,
                        width=640,
                        height=480,
                        target_fps=self.fps,
                        open_retries=self._open_retries,
                        open_retry_delay_s=self._open_retry_delay_s,
                    )
                    provider = MediaPipeFaceProvider(cfg)
                provider.start()
                self._provider = provider
                self._last_ts = -1
                self._last_frame_perf = 0.0
                self._camera_started_perf = time.perf_counter()
                self._poll_timer.start()
                self.camera_ready.emit()
                return True
            except Exception as exc:
                last_error = exc
                if provider is not None:
                    try:
                        provider.stop()
                    except Exception:
                        pass
                self._provider = None
                if attempt < self._open_retries and self._open_retry_delay_s > 0.0:
                    time.sleep(self._open_retry_delay_s)

        detail = str(last_error) if last_error is not None else "dispositivo ocupado"
        self.camera_error.emit(f"Sin señal de cámara ({detail})")
        return False

    # Alias ergonómico para coordinación unificada entre vistas
    start = start_camera

    def stop_camera(self, wait_timeout_s: float = 1.5) -> None:
        """Detiene síncronamente la cámara y libera todas las entradas y `VideoCapture` (R9.4)."""
        self._poll_timer.stop()
        self._recognition_enabled = False
        self.set_sendinput_enabled(False)
        self._manager.release_all()
        self._stop_provider_only(wait_timeout_s=wait_timeout_s)

    stop = stop_camera

    def _poll_once(self) -> None:
        if self._provider is None or not self.is_running():
            self._poll_timer.stop()
            return
        obs = self._provider.get_latest(timeout_s=0.0)
        if obs is None or obs.timestamp_ms == self._last_ts:
            return
        self._last_ts = obs.timestamp_ms

        if obs.camera_error:
            if not self.is_running():
                return
            self._last_camera_error = obs.camera_error
            self._manager.release_all()
            self.camera_error.emit(obs.camera_error)
            return

        if obs.frame_bgr is not None or obs.face_detected:
            self._last_frame_perf = time.perf_counter()
            if obs.frame_width > 0 and obs.frame_height > 0:
                self._last_frame_resolution = (int(obs.frame_width), int(obs.frame_height))
            if self._last_camera_error is not None:
                self._last_camera_error = None
                self.camera_ready.emit()

        if obs.frame_bgr is not None:
            qres = evaluate_frame_quality(obs.frame_bgr, config=self._quality_config)
            self._last_quality = qres
            self.quality_updated.emit(qres)

        raw_vec: Optional[np.ndarray] = None
        if obs.face_detected and obs.landmarks is not None:
            raw_vec = self._extractor.extract_raw(
                obs.landmarks,
                frame_width=obs.frame_width,
                frame_height=obs.frame_height,
                transformation_matrix=obs.transformation_matrix,
                blendshapes=obs.blendshapes,
            )

        self.observation_ready.emit(obs)
        self.raw_features_ready.emit(obs, raw_vec)

        if self._recognition_enabled and self._neutral_arr is not None:
            now_ms = int(time.perf_counter() * 1000)
            if obs.face_detected and raw_vec is not None:
                norm_vec = self._extractor.normalize_against_neutral(
                    raw_vec, self._neutral_arr
                )
                cls_res = self._classifier.evaluate(norm_vec)
                state = self._manager.update(cls_res, face_detected=True, now_ms=now_ms)
            else:
                # R9.4 / R10.19: pérdida de rostro libera inmediatamente todas las teclas
                state = self._manager.update(None, face_detected=False, now_ms=now_ms)
            self.action_state_updated.emit(state)
