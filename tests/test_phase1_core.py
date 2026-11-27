"""Pruebas automatizadas de la Fase 1 (PoC Técnica) de MOVA.

Valida estrictamente todas las reglas confirmadas [C] y provisionales [DP]
cubiertas en la Fase 1, sin requerir hardware de cámara en tiempo de test.
"""

from __future__ import annotations

import ctypes
import json
import platform
import time
from pathlib import Path

import numpy as np
import pytest

from catalog import (
    CONSOLAS,
    CONTROL_PROTOTIPO,
    MAX_LOGICAL_INPUTS,
    validate_gesture_label,
)
from input import (
    ActionManager,
    ActionManagerConfig,
    DryRunInputSink,
    INPUT,
    SCANCODES,
    SendInputSink,
)
from input.sendinput_sink import (
    KEYEVENTF_EXTENDEDKEY,
    KEYEVENTF_KEYUP,
    KEYEVENTF_SCANCODE,
    build_key_input,
)
from recognition import (
    DEFAULT_MODEL_PATH,
    FEATURE_DIM,
    FEATURE_NAMES,
    ButtonSampler,
    CalibrationProfile,
    CaptureConfig,
    ClassifierConfig,
    GeometricFeatureExtractor,
    IndependentButtonKNN,
    NeutralCalibrator,
    NeutralCaptureConfig,
    NeutralCapturePhase,
    NeutralReference,
    SampleEvent,
    SamplerPhase,
    SamplingConfig,
    build_button_entry,
    check_neutral_compatibility,
    compute_subspace_weights,
    load_calibration,
    save_calibration,
    update_single_button_in_file,
)


def _make_synthetic_face(
    tx: float = 0.5,
    ty: float = 0.5,
    scale: float = 1.0,
    aspect: float = 640 / 480,
) -> np.ndarray:
    """Construye un conjunto sintético de 478 landmarks en coordenadas normalizadas [0..1]."""
    rng = np.random.default_rng(42)
    # Coordenadas canónicas isotrópicas centradas en (0, 0)
    pts = rng.normal(0.0, 0.01, size=(478, 3))
    pts[33] = [-0.10, 0.00, 0.00]   # Left eye outer
    pts[133] = [-0.04, 0.00, 0.00]  # Left eye inner
    pts[362] = [0.04, 0.00, 0.00]   # Right eye inner
    pts[263] = [0.10, 0.00, 0.00]   # Right eye outer

    pts[159] = [-0.07, -0.015, 0.0]
    pts[145] = [-0.07, 0.015, 0.0]
    pts[158] = [-0.06, -0.015, 0.0]
    pts[153] = [-0.06, 0.015, 0.0]

    pts[386] = [0.07, -0.015, 0.0]
    pts[374] = [0.07, 0.015, 0.0]
    pts[385] = [0.06, -0.015, 0.0]
    pts[380] = [0.06, 0.015, 0.0]

    pts[107] = [-0.03, -0.045, 0.0]
    pts[105] = [-0.07, -0.050, 0.0]
    pts[70] = [-0.10, -0.042, 0.0]
    pts[336] = [0.03, -0.045, 0.0]
    pts[334] = [0.07, -0.050, 0.0]
    pts[300] = [0.10, -0.042, 0.0]

    pts[168] = [0.00, -0.01, 0.02]
    pts[1] = [0.00, 0.06, 0.05]
    pts[10] = [0.00, -0.14, 0.00]
    pts[152] = [0.00, 0.18, 0.00]
    pts[234] = [-0.15, 0.02, -0.04]
    pts[454] = [0.15, 0.02, -0.04]
    pts[205] = [-0.07, 0.06, 0.01]
    pts[425] = [0.07, 0.06, 0.01]

    pts[61] = [-0.05, 0.11, 0.01]
    pts[291] = [0.05, 0.11, 0.01]
    pts[13] = [0.00, 0.105, 0.02]
    pts[14] = [0.00, 0.115, 0.02]
    pts[0] = [0.00, 0.095, 0.02]
    pts[17] = [0.00, 0.125, 0.02]

    # Escalar y proyectar a coordenadas de imagen [0..1] con relación de aspecto
    out = np.empty_like(pts)
    out[:, 0] = tx + (pts[:, 0] * scale) / aspect
    out[:, 1] = ty + (pts[:, 1] * scale)
    out[:, 2] = (pts[:, 2] * scale) / aspect
    return out


# ---------------------------------------------------------------------------
# 1. Catálogo y etiquetas (A3.1, A3.2, B5.3)
# ---------------------------------------------------------------------------


def test_prototype_and_console_definitions():
    assert CONTROL_PROTOTIPO.button_names == (
        "Arriba",
        "Abajo",
        "Izquierda",
        "Derecha",
        "A",
        "Start",
    )
    assert CONTROL_PROTOTIPO.pause_button == "Start"
    for profile in CONSOLAS.values():
        assert len(profile.buttons) <= MAX_LOGICAL_INPUTS
        assert profile.pause_button in profile.button_names


def test_gesture_label_validation_b5_3():
    assert validate_gesture_label("Girar cabeza izquierda")[0] is True
    assert validate_gesture_label("Señal de ataque 2")[0] is True
    assert validate_gesture_label("Ñandú áéíóú Ü 123")[0] is True
    assert validate_gesture_label("   ")[0] is False
    assert validate_gesture_label("A" * 31)[0] is False
    assert validate_gesture_label("Abrir_boca!")[0] is False
    assert validate_gesture_label("Gesto@1")[0] is False


# ---------------------------------------------------------------------------
# 2. Normalización geométrica invariante (R6.3–R6.5)
# ---------------------------------------------------------------------------


def test_geometric_features_invariant_to_position_and_scale():
    extractor = GeometricFeatureExtractor()
    base = _make_synthetic_face(tx=0.50, ty=0.50, scale=1.0)
    shifted_small = _make_synthetic_face(tx=0.22, ty=0.73, scale=0.55)
    shifted_large = _make_synthetic_face(tx=0.81, ty=0.31, scale=1.75)

    v_base = extractor.extract_raw(base, 640, 480)
    v_small = extractor.extract_raw(shifted_small, 640, 480)
    v_large = extractor.extract_raw(shifted_large, 640, 480)

    assert v_base is not None and v_base.shape == (FEATURE_DIM,)
    assert np.allclose(v_base, v_small, atol=1e-6)
    assert np.allclose(v_base, v_large, atol=1e-6)

    delta = extractor.normalize_against_neutral(v_large, v_base)
    assert np.allclose(delta, np.zeros(FEATURE_DIM), atol=1e-6)


# ---------------------------------------------------------------------------
# 3. Pose neutral de 2 segundos y compatibilidad (B4.0, R6.7, R6.8)
# ---------------------------------------------------------------------------


def test_neutral_capture_success_and_retry_on_loss_or_instability():
    cal = NeutralCalibrator(NeutralCaptureConfig(duration_s=2.0, min_valid_frames=10))
    cal.start()
    base = np.zeros(FEATURE_DIM, dtype=np.float64)

    # Pérdida de rostro a mitad -> reinicia
    t = 0.0
    for _ in range(10):
        st = cal.feed(True, base, now_s=t)
        assert st.phase == NeutralCapturePhase.CAPTURING
        t += 0.05
    # 3 frames sin rostro superan max_missing_frames=2 -> RETRY_NO_FACE
    for _ in range(3):
        st = cal.feed(False, None, now_s=t)
        t += 0.05
    assert st.phase == NeutralCapturePhase.RETRY_NO_FACE

    # Captura estable de 2 s completos -> COMPLETED
    for _ in range(42):
        st = cal.feed(True, base + 0.001, now_s=t)
        t += 0.05
    assert st.phase == NeutralCapturePhase.COMPLETED
    assert st.reference is not None
    assert st.reference.sample_count >= 40

    # Compatibilidad neutral (R6.7)
    compat_ok = check_neutral_compatibility(base, st.reference)
    assert compat_ok.compatible is True
    compat_bad = check_neutral_compatibility(base + 5.0, st.reference)
    assert compat_bad.compatible is False


# ---------------------------------------------------------------------------
# 4. Calibración por botón: 8×2s, consistencia 5.ª, 4 rechazos, pérdida de rostro (R7.1–R7.10)
# ---------------------------------------------------------------------------


def _feed_window(
    sampler: ButtonSampler,
    vec: np.ndarray,
    t_start: float,
    countdown_s: float = 0.2,
    duration_s: float = 2.0,
    fps: int = 20,
):
    """Alimenta cuenta regresiva + ventana completa de 2 segundos."""
    dt = 1.0 / fps
    t = t_start
    # Cuenta regresiva
    steps_cd = int(round(countdown_s / dt)) + 1
    status = None
    for _ in range(steps_cd):
        status = sampler.feed(True, vec, now_s=t)
        t += dt
    # Grabación de 2 segundos
    steps_rec = int(round(duration_s / dt)) + 1
    for _ in range(steps_rec):
        status = sampler.feed(True, vec, now_s=t)
        t += dt
        if status.event != SampleEvent.NONE:
            break
    return status, t


def test_button_sampler_full_8_samples_and_face_loss_does_not_count_as_rejection():
    cfg = SamplingConfig(
        samples_required=8,
        sample_duration_s=2.0,
        countdown_s=0.2,
        consistency_start_sample=5,
        max_rejections=4,
    )
    sampler = ButtonSampler("A", config=cfg)
    t = 0.0
    sampler.start(now_s=t)

    gesture = np.zeros(FEATURE_DIM, dtype=np.float64)
    gesture[3] = 2.0  # mouth_open

    # 3 muestras aceptadas
    for i in range(3):
        st, t = _feed_window(sampler, gesture + i * 0.02, t, countdown_s=cfg.countdown_s)
        assert st.event == SampleEvent.SAMPLE_ACCEPTED

    assert sampler.rejections == 0

    # Durante muestra 4 se pierde el rostro -> invalida SIN contar rechazo (R7.6 / DP-03)
    for _ in range(6):
        st = sampler.feed(True, gesture, now_s=t)
        t += 0.05
    assert sampler.phase == SamplerPhase.RECORDING
    st = sampler.feed(False, None, now_s=t)
    t += 0.05
    assert st.event == SampleEvent.SAMPLE_INVALIDATED_NO_FACE
    assert sampler.rejections == 0  # ¡NO cuenta como rechazo!
    assert sampler.invalidations == 1
    assert st.samples_accepted == 3  # Sigue pidiendo muestra 4

    # Completar muestras 4..8 consistentemente
    for i in range(5):
        st, t = _feed_window(sampler, gesture + 0.03, t, countdown_s=cfg.countdown_s)

    assert st.phase == SamplerPhase.COMPLETED
    assert st.event == SampleEvent.BUTTON_COMPLETED
    assert st.completed_samples is not None
    assert len(st.completed_samples) == 8
    assert sampler.rejections == 0


def test_button_sampler_consistency_from_5th_and_reset_on_4_nonconsecutive_rejections():
    cfg = SamplingConfig(
        samples_required=8,
        sample_duration_s=2.0,
        countdown_s=0.2,
        consistency_start_sample=5,
        max_rejections=4,
        consistency_distance_threshold=0.5,
    )
    sampler = ButtonSampler("Arriba", config=cfg)
    t = 0.0
    sampler.start(now_s=t)

    good = np.zeros(FEATURE_DIM, dtype=np.float64)
    good[13] = 2.0  # brow raise

    bad = np.zeros(FEATURE_DIM, dtype=np.float64)
    bad[0] = -2.5  # totalmente distinto (yaw)

    # Muestras 1..4 aceptadas
    for _ in range(4):
        st, t = _feed_window(sampler, good, t, countdown_s=cfg.countdown_s)
        assert st.event == SampleEvent.SAMPLE_ACCEPTED

    # 5.ª muestra distinta -> rechazo 1 (R7.7, R7.8)
    st, t = _feed_window(sampler, bad, t, countdown_s=cfg.countdown_s)
    assert st.event == SampleEvent.SAMPLE_REJECTED_INCONSISTENT
    assert sampler.rejections == 1
    assert st.samples_accepted == 4

    # 5.ª muestra repetida bien -> aceptada (para probar rechazos NO consecutivos!)
    st, t = _feed_window(sampler, good, t, countdown_s=cfg.countdown_s)
    assert st.event == SampleEvent.SAMPLE_ACCEPTED
    assert st.samples_accepted == 5
    assert sampler.rejections == 1

    # Rechazos 2 y 3 en muestra 6
    st, t = _feed_window(sampler, bad, t, countdown_s=cfg.countdown_s)
    assert sampler.rejections == 2
    st, t = _feed_window(sampler, bad, t, countdown_s=cfg.countdown_s)
    assert sampler.rejections == 3

    # Aceptamos muestra 6 bien
    st, t = _feed_window(sampler, good, t, countdown_s=cfg.countdown_s)
    assert st.samples_accepted == 6
    assert sampler.rejections == 3

    # 4.º rechazo acumulado (NO consecutivo) en muestra 7 -> REINICIO INMEDIATO (R7.9)
    st, t = _feed_window(sampler, bad, t, countdown_s=cfg.countdown_s)
    assert st.event == SampleEvent.BUTTON_RESTARTED_MAX_REJECTIONS
    assert st.samples_accepted == 0
    assert sampler.rejections == 0
    assert st.current_sample_index == 1


# ---------------------------------------------------------------------------
# 5. Almacenamiento JSON por botón y recarga individual (R4.22, C4 #7)
# ---------------------------------------------------------------------------


def test_storage_single_button_overwrite_and_fast_classifier_reload(tmp_path: Path):
    neutral = NeutralReference(
        raw_vector=[0.0] * FEATURE_DIM,
        spread=[0.01] * FEATURE_DIM,
        sample_count=40,
    )
    vec_a = [0.0] * FEATURE_DIM
    vec_a[3] = 2.0
    vec_up = [0.0] * FEATURE_DIM
    vec_up[13] = 2.0

    profile = CalibrationProfile(
        name="prueba_proto",
        console="prototipo",
        neutral=neutral,
        buttons={
            "A": {"label": "Abrir boca", "samples": [vec_a] * 8},
            "Arriba": {"label": "Subir cejas", "samples": [vec_up] * 8},
        },
    )
    saved = save_calibration(profile, directory=tmp_path)
    assert saved.exists()

    # Sobrescribir SOLO 'A' (R4.22)
    vec_a_new = [0.0] * FEATURE_DIM
    vec_a_new[4] = 2.5
    updated = update_single_button_in_file(
        saved, "A", [vec_a_new] * 8, "Sonreir amplio"
    )
    assert updated.buttons["A"]["label"] == "Sonreir amplio"
    assert updated.buttons["A"]["samples"][0][4] == pytest.approx(2.5)
    # 'Arriba' quedó intacto
    assert updated.buttons["Arriba"]["label"] == "Subir cejas"
    assert updated.buttons["Arriba"]["samples"][0][13] == pytest.approx(2.0)

    # Confirmar persistencia en disco
    reloaded = load_calibration(saved)
    assert reloaded.buttons["Arriba"] == profile.buttons["Arriba"]

    # Recarga inmediata del clasificador (C4 #7)
    clf = IndependentButtonKNN()
    clf.load_configuration(profile.buttons)
    t0 = time.perf_counter()
    clf.update_button("A", [vec_a_new] * 8, label="Sonreir amplio")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 50.0  # Normalmente < 0.5 ms


# ---------------------------------------------------------------------------
# 6. KNN independiente por botón, 3 barreras, 3 simultáneas, 600ms hold, pérdida rostro
# ---------------------------------------------------------------------------


def _build_four_orthogonal_classifier() -> tuple[IndependentButtonKNN, dict[str, np.ndarray]]:
    """Crea 4 gestos en subespacios distintos (Arriba, Izquierda, A, Start)."""
    vecs = {
        "Arriba": np.zeros(FEATURE_DIM, dtype=np.float64),
        "Izquierda": np.zeros(FEATURE_DIM, dtype=np.float64),
        "A": np.zeros(FEATURE_DIM, dtype=np.float64),
        "Start": np.zeros(FEATURE_DIM, dtype=np.float64),
    }
    vecs["Arriba"][13] = 2.0      # Cejas
    vecs["Izquierda"][0] = -2.0   # Yaw izquierda
    vecs["A"][3] = 2.0            # Boca abierta
    vecs["Start"][20] = -2.0      # Guiño ojo izquierdo

    clf = IndependentButtonKNN(ClassifierConfig(deadzone_radius=0.55))
    for name, v in vecs.items():
        samples = [(v + np.random.default_rng(idx).normal(0, 0.03, FEATURE_DIM)).tolist() for idx in range(8)]
        clf.update_button(name, samples, label=f"Gesto {name}")
    return clf, vecs


def test_three_barriers_simultaneous_actions_hold_600ms_and_face_loss():
    clf, vecs = _build_four_orthogonal_classifier()
    sink = DryRunInputSink()
    mgr = ActionManager(
        sink=sink,
        config=ActionManagerConfig(
            sensitivity_threshold=0.55,
            debounce_frames=3,
            release_debounce_frames=1,
            max_simultaneous=3,
            hold_confirm_ms=600,
            pause_button="Start",
        ),
    )

    # Barrera 1: zona muerta neutral -> nunca activa
    small_noise = np.zeros(FEATURE_DIM, dtype=np.float64)
    small_noise[3] = 0.20
    res_dead = clf.evaluate(small_noise)
    assert res_dead.in_deadzone is True
    st = mgr.update(res_dead, face_detected=True, now_ms=1000)
    assert st.active_buttons == ()
    assert sink.pressed_buttons() == set()

    # Barrera 2: gesto demasiado débil (fuera de deadzone, pero bajo umbral de similitud)
    weak = np.zeros(FEATURE_DIM, dtype=np.float64)
    weak[3] = 0.70  # dist relativa ~0.65 -> sim ~0.35 < 0.55
    res_weak = clf.evaluate(weak)
    assert res_weak.in_deadzone is False
    assert res_weak.scores["A"] < 0.55
    for step in range(5):
        st = mgr.update(res_weak, face_detected=True, now_ms=1100 + step * 50)
    assert st.active_buttons == ()

    # Barrera 3: parpadeo / gesto de 2 fotogramas no dispara (debounce=3)
    res_a = clf.evaluate(vecs["A"])
    assert res_a.scores["A"] > 0.90
    st1 = mgr.update(res_a, face_detected=True, now_ms=2000)
    st2 = mgr.update(res_a, face_detected=True, now_ms=2050)
    assert st1.active_buttons == ()
    assert st2.active_buttons == ()
    # 3.er fotograma consecutivo -> PRESIONA
    st3 = mgr.update(res_a, face_detected=True, now_ms=2100)
    assert st3.active_buttons == ("A",)
    assert sink.pressed_buttons() == {"A"}
    assert st3.hold_durations_ms["A"] == 0

    # Pulsación mantenida de 600 ms (R7.17, F.4)
    st_mid = mgr.update(res_a, face_detected=True, now_ms=2450)
    assert st_mid.hold_durations_ms["A"] == 350
    assert "A" not in st_mid.hold_confirmed

    st_600 = mgr.update(res_a, face_detected=True, now_ms=2700)
    assert st_600.hold_durations_ms["A"] == 600
    assert st_600.hold_progress["A"] == pytest.approx(1.0)
    assert "A" in st_600.hold_confirmed

    # 3 ACCIONES SIMULTÁNEAS (R7.12, R7.13): Arriba + Izquierda + A a la vez
    combo3 = vecs["Arriba"] + vecs["Izquierda"] + vecs["A"]
    res_combo3 = clf.evaluate(combo3)
    assert res_combo3.scores["Arriba"] > 0.85
    assert res_combo3.scores["Izquierda"] > 0.85
    assert res_combo3.scores["A"] > 0.85
    for k in range(3):
        st_c3 = mgr.update(res_combo3, face_detected=True, now_ms=3000 + k * 50)
    assert set(st_c3.active_buttons) == {"Arriba", "Izquierda", "A"}
    assert sink.pressed_buttons() == {"Arriba", "Izquierda", "A"}

    # Tope de 3 activas si 4 superan el umbral simultáneamente (R7.13 #4)
    combo4 = vecs["Arriba"] + vecs["Izquierda"] + vecs["A"] + vecs["Start"]
    res_combo4 = clf.evaluate(combo4)
    for k in range(4):
        st_c4 = mgr.update(res_combo4, face_detected=True, now_ms=3500 + k * 50)
    assert len(st_c4.active_buttons) == 3
    assert len(sink.pressed_buttons()) == 3

    # Pérdida de rostro -> liberación INMEDIATA de todas las teclas sin pausar (R9.4, R10.11, R10.19)
    st_lost = mgr.update(None, face_detected=False, now_ms=4000)
    assert st_lost.active_buttons == ()
    assert sink.pressed_buttons() == set()
    assert mgr.paused is False

    # Modo pausa (R10.17): solo 'Start' puede activarse
    mgr.set_paused(True)
    res_combo_p = clf.evaluate(vecs["A"] + vecs["Start"])
    for k in range(3):
        st_p = mgr.update(res_combo_p, face_detected=True, now_ms=4500 + k * 50)
    assert st_p.active_buttons == ("Start",)
    assert sink.pressed_buttons() == {"Start"}


# ---------------------------------------------------------------------------
# 7. Win32 SendInput & MediaPipe offline model (R9.12, DP-04, R1.1)
# ---------------------------------------------------------------------------


def test_sendinput_struct_and_scancodes():
    if platform.system() == "Windows" and ctypes.sizeof(ctypes.c_void_p) == 8:
        assert ctypes.sizeof(INPUT) == 40

    # Flechas deben llevar KEYEVENTF_EXTENDEDKEY + KEYEVENTF_SCANCODE
    sc_up, ext_up = SCANCODES["up"]
    assert ext_up is True
    inp_up = build_key_input(sc_up, ext_up, key_up=False)
    assert inp_up.ii.ki.dwFlags == (KEYEVENTF_SCANCODE | KEYEVENTF_EXTENDEDKEY)
    assert inp_up.ii.ki.wScan == 0x48

    # Tecla 'z' (A) liberada lleva KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP
    sc_z, ext_z = SCANCODES["z"]
    assert ext_z is False
    inp_z_up = build_key_input(sc_z, ext_z, key_up=True)
    assert inp_z_up.ii.ki.dwFlags == (KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP)

    if platform.system() == "Windows":
        sink = SendInputSink(CONTROL_PROTOTIPO.default_key_map, enabled=False)
        sink.press("A")
        sink.press("Arriba")
        sink.press("A")  # idempotente
        assert sink.pressed_buttons() == {"A", "Arriba"}
        sink.release_all()
        assert sink.pressed_buttons() == set()


def test_capture_config_and_local_mediapipe_model():
    cfg = CaptureConfig(width=640, height=480, target_fps=20, queue_maxsize=1)
    assert cfg.target_fps == 20
    with pytest.raises(ValueError):
        CaptureConfig(target_fps=10)
    with pytest.raises(ValueError):
        CaptureConfig(target_fps=60)

    # Verificar que el modelo offline existe en data/models/face_landmarker.task
    assert DEFAULT_MODEL_PATH.exists()
    assert DEFAULT_MODEL_PATH.stat().st_size > 1_000_000


# ---------------------------------------------------------------------------
# 8. Subespacio activo (w_i en [0,1], umbral 25%), sonrisa cerrada vs MAR y pausa previa
# ---------------------------------------------------------------------------


def test_active_subspace_weights_threshold_and_simultaneous_head_plus_mouth(tmp_path: Path):
    # Activación con 1 rasgo dominante (2.0), 1 secundario >=25% (0.8 -> 0.4) y ruido <25% (0.3 -> 0.0)
    sample = np.zeros(FEATURE_DIM, dtype=np.float64)
    sample[2] = 2.0   # head_roll = 100%
    sample[0] = -0.8  # head_yaw = 40% (>= 25%)
    sample[3] = 0.3   # mouth_open = 15% (< 25% -> debe quedar en 0.0)
    weights = compute_subspace_weights([sample] * 8, peak_ratio=0.25)

    assert np.all(weights >= 0.0) and np.all(weights <= 1.0)
    assert weights[2] == pytest.approx(1.0)
    assert weights[0] == pytest.approx(0.4)
    assert weights[3] == pytest.approx(0.0)

    # Calibrar cabeza (head_roll) y boca (mouth_open + MAR) con pequeño ruido cruzado (<25%)
    idx_roll = FEATURE_NAMES.index("head_roll")
    idx_open = FEATURE_NAMES.index("mouth_open")
    idx_mar = FEATURE_NAMES.index("mouth_aspect_ratio")

    head_vec = np.zeros(FEATURE_DIM, dtype=np.float64)
    head_vec[idx_roll] = 2.0
    head_vec[idx_open] = 0.15  # ruido labial leve (< 25%)

    mouth_vec = np.zeros(FEATURE_DIM, dtype=np.float64)
    mouth_vec[idx_open] = 2.2
    mouth_vec[idx_mar] = 1.8
    mouth_vec[idx_roll] = -0.10  # ligero movimiento de cabeza (< 25%)

    buttons_data = {
        "Derecha": build_button_entry([head_vec.tolist()] * 8, "Inclinar cabeza derecha"),
        "A": build_button_entry([mouth_vec.tolist()] * 8, "Abrir la boca"),
    }
    assert "weights" in buttons_data["Derecha"]
    assert buttons_data["Derecha"]["weights"][idx_open] == 0.0
    assert buttons_data["A"]["weights"][idx_roll] == 0.0

    # Guardar, recargar y ajustar con fit()
    neutral = NeutralReference([0.0] * FEATURE_DIM, [0.01] * FEATURE_DIM, sample_count=40)
    saved = save_calibration(
        CalibrationProfile(name="subspace_test", console="prototipo", neutral=neutral, buttons=buttons_data),
        directory=tmp_path,
    )
    loaded = load_calibration(saved)
    clf = IndependentButtonKNN().fit(loaded.buttons)

    # Al hacer AMBOS gestos a la vez (inclinar cabeza + abrir boca), ninguno penaliza al otro
    simultaneous = np.zeros(FEATURE_DIM, dtype=np.float64)
    simultaneous[idx_roll] = 2.0
    simultaneous[idx_open] = 2.2
    simultaneous[idx_mar] = 1.8

    res = clf.evaluate(simultaneous)
    assert res.in_deadzone is False
    assert res.scores["Derecha"] > 0.90
    assert res.scores["A"] > 0.90


def test_closed_smile_vs_open_mouth_feature_separation():
    extractor = GeometricFeatureExtractor()
    neutral_lm = _make_synthetic_face(tx=0.5, ty=0.5, scale=1.0)
    neutral_raw = extractor.extract_raw(neutral_lm, 640, 480)
    assert neutral_raw is not None

    # 1) Boca abierta verticalmente (bajan labio inferior y mentón; comisuras sin elevarse)
    open_lm = neutral_lm.copy()
    open_lm[14, 1] += 0.045   # labio inferior interno baja
    open_lm[17, 1] += 0.048   # labio inferior externo baja
    open_lm[152, 1] += 0.040  # mentón baja
    open_delta = extractor.normalize_against_neutral(
        extractor.extract_raw(open_lm, 640, 480), neutral_raw
    )

    # 2) Sonrisa cerrada (comisuras 61 y 291 suben y se ensanchan; labios cerrados)
    smile_lm = neutral_lm.copy()
    smile_lm[61, 1] -= 0.022
    smile_lm[291, 1] -= 0.022
    smile_lm[61, 0] -= 0.018
    smile_lm[291, 0] += 0.018
    smile_delta = extractor.normalize_against_neutral(
        extractor.extract_raw(smile_lm, 640, 480), neutral_raw
    )

    idx_open = FEATURE_NAMES.index("mouth_open")
    idx_mar = FEATURE_NAMES.index("mouth_aspect_ratio")
    idx_lift = FEATURE_NAMES.index("mouth_corner_lift")

    # Abrir boca activa MAR y mouth_open sin contaminar mouth_corner_lift
    assert open_delta[idx_open] > 1.5
    assert open_delta[idx_mar] > 1.5
    assert abs(open_delta[idx_lift]) < 0.05

    # Sonrisa cerrada activa mouth_corner_lift sin aumentar apertura vertical (MAR <= 0)
    assert smile_delta[idx_lift] > 1.5
    assert abs(smile_delta[idx_open]) < 0.05
    assert smile_delta[idx_mar] <= 0.05

    # El clasificador distingue nítidamente ambos gestos sin falsas activaciones cruzadas
    clf = IndependentButtonKNN().fit(
        {
            "A": build_button_entry([open_delta.tolist()] * 8, "Abrir la boca"),
            "Start": build_button_entry([smile_delta.tolist()] * 8, "Sonrisa cerrada"),
        }
    )
    res_open = clf.evaluate(open_delta)
    assert res_open.scores["A"] > 0.90
    assert res_open.scores["Start"] < 0.20

    res_smile = clf.evaluate(smile_delta)
    assert res_smile.scores["Start"] > 0.90
    assert res_smile.scores["A"] < 0.20


def test_waiting_ready_gate_neutral_and_button_sampler():
    # 1) Pose neutral: en WAITING_READY nunca captura aunque lleguen fotogramas
    cal = NeutralCalibrator(NeutralCaptureConfig(duration_s=2.0, min_valid_frames=10))
    st_wait = cal.prepare()
    assert st_wait.phase == NeutralCapturePhase.WAITING_READY
    base = np.zeros(FEATURE_DIM, dtype=np.float64)
    t = 0.0
    for _ in range(60):
        st_wait = cal.feed(True, base, now_s=t)
        assert st_wait.phase == NeutralCapturePhase.WAITING_READY
        assert st_wait.valid_frames == 0
        t += 0.05

    # Solo tras confirmar con start() inicia los 2 segundos y completa
    cal.start()
    for _ in range(42):
        st = cal.feed(True, base, now_s=t)
        t += 0.05
    assert st.phase == NeutralCapturePhase.COMPLETED

    # 2) ButtonSampler: en WAITING_READY nunca inicia muestra 1/8 hasta llamar start()
    cfg = SamplingConfig(samples_required=8, sample_duration_s=2.0, countdown_s=0.2)
    sampler = ButtonSampler("A", config=cfg)
    st_b = sampler.prepare(label="Abrir la boca")
    assert st_b.phase == SamplerPhase.WAITING_READY
    assert "Abrir la boca" in st_b.message

    gesture = np.zeros(FEATURE_DIM, dtype=np.float64)
    gesture[FEATURE_NAMES.index("mouth_open")] = 2.0
    for _ in range(30):
        st_b = sampler.feed(True, gesture, now_s=t)
        assert st_b.phase == SamplerPhase.WAITING_READY
        assert st_b.samples_accepted == 0
        t += 0.05

    # Tras confirmar con start(), recorre las 8 muestras de forma continua sin volver a pausar
    sampler.start(now_s=t)
    for _ in range(8):
        st_b, t = _feed_window(sampler, gesture, t, countdown_s=cfg.countdown_s)
        assert st_b.phase != SamplerPhase.WAITING_READY
    assert st_b.phase == SamplerPhase.COMPLETED
    assert st_b.completed_samples is not None and len(st_b.completed_samples) == 8
