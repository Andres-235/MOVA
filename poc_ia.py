"""MOVA — Fase 1: Prueba de Concepto Técnica (Parte C4).

Script ejecutable para:
1. Verificar entorno local (Windows 64 bits, CPU, RAM, modelo MediaPipe y cámara).
2. Calibrar la pose neutral (2 s, B4.0) y las 6 entradas del control prototipo
   (Arriba, Abajo, Izquierda, Derecha, A, Start) con 8 muestras × 2 s (R7.1–R7.10).
3. Recalibrar individualmente un botón sobrescribiendo solo su clave JSON y
   midiendo el tiempo de recarga inmediata del clasificador (R4.22, C4 #7).
4. Probar en vivo el reconocimiento independiente por botón (hasta 3 acciones
   simultáneas, R7.12–R7.13), las 3 barreras anti-falsos positivos (A7.16),
   la pulsación mantenida de 600 ms (R7.17, F.4), la liberación inmediata al
   perder el rostro (R9.4, R10.19) y la inyección real con SendInput (R9.12).
"""

from __future__ import annotations

import argparse
import ctypes
import math
import os
import platform
import sys
import time
import unicodedata
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from catalog import CONTROL_PROTOTIPO, validate_gesture_label
from input import (
    ActionManager,
    ActionManagerConfig,
    ActionState,
    DryRunInputSink,
    SendInputSink,
)
from recognition import (
    DEFAULT_CALIBRATIONS_DIR,
    DEFAULT_MODEL_PATH,
    ButtonSampler,
    CalibrationProfile,
    CaptureConfig,
    ClassifierConfig,
    FaceObservation,
    GeometricFeatureExtractor,
    IndependentButtonKNN,
    MediaPipeFaceProvider,
    NeutralCalibrator,
    NeutralCaptureConfig,
    NeutralCapturePhase,
    NeutralReference,
    SampleEvent,
    SamplerPhase,
    SamplingConfig,
    build_button_entry,
    check_neutral_compatibility,
    ensure_face_landmarker_model,
    get_calibration_path,
    list_calibrations,
    load_calibration,
    save_calibration,
    update_single_button_in_file,
)

WINDOW_NAME = "MOVA - Fase 1 PoC (Tecnica)"

# Rectángulo (x1, y1, x2, y2) del botón clickeable "EMPEZAR" en vista de calibración (640x480)
_START_BTN_RECT: tuple[int, int, int, int] = (185, 398, 455, 452)


class _StartButtonTrigger:
    """Controla el botón clickeable EMPEZAR en la ventana OpenCV."""

    def __init__(self, rect: tuple[int, int, int, int] = _START_BTN_RECT) -> None:
        self.rect = rect
        self.clicked: bool = False
        self.hovered: bool = False

    def reset(self) -> None:
        self.clicked = False

    def bind(self, window_name: str) -> None:
        cv2.namedWindow(window_name, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(window_name, self._on_mouse)

    def _on_mouse(self, event: int, x: int, y: int, _flags: int, _param) -> None:
        x1, y1, x2, y2 = self.rect
        inside = x1 <= x <= x2 and y1 <= y <= y2
        self.hovered = inside
        if event == cv2.EVENT_LBUTTONDOWN and inside:
            self.clicked = True

    def draw(self, canvas: np.ndarray, face_detected: bool) -> None:
        x1, y1, x2, y2 = self.rect
        fill = (60, 200, 105) if self.hovered else (42, 168, 88)
        border = (220, 255, 230) if self.hovered else (150, 235, 175)
        cv2.rectangle(canvas, (x1, y1), (x2, y2), fill, -1)
        cv2.rectangle(canvas, (x1, y1), (x2, y2), border, 2)
        cv2.putText(
            canvas,
            "EMPEZAR  [ESPACIO]",
            (x1 + 32, y1 + 35),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.66,
            (15, 20, 18),
            2,
            cv2.LINE_AA,
        )
        # Indicador discreto de presencia de rostro sobre el botón
        face_txt = "ROSTRO DETECTADO: OK" if face_detected else "ROSTRO NO DETECTADO"
        face_col = (80, 235, 125) if face_detected else (70, 95, 245)
        cv2.rectangle(canvas, (205, y1 - 30), (435, y1 - 6), (22, 24, 30), -1)
        cv2.putText(
            canvas,
            face_txt,
            (220, y1 - 13),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            face_col,
            1,
            cv2.LINE_AA,
        )

# Símbolos ASCII seguros para OpenCV Hershey fonts
_CV_SYMBOLS: dict[str, str] = {
    "Arriba": "UP",
    "Abajo": "DN",
    "Izquierda": "LT",
    "Derecha": "RT",
    "A": "A",
    "Start": "ST",
}

# Sugerencias de etiqueta recordatoria (solo sugerencias editables, B5.3 / D-04)
_SUGGESTED_LABELS: dict[str, str] = {
    "Arriba": "Subir cejas",
    "Abajo": "Bajar mirada",
    "Izquierda": "Girar cabeza izquierda",
    "Derecha": "Girar cabeza derecha",
    "A": "Abrir la boca",
    "Start": "Sonreir amplio",
}


def _cv_text(text: str) -> str:
    """Convierte texto UTF-8 a ASCII seguro para `cv2.putText` (evita '?' en tildes)."""
    normalized = unicodedata.normalize("NFKD", text)
    return normalized.encode("ascii", "ignore").decode("ascii")


def _draw_landmarks_overlay(frame: np.ndarray, obs: FaceObservation) -> None:
    """Dibuja puntos clave faciales discretos sobre el fotograma BGR."""
    if not obs.face_detected or obs.landmarks is None:
        return
    h, w = frame.shape[:2]
    # Subconjunto clave (ojos, cejas, nariz, boca, contorno) para vista limpia y ligera
    key_indices = (
        33, 133, 159, 145, 263, 362, 386, 374,
        107, 105, 70, 336, 334, 300,
        1, 168, 61, 291, 13, 14, 0, 17, 10, 152, 234, 454,
    )
    for idx in key_indices:
        if idx < obs.landmarks.shape[0]:
            x = int(obs.landmarks[idx, 0] * w)
            y = int(obs.landmarks[idx, 1] * h)
            cv2.circle(frame, (x, y), 2, (80, 230, 180), -1, cv2.LINE_AA)


def _draw_progress_bar(
    canvas: np.ndarray,
    x: int,
    y: int,
    w: int,
    h: int,
    progress: float,
    color: tuple[int, int, int],
    bg_color: tuple[int, int, int] = (45, 48, 56),
) -> None:
    p = max(0.0, min(1.0, progress))
    cv2.rectangle(canvas, (x, y), (x + w, y + h), bg_color, -1)
    fill_w = int(w * p)
    if fill_w > 0:
        cv2.rectangle(canvas, (x, y), (x + fill_w, y + h), color, -1)
    cv2.rectangle(canvas, (x, y), (x + w, y + h), (110, 115, 130), 1)


def _draw_hold_circle(
    canvas: np.ndarray,
    center: tuple[int, int],
    radius: int,
    progress: float,
    button_name: str,
    duration_ms: int,
    hold_target_ms: int,
) -> None:
    """Dibuja el círculo de carga de pulsación mantenida (F.4: 600 ms)."""
    cx, cy = center
    p = max(0.0, min(1.0, progress))
    confirmed = duration_ms >= hold_target_ms
    ring_color = (80, 235, 120) if confirmed else (60, 200, 255)

    cv2.circle(canvas, (cx, cy), radius, (50, 54, 64), 5, cv2.LINE_AA)
    end_angle = int(360 * p)
    if end_angle > 0:
        cv2.ellipse(
            canvas,
            (cx, cy),
            (radius, radius),
            -90,
            0,
            end_angle,
            ring_color,
            6,
            cv2.LINE_AA,
        )
    sym = _CV_SYMBOLS.get(button_name, button_name[:3])
    cv2.putText(
        canvas,
        _cv_text(sym),
        (cx - 14, cy - 2),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        (245, 245, 245),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        f"{duration_ms}ms",
        (cx - 26, cy + 18),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.45,
        ring_color,
        1,
        cv2.LINE_AA,
    )


def check_environment(camera_index: int = 0) -> None:
    """Comprobación local de hardware, SO, modelo y cámara (C4 #1, R1.3)."""
    print("\n=== VERIFICACIÓN DE ENTORNO LOCAL MOVA (C4 #1) ===")
    sys_name = platform.system()
    release = platform.release()
    version = platform.version()
    arch = platform.machine()
    bits = "64 bits" if ctypes.sizeof(ctypes.c_void_p) == 8 else "32 bits"
    print(f"  Sistema Operativo : {sys_name} {release} ({version}) [{arch}, {bits}]")
    print(f"  Python            : {sys.version.split()[0]}")
    print(f"  CPU (hilos)       : {os.cpu_count()}")

    if sys_name == "Windows":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        mem = MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            total_gb = mem.ullTotalPhys / (1024**3)
            avail_gb = mem.ullAvailPhys / (1024**3)
            print(f"  RAM               : {total_gb:.2f} GB total ({avail_gb:.2f} GB libre)")

        from input.sendinput_sink import INPUT

        print(f"  Win32 SendInput   : OK (sizeof(INPUT) = {ctypes.sizeof(INPUT)} bytes)")

    model_ok = DEFAULT_MODEL_PATH.exists() and DEFAULT_MODEL_PATH.stat().st_size > 0
    print(
        f"  Modelo MediaPipe  : {'OK' if model_ok else 'FALTA'} ({DEFAULT_MODEL_PATH})"
    )

    cap = (
        cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
        if sys_name == "Windows"
        else cv2.VideoCapture(camera_index)
    )
    if cap.isOpened():
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        ok, frame = cap.read()
        actual_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        actual_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()
        print(
            f"  Cámara [{camera_index}]        : "
            f"{'OK' if ok and frame is not None else 'SIN FRAMES'} ({actual_w}x{actual_h})"
        )
    else:
        print(f"  Cámara [{camera_index}]        : NO DISPONIBLE / PERMISO DENEGADO")
    print("=" * 52)


def _prompt_label(button_name: str, default_label: Optional[str] = None) -> str:
    """Solicita una etiqueta válida según B5.3 (máx 30 chars, sin símbolos especiales)."""
    suggestion = default_label or _SUGGESTED_LABELS.get(button_name, f"Gesto {button_name}")
    while True:
        raw = input(
            f"  Etiqueta para '{button_name}' [Enter = '{suggestion}']: "
        ).strip()
        chosen = raw if raw else suggestion
        ok, result = validate_gesture_label(chosen)
        if ok:
            return result
        print(f"    [!] {result}")


def _capture_neutral_interactive(
    provider: MediaPipeFaceProvider,
    extractor: GeometricFeatureExtractor,
) -> Optional[NeutralReference]:
    """Ejecuta la captura obligatoria de pose neutral de 2 segundos (B4.0).

    Incluye estado previo 'Listo para empezar' con vista previa de landmarks para
    evitar capturar antes de que el usuario esté acomodado.
    """
    print("\n--- PASO 1: CAPTURA DE POSE NEUTRAL (2 segundos, B4.0) ---")
    print(
        "Acomódate frente a la cámara en pose neutral y presiona [ESPACIO] "
        "o haz clic en EMPEZAR. (ESC para cancelar)"
    )

    calibrator = NeutralCalibrator(NeutralCaptureConfig(duration_s=2.0))
    status = calibrator.prepare()
    trigger = _StartButtonTrigger()
    trigger.bind(WINDOW_NAME)
    last_ts = -1

    while True:
        obs = provider.get_latest(timeout_s=0.1)
        if obs is None:
            continue

        if obs.timestamp_ms != last_ts:
            last_ts = obs.timestamp_ms
            raw_vec = (
                extractor.extract_raw(
                    obs.landmarks,
                    frame_width=obs.frame_width,
                    frame_height=obs.frame_height,
                    transformation_matrix=obs.transformation_matrix,
                )
                if obs.face_detected and obs.landmarks is not None
                else None
            )
            status = calibrator.feed(
                face_detected=obs.face_detected and raw_vec is not None,
                raw_features=raw_vec,
                now_s=time.perf_counter(),
            )

        frame = (
            obs.frame_bgr.copy()
            if obs.frame_bgr is not None
            else np.zeros((480, 640, 3), dtype=np.uint8)
        )
        _draw_landmarks_overlay(frame, obs)

        # Cabecera visual
        cv2.rectangle(frame, (0, 0), (640, 108), (22, 24, 30), -1)
        if status.phase == NeutralCapturePhase.WAITING_READY:
            cv2.putText(
                frame,
                "PASO 1: POSE NEUTRAL - LISTO PARA EMPEZAR",
                (16, 28),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.60,
                (90, 225, 255),
                2,
                cv2.LINE_AA,
            )
            cv2.putText(
                frame,
                "Acomodate frente a la camara en pose neutral (sin gestos)",
                (16, 58),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.50,
                (235, 240, 245),
                1,
                cv2.LINE_AA,
            )
            cv2.putText(
                frame,
                "y presiona [ESPACIO] o haz clic en EMPEZAR",
                (16, 84),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.50,
                (180, 235, 195),
                1,
                cv2.LINE_AA,
            )
            trigger.draw(frame, face_detected=obs.face_detected)
        else:
            cv2.putText(
                frame,
                "PASO 1: POSE NEUTRAL (2.0 s) - Mira al frente en reposo",
                (16, 28),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.58,
                (240, 240, 240),
                2,
                cv2.LINE_AA,
            )
            bar_color = (
                (70, 210, 120)
                if status.phase == NeutralCapturePhase.COMPLETED
                else (60, 185, 250)
            )
            if status.phase in (
                NeutralCapturePhase.RETRY_NO_FACE,
                NeutralCapturePhase.RETRY_UNSTABLE,
            ):
                bar_color = (60, 90, 240)
            _draw_progress_bar(frame, 16, 46, 608, 22, status.progress, bar_color)
            cv2.putText(
                frame,
                _cv_text(status.message),
                (16, 90),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (210, 220, 230),
                1,
                cv2.LINE_AA,
            )

        cv2.imshow(WINDOW_NAME, frame)
        key = cv2.waitKey(1) & 0xFF
        if key == 27:  # ESC
            return None

        if status.phase == NeutralCapturePhase.WAITING_READY:
            if key == ord(" ") or trigger.clicked:
                trigger.reset()
                calibrator.start()
                print("  [Iniciando] Capturando pose neutral durante 2.0 s...")
        elif status.phase == NeutralCapturePhase.COMPLETED:
            assert status.reference is not None
            print(
                f"  [OK] Pose neutral capturada ({status.reference.sample_count} fotogramas válidos)."
            )
            return status.reference


def _calibrate_button_interactive(
    provider: MediaPipeFaceProvider,
    extractor: GeometricFeatureExtractor,
    neutral_ref: NeutralReference,
    button_name: str,
    label: str,
    sampling_cfg: Optional[SamplingConfig] = None,
) -> Optional[list[list[float]]]:
    """Calibra un único botón (8 muestras × 2 s, R7.1–R7.10) con pausa previa de preparación.

    Espera confirmación ([ESPACIO] o clic en EMPEZAR) antes de la muestra 1/8; entre
    las muestras 1..8 del mismo botón mantiene el flujo continuo con cuenta regresiva.
    """
    print(f"\n--- CALIBRANDO BOTÓN '{button_name}' ({label}) ---")
    print(
        f"Prepárate para el gesto '{button_name} ({label})' y presiona [ESPACIO] "
        "o haz clic en EMPEZAR. (ESC para cancelar)"
    )

    sampler = ButtonSampler(button_name, config=sampling_cfg or SamplingConfig())
    status = sampler.prepare(label=label)
    trigger = _StartButtonTrigger()
    trigger.bind(WINDOW_NAME)
    neutral_arr = neutral_ref.as_array()
    last_ts = -1
    last_event_banner = ""
    last_event_until = 0.0

    while True:
        obs = provider.get_latest(timeout_s=0.1)
        if obs is None:
            continue

        now_s = time.perf_counter()
        if obs.timestamp_ms != last_ts:
            last_ts = obs.timestamp_ms
            norm_vec: Optional[np.ndarray] = None
            if obs.face_detected and obs.landmarks is not None:
                raw_vec = extractor.extract_raw(
                    obs.landmarks,
                    frame_width=obs.frame_width,
                    frame_height=obs.frame_height,
                    transformation_matrix=obs.transformation_matrix,
                )
                if raw_vec is not None:
                    norm_vec = extractor.normalize_against_neutral(raw_vec, neutral_arr)

            status = sampler.feed(
                face_detected=obs.face_detected and norm_vec is not None,
                normalized_features=norm_vec,
                now_s=now_s,
            )

            if status.event != SampleEvent.NONE:
                print(f"  [{status.event.value}] {status.message}")
                last_event_banner = status.message
                last_event_until = now_s + 2.0

        frame = (
            obs.frame_bgr.copy()
            if obs.frame_bgr is not None
            else np.zeros((480, 640, 3), dtype=np.uint8)
        )
        _draw_landmarks_overlay(frame, obs)

        # Panel superior con información de progreso o pausa de preparación
        cv2.rectangle(frame, (0, 0), (640, 128), (22, 24, 30), -1)
        header = f"BOTON: {button_name}  |  Etiqueta: {label}"
        cv2.putText(
            frame,
            _cv_text(header),
            (16, 26),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.58,
            (250, 250, 250),
            2,
            cv2.LINE_AA,
        )

        if status.phase == SamplerPhase.WAITING_READY:
            cv2.putText(
                frame,
                _cv_text(f"Preparate para el gesto '{button_name} ({label})'"),
                (16, 62),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.52,
                (90, 225, 255),
                1,
                cv2.LINE_AA,
            )
            cv2.putText(
                frame,
                "y presiona [ESPACIO] o haz clic en EMPEZAR (8 muestras x 2s)",
                (16, 90),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (180, 235, 195),
                1,
                cv2.LINE_AA,
            )
            cv2.putText(
                frame,
                "Las 8 muestras se tomaran seguidas con cuenta regresiva automatica.",
                (16, 114),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.43,
                (185, 195, 210),
                1,
                cv2.LINE_AA,
            )
            trigger.draw(frame, face_detected=obs.face_detected)
        else:
            stats = (
                f"Muestra: {status.samples_accepted}/{status.samples_required}  |  "
                f"Rechazos: {status.rejections}/{status.max_rejections}  |  "
                f"Invalidaciones (sin rostro): {status.invalidations}"
            )
            cv2.putText(
                frame,
                _cv_text(stats),
                (16, 52),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (190, 210, 230),
                1,
                cv2.LINE_AA,
            )

            # Barra de fase (cuenta regresiva en amarillo, grabando 2 s en verde)
            if status.phase == SamplerPhase.COUNTDOWN:
                bar_color = (50, 200, 255)
                phase_tag = f"CUENTA REGRESIVA ({status.remaining_s:.1f}s)"
            elif status.phase == SamplerPhase.RECORDING:
                bar_color = (70, 230, 120)
                phase_tag = f"GRABANDO MUESTRA {status.current_sample_index}/8 ({status.remaining_s:.1f}s)"
            else:
                bar_color = (80, 240, 140)
                phase_tag = "COMPLETADO"

            _draw_progress_bar(frame, 16, 64, 608, 22, status.phase_progress, bar_color)
            cv2.putText(
                frame,
                _cv_text(phase_tag),
                (24, 80),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.50,
                (15, 18, 22),
                2,
                cv2.LINE_AA,
            )

            msg_to_show = last_event_banner if now_s < last_event_until else status.message
            cv2.putText(
                frame,
                _cv_text(msg_to_show[:82]),
                (16, 112),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (235, 220, 140) if now_s < last_event_until else (210, 215, 225),
                1,
                cv2.LINE_AA,
            )

            # Círculos inferiores representando las 8 muestras
            for i in range(status.samples_required):
                cx = 160 + i * 46
                cy = 448
                done = i < status.samples_accepted
                current = i == status.samples_accepted and status.phase == SamplerPhase.RECORDING
                fill = (70, 220, 110) if done else ((50, 200, 255) if current else (60, 64, 74))
                cv2.circle(frame, (cx, cy), 14, fill, -1, cv2.LINE_AA)
                cv2.putText(
                    frame,
                    str(i + 1),
                    (cx - 5, cy + 5),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.48,
                    (15, 18, 22) if (done or current) else (200, 205, 215),
                    1,
                    cv2.LINE_AA,
                )

        cv2.imshow(WINDOW_NAME, frame)
        key = cv2.waitKey(1) & 0xFF
        if key == 27:  # ESC
            return None

        if status.phase == SamplerPhase.WAITING_READY:
            if key == ord(" ") or trigger.clicked:
                trigger.reset()
                status = sampler.start(time.perf_counter())
                print(
                    f"  [Iniciando] Captura continua de 8 muestras para '{button_name}'..."
                )
        elif status.phase == SamplerPhase.COMPLETED and status.completed_samples is not None:
            return status.completed_samples


def run_full_calibration(
    config_name: Optional[str] = None,
    camera_index: int = 0,
    fps: int = 20,
) -> Optional[Path]:
    """Calibra pose neutral + las 6 entradas del control prototipo y guarda JSON."""
    if not config_name:
        while True:
            entered = input(
                "\nNombre de la configuración (obligatorio, ej. 'prototipo_default'): "
            ).strip()
            if entered:
                config_name = entered
                break
            print("  [!] El nombre de la configuración es obligatorio (R4.3).")

    buttons_to_calibrate = list(CONTROL_PROTOTIPO.button_names)
    print(f"\nControl: {CONTROL_PROTOTIPO.display_name}")
    print(f"Entradas ({len(buttons_to_calibrate)}): {', '.join(buttons_to_calibrate)}")

    # Pedir etiquetas antes de abrir la ventana de cámara para no interrumpir la captura
    labels: dict[str, str] = {}
    print("\nDefine una etiqueta recordatoria por botón (B5.3, máx. 30 caracteres):")
    for btn in buttons_to_calibrate:
        labels[btn] = _prompt_label(btn)

    ensure_face_landmarker_model(DEFAULT_MODEL_PATH, allow_download=False)
    extractor = GeometricFeatureExtractor()
    cap_cfg = CaptureConfig(camera_index=camera_index, width=640, height=480, target_fps=fps)

    with MediaPipeFaceProvider(cap_cfg) as provider:
        try:
            neutral_ref = _capture_neutral_interactive(provider, extractor)
            if neutral_ref is None:
                print("Calibración cancelada en pose neutral.")
                return None

            profile = CalibrationProfile(
                name=config_name,
                console=CONTROL_PROTOTIPO.id,
                neutral=neutral_ref,
                buttons={},
            )

            for btn in buttons_to_calibrate:
                samples = _calibrate_button_interactive(
                    provider=provider,
                    extractor=extractor,
                    neutral_ref=neutral_ref,
                    button_name=btn,
                    label=labels[btn],
                )
                if samples is None:
                    print(f"Calibración cancelada en el botón '{btn}'.")
                    if profile.buttons:
                        partial_path = save_calibration(profile)
                        print(f"Guardado parcial en: {partial_path}")
                        return partial_path
                    return None

                profile.buttons[btn] = build_button_entry(samples, labels[btn])
                # Guardado incremental por botón con pesos de subespacio (R4.22)
                saved_path = save_calibration(profile)
                print(f"  [Guardado] '{btn}' escrito en {saved_path}")

            final_path = save_calibration(profile)
            print(f"\n[ÉXITO] Configuración '{config_name}' guardada en: {final_path}")
            return final_path
        finally:
            cv2.destroyAllWindows()


def run_recalibrate_single_button(
    config_path: Path,
    button_name: Optional[str] = None,
    camera_index: int = 0,
    fps: int = 20,
) -> None:
    """Recalibra un solo botón, sobrescribe solo su clave JSON y mide recarga (R4.22, C4 #7)."""
    profile = load_calibration(config_path)
    classifier = IndependentButtonKNN(
        ClassifierConfig(deadzone_radius=profile.deadzone_radius)
    )
    classifier.load_configuration(profile.buttons)

    if button_name is None:
        print("\nBotones del control prototipo:")
        for idx, btn in enumerate(CONTROL_PROTOTIPO.button_names, start=1):
            cur_lbl = profile.buttons.get(btn, {}).get("label", "(sin calibrar)")
            print(f"  {idx}. {btn} — {cur_lbl}")
        choice = input("Número del botón a recalibrar: ").strip()
        try:
            button_name = CONTROL_PROTOTIPO.button_names[int(choice) - 1]
        except Exception:
            print("Selección inválida.")
            return

    cur_label = profile.buttons.get(button_name, {}).get("label")
    label = _prompt_label(button_name, default_label=cur_label)

    cap_cfg = CaptureConfig(camera_index=camera_index, width=640, height=480, target_fps=fps)
    extractor = GeometricFeatureExtractor()
    with MediaPipeFaceProvider(cap_cfg) as provider:
        try:
            samples = _calibrate_button_interactive(
                provider=provider,
                extractor=extractor,
                neutral_ref=profile.neutral,
                button_name=button_name,
                label=label,
            )
            if samples is None:
                print("Recalibración cancelada.")
                return
        finally:
            cv2.destroyAllWindows()

    # R4.22: sobrescribir únicamente esa clave en disco
    update_single_button_in_file(config_path, button_name, samples, label)

    # C4 #7: medir tiempo de recarga inmediata del clasificador
    t0 = time.perf_counter()
    classifier.update_button(button_name, samples, label=label)
    reload_ms = (time.perf_counter() - t0) * 1000.0
    print(
        f"\n[OK] Botón '{button_name}' actualizado en {config_path} sin tocar los demás botones."
    )
    print(f"[MÉTRICA C4 #7] Recarga inmediata del clasificador: {reload_ms:.3f} ms.")


def _render_live_dashboard(
    frame_bgr: np.ndarray,
    obs: FaceObservation,
    state: ActionState,
    profile: CalibrationProfile,
    manager: ActionManager,
    classifier: IndependentButtonKNN,
    inject_enabled: bool,
    e2e_latency_ms: float,
    key_map: dict[str, str],
) -> np.ndarray:
    """Construye el panel visual de la prueba en vivo (640×480 cámara + 380 px telemetría)."""
    cam = frame_bgr.copy()
    _draw_landmarks_overlay(cam, obs)

    # Indicadores circulares minimalistas en parte superior izquierda (máx. 3, R10.13–R10.15)
    for idx, btn in enumerate(state.active_buttons[:3]):
        cx = 34 + idx * 54
        cy = 34
        cv2.circle(cam, (cx, cy), 22, (25, 28, 34), -1, cv2.LINE_AA)
        cv2.circle(cam, (cx, cy), 22, (235, 240, 245), 2, cv2.LINE_AA)
        sym = _CV_SYMBOLS.get(btn, btn[:2])
        cv2.putText(
            cam,
            _cv_text(sym),
            (cx - 12, cy + 6),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (245, 245, 245),
            2,
            cv2.LINE_AA,
        )

    # Badge de acciones simultáneas (R7.12)
    if len(state.active_buttons) >= 2:
        cv2.rectangle(cam, (420, 12), (628, 44), (30, 130, 75), -1)
        cv2.putText(
            cam,
            f"SIMULTANEAS: {len(state.active_buttons)}/3",
            (432, 34),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (250, 250, 250),
            2,
            cv2.LINE_AA,
        )

    # Círculo de carga de 600 ms para botón A (o cualquier botón mantenido, F.4 / R7.17)
    hold_btn = "A" if "A" in state.active_buttons else (
        state.active_buttons[0] if state.active_buttons else None
    )
    if hold_btn is not None:
        dur = state.hold_durations_ms.get(hold_btn, 0)
        prog = state.hold_progress.get(hold_btn, 0.0)
        _draw_hold_circle(
            cam,
            center=(575, 415),
            radius=44,
            progress=prog,
            button_name=hold_btn,
            duration_ms=dur,
            hold_target_ms=manager.config.hold_confirm_ms,
        )
        if dur >= manager.config.hold_confirm_ms:
            cv2.putText(
                cam,
                f"HOLD {manager.config.hold_confirm_ms}ms OK!",
                (445, 470),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (80, 245, 130),
                2,
                cv2.LINE_AA,
            )

    # Banner de pérdida de rostro (R9.4, R10.19)
    if not state.face_detected:
        cv2.rectangle(cam, (0, 200), (640, 280), (30, 30, 180), -1)
        cv2.putText(
            cam,
            "ROSTRO PERDIDO -> TODAS LAS TECLAS LIBERADAS",
            (55, 248),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.68,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )

    # Panel derecho de telemetría (380 x 480)
    panel_w = 380
    panel = np.full((480, panel_w, 3), (24, 26, 32), dtype=np.uint8)

    y = 24
    cv2.putText(
        panel,
        _cv_text(f"CONFIG: {profile.name}"),
        (14, y),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (240, 240, 245),
        1,
        cv2.LINE_AA,
    )
    y += 22
    inj_txt = "SENDINPUT: ACTIVO (REAL)" if inject_enabled else "SENDINPUT: SIMULACION [K]"
    inj_col = (70, 235, 120) if inject_enabled else (80, 200, 250)
    cv2.putText(
        panel,
        inj_txt,
        (14, y),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.50,
        inj_col,
        1,
        cv2.LINE_AA,
    )
    y += 22
    metrics = f"FPS: {obs.capture_fps:4.1f}  |  Latencia: {e2e_latency_ms:4.1f} ms"
    lat_col = (80, 230, 130) if e2e_latency_ms <= 120.0 else (60, 120, 250)
    cv2.putText(
        panel,
        metrics,
        (14, y),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.48,
        lat_col,
        1,
        cv2.LINE_AA,
    )
    y += 22
    b_txt = (
        f"B1 Deadzone: {classifier.config.deadzone_radius:.2f} "
        f"({'REPOSO' if state.in_deadzone else 'GESTO'})"
    )
    cv2.putText(
        panel,
        b_txt,
        (14, y),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.44,
        (180, 200, 220),
        1,
        cv2.LINE_AA,
    )
    y += 18
    b2_txt = (
        f"B2 Umbral: {manager.config.sensitivity_threshold:.2f}  |  "
        f"B3 Debounce: {manager.config.debounce_frames}f"
    )
    cv2.putText(
        panel,
        b2_txt,
        (14, y),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.44,
        (180, 200, 220),
        1,
        cv2.LINE_AA,
    )
    y += 18
    if state.paused:
        cv2.putText(
            panel,
            "ESTADO: PAUSADO (solo Start activo - R10.17)",
            (14, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.44,
            (70, 180, 255),
            1,
            cv2.LINE_AA,
        )
    y += 14
    cv2.line(panel, (12, y), (panel_w - 12, y), (60, 65, 78), 1)
    y += 20

    # Barras por botón del control prototipo
    for btn in CONTROL_PROTOTIPO.button_names:
        score = state.scores.get(btn, 0.0)
        is_active = btn in state.active_buttons
        dur_ms = state.hold_durations_ms.get(btn, 0)
        key_name = key_map.get(btn, "-")
        label = profile.buttons.get(btn, {}).get("label", "(sin calibrar)")

        header_line = f"{btn} [{key_name}] - {label[:18]}"
        cv2.putText(
            panel,
            _cv_text(header_line),
            (14, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.44,
            (100, 245, 140) if is_active else (210, 215, 225),
            1,
            cv2.LINE_AA,
        )
        y += 6
        bar_col = (70, 235, 120) if is_active else (80, 140, 210)
        _draw_progress_bar(panel, 14, y, 250, 14, score, bar_col)
        # Línea vertical del umbral de Barrera 2
        thresh_x = 14 + int(250 * manager.config.sensitivity_threshold)
        cv2.line(panel, (thresh_x, y - 2), (thresh_x, y + 16), (60, 200, 255), 2)

        info_right = f"{score:.2f} {dur_ms}ms" if is_active else f"{score:.2f}"
        cv2.putText(
            panel,
            info_right,
            (272, y + 12),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.43,
            (100, 245, 140) if is_active else (170, 175, 185),
            1,
            cv2.LINE_AA,
        )
        y += 34

    # Atajos en el pie
    cv2.line(panel, (12, 412), (panel_w - 12, 412), (60, 65, 78), 1)
    footer_lines = (
        "[K] SendInput ON/OFF   [P] Pausa (R10.17)",
        "[+]/[-] Sensibilidad   [1]/[2] Deadzone",
        "[Q/ESC] Salir y liberar todas las teclas",
    )
    fy = 430
    for line in footer_lines:
        cv2.putText(
            panel,
            line,
            (14, fy),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.40,
            (165, 172, 185),
            1,
            cv2.LINE_AA,
        )
        fy += 18

    return np.hstack([cam, panel])


def run_live_test(
    config_path: Path,
    camera_index: int = 0,
    fps: int = 20,
    inject_on_start: bool = False,
    dry_run: bool = False,
) -> None:
    """Ejecuta la prueba en vivo completa (C1: captura -> reconocimiento -> acciones -> SendInput)."""
    profile = load_calibration(config_path)
    key_map = CONTROL_PROTOTIPO.default_key_map

    classifier = IndependentButtonKNN(
        ClassifierConfig(deadzone_radius=profile.deadzone_radius)
    )
    classifier.load_configuration(profile.buttons)

    if dry_run:
        sink = DryRunInputSink(key_map=key_map)
        inject_enabled = False
    else:
        sink = SendInputSink(key_map=key_map, enabled=inject_on_start)
        inject_enabled = inject_on_start

    manager = ActionManager(
        sink=sink,
        config=ActionManagerConfig(
            sensitivity_threshold=profile.sensitivity,
            debounce_frames=profile.debounce_frames,
            hold_confirm_ms=profile.hold_confirm_ms,
            max_simultaneous=3,
            pause_button=CONTROL_PROTOTIPO.pause_button,
        ),
    )

    extractor = GeometricFeatureExtractor()
    neutral_arr = profile.neutral.as_array()
    cap_cfg = CaptureConfig(camera_index=camera_index, width=640, height=480, target_fps=fps)

    print(f"\n=== PRUEBA EN VIVO MOVA — '{profile.name}' ===")
    print(f"Botones cargados: {', '.join(classifier.calibrated_buttons())}")
    print(f"Mapeo SendInput : {key_map}")
    print("Atajos en la ventana: [K] SendInput ON/OFF | [+]/[-] Sensibilidad | [P] Pausa | [Q] Salir")

    neutral_checked = False
    last_ts = -1

    with MediaPipeFaceProvider(cap_cfg) as provider:
        try:
            while True:
                obs = provider.get_latest(timeout_s=0.1)
                if obs is None:
                    continue

                t_proc = time.perf_counter()
                now_ms = int(t_proc * 1000)

                if obs.timestamp_ms != last_ts:
                    last_ts = obs.timestamp_ms
                    if obs.face_detected and obs.landmarks is not None:
                        raw_vec = extractor.extract_raw(
                            obs.landmarks,
                            frame_width=obs.frame_width,
                            frame_height=obs.frame_height,
                            transformation_matrix=obs.transformation_matrix,
                        )
                        if raw_vec is not None:
                            if not neutral_checked:
                                compat = check_neutral_compatibility(raw_vec, profile.neutral)
                                print(f"  [Compatibilidad neutral R6.7] {compat.message}")
                                neutral_checked = True
                            norm_vec = extractor.normalize_against_neutral(raw_vec, neutral_arr)
                            cls_res = classifier.evaluate(norm_vec)
                            state = manager.update(cls_res, face_detected=True, now_ms=now_ms)
                        else:
                            state = manager.update(None, face_detected=False, now_ms=now_ms)
                    else:
                        state = manager.update(None, face_detected=False, now_ms=now_ms)

                    proc_ms = (time.perf_counter() - t_proc) * 1000.0
                    e2e_ms = obs.inference_latency_ms + proc_ms

                    if state.newly_pressed:
                        print(f"  [PRESS]   {state.newly_pressed}")
                    if state.newly_released:
                        print(f"  [RELEASE] {state.newly_released}")

                    frame_bgr = (
                        obs.frame_bgr
                        if obs.frame_bgr is not None
                        else np.zeros((480, 640, 3), dtype=np.uint8)
                    )
                    dashboard = _render_live_dashboard(
                        frame_bgr=frame_bgr,
                        obs=obs,
                        state=state,
                        profile=profile,
                        manager=manager,
                        classifier=classifier,
                        inject_enabled=inject_enabled,
                        e2e_latency_ms=e2e_ms,
                        key_map=key_map,
                    )
                    cv2.imshow(WINDOW_NAME, dashboard)

                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), ord("Q"), 27):
                    break
                elif key in (ord("k"), ord("K")) and isinstance(sink, SendInputSink):
                    inject_enabled = not inject_enabled
                    sink.set_enabled(inject_enabled)
                    print(
                        f"  [SendInput] {'ACTIVADO (envío real)' if inject_enabled else 'DESACTIVADO (simulación)'}"
                    )
                elif key in (ord("+"), ord("=")):
                    manager.config.sensitivity_threshold = min(
                        0.95, round(manager.config.sensitivity_threshold + 0.05, 2)
                    )
                elif key in (ord("-"), ord("_")):
                    manager.config.sensitivity_threshold = max(
                        0.15, round(manager.config.sensitivity_threshold - 0.05, 2)
                    )
                elif key == ord("1"):
                    classifier.config.deadzone_radius = max(
                        0.10, round(classifier.config.deadzone_radius - 0.05, 2)
                    )
                elif key == ord("2"):
                    classifier.config.deadzone_radius = min(
                        1.50, round(classifier.config.deadzone_radius + 0.05, 2)
                    )
                elif key in (ord("p"), ord("P")):
                    manager.set_paused(not manager.paused)
                    print(f"  [Pausa R10.17] paused={manager.paused}")
        finally:
            manager.release_all()
            cv2.destroyAllWindows()
            print("Todas las entradas fueron liberadas de forma segura (R9.4).")


def run_sendinput_smoke_test() -> None:
    """Prueba directa de SendInput: pulsación, hold de 600 ms, 3 simultáneas y liberación."""
    print("\n=== PRUEBA DIRECTA DE SENDINPUT (R9.12, R9.5) ===")
    print("Enfoca el Bloc de notas o RetroArch ahora. Iniciando en 3 segundos...")
    for i in (3, 2, 1):
        print(f"  {i}...")
        time.sleep(1.0)

    with SendInputSink(CONTROL_PROTOTIPO.default_key_map, enabled=True) as sink:
        print("1) Pulsación mantenida 600 ms en 'A' (tecla 'z')...")
        sink.press("A")
        time.sleep(0.60)
        sink.release("A")
        time.sleep(0.25)

        print("2) Combinación de 3 entradas simultáneas: Arriba + Derecha + A...")
        sink.press("Arriba")
        sink.press("Derecha")
        sink.press("A")
        time.sleep(0.35)

        print("3) Liberación total inmediata (release_all)...")
        sink.release_all()
        assert len(sink.pressed_buttons()) == 0
    print("[OK] Prueba de SendInput completada con 0 teclas atascadas.")


def _choose_calibration_file() -> Optional[Path]:
    files = list_calibrations(DEFAULT_CALIBRATIONS_DIR)
    if not files:
        print(f"\nNo hay configuraciones guardadas en {DEFAULT_CALIBRATIONS_DIR}.")
        print("Ejecuta primero la opción 1 para calibrar el control prototipo.")
        return None
    print("\nConfiguraciones locales disponibles:")
    for idx, fpath in enumerate(files, start=1):
        print(f"  {idx}. {fpath.name}")
    raw = input("Elige número [Enter = 1]: ").strip()
    try:
        idx = int(raw) - 1 if raw else 0
        return files[idx]
    except Exception:
        print("Selección inválida.")
        return None


def _interactive_menu(camera_index: int, fps: int) -> None:
    while True:
        print("\n====================================================")
        print("   MOVA — Fase 1 (Prueba de Concepto Técnica C4)")
        print("====================================================")
        print("1. Calibrar control prototipo (Pose neutral 2s + 6 botones × 8 muestras)")
        print("2. Recalibrar un solo botón y medir recarga inmediata (R4.22)")
        print("3. Probar en vivo (reconocimiento + SendInput + 600ms + 3 simultáneas)")
        print("4. Prueba rápida directa de SendInput (scancodes Windows)")
        print("5. Verificar entorno local y cámara (C4 #1)")
        print("0. Salir")
        choice = input("\nSelecciona una opción: ").strip()

        if choice == "1":
            run_full_calibration(camera_index=camera_index, fps=fps)
        elif choice == "2":
            cfg = _choose_calibration_file()
            if cfg is not None:
                run_recalibrate_single_button(cfg, camera_index=camera_index, fps=fps)
        elif choice == "3":
            cfg = _choose_calibration_file()
            if cfg is not None:
                run_live_test(cfg, camera_index=camera_index, fps=fps)
        elif choice == "4":
            run_sendinput_smoke_test()
        elif choice == "5":
            check_environment(camera_index=camera_index)
        elif choice == "0":
            print("Saliendo de MOVA PoC.")
            break
        else:
            print("Opción no válida.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="MOVA Fase 1 — Prueba de Concepto Técnica (Captura, KNN por botón y SendInput)"
    )
    parser.add_argument("--camera", type=int, default=0, help="Índice de cámara (por defecto 0)")
    parser.add_argument("--fps", type=int, default=20, help="FPS objetivo 15..30 (por defecto 20)")
    parser.add_argument("--check-env", action="store_true", help="Verifica entorno y cámara (C4 #1)")
    parser.add_argument("--calibrate", type=str, metavar="NOMBRE", help="Calibra los 6 botones del prototipo")
    parser.add_argument("--recalibrate", type=str, metavar="ARCHIVO_JSON", help="Recalibra 1 botón (R4.22)")
    parser.add_argument("--button", type=str, help="Nombre del botón para --recalibrate")
    parser.add_argument("--live", type=str, metavar="ARCHIVO_JSON", help="Prueba en vivo con un perfil JSON")
    parser.add_argument("--inject", action="store_true", help="Iniciar --live con SendInput activo")
    parser.add_argument("--dry-run", action="store_true", help="No enviar teclas reales al SO en --live")
    parser.add_argument("--test-sendinput", action="store_true", help="Prueba rápida de SendInput")
    args = parser.parse_args()

    if args.check_env:
        check_environment(camera_index=args.camera)
    elif args.calibrate:
        run_full_calibration(config_name=args.calibrate, camera_index=args.camera, fps=args.fps)
    elif args.recalibrate:
        run_recalibrate_single_button(
            Path(args.recalibrate),
            button_name=args.button,
            camera_index=args.camera,
            fps=args.fps,
        )
    elif args.live:
        run_live_test(
            Path(args.live),
            camera_index=args.camera,
            fps=args.fps,
            inject_on_start=args.inject,
            dry_run=args.dry_run,
        )
    elif args.test_sendinput:
        run_sendinput_smoke_test()
    else:
        _interactive_menu(camera_index=args.camera, fps=args.fps)


if __name__ == "__main__":
    main()
