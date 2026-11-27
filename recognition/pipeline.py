"""Captura de cámara y MediaPipe Face Landmarker (LIVE_STREAM) en hilo dedicado.

Reglas cubiertas:
- C1 / C3: Cámara a 640×480 con límite de 20 fps (configurable 15–30, DP-04),
  hilo dedicado y cola acotada que descarta fotogramas antiguos para no acumular latencia.
- R6.1 / R6.2 [P]: MediaPipe Face Landmarker aislado tras la interfaz `FaceProvider`.
- R10.20 [C]: Vista de cámara 100 % local; nunca se guarda ni transmite vídeo.
"""

from __future__ import annotations

import concurrent.futures
import platform
import queue
import threading
import time
import urllib.request
from concurrent.futures.process import ProcessPoolExecutor as _ProcessPoolExecutor
from concurrent.futures.thread import ThreadPoolExecutor as _ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from core.paths import get_model_path

from .interfaces import FaceObservation, FaceProvider


def ensure_mediapipe_runtime_ready() -> None:
    """Resuelve lazy_imports de Python 3.15 antes de inicializar MediaPipe.

    En Python 3.15, `concurrent.futures.ThreadPoolExecutor` usa PEP 810 `lazy_import`;
    con ciertos hooks de importación externos, el acceso diferido desde
    `mediapipe.tasks.python.core.serial_dispatcher` puede devolver un objeto `lazy_import`
    no invocable. Enlazar las clases reales explícitamente en el hilo principal evita
    `TypeError: 'lazy_import' object is not callable`.
    """
    if not callable(getattr(concurrent.futures, "ThreadPoolExecutor", None)):
        concurrent.futures.ThreadPoolExecutor = _ThreadPoolExecutor  # type: ignore[assignment]
    if not callable(getattr(concurrent.futures, "ProcessPoolExecutor", None)):
        concurrent.futures.ProcessPoolExecutor = _ProcessPoolExecutor  # type: ignore[assignment]
    # Asegurar referencias de MediaPipe Tasks resueltas en el hilo principal
    _ = (
        BaseOptions,
        vision.FaceLandmarker,
        vision.FaceLandmarkerOptions,
        vision.RunningMode,
    )


# Resolver de inmediato al importar el módulo
ensure_mediapipe_runtime_ready()

DEFAULT_MODEL_PATH = get_model_path()
OFFICIAL_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/latest/face_landmarker.task"
)


@dataclass
class CaptureConfig:
    """Configuración del hilo de captura e inferencia (DP-04, C3)."""

    camera_index: int = 0
    width: int = 640
    height: int = 480
    target_fps: int = 20  # Configurable 15–30 fps (DP-04)
    model_path: Path = DEFAULT_MODEL_PATH
    mirror_frame: bool = True  # Vista espejo natural para el jugador
    include_frame: bool = True  # Adjuntar fotograma BGR para vista previa local
    min_face_detection_confidence: float = 0.5
    min_face_presence_confidence: float = 0.5
    min_tracking_confidence: float = 0.5
    queue_maxsize: int = 1  # Cola acotada: descarta fotogramas viejos (C1, C3)
    open_retries: int = 3  # Reintentos cortos si el dispositivo estuvo ocupado tras stop()
    open_retry_delay_s: float = 0.15  # 150 ms entre reintentos de apertura de VideoCapture

    def __post_init__(self) -> None:
        if not (15 <= self.target_fps <= 30):
            raise ValueError(
                f"target_fps={self.target_fps} fuera del rango permitido [15, 30] (DP-04)."
            )
        if self.queue_maxsize < 1:
            raise ValueError("queue_maxsize debe ser >= 1.")


def ensure_face_landmarker_model(
    model_path: Path = DEFAULT_MODEL_PATH, allow_download: bool = False
) -> Path:
    """Verifica que el modelo `face_landmarker.task` exista localmente (R1.1 offline).

    Solo intenta descarga si `allow_download=True` y el archivo no existe todavía.
    """
    path = Path(model_path)
    if path.exists() and path.stat().st_size > 0:
        return path
    if not allow_download:
        raise FileNotFoundError(
            f"Modelo MediaPipe no encontrado en '{path}'. "
            "Descarga 'face_landmarker.task' en data/models/ para operar sin conexión."
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".task.tmp")
    urllib.request.urlretrieve(OFFICIAL_MODEL_URL, tmp)
    tmp.replace(path)
    return path


class MediaPipeFaceProvider(FaceProvider):
    """Proveedor de landmarks faciales usando MediaPipe Face Landmarker (`LIVE_STREAM`).

    Arquitectura interna:
    - Hilo dedicado captura de OpenCV a 640×480 con pacing a `target_fps` (20 fps).
    - Envía cada fotograma a MediaPipe mediante `detect_async` (modo `LIVE_STREAM`).
    - El callback de MediaPipe empaqueta `FaceObservation` y la publica en una cola
      acotada (`maxsize=1`), descartando cualquier observación previa no consumida
      para garantizar latencia mínima sin acumulación (C1, C3).
    """

    def __init__(self, config: Optional[CaptureConfig] = None) -> None:
        self.config = config or CaptureConfig()
        self._running = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._capture: Optional[cv2.VideoCapture] = None
        self._landmarker: Optional[vision.FaceLandmarker] = None

        # Cola acotada para observaciones recientes (nunca acumula latencia)
        self._obs_queue: queue.Queue[FaceObservation] = queue.Queue(
            maxsize=self.config.queue_maxsize
        )
        self._state_lock = threading.Lock()
        self._latest_obs: Optional[FaceObservation] = None

        # Registro ligero para medir latencia de inferencia y asociar el fotograma
        self._pending_meta: dict[int, tuple[float, Optional[np.ndarray], int, int]] = {}
        self._fps_ema: float = 0.0
        self._last_result_perf: Optional[float] = None
        self._last_sent_ts_ms: int = 0
        self._in_flight: int = 0

    def start(self) -> None:
        """Abre la cámara, crea FaceLandmarker LIVE_STREAM e inicia el hilo dedicado."""
        if self._running.is_set():
            return

        # Garantizar resolución de lazy_import en el hilo principal antes de crear FaceLandmarker
        ensure_mediapipe_runtime_ready()

        model_path = ensure_face_landmarker_model(self.config.model_path, allow_download=False)
        model_bytes = model_path.read_bytes()

        cap = self._open_camera(self.config.camera_index)
        if cap is None or not cap.isOpened():
            raise RuntimeError(
                f"No se pudo abrir la cámara (índice {self.config.camera_index}). "
                "Verifica que esté conectada y con permisos habilitados (B5.2)."
            )

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.config.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.config.height)
        cap.set(cv2.CAP_PROP_FPS, self.config.target_fps)
        # Reducir buffer interno de OpenCV al mínimo posible para bajar latencia
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        options = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_buffer=model_bytes),
            running_mode=vision.RunningMode.LIVE_STREAM,
            num_faces=1,
            min_face_detection_confidence=self.config.min_face_detection_confidence,
            min_face_presence_confidence=self.config.min_face_presence_confidence,
            min_tracking_confidence=self.config.min_tracking_confidence,
            output_face_blendshapes=True,
            output_facial_transformation_matrixes=True,
            result_callback=self._on_landmarker_result,
        )
        self._landmarker = vision.FaceLandmarker.create_from_options(options)
        self._capture = cap

        with self._state_lock:
            self._pending_meta.clear()
            self._latest_obs = None
            self._fps_ema = 0.0
            self._last_result_perf = None
            self._last_sent_ts_ms = 0
            self._in_flight = 0

        self._running.set()
        self._thread = threading.Thread(
            target=self._capture_loop,
            name="MOVA-FaceProvider",
            daemon=True,
        )
        self._thread.start()

    @property
    def capture_thread(self) -> Optional[threading.Thread]:
        """Devuelve el hilo daemon de captura actual (útil para diagnóstico y pruebas)."""
        return self._thread

    def stop(self, wait_timeout_s: float = 1.5) -> None:
        """Detiene síncronamente el hilo daemon y garantiza `cap.release()` antes de retornar."""
        self._running.clear()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=max(0.1, float(wait_timeout_s)))
        self._thread = None

        # Liberar VideoCapture primero para soltar el handle DirectShow de Windows de inmediato
        cap = self._capture
        self._capture = None
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass

        landmarker = self._landmarker
        self._landmarker = None
        if landmarker is not None:
            try:
                landmarker.close()
            except Exception:
                pass

        with self._state_lock:
            self._pending_meta.clear()
            self._in_flight = 0

    def is_running(self) -> bool:
        return self._running.is_set()

    def get_latest(self, timeout_s: Optional[float] = None) -> Optional[FaceObservation]:
        """Obtiene la observación más reciente de la cola acotada."""
        if timeout_s is not None and timeout_s > 0.0:
            try:
                obs = self._obs_queue.get(timeout=timeout_s)
                # Vaciar si llegó uno aún más nuevo mientras despertaba
                while True:
                    try:
                        obs = self._obs_queue.get_nowait()
                    except queue.Empty:
                        return obs
            except queue.Empty:
                with self._state_lock:
                    return self._latest_obs
        else:
            latest: Optional[FaceObservation] = None
            while True:
                try:
                    latest = self._obs_queue.get_nowait()
                except queue.Empty:
                    break
            if latest is not None:
                return latest
            with self._state_lock:
                return self._latest_obs

    def _open_camera(self, index: int) -> Optional[cv2.VideoCapture]:
        """Abre la cámara con fallback `CAP_DSHOW -> CAP_MSMF -> default` validando entrega de frames.

        En Windows algunos controladores DirectShow devuelven `isOpened() == True` pero `read() == (False, None)`.
        Si un backend abre pero no entrega un fotograma válido tras unos pocos intentos cortos de calentamiento,
        se libera inmediatamente y se continúa al siguiente backend (`CAP_MSMF` / `default`).
        """
        retries = max(0, int(self.config.open_retries))
        delay_s = max(0.0, float(self.config.open_retry_delay_s))

        if platform.system() == "Windows":
            backends: tuple[Optional[int], ...] = (
                cv2.CAP_DSHOW,
                cv2.CAP_MSMF,
                None,
            )
        else:
            backends = (None,)

        for attempt in range(retries + 1):
            for backend in backends:
                cap: Optional[cv2.VideoCapture] = None
                try:
                    cap = (
                        cv2.VideoCapture(index, backend)
                        if backend is not None
                        else cv2.VideoCapture(index)
                    )
                    if cap is not None and cap.isOpened():
                        if hasattr(cap, "read") and callable(cap.read):
                            if hasattr(cap, "set"):
                                try:
                                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.config.width)
                                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.config.height)
                                    cap.set(cv2.CAP_PROP_FPS, self.config.target_fps)
                                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                                except Exception:
                                    pass
                            frame_ok = False
                            for _ in range(4):
                                ok, frame = cap.read()
                                if ok and frame is not None and getattr(frame, "size", 0) > 0:
                                    frame_ok = True
                                    break
                                time.sleep(0.03)
                            if frame_ok:
                                return cap
                        else:
                            # Compatibilidad con mocks mínimos en pruebas unitarias sin método read()
                            return cap
                except Exception:
                    pass
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
            if attempt < retries and delay_s > 0.0:
                time.sleep(delay_s)
        return None

    def _publish_observation(self, obs: FaceObservation) -> None:
        with self._state_lock:
            self._latest_obs = obs
        # Política drop-oldest en cola acotada: nunca acumular fotogramas viejos
        while True:
            try:
                self._obs_queue.put_nowait(obs)
                break
            except queue.Full:
                try:
                    self._obs_queue.get_nowait()
                except queue.Empty:
                    break

    def _capture_loop(self) -> None:
        frame_interval = 1.0 / float(self.config.target_fps)
        next_frame_due = time.perf_counter()
        loop_start = next_frame_due
        consecutive_failures = 0

        while self._running.is_set():
            cap = self._capture
            landmarker = self._landmarker
            if cap is None or landmarker is None:
                break

            now = time.perf_counter()
            sleep_s = next_frame_due - now
            if sleep_s > 0.001:
                time.sleep(min(sleep_s, frame_interval))
                continue

            # Reajustar reloj para no acumular "bursts" si un frame tardó de más
            next_frame_due = max(now + frame_interval, next_frame_due + frame_interval)

            ok, frame_bgr = cap.read()
            if not self._running.is_set():
                break
            if not ok or frame_bgr is None:
                consecutive_failures += 1
                # Dar margen breve de calentamiento al sensor tras abrir DirectShow (0.6 s / 10 fallos)
                if consecutive_failures >= 10 and (time.perf_counter() - loop_start) >= 0.6:
                    # Emitir pérdida de cámara/rostro para liberar teclas (R9.4, R10.19)
                    ts_ms = int(time.perf_counter() * 1000)
                    self._publish_observation(
                        FaceObservation(
                            timestamp_ms=ts_ms,
                            face_detected=False,
                            camera_error="Sin señal de cámara.",
                        )
                    )
                time.sleep(0.02)
                continue

            consecutive_failures = 0

            # Evitar saturar el pipeline asíncrono si aún hay inferencia en vuelo (backpressure)
            with self._state_lock:
                if self._in_flight >= 2:
                    continue

            if frame_bgr.shape[1] != self.config.width or frame_bgr.shape[0] != self.config.height:
                frame_bgr = cv2.resize(
                    frame_bgr,
                    (self.config.width, self.config.height),
                    interpolation=cv2.INTER_AREA,
                )

            if self.config.mirror_frame:
                frame_bgr = cv2.flip(frame_bgr, 1)

            frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)

            send_perf = time.perf_counter()
            ts_ms = int(send_perf * 1000)
            with self._state_lock:
                if ts_ms <= self._last_sent_ts_ms:
                    ts_ms = self._last_sent_ts_ms + 1
                self._last_sent_ts_ms = ts_ms
                self._in_flight += 1
                self._pending_meta[ts_ms] = (
                    send_perf,
                    frame_bgr if self.config.include_frame else None,
                    int(frame_bgr.shape[1]),
                    int(frame_bgr.shape[0]),
                )
                # Limpiar metadatos huérfanos si hubiera alguno antiguo
                if len(self._pending_meta) > 8:
                    oldest_key = min(self._pending_meta.keys())
                    self._pending_meta.pop(oldest_key, None)

            try:
                landmarker.detect_async(mp_image, ts_ms)
            except Exception as exc:
                with self._state_lock:
                    self._in_flight = max(0, self._in_flight - 1)
                    self._pending_meta.pop(ts_ms, None)
                self._publish_observation(
                    FaceObservation(
                        timestamp_ms=ts_ms,
                        face_detected=False,
                        camera_error=f"Error de inferencia MediaPipe: {exc}",
                    )
                )

    def _on_landmarker_result(
        self,
        result: vision.FaceLandmarkerResult,
        _output_image: mp.Image,
        timestamp_ms: int,
    ) -> None:
        done_perf = time.perf_counter()
        with self._state_lock:
            self._in_flight = max(0, self._in_flight - 1)
            meta = self._pending_meta.pop(timestamp_ms, None)
            if self._last_result_perf is not None:
                dt = done_perf - self._last_result_perf
                if dt > 1e-4:
                    inst_fps = 1.0 / dt
                    self._fps_ema = (
                        inst_fps
                        if self._fps_ema == 0.0
                        else 0.85 * self._fps_ema + 0.15 * inst_fps
                    )
            self._last_result_perf = done_perf
            fps_now = self._fps_ema

        if meta is not None:
            send_perf, frame_bgr, width, height = meta
            latency_ms = (done_perf - send_perf) * 1000.0
        else:
            frame_bgr = None
            width = self.config.width
            height = self.config.height
            latency_ms = 0.0

        face_detected = bool(result.face_landmarks)
        landmarks_arr: Optional[np.ndarray] = None
        transform_mat: Optional[np.ndarray] = None
        blendshapes_map: Optional[dict[str, float]] = None

        if face_detected:
            lm_list = result.face_landmarks[0]
            landmarks_arr = np.array(
                [[lm.x, lm.y, lm.z] for lm in lm_list], dtype=np.float64
            )
            if result.facial_transformation_matrixes:
                transform_mat = np.asarray(
                    result.facial_transformation_matrixes[0], dtype=np.float64
                )
            if getattr(result, "face_blendshapes", None):
                blendshapes_map = {
                    str(cat.category_name): float(cat.score)
                    for cat in result.face_blendshapes[0]
                }

        obs = FaceObservation(
            timestamp_ms=timestamp_ms,
            face_detected=face_detected,
            landmarks=landmarks_arr,
            transformation_matrix=transform_mat,
            blendshapes=blendshapes_map,
            frame_width=width,
            frame_height=height,
            frame_bgr=frame_bgr,
            capture_fps=fps_now,
            inference_latency_ms=latency_ms,
        )
        self._publish_observation(obs)

    def __enter__(self) -> "MediaPipeFaceProvider":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()
