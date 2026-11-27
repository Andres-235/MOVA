"""Pruebas unitarias y de integración para mejoras de precisión facial, recalibración y prueba previa.

Cubre:
1. Recalibración de 1 botón: edición libre de etiqueta recordatoria (regex B5.3), captura de
   pose neutral rápida de sesión (2 s) sin alterar `profile.neutral` ni otros botones, cero
   duplicados y guardado como nueva versión `[Nombre] (v2)`.
2. Desacoplamiento `head_pitch` (tercio superior rígido) vs. elevación de cejas y vs. apertura
   bucal simultánea (`Abajo` + `A`).
3. Detección ocular EAR de 6 puntos completos (33,160,158,133,153,144 y 362,385,387,263,373,380)
   combinada con blendshapes `eyeBlinkLeft`/`eyeBlinkRight`, filtro anti-parpadeo (< 350 ms)
   y desacoplamiento frente a sonrisa/habla.
4. Pausa y las 4 opciones exactas al fallar 2 intentos en la Prueba Previa.
"""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

import numpy as np
import pytest

from catalog import CONSOLAS
from input import ActionManager, ActionManagerConfig, DryRunInputSink
from recognition import (
    FEATURE_DIM,
    FEATURE_NAMES,
    LM_LEFT_EYE_6PT,
    LM_RIGHT_EYE_6PT,
    CalibrationProfile,
    ClassifierConfig,
    ConfigurationLibrary,
    GeometricFeatureExtractor,
    IndependentButtonKNN,
    NeutralCompatibilityResult,
    NeutralReference,
    build_button_entry,
    compute_eye_aspect_ratio_6pt,
    compute_subspace_weights,
    list_calibrations,
    load_calibration,
    next_version_name,
    save_calibration,
    save_single_button_as_new_version,
)
from recognition.interfaces import FaceObservation, FaceProvider
from recognition.neutral import NeutralCapturePhase


class _NoOpFaceProvider(FaceProvider):
    """Proveedor facial sin hardware para pruebas unitarias deterministas."""

    def __init__(self) -> None:
        self._running = False

    def start(self) -> None:
        self._running = True

    def stop(self) -> None:
        self._running = False

    def is_running(self) -> bool:
        return self._running

    def get_latest(self, timeout_s=None):
        return None
from ui.pretest.controller import (
    AttemptCounterStore,
    PreTestConfig,
    PreTestController,
    PreTestFailureAction,
    PreTestPhase,
)


def _get_qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    return app


def _make_full_3d_face(z_sign: float = -1.0) -> np.ndarray:
    """Construye 478 landmarks 3D con los 6 puntos completos de cada ojo, cejas, boca y puente nasal."""
    aspect = 640.0 / 480.0
    pts = np.zeros((478, 3), dtype=np.float64)

    # Cantos oculares rígidos (33, 133, 362, 263)
    pts[33] = [-0.10, 0.00, 0.00]
    pts[133] = [-0.04, 0.00, 0.00]
    pts[362] = [0.04, 0.00, 0.00]
    pts[263] = [0.10, 0.00, 0.00]

    # Contorno completo de 6 puntos ojo izquierdo: (33, 160, 158, 133, 153, 144) + 159/145
    pts[160] = [-0.08, -0.012, 0.00]
    pts[159] = [-0.07, -0.013, 0.00]
    pts[158] = [-0.06, -0.012, 0.00]
    pts[153] = [-0.06, 0.012, 0.00]
    pts[145] = [-0.07, 0.013, 0.00]
    pts[144] = [-0.08, 0.012, 0.00]

    # Contorno completo de 6 puntos ojo derecho: (362, 385, 387, 263, 373, 380) + 386/374
    pts[385] = [0.06, -0.012, 0.00]
    pts[386] = [0.07, -0.013, 0.00]
    pts[387] = [0.08, -0.012, 0.00]
    pts[373] = [0.08, 0.012, 0.00]
    pts[374] = [0.07, 0.013, 0.00]
    pts[380] = [0.06, 0.012, 0.00]

    # Cejas (adelantadas en Z como arco superciliar real)
    pts[107] = [-0.03, -0.045, 0.02 * z_sign]
    pts[105] = [-0.07, -0.050, 0.02 * z_sign]
    pts[70] = [-0.10, -0.042, 0.015 * z_sign]
    pts[336] = [0.03, -0.045, 0.02 * z_sign]
    pts[334] = [0.07, -0.050, 0.02 * z_sign]
    pts[300] = [0.10, -0.042, 0.015 * z_sign]

    # Puente nasal rígido (168), punta nasal (1), frente (10), mentón (152), mejillas
    pts[168] = [0.00, -0.01, 0.025 * z_sign]
    pts[1] = [0.00, 0.06, 0.065 * z_sign]
    pts[10] = [0.00, -0.14, -0.01 * z_sign]
    pts[152] = [0.00, 0.18, 0.00]
    pts[234] = [-0.15, 0.02, -0.04 * z_sign]
    pts[454] = [0.15, 0.02, -0.04 * z_sign]
    pts[205] = [-0.07, 0.06, 0.015 * z_sign]
    pts[425] = [0.07, 0.06, 0.015 * z_sign]

    # Boca y labios
    pts[61] = [-0.05, 0.11, 0.01 * z_sign]
    pts[291] = [0.05, 0.11, 0.01 * z_sign]
    pts[13] = [0.00, 0.105, 0.02 * z_sign]
    pts[14] = [0.00, 0.115, 0.02 * z_sign]
    pts[0] = [0.00, 0.095, 0.02 * z_sign]
    pts[17] = [0.00, 0.125, 0.02 * z_sign]

    out = np.empty_like(pts)
    out[:, 0] = 0.5 + pts[:, 0] / aspect
    out[:, 1] = 0.5 + pts[:, 1]
    out[:, 2] = pts[:, 2] / aspect
    return out


def _rotate_pitch(landmarks: np.ndarray, angle_deg: float, z_sign: float = -1.0) -> np.ndarray:
    """Rota rígidamente la cabeza en pitch (+angle = mirar abajo, -angle = mirar arriba)."""
    aspect = 640.0 / 480.0
    pts = np.empty_like(landmarks)
    pts[:, 0] = (landmarks[:, 0] - 0.5) * aspect
    pts[:, 1] = landmarks[:, 1] - 0.5
    pts[:, 2] = landmarks[:, 2] * aspect

    theta = math.radians(angle_deg)
    c, s = math.cos(theta), math.sin(theta)
    z_cam = pts[:, 2] * z_sign
    y_new = pts[:, 1] * c + z_cam * s
    z_cam_new = -pts[:, 1] * s + z_cam * c

    out = np.empty_like(landmarks)
    out[:, 0] = 0.5 + pts[:, 0] / aspect
    out[:, 1] = 0.5 + y_new
    out[:, 2] = (z_cam_new * z_sign) / aspect
    return out


def _make_profile(name: str = "Configuración General", console: str = "prototipo") -> CalibrationProfile:
    neutral = NeutralReference(
        raw_vector=[0.0] * FEATURE_DIM,
        spread=[0.01] * FEATURE_DIM,
        sample_count=40,
    )
    buttons = {}
    for idx, btn in enumerate(CONSOLAS[console].buttons):
        vec = [0.0] * FEATURE_DIM
        vec[idx % FEATURE_DIM] = 2.0
        buttons[btn.name] = build_button_entry([vec] * 8, f"Gesto {btn.name}", button_name=btn.name)
    return CalibrationProfile(
        name=name,
        console=console,
        neutral=neutral,
        buttons=buttons,
        is_general=(name == "Configuración General"),
    )


# ---------------------------------------------------------------------------
# 1. Recalibración de 1 botón: etiqueta editable + pose neutral de sesión + nueva versión
# ---------------------------------------------------------------------------


def test_single_button_recalibration_unlocks_label_captures_session_neutral_and_no_duplicates(
    tmp_path: Path,
):
    _get_qapp()
    from ui.calibration_view import CalibrationView, _CalStage
    from ui.vision_service import VisionService

    prof = _make_profile("Configuración General", console="prototipo")
    saved_path = save_calibration(prof, directory=tmp_path, overwrite=False)
    original_neutral = list(prof.neutral.raw_vector)
    original_start_btn = dict(prof.buttons["Start"])

    vision = VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False)
    view = CalibrationView(vision=vision, calibrations_dir=tmp_path)
    view.start_single_button_mode(prof, saved_path, "A")

    # 1) Campo de etiqueta recordatoria desbloqueado y editable (B5.3)
    lbl_edit = view._label_inputs["A"]
    assert lbl_edit.isEnabled() is True
    assert lbl_edit.isReadOnly() is False

    # Validación regex B5.3: rechazar símbolos especiales
    lbl_edit.setText("Abrir_boca!")
    view._on_begin_wizard()
    assert "Etiqueta inválida" in view.lbl_setup_error.text()
    assert view._stage == _CalStage.SETUP

    # Etiqueta válida -> avanza a captura de POSE NEUTRAL DE SESIÓN (2 s), no la omite
    lbl_edit.setText("Abrir boca grande")
    view._on_begin_wizard()
    assert view._stage == _CalStage.NEUTRAL
    assert view._neutral_cal is not None
    assert view._neutral_cal.phase == NeutralCapturePhase.WAITING_READY

    # Simular pose neutral de sesión desplazada respecto al día en que se creó el perfil
    session_neutral_raw = np.full(FEATURE_DIM, 0.35, dtype=np.float64)
    view._neutral_cal.start(now_s=0.0)
    t = 0.0
    st = None
    for _ in range(45):
        st = view._neutral_cal.feed(True, session_neutral_raw, now_s=t)
        t += 0.05
    assert st is not None and st.phase == NeutralCapturePhase.COMPLETED and st.reference is not None
    view._session_neutral_ref = st.reference
    view._neutral_ref = st.reference

    # Simular que hoy el gesto 'A' es session_neutral + delta_boca (normalizado contra sesión)
    gesture_raw = session_neutral_raw.copy()
    gesture_raw[FEATURE_NAMES.index("mouth_open")] += 0.24  # delta = +2.0
    delta_vec = vision.extractor.normalize_against_neutral(
        gesture_raw, view._session_neutral_ref.as_array()
    )
    assert delta_vec[FEATURE_NAMES.index("mouth_open")] == pytest.approx(2.0, abs=1e-4)
    # Sin desplazamiento residual en otras dimensiones pese a cambiar postura de sesión
    assert abs(delta_vec[FEATURE_NAMES.index("head_pitch")]) < 1e-4

    # Finalizar botón A: actualiza el archivo existente sin duplicar ni alterar neutral/otros botones
    emitted: list[tuple] = []
    view.single_button_recalibrated.connect(lambda p, path, b, ms: emitted.append((p, path, b, ms)))
    view._on_button_completed("A", [delta_vec.tolist()] * 8)

    assert len(emitted) == 1
    assert len(list_calibrations(tmp_path)) == 1  # Cero duplicados
    reloaded = load_calibration(saved_path)
    assert reloaded.buttons["A"]["label"] == "Abrir boca grande"
    assert len(reloaded.buttons["A"]["samples"]) == 8
    assert reloaded.buttons["A"]["samples"][0][FEATURE_NAMES.index("mouth_open")] == pytest.approx(
        2.0, abs=1e-4
    )
    # `profile.neutral` y los demás botones quedaron intactos
    assert reloaded.neutral.raw_vector == original_neutral
    assert reloaded.buttons["Start"] == original_start_btn


def test_save_single_button_as_new_version_preserves_original_and_increments_v2_v3(
    tmp_path: Path,
):
    base = _make_profile("Mi Control NES", console="nes")
    base_path = save_calibration(base, directory=tmp_path, overwrite=False)

    assert next_version_name("Mi Control NES", directory=tmp_path, console="nes") == "Mi Control NES (v2)"

    vec_new = [0.0] * FEATURE_DIM
    vec_new[FEATURE_NAMES.index("mouth_open")] = 2.5
    v2_prof, v2_path = save_single_button_as_new_version(
        base, "A", [vec_new] * 8, "Boca amplia", directory=tmp_path
    )
    assert v2_prof.name == "Mi Control NES (v2)"
    assert v2_path.exists() and v2_path != base_path
    assert v2_prof.buttons["A"]["label"] == "Boca amplia"
    # La versión original permanece completamente intacta
    orig_reloaded = load_calibration(base_path)
    assert orig_reloaded.buttons["A"]["label"] == "Gesto A"

    # Siguiente versión libre es (v3) incluso partiendo de "(v2)"
    assert next_version_name(v2_prof.name, directory=tmp_path, console="nes") == "Mi Control NES (v3)"


# ---------------------------------------------------------------------------
# 2. Independencia `head_pitch` vs. cejas y mirar abajo + abrir boca simultáneos
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("z_sign", [-1.0, 1.0])
def test_head_pitch_up_does_not_trigger_eyebrow_raise_and_vice_versa(z_sign: float):
    extractor = GeometricFeatureExtractor()
    neutral_lm = _make_full_3d_face(z_sign=z_sign)
    neutral_raw = extractor.extract_raw(neutral_lm, 640, 480)
    assert neutral_raw is not None

    # 1) Mirar hacia ARRIBA (-22°) con cejas relajadas
    look_up_lm = _rotate_pitch(neutral_lm, angle_deg=-22.0, z_sign=z_sign)
    look_up_raw = extractor.extract_raw(look_up_lm, 640, 480)
    assert look_up_raw is not None
    look_up_delta = extractor.normalize_against_neutral(look_up_raw, neutral_raw)

    # 2) Levantar las cejas en pose neutral (sin inclinar la cabeza)
    brow_up_lm = neutral_lm.copy()
    for idx in (107, 105, 70, 336, 334, 300):
        brow_up_lm[idx, 1] -= 0.025
    brow_up_raw = extractor.extract_raw(brow_up_lm, 640, 480)
    assert brow_up_raw is not None
    brow_up_delta = extractor.normalize_against_neutral(brow_up_raw, neutral_raw)

    idx_pitch = FEATURE_NAMES.index("head_pitch")
    brow_indices = [
        FEATURE_NAMES.index(n)
        for n in (
            "brow_left_inner_y",
            "brow_left_mid_y",
            "brow_left_outer_y",
            "brow_right_inner_y",
            "brow_right_mid_y",
            "brow_right_outer_y",
        )
    ]

    # Mirar hacia arriba produce un head_pitch fuerte negativo y CERO elevación falsa de cejas
    assert look_up_delta[idx_pitch] < -1.5
    for b_idx in brow_indices:
        assert abs(look_up_delta[b_idx]) < 1e-4

    # Levantar las cejas NO altera head_pitch y produce señal fuerte en las cejas
    assert abs(brow_up_delta[idx_pitch]) < 1e-6
    assert brow_up_delta[FEATURE_NAMES.index("brow_left_mid_y")] > 1.5
    assert brow_up_delta[FEATURE_NAMES.index("brow_right_mid_y")] > 1.5

    # Clasificador: mirar arriba activa "Arriba" pero NO dispara falsamente "B" (levantar cejas)
    clf = IndependentButtonKNN().fit(
        {
            "Arriba": build_button_entry([look_up_delta.tolist()] * 8, "Mirar arriba", button_name="Arriba"),
            "B": build_button_entry([brow_up_delta.tolist()] * 8, "Subir cejas", button_name="B"),
        }
    )
    res_up = clf.evaluate(look_up_delta)
    assert res_up.scores["Arriba"] > 0.90
    assert res_up.scores["B"] < 0.25


def test_directional_head_down_and_action_open_mouth_decoupled_simultaneous():
    idx_pitch = FEATURE_NAMES.index("head_pitch")
    idx_open = FEATURE_NAMES.index("mouth_open")
    idx_mar = FEATURE_NAMES.index("mouth_aspect_ratio")

    # Simular calibración con leve contaminación cruzada realista:
    # al calibrar "Abajo" el jugador relaja ligeramente la boca (+0.7);
    # al calibrar "A" (abrir boca) inclina ligeramente la cabeza (+0.6).
    down_sample = np.zeros(FEATURE_DIM, dtype=np.float64)
    down_sample[idx_pitch] = 2.2
    down_sample[idx_open] = 0.7

    mouth_sample = np.zeros(FEATURE_DIM, dtype=np.float64)
    mouth_sample[idx_open] = 2.4
    mouth_sample[idx_mar] = 2.0
    mouth_sample[idx_pitch] = 0.6

    # Verificar que los pesos desacoplan cabeza (direccional) vs boca (acción)
    w_down = compute_subspace_weights([down_sample] * 8, button_name="Abajo")
    w_a = compute_subspace_weights([mouth_sample] * 8, button_name="A")
    assert w_down[idx_open] == 0.0
    assert w_a[idx_pitch] == 0.0

    clf = IndependentButtonKNN().fit(
        {
            "Abajo": build_button_entry([down_sample.tolist()] * 8, "Mirar abajo", button_name="Abajo"),
            "A": build_button_entry([mouth_sample.tolist()] * 8, "Abrir la boca", button_name="A"),
        }
    )

    # Hacer ambos a la vez: bajar cabeza + abrir la boca
    combo = np.zeros(FEATURE_DIM, dtype=np.float64)
    combo[idx_pitch] = 2.2
    combo[idx_open] = 2.4
    combo[idx_mar] = 2.0

    res = clf.evaluate(combo)
    assert res.in_deadzone is False
    assert res.scores["Abajo"] > 0.90
    assert res.scores["A"] > 0.90


# ---------------------------------------------------------------------------
# 3. EAR de 6 puntos + blendshapes + filtro anti-parpadeo (< 350 ms) + desacoplamiento sonrisa
# ---------------------------------------------------------------------------


def test_eye_6pt_ear_blendshapes_antimouth_decoupling_and_350ms_blink_filter():
    extractor = GeometricFeatureExtractor()
    neutral_lm = _make_full_3d_face(z_sign=-1.0)
    neutral_bs = {
        "eyeBlinkLeft": 0.02,
        "eyeBlinkRight": 0.02,
        "cheekSquintLeft": 0.02,
        "cheekSquintRight": 0.02,
    }
    neutral_raw = extractor.extract_raw(neutral_lm, 640, 480, blendshapes=neutral_bs)
    assert neutral_raw is not None

    # Verificar que la función 6pt EAR usa los 6 puntos exactos pedidos
    assert LM_LEFT_EYE_6PT == (33, 160, 158, 133, 153, 144)
    assert LM_RIGHT_EYE_6PT == (362, 385, 387, 263, 373, 380)
    ear_open = compute_eye_aspect_ratio_6pt(neutral_lm, LM_LEFT_EYE_6PT)
    assert ear_open > 0.25

    # 1) Guiño / cierre ojo izquierdo real (EAR colapsa + blendshape eyeBlinkLeft alto bajo luz fuerte)
    wink_lm = neutral_lm.copy()
    wink_lm[160, 1] = neutral_lm[33, 1] - 0.001
    wink_lm[158, 1] = neutral_lm[33, 1] - 0.001
    wink_lm[144, 1] = neutral_lm[33, 1] + 0.001
    wink_lm[153, 1] = neutral_lm[33, 1] + 0.001
    wink_bs = {
        "eyeBlinkLeft": 0.92,
        "eyeBlinkRight": 0.04,
        "cheekSquintLeft": 0.10,
        "cheekSquintRight": 0.05,
    }
    wink_raw = extractor.extract_raw(wink_lm, 640, 480, blendshapes=wink_bs)
    assert wink_raw is not None
    wink_delta = extractor.normalize_against_neutral(wink_raw, neutral_raw)
    assert wink_delta[FEATURE_NAMES.index("eye_blink_left")] > 1.8

    # 2) Hablar / sonreír amplio (suben mejillas y comisuras + ligero estrechamiento EAR, ojos abiertos)
    smile_lm = neutral_lm.copy()
    smile_lm[61, 1] -= 0.024
    smile_lm[291, 1] -= 0.024
    smile_lm[205, 1] -= 0.018
    smile_lm[425, 1] -= 0.018
    # Leve estrechamiento del párpado inferior inducido por mejilla al sonreír
    smile_lm[144, 1] -= 0.004
    smile_lm[153, 1] -= 0.004
    smile_bs = {
        "eyeBlinkLeft": 0.08,
        "eyeBlinkRight": 0.08,
        "cheekSquintLeft": 0.65,
        "cheekSquintRight": 0.65,
    }
    smile_raw = extractor.extract_raw(smile_lm, 640, 480, blendshapes=smile_bs)
    assert smile_raw is not None
    smile_delta = extractor.normalize_against_neutral(smile_raw, neutral_raw)

    # Clasificador con guiño izquierdo en botón "Select" y abrir boca en "A"
    clf = IndependentButtonKNN(ClassifierConfig(deadzone_radius=0.55)).fit(
        {
            "Select": build_button_entry([wink_delta.tolist()] * 8, "Guino izquierdo", button_name="Select"),
        }
    )
    assert clf.is_eye_button("Select") is True

    # Sonreír / hablar NO dispara el guiño
    res_smile = clf.evaluate(smile_delta)
    assert res_smile.scores["Select"] < 0.35

    # Filtro anti-parpadeo (< 350 ms) en ActionManager:
    sink = DryRunInputSink()
    mgr = ActionManager(
        sink=sink,
        config=ActionManagerConfig(
            sensitivity_threshold=0.55,
            debounce_frames=3,
            eye_blink_filter_ms=350,
        ),
    )
    res_wink = clf.evaluate(wink_delta)
    assert res_wink.scores["Select"] > 0.85
    assert "Select" in res_wink.eye_buttons

    # Parpadeo natural corto de 200 ms (0, 50, 100, 150, 200 ms) -> NO debe activar
    for t_ms in (1000, 1050, 1100, 1150, 1200):
        st = mgr.update(res_wink, face_detected=True, now_ms=t_ms)
        assert st.active_buttons == ()
        assert sink.pressed_buttons() == set()

    # Soltar el parpadeo natural (abrir ojos) reinicia el temporizador
    res_neutral = clf.evaluate(np.zeros(FEATURE_DIM, dtype=np.float64))
    mgr.update(res_neutral, face_detected=True, now_ms=1250)

    # Guiño sostenido voluntario >= 350 ms (2000 -> 2350 ms) -> ACTIVA con fiabilidad
    for t_ms in (2000, 2050, 2100, 2200, 2300):
        st = mgr.update(res_wink, face_detected=True, now_ms=t_ms)
        assert st.active_buttons == ()
    st_ok = mgr.update(res_wink, face_detected=True, now_ms=2350)
    assert st_ok.active_buttons == ("Select",)
    assert sink.pressed_buttons() == {"Select"}


# ---------------------------------------------------------------------------
# 4. Prueba previa: pausa tras 2 fallos + las 4 opciones exactas y reintento
# ---------------------------------------------------------------------------


def test_pretest_two_failures_pause_and_offer_exact_four_options(tmp_path: Path):
    _get_qapp()
    from ui.floating_overlay import FloatingCameraOverlay
    from ui.pretest.dialog import PreTestDialog
    from ui.vision_service import VisionService

    prof = _make_profile("Configuración General", console="prototipo")
    store = AttemptCounterStore(storage_path=tmp_path / "attempts.json")
    vision = VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False)
    overlay = FloatingCameraOverlay()

    dlg = PreTestDialog(
        profile=prof,
        vision=vision,
        overlay=overlay,
        counter_store=store,
        assigned_games=("La culebrita (Snake)", "Pong"),
        game_title="La culebrita (Snake)",
        suggested_version_name="Configuración General (v2)",
    )

    # Pasar comprobación neutral
    st = dlg.controller.submit_neutral_check(
        NeutralCompatibilityResult(True, 0.2, 1.8, "OK"), now_s=0.0
    )
    dlg._render_status(st)
    assert dlg.controller.phase == PreTestPhase.WAITING_GESTURE
    assert dlg.failure_options_panel.isHidden() is True

    # Fallar 2 intentos en el primer botón ("Arriba")
    dlg._on_manual_fail_attempt()
    assert dlg.controller.phase == PreTestPhase.WAITING_GESTURE
    dlg._on_manual_fail_attempt()
    assert dlg.controller.phase == PreTestPhase.FAILED

    # La prueba queda PAUSADA (timer detenido, sin cerrar el diálogo ni bloquear al usuario)
    assert dlg._tick_timer.isActive() is False
    assert dlg.failure_options_panel.isHidden() is False
    assert "La culebrita (Snake)" in dlg.lbl_failure_affected_games.text()
    assert "Pong" in dlg.lbl_failure_affected_games.text()

    # Verificar que existen exactamente las 4 opciones pedidas
    btns = dlg.failure_option_buttons()
    assert len(btns) == 4
    assert "Volver a intentar prueba" in btns[0].text()
    assert "Recalibrar solo" in btns[1].text() and "actualizar actual" in btns[1].text()
    assert "Guardar cambio como una nueva versión" in btns[2].text()
    assert "Configuración General (v2)" in btns[2].text()
    assert "Recalibrar configuración completa" in btns[3].text()

    # Opción 1: «Volver a intentar prueba» reinicia los intentos y reanuda sin cambiar de config
    dlg.btn_retry_test.click()
    assert dlg.selected_failure_action == PreTestFailureAction.RETRY_TEST
    assert dlg.controller.phase == PreTestPhase.WAITING_GESTURE
    assert store.get(prof.name, "Arriba") == 0
    assert dlg.failure_options_panel.isHidden() is True
    assert dlg._tick_timer.isActive() is True

    # Volver a fallar 2 veces para probar señales de las opciones 2, 3 y 4
    signals_captured: list[tuple[str, str]] = []
    dlg.recalibrate_button_chosen.connect(lambda b: signals_captured.append(("update", b)))
    dlg.recalibrate_button_new_version_chosen.connect(
        lambda b: signals_captured.append(("new_version", b))
    )
    dlg.recalibrate_full_profile_requested.connect(lambda: signals_captured.append(("full", "*")))

    dlg._on_manual_fail_attempt()
    dlg._on_manual_fail_attempt()
    assert dlg.controller.phase == PreTestPhase.FAILED
    dlg.btn_recal_single.click()
    assert signals_captured[-1] == ("update", "Arriba")

    # Probar Opción 3 (nueva versión) en un diálogo nuevo
    dlg2 = PreTestDialog(
        profile=prof,
        vision=vision,
        overlay=overlay,
        counter_store=AttemptCounterStore(),
        game_title="Pong",
        suggested_version_name="Configuración General (v2)",
    )
    dlg2.recalibrate_button_new_version_chosen.connect(
        lambda b: signals_captured.append(("new_version", b))
    )
    dlg2._render_status(
        dlg2.controller.submit_neutral_check(
            NeutralCompatibilityResult(True, 0.2, 1.8, "OK"), now_s=0.0
        )
    )
    dlg2._on_manual_fail_attempt()
    dlg2._on_manual_fail_attempt()
    dlg2.btn_recal_new_version.click()
    assert signals_captured[-1] == ("new_version", "Arriba")

    # Probar Opción 4 (recalibrar configuración completa)
    dlg3 = PreTestDialog(
        profile=prof,
        vision=vision,
        overlay=overlay,
        counter_store=AttemptCounterStore(),
    )
    dlg3.recalibrate_full_profile_requested.connect(
        lambda: signals_captured.append(("full", "*"))
    )
    dlg3._render_status(
        dlg3.controller.submit_neutral_check(
            NeutralCompatibilityResult(True, 0.2, 1.8, "OK"), now_s=0.0
        )
    )
    dlg3._on_manual_fail_attempt()
    dlg3._on_manual_fail_attempt()
    dlg3.btn_recal_full.click()
    assert signals_captured[-1] == ("full", "*")
    overlay.force_close()


def test_new_version_assignment_only_affects_current_game(tmp_path: Path):
    """Opción 3: guardar como nueva versión asigna `(v2)` solo al juego actual sin tocar los demás."""
    lib = ConfigurationLibrary(tmp_path)
    base = _make_profile("Configuración General", console="prototipo")
    base_path = save_calibration(base, directory=tmp_path, overwrite=False)
    lib.set_general_config("prototipo", base_path, base)
    lib.assign_config_to_game("prototipo", "snake", "La culebrita (Snake)", base.name)
    lib.assign_config_to_game("prototipo", "pong", "Pong", base.name)

    vec = [0.0] * FEATURE_DIM
    vec[FEATURE_NAMES.index("mouth_open")] = 2.2
    v2_prof, _v2_path = save_single_button_as_new_version(
        base, "A", [vec] * 8, "Boca abierta v2", directory=tmp_path
    )
    # Asignar la nueva versión solo al juego actual ("snake")
    lib.assign_config_to_game("prototipo", "snake", "La culebrita (Snake)", v2_prof.name)

    assert lib.get_games_for_config("prototipo", v2_prof.name) == ["La culebrita (Snake)"]
    assert lib.get_last_config_for_game("prototipo", "snake") == "Configuración General (v2)"
    # "Pong" sigue intacto con "Configuración General"
    assert lib.get_last_config_for_game("prototipo", "pong") == "Configuración General"


# ---------------------------------------------------------------------------
# 5. Mejoras Ronda 3: pausa 0.7 s, invarianza head_yaw, ~70 landmarks,
#    probador en vivo en Diagnóstico, auto-pausa por foco y ventana RetroArch
# ---------------------------------------------------------------------------


def _rotate_yaw(landmarks: np.ndarray, angle_deg: float, z_sign: float = -1.0) -> np.ndarray:
    """Rota rígidamente la cabeza en yaw (+angle = girar derecha, -angle = girar izquierda)."""
    aspect = 640.0 / 480.0
    pts = np.empty_like(landmarks)
    pts[:, 0] = (landmarks[:, 0] - 0.5) * aspect
    pts[:, 1] = landmarks[:, 1] - 0.5
    pts[:, 2] = landmarks[:, 2] * aspect

    theta = math.radians(angle_deg)
    c, s = math.cos(theta), math.sin(theta)
    z_cam = pts[:, 2] * z_sign
    x_new = pts[:, 0] * c + z_cam * s
    z_cam_new = -pts[:, 0] * s + z_cam * c

    out = np.empty_like(landmarks)
    out[:, 0] = 0.5 + x_new / aspect
    out[:, 1] = 0.5 + pts[:, 1]
    out[:, 2] = (z_cam_new * z_sign) / aspect
    return out


def test_sampling_countdown_reduced_to_0_7s_with_8_samples():
    from recognition.sampling import SamplingConfig

    cfg = SamplingConfig()
    assert cfg.samples_required == 8
    assert cfg.sample_duration_s == pytest.approx(2.0)
    assert cfg.countdown_s == pytest.approx(0.7)


@pytest.mark.parametrize("z_sign", [-1.0, 1.0])
def test_head_yaw_invariance_vs_unilateral_smile_cheek_and_zero_head_weights(z_sign: float):
    from recognition.storage import align_raw_sample_to_base_neutral

    extractor = GeometricFeatureExtractor()
    neutral_lm = _make_full_3d_face(z_sign=z_sign)
    neutral_bs = {
        "mouthSmileLeft": 0.02,
        "mouthSmileRight": 0.02,
        "cheekSquintLeft": 0.02,
        "cheekSquintRight": 0.02,
    }
    neutral_raw = extractor.extract_raw(neutral_lm, 640, 480, blendshapes=neutral_bs)
    assert neutral_raw is not None

    # 1) Giro fuerte de cabeza (head_yaw +24°) con rostro relajado
    yaw_lm = _rotate_yaw(neutral_lm, angle_deg=24.0, z_sign=z_sign)
    yaw_raw = extractor.extract_raw(yaw_lm, 640, 480, blendshapes=neutral_bs)
    assert yaw_raw is not None
    yaw_delta = extractor.normalize_against_neutral(yaw_raw, neutral_raw)

    # 2) Sonrisa/mejilla unilateral real (comisura y mejilla izquierda arriba + blendshapes)
    smirk_lm = neutral_lm.copy()
    smirk_lm[61, 0] -= 0.014
    smirk_lm[61, 1] -= 0.022
    smirk_lm[205, 1] -= 0.018
    smirk_bs = {
        "mouthSmileLeft": 0.85,
        "mouthSmileRight": 0.05,
        "cheekSquintLeft": 0.78,
        "cheekSquintRight": 0.04,
    }
    smirk_raw = extractor.extract_raw(smirk_lm, 640, 480, blendshapes=smirk_bs)
    assert smirk_raw is not None
    smirk_delta = extractor.normalize_against_neutral(smirk_raw, neutral_raw)

    idx_yaw = FEATURE_NAMES.index("head_yaw")
    idx_pitch = FEATURE_NAMES.index("head_pitch")
    idx_roll = FEATURE_NAMES.index("head_roll")

    # El giro de cabeza produce head_yaw fuerte pero NO contamina boca/mejilla
    assert abs(yaw_delta[idx_yaw]) > 1.2
    for fname in (
        "mouth_shift_x",
        "mouth_smile_asym",
        "mouth_corner_left_y",
        "mouth_corner_right_y",
        "cheek_lift_avg",
    ):
        assert abs(yaw_delta[FEATURE_NAMES.index(fname)]) < 0.20

    # La sonrisa unilateral sí produce señal fuerte en sonrisa/mejilla
    assert smirk_delta[FEATURE_NAMES.index("mouth_corner_left_y")] > 1.2
    assert smirk_delta[FEATURE_NAMES.index("cheek_lift_avg")] > 0.8

    # Pesos de cabeza forzados a 0.0 cuando un botón de acción tiene energía principal facial
    contaminated_smirk = smirk_delta.copy()
    contaminated_smirk[idx_yaw] = 0.8
    contaminated_smirk[idx_pitch] = 0.5
    contaminated_smirk[idx_roll] = 0.4
    w_action = compute_subspace_weights([contaminated_smirk] * 8, button_name="A")
    assert w_action[idx_yaw] == 0.0
    assert w_action[idx_pitch] == 0.0
    assert w_action[idx_roll] == 0.0

    # Clasificador: girar la cabeza activa "Derecha" y NO dispara el botón de sonrisa "A"
    clf = IndependentButtonKNN().fit(
        {
            "Derecha": build_button_entry([yaw_delta.tolist()] * 8, "Girar derecha", button_name="Derecha"),
            "A": build_button_entry([contaminated_smirk.tolist()] * 8, "Sonrisa izq", button_name="A"),
        }
    )
    res_yaw = clf.evaluate(yaw_delta)
    assert res_yaw.scores["Derecha"] > 0.85
    assert res_yaw.scores["A"] < 0.25

    res_smirk = clf.evaluate(smirk_delta)
    assert res_smirk.scores["A"] > 0.85

    # Alineación de muestra de recalibración de 1 botón: sample - session_neutral + base_neutral
    base_n = np.linspace(0.1, 0.5, FEATURE_DIM)
    sess_n = base_n + 0.15
    raw_sample = sess_n + 0.42
    aligned = align_raw_sample_to_base_neutral(raw_sample, sess_n, base_n)
    assert np.allclose(aligned, base_n + 0.42, atol=1e-9)


def test_camera_preview_draws_approx_70_landmarks_including_6pt_eyes_and_contours():
    from ui.theme.layout import (
        EYE_LEFT_CONTOUR,
        EYE_RIGHT_CONTOUR,
        OVERLAY_LANDMARK_INDICES,
        draw_landmarks_on_bgr,
    )

    assert 65 <= len(OVERLAY_LANDMARK_INDICES) <= 75
    assert len(set(OVERLAY_LANDMARK_INDICES)) == len(OVERLAY_LANDMARK_INDICES)
    assert EYE_LEFT_CONTOUR == (33, 160, 158, 133, 153, 144)
    assert EYE_RIGHT_CONTOUR == (362, 385, 387, 263, 373, 380)
    for idx in EYE_LEFT_CONTOUR + EYE_RIGHT_CONTOUR:
        assert idx in OVERLAY_LANDMARK_INDICES

    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    lm = _make_full_3d_face()
    drawn = draw_landmarks_on_bgr(frame, lm)
    assert drawn.shape == frame.shape
    assert int(drawn.sum()) > 0


def test_diagnostics_live_gesture_tester_updates_bars_and_green_threshold_state():
    _get_qapp()
    from input.manager import ActionState
    from ui.diagnostics_view import DiagnosticsView

    prof = _make_profile("Configuración General", console="prototipo")
    prof.sensitivity = 0.55
    view = DiagnosticsView()
    view.set_active_profile(prof)
    view.set_live_tester_running(True)

    bars = view.live_progress_bars
    assert set(bars.keys()) == set(prof.buttons.keys())

    # Enviar frame + puntuaciones en vivo: "A" supera umbral (85 %), "Start" queda abajo (20 %)
    frame = np.full((240, 320, 3), 80, dtype=np.uint8)
    lm = _make_full_3d_face()
    view.update_live_frame(frame, lm, face_detected=True)

    state = ActionState(
        active_buttons=("A",),
        face_detected=True,
        in_deadzone=False,
        scores={"A": 0.85, "Start": 0.20, "Arriba": 0.60},
    )
    view.update_live_scores(state, threshold=0.55)

    assert bars["A"].value() == 85
    assert bars["Start"].value() == 20
    assert bars["Arriba"].value() == 60
    assert view.is_button_highlighted_active("A") is True
    assert view.is_button_highlighted_active("Arriba") is True
    assert view.is_button_highlighted_active("Start") is False
    assert "#30d158" in bars["A"].styleSheet().lower()
    assert "#0a84ff" in bars["Start"].styleSheet().lower()


def test_out_of_focus_guard_pauses_sendinput_releases_keys_and_shows_overlay_badge():
    _get_qapp()
    from recognition.interfaces import ClassificationResult
    from ui.floating_overlay import FOCUS_PAUSED_LABEL, FloatingCameraOverlay

    current_fg = {"pid": 1001}
    sink = DryRunInputSink()
    mgr = ActionManager(
        sink=sink,
        config=ActionManagerConfig(sensitivity_threshold=0.55, debounce_frames=2),
    )
    mgr.set_foreground_guard(
        {1001},
        foreground_pid_provider=lambda: current_fg["pid"],
    )

    cls_res = ClassificationResult(
        scores={"A": 0.92},
        in_deadzone=False,
        neutral_distance=2.0,
    )

    # 1) Ventana de juego en primer plano -> activa "A" normalmente
    mgr.update(cls_res, face_detected=True, now_ms=100)
    st_active = mgr.update(cls_res, face_detected=True, now_ms=150)
    assert st_active.focus_paused is False
    assert st_active.active_buttons == ("A",)
    assert sink.pressed_buttons() == {"A"}

    # 2) Usuario cambia a otra aplicación (navegador PID 9999) -> pausa y libera teclas
    current_fg["pid"] = 9999
    st_bg = mgr.update(cls_res, face_detected=True, now_ms=200)
    assert st_bg.focus_paused is True
    assert st_bg.active_buttons == ()
    assert st_bg.newly_released == ("A",)
    assert sink.pressed_buttons() == set()

    # La ventana flotante refleja el estado «Pausado (ventana en segundo plano)»
    overlay = FloatingCameraOverlay()
    overlay.update_view(None, None, st_bg)
    assert overlay.is_focus_paused is True
    assert overlay.focus_status_text == FOCUS_PAUSED_LABEL == "Pausado (ventana en segundo plano)"

    # 3) Usuario regresa al juego (PID 1001) -> reanuda inyección normalmente
    current_fg["pid"] = 1001
    mgr.update(cls_res, face_detected=True, now_ms=250)
    st_resumed = mgr.update(cls_res, face_detected=True, now_ms=300)
    assert st_resumed.focus_paused is False
    assert st_resumed.active_buttons == ("A",)
    assert sink.pressed_buttons() == {"A"}
    overlay.update_view(None, None, st_resumed)
    assert overlay.is_focus_paused is False
    assert overlay.focus_status_text == ""
    overlay.force_close()


def test_retroarch_config_sync_sets_large_default_window_and_4_3_aspect(tmp_path: Path):
    from emulator.retroarch import (
        DEFAULT_RETROARCH_VIDEO_SETTINGS,
        read_retroarch_config,
        sync_retroarch_config,
    )

    cfg = tmp_path / "retroarch.cfg"
    cfg.write_text(
        'video_driver = "gl"\n'
        'video_windowed_position_width = "320"\n'
        'video_windowed_position_height = "240"\n'
        'video_scale_integer = "true"\n'
        'aspect_ratio_index = "0"\n',
        encoding="utf-8",
    )

    report = sync_retroarch_config(cfg, console_id="nes")
    parsed = read_retroarch_config(cfg)

    assert parsed["video_driver"] == "gl"
    assert parsed["video_windowed_position_width"] == "1152"
    assert parsed["video_windowed_position_height"] == "864"
    assert parsed["video_scale_integer"] == "false"
    assert parsed["aspect_ratio_index"] == "22"
    assert parsed["video_fullscreen"] == "false"
    assert report.video_updates == DEFAULT_RETROARCH_VIDEO_SETTINGS


# ---------------------------------------------------------------------------
# 6. Correcciones exactas: prioridad head_yaw en Izquierda/Derecha (perfil
#    guardado Configuración_General_2.json), cejas vs Arriba y botones >= 40 px
# ---------------------------------------------------------------------------


def test_loading_configuracion_general_2_reassigns_head_yaw_1_and_zeros_mouth_shift_x(
    tmp_path: Path,
):
    import json
    from recognition import CalibrationClassifier, load_calibration_profile

    idx_yaw = FEATURE_NAMES.index("head_yaw")
    idx_pitch = FEATURE_NAMES.index("head_pitch")
    idx_shift = FEATURE_NAMES.index("mouth_shift_x")
    idx_asym = FEATURE_NAMES.index("mouth_smile_asym")
    idx_cl = FEATURE_NAMES.index("mouth_corner_left_y")
    idx_cr = FEATURE_NAMES.index("mouth_corner_right_y")
    idx_cheek = FEATURE_NAMES.index("cheek_lift_avg")

    # Simular un perfil antiguo guardado como Configuración_General_2.json donde
    # mouth_shift_x dominaba sobre head_yaw y los pesos guardados estaban obsoletos.
    left_vec = [0.0] * FEATURE_DIM
    left_vec[idx_yaw] = -1.70
    left_vec[idx_shift] = 2.46
    left_vec[idx_asym] = 1.38
    left_vec[idx_cr] = -0.80
    left_vec[idx_cheek] = 0.65

    right_vec = [0.0] * FEATURE_DIM
    right_vec[idx_yaw] = 1.66
    right_vec[idx_shift] = -2.64
    right_vec[idx_asym] = -2.02
    left_stale_w = [0.0] * FEATURE_DIM
    left_stale_w[idx_yaw] = 0.69
    left_stale_w[idx_shift] = 1.0

    up_vec = [0.0] * FEATURE_DIM
    up_vec[idx_pitch] = -2.23
    up_vec[FEATURE_NAMES.index("eye_left_ear")] = -1.08
    up_vec[FEATURE_NAMES.index("eye_right_ear")] = -1.35
    up_vec[FEATURE_NAMES.index("eye_blink_left")] = 1.14
    up_vec[FEATURE_NAMES.index("brow_left_mid_y")] = 0.90

    legacy_payload = {
        "schema_version": 1,
        "name": "Configuración General 2",
        "console": "prototipo",
        "is_general": True,
        "sensitivity": 0.60,
        "deadzone_radius": 0.55,
        "debounce_frames": 3,
        "hold_confirm_ms": 600,
        "neutral": {
            "version": 1,
            "duration_s": 2.0,
            "sample_count": 32,
            "feature_names": list(FEATURE_NAMES),
            "raw_vector": [0.0] * FEATURE_DIM,
            "spread": [0.01] * FEATURE_DIM,
        },
        "buttons": {
            "Izquierda": {
                "label": "Girar cabeza izquierda",
                "samples": [list(left_vec) for _ in range(8)],
                "weights": list(left_stale_w),
            },
            "Derecha": {
                "label": "Girar cabeza derecha",
                "samples": [list(right_vec) for _ in range(8)],
                "weights": list(left_stale_w),
            },
            "Arriba": {
                "label": "Mirar arriba",
                "samples": [list(up_vec) for _ in range(8)],
                "weights": [0.5] * FEATURE_DIM,
            },
        },
    }

    cfg_path = tmp_path / "Configuración_General_2.json"
    cfg_path.write_text(json.dumps(legacy_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # 1) Al cargar con load_calibration_profile, se recalculan los pesos automáticamente
    prof = load_calibration_profile(cfg_path)
    for btn in ("Izquierda", "Derecha"):
        w = prof.buttons[btn]["weights"]
        assert w[idx_yaw] == pytest.approx(1.0)
        assert w[idx_shift] == 0.0
        assert w[idx_asym] == 0.0
        assert w[idx_cl] == 0.0
        assert w[idx_cr] == 0.0
        assert w[idx_cheek] == 0.0

    # 2) Al cargar en CalibrationClassifier, también se recalculan y girar la cabeza
    # activa Izquierda/Derecha al 100 % incluso con mouth_shift_x == 0.0 (compensado 3D)
    clf = CalibrationClassifier().fit(prof.buttons)
    for btn in ("Izquierda", "Derecha"):
        w_clf = clf.get_button_weights(btn)
        assert w_clf is not None
        assert w_clf[idx_yaw] == pytest.approx(1.0)
        assert w_clf[idx_shift] == 0.0

    live_left = np.zeros(FEATURE_DIM, dtype=np.float64)
    live_left[idx_yaw] = -1.70
    assert clf.evaluate(live_left).scores["Izquierda"] == pytest.approx(1.0, abs=1e-4)

    live_right = np.zeros(FEATURE_DIM, dtype=np.float64)
    live_right[idx_yaw] = 1.66
    assert clf.evaluate(live_right).scores["Derecha"] == pytest.approx(1.0, abs=1e-4)


@pytest.mark.parametrize("z_sign", [-1.0, 1.0])
def test_raising_eyebrows_and_eye_motion_never_triggers_arriba(z_sign: float):
    extractor = GeometricFeatureExtractor()
    neutral_lm = _make_full_3d_face(z_sign=z_sign)
    neutral_raw = extractor.extract_raw(neutral_lm, 640, 480)
    assert neutral_raw is not None

    # Levantar las cejas fuerte + arrastrar entrecejo (168) + abrir/estrechar párpados
    brows_eyes_lm = neutral_lm.copy()
    for idx in (107, 105, 70, 336, 334, 300):
        brows_eyes_lm[idx, 1] -= 0.028
    brows_eyes_lm[168, 1] -= 0.012  # arrastre de piel en el entrecejo (glabella)
    for idx in (159, 160, 158, 386, 385, 387):
        brows_eyes_lm[idx, 1] -= 0.005
    brows_eyes_raw = extractor.extract_raw(brows_eyes_lm, 640, 480)
    assert brows_eyes_raw is not None
    brows_eyes_delta = extractor.normalize_against_neutral(brows_eyes_raw, neutral_raw)

    idx_pitch = FEATURE_NAMES.index("head_pitch")
    # Normal facial 3D rígida: head_pitch es exactamente 0 ante cejas, entrecejo y párpados
    assert abs(brows_eyes_delta[idx_pitch]) < 1e-6

    # Calibración realista de "Arriba" y "Abajo" con contaminación en ojos y cejas
    up_sample = np.zeros(FEATURE_DIM, dtype=np.float64)
    up_sample[idx_pitch] = -2.23
    up_sample[FEATURE_NAMES.index("eye_left_ear")] = -1.10
    up_sample[FEATURE_NAMES.index("eye_right_ear")] = -1.35
    up_sample[FEATURE_NAMES.index("eye_blink_left")] = 1.15
    up_sample[FEATURE_NAMES.index("eye_blink_right")] = 1.05
    up_sample[FEATURE_NAMES.index("brow_left_mid_y")] = 1.20
    up_sample[FEATURE_NAMES.index("brow_right_mid_y")] = 1.15

    down_sample = np.zeros(FEATURE_DIM, dtype=np.float64)
    down_sample[idx_pitch] = 2.60
    down_sample[FEATURE_NAMES.index("eye_left_ear")] = 1.40
    down_sample[FEATURE_NAMES.index("eye_right_ear")] = 1.30

    for bname, sample in (("Arriba", up_sample), ("Abajo", down_sample)):
        w = compute_subspace_weights([sample] * 8, button_name=bname)
        assert w[idx_pitch] == pytest.approx(1.0)
        for fname in (
            "eye_left_ear",
            "eye_right_ear",
            "eye_ear_asym",
            "eye_blink_left",
            "eye_blink_right",
            "brow_left_inner_y",
            "brow_left_mid_y",
            "brow_left_outer_y",
            "brow_right_inner_y",
            "brow_right_mid_y",
            "brow_right_outer_y",
            "brow_furrow",
            "brow_asym",
        ):
            assert w[FEATURE_NAMES.index(fname)] == 0.0

    clf = IndependentButtonKNN().fit(
        {
            "Arriba": build_button_entry([up_sample.tolist()] * 8, "Mirar arriba", button_name="Arriba"),
            "Abajo": build_button_entry([down_sample.tolist()] * 8, "Mirar abajo", button_name="Abajo"),
        }
    )

    # Levantar las cejas NO dispara Arriba ni Abajo
    res_brows = clf.evaluate(brows_eyes_delta)
    assert res_brows.scores["Arriba"] < 0.15
    assert res_brows.scores["Abajo"] < 0.15


def test_pretest_paused_dialog_minimum_size_scroll_area_and_40px_buttons(tmp_path: Path):
    app = _get_qapp()
    from ui.floating_overlay import FloatingCameraOverlay
    from ui.pretest.dialog import PreTestDialog
    from ui.vision_service import VisionService

    prof = _make_profile("Configuración General", console="prototipo")
    store = AttemptCounterStore(storage_path=tmp_path / "attempts_layout.json")
    vision = VisionService(provider_factory=_NoOpFaceProvider, use_real_sendinput=False)
    overlay = FloatingCameraOverlay()

    dlg = PreTestDialog(
        profile=prof,
        vision=vision,
        overlay=overlay,
        counter_store=store,
        assigned_games=("La culebrita (Snake)", "Pong"),
        game_title="La culebrita (Snake)",
        suggested_version_name="Configuración General (v2)",
    )

    assert dlg.minimumWidth() >= 820
    assert dlg.minimumHeight() >= 580
    assert dlg.right_scroll.widgetResizable() is True
    assert dlg.right_scroll.widget() is dlg.failure_options_panel

    # Pasar comprobación neutral y provocar pausa por 2 fallos
    dlg._render_status(
        dlg.controller.submit_neutral_check(
            NeutralCompatibilityResult(True, 0.2, 1.8, "OK"), now_s=0.0
        )
    )
    dlg._on_manual_fail_attempt()
    dlg._on_manual_fail_attempt()
    assert dlg.controller.phase == PreTestPhase.FAILED

    dlg.show()
    app.processEvents()

    btns = dlg.failure_option_buttons()
    assert len(btns) == 4
    for btn in btns:
        assert btn.minimumHeight() >= 40
        assert btn.height() >= 40

    dlg.reject()
    overlay.force_close()


# ---------------------------------------------------------------------------
# 7. Propiedad exclusiva de cámara y reconexión limpia sin «Sin señal de cámara»
#    en transiciones Diagnóstico -> Juegos -> Prueba Previa -> Calibración
# ---------------------------------------------------------------------------


def test_exclusive_camera_navigation_diagnostics_games_pretest_calibration_no_lock(
    tmp_path: Path,
):
    app = _get_qapp()
    from ui.main_window import MainWindow
    from ui.pretest.dialog import PreTestDialog
    from ui.vision_service import VisionService

    # Verificar estáticamente que DiagnosticsView nunca abre un cv2.VideoCapture propio
    diag_src = (
        Path(__file__).resolve().parent.parent / "ui" / "diagnostics_view.py"
    ).read_text(encoding="utf-8")
    assert "VideoCapture" not in diag_src

    # Simulador estricto de cámara exclusiva de Windows:
    # - Falla si se intenta abrir una segunda instancia mientras sigue abierta.
    # - Tras un stop(), simula 2 intentos breves de dispositivo ocupado para validar los 3 reintentos.
    hw_state = {
        "in_use": False,
        "open_calls": 0,
        "close_calls": 0,
        "busy_remaining": 0,
        "frame_seq": 0,
    }

    class _ExclusiveCameraProvider(FaceProvider):
        def __init__(self) -> None:
            self._running = False

        def start(self) -> None:
            if hw_state["in_use"]:
                raise RuntimeError("Bloqueo exclusivo: cámara ya abierta por otra instancia")
            if hw_state["busy_remaining"] > 0:
                hw_state["busy_remaining"] -= 1
                raise RuntimeError("DirectShow liberando dispositivo")
            hw_state["in_use"] = True
            hw_state["open_calls"] += 1
            self._running = True

        def stop(self) -> None:
            if self._running:
                self._running = False
                hw_state["in_use"] = False
                hw_state["close_calls"] += 1
                hw_state["busy_remaining"] = 2  # Simular ocupación breve tras release()

        def is_running(self) -> bool:
            return self._running

        def get_latest(self, timeout_s=None):
            if not self._running:
                return None
            hw_state["frame_seq"] += 1
            frame = np.full((240, 320, 3), 120, dtype=np.uint8)
            return FaceObservation(
                timestamp_ms=hw_state["frame_seq"] * 50,
                face_detected=True,
                landmarks=_make_full_3d_face(),
                frame_width=320,
                frame_height=240,
                frame_bgr=frame,
            )

    vision = VisionService(
        provider_factory=_ExclusiveCameraProvider,
        use_real_sendinput=False,
        open_retries=3,
        open_retry_delay_s=0.01,
    )
    camera_errors: list[str] = []
    camera_ready_events: list[int] = []
    vision.camera_error.connect(camera_errors.append)
    vision.camera_ready.connect(lambda: camera_ready_events.append(1))

    # Preparar configuración general de prototipo para poder abrir Prueba Previa y Calibración
    prof = _make_profile("Configuración General", console="prototipo")
    save_calibration(prof, directory=tmp_path, overwrite=True)

    win = MainWindow(
        calibrations_dir=tmp_path,
        run_startup_check=False,
        probe_camera_on_startup=False,
        vision_service=vision,
    )
    win.library.set_general_config(
        "prototipo", tmp_path / "Configuración_General.json", prof
    )
    win._set_active_profile(prof, tmp_path / "Configuración_General.json", require_pretest=True)

    # 1) DIAGNÓSTICO: iniciar probador en vivo (abre cámara exclusiva 1 vez y entrega frame)
    win._navigate("diagnostics")
    win._on_diagnostics_live_tester_toggled(True)
    vision._poll_once()
    assert win.diagnostics_view.is_live_tester_running is True
    assert vision.is_running() is True
    assert vision.has_recent_frames(1.0) is True
    assert hw_state["open_calls"] == 1
    assert len(camera_ready_events) == 1
    assert camera_errors == []

    # Re-comprobar entorno estando en Diagnóstico NO abre un segundo VideoCapture ni da error
    rep = win.run_startup_diagnostic(probe_camera=True)
    assert rep.camera_available is True
    assert hw_state["open_calls"] == 1
    assert camera_errors == []

    # 2) DIAGNÓSTICO -> JUEGOS: detiene probe de UI y pasa a standby sin cerrar VideoCapture (sesión única)
    win._navigate("games")
    assert win.diagnostics_view.is_live_tester_running is False
    assert vision.is_running() is True
    assert hw_state["open_calls"] == 1
    assert hw_state["close_calls"] == 0

    # 3) Activar «Jugar sin gestos» explícitamente SÍ libera VideoCapture; al desmarcarlo reabre con 3 reintentos
    win.set_no_gestures_mode(True)
    assert vision.is_running() is False
    assert hw_state["in_use"] is False
    assert hw_state["close_calls"] == 1
    win.set_no_gestures_mode(False)

    # 4) JUEGOS -> PRUEBA PREVIA: reabre tras ocupación breve usando los 3 reintentos sin error
    dlg = PreTestDialog(
        profile=prof,
        vision=vision,
        overlay=win.overlay,
        counter_store=win.attempt_counters,
        parent=win,
    )
    vision._poll_once()
    assert vision.is_running() is True
    assert vision.has_recent_frames(1.0) is True
    assert hw_state["open_calls"] == 2
    assert len(camera_ready_events) == 2
    assert camera_errors == []

    # 5) PRUEBA PREVIA -> CALIBRACIÓN: reutiliza la sesión activa SIN abrir una segunda cámara
    dlg.recalibrate_button_chosen.connect(
        lambda btn: win._on_recalibrate_single_button(
            prof, tmp_path / "Configuración_General.json", btn
        )
    )
    dlg._render_status(
        dlg.controller.submit_neutral_check(
            NeutralCompatibilityResult(True, 0.2, 1.8, "OK"), now_s=0.0
        )
    )
    dlg._on_manual_fail_attempt()
    dlg._on_manual_fail_attempt()
    dlg.btn_recal_single.click()
    app.processEvents()

    assert win.stack.currentIndex() == win._page_indices["calibrate"]
    assert vision.is_running() is True
    assert hw_state["open_calls"] == 2  # Reutilizada, jamás abrió un 3.er VideoCapture
    assert len(camera_ready_events) == 3  # Emitió camera_ready al reutilizar
    assert camera_errors == []  # Cero "Sin señal de cámara"

    # Cierre limpio
    win.close()
    assert vision.is_running() is False
    assert hw_state["in_use"] is False


def test_unilateral_wink_asymmetry_guard_blocks_bilateral_blink_but_allows_intentional_both_eyes_closed():
    """Protección de asimetría ocular para guiños unilaterales:
    (a) Guiño izquierdo / derecho calibrado se activa cuando solo ese ojo se cierra.
    (b) NO se activa al parpadear o cerrar ambos ojos a la vez (EAR y/o blendshapes).
    (c) Un botón calibrado intencionalmente cerrando ambos ojos SÍ sigue funcionando.
    """
    extractor = GeometricFeatureExtractor()
    neutral_lm = _make_full_3d_face(z_sign=-1.0)
    neutral_bs = {
        "eyeBlinkLeft": 0.02,
        "eyeBlinkRight": 0.02,
        "cheekSquintLeft": 0.02,
        "cheekSquintRight": 0.02,
    }
    neutral_raw = extractor.extract_raw(neutral_lm, 640, 480, blendshapes=neutral_bs)
    assert neutral_raw is not None

    def _close_left_eye(lm: np.ndarray) -> np.ndarray:
        out = lm.copy()
        out[160, 1] = neutral_lm[33, 1] - 0.001
        out[158, 1] = neutral_lm[33, 1] - 0.001
        out[144, 1] = neutral_lm[33, 1] + 0.001
        out[153, 1] = neutral_lm[33, 1] + 0.001
        return out

    def _close_right_eye(lm: np.ndarray) -> np.ndarray:
        out = lm.copy()
        out[385, 1] = neutral_lm[362, 1] - 0.001
        out[387, 1] = neutral_lm[362, 1] - 0.001
        out[380, 1] = neutral_lm[362, 1] + 0.001
        out[373, 1] = neutral_lm[362, 1] + 0.001
        return out

    def _delta(lm: np.ndarray, bs: dict[str, float]) -> np.ndarray:
        raw = extractor.extract_raw(lm, 640, 480, blendshapes=bs)
        assert raw is not None
        return extractor.normalize_against_neutral(raw, neutral_raw)

    # 1) Guiño izquierdo (solo ojo izquierdo cerrado, ojo derecho claramente abierto)
    left_wink_delta = _delta(
        _close_left_eye(neutral_lm),
        {"eyeBlinkLeft": 0.92, "eyeBlinkRight": 0.04, "cheekSquintLeft": 0.08, "cheekSquintRight": 0.03},
    )
    # Guiño izquierdo realista con leve tensión simpática en el ojo derecho (sigue claramente abierto)
    left_wink_sympathetic_delta = _delta(
        _close_left_eye(neutral_lm),
        {"eyeBlinkLeft": 0.92, "eyeBlinkRight": 0.16, "cheekSquintLeft": 0.10, "cheekSquintRight": 0.06},
    )
    # 2) Guiño derecho (solo ojo derecho cerrado, ojo izquierdo claramente abierto)
    right_wink_delta = _delta(
        _close_right_eye(neutral_lm),
        {"eyeBlinkLeft": 0.04, "eyeBlinkRight": 0.92, "cheekSquintLeft": 0.03, "cheekSquintRight": 0.08},
    )
    # 3) Parpadeo / cierre bilateral de ambos ojos a la vez
    both_closed_lm = _close_right_eye(_close_left_eye(neutral_lm))
    bilateral_blink_delta = _delta(
        both_closed_lm,
        {"eyeBlinkLeft": 0.92, "eyeBlinkRight": 0.90, "cheekSquintLeft": 0.05, "cheekSquintRight": 0.05},
    )
    # Cierre bilateral también cuando solo hay señal EAR (sin blendshapes disponibles)
    bilateral_ear_only_delta = _delta(both_closed_lm, {})

    clf = IndependentButtonKNN().fit(
        {
            "Select": build_button_entry([left_wink_delta.tolist()] * 8, "Guino izquierdo", button_name="Select"),
            "Y": build_button_entry([right_wink_delta.tolist()] * 8, "Guino derecho", button_name="Y"),
            "Start": build_button_entry([bilateral_blink_delta.tolist()] * 8, "Cerrar ambos ojos", button_name="Start"),
        }
    )

    # Detección automática de guiños unilaterales vs. cierre bilateral intencional
    assert clf.is_eye_button("Select") is True
    assert clf.is_eye_button("Y") is True
    assert clf.is_eye_button("Start") is True
    assert clf.get_unilateral_wink_side("Select") == "left"
    assert clf.get_unilateral_wink_side("Y") == "right"
    assert clf.get_unilateral_wink_side("Start") is None

    # (a) Guiño izquierdo se activa con ojo izq. cerrado + der. abierto (incluso con leve tensión simpática)
    res_left = clf.evaluate(left_wink_delta)
    assert res_left.scores["Select"] > 0.90
    assert res_left.scores["Y"] == 0.0

    res_left_symp = clf.evaluate(left_wink_sympathetic_delta)
    assert res_left_symp.scores["Select"] > 0.80
    assert res_left_symp.scores["Y"] == 0.0

    # (a2) Guiño derecho se activa simétricamente
    res_right = clf.evaluate(right_wink_delta)
    assert res_right.scores["Y"] > 0.90
    assert res_right.scores["Select"] == 0.0

    # (b) Parpadeo / cierre bilateral NO activa ninguno de los guiños unilaterales
    res_both = clf.evaluate(bilateral_blink_delta)
    assert res_both.scores["Select"] == 0.0
    assert res_both.scores["Y"] == 0.0
    assert math.isinf(res_both.distances["Select"])
    assert math.isinf(res_both.distances["Y"])

    res_both_ear_only = clf.evaluate(bilateral_ear_only_delta)
    assert res_both_ear_only.scores["Select"] == 0.0
    assert res_both_ear_only.scores["Y"] == 0.0

    # (c) Cerrar ambos ojos SÍ activa el botón calibrado intencionalmente para cierre bilateral
    assert res_both.scores["Start"] > 0.90

    # Integración con ActionManager: sostener cierre bilateral > 400 ms dispara Start, nunca Select ni Y
    sink = DryRunInputSink()
    mgr = ActionManager(
        sink=sink,
        config=ActionManagerConfig(
            sensitivity_threshold=0.55,
            debounce_frames=2,
            eye_blink_filter_ms=350,
        ),
    )
    for t_ms in (0, 100, 200, 300, 400, 450):
        st = mgr.update(clf.evaluate(bilateral_blink_delta), face_detected=True, now_ms=t_ms)
    assert "Start" in st.active_buttons
    assert "Select" not in st.active_buttons
    assert "Y" not in st.active_buttons

