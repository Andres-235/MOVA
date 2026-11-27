"""Lógica de la prueba previa obligatoria de 2 intentos (R8.1–R8.10, B7, DP-05).

Reglas implementadas:
- R8.1 [C]: Se ejecuta antes de CADA inicio de juego con gestos.
- R8.2 / B7.3 [C]: Comprueba compatibilidad de referencia neutral antes de pedir gestos.
  Si es incompatible, informa sin sobrescribir configuraciones (R6.9).
- R8.3 / B7.4 [C]: Solicita botones uno por uno mostrando botón y etiqueta del jugador.
- R8.4 / B7.5 [C]: Máximo 2 intentos por botón.
- R8.5 / R8.10 / DP-05 [C]: Al fallar 2 intentos, termina la prueba, vuelve al menú y
  ofrece recalibrar ese botón (R4.22) o elegir otra configuración.
- R8.6 [C]: Cerrar y reabrir la prueba NO reinicia el contador de intentos fallidos.
- R8.7 [C]: Sin pantalla de resumen final; completar la secuencia aprueba de inmediato.
- R8.9 [C]: Al reconocer correctamente un gesto, ilumina en verde con «¡Reconocido!».
- Exige al menos 2 activaciones exitosas de prueba antes de liberar el paso a juegos.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional, Sequence

from input.manager import ActionState
from recognition.neutral import NeutralCompatibilityResult


class PreTestPhase(str, Enum):
    CHECKING_NEUTRAL = "checking_neutral"
    NEUTRAL_INCOMPATIBLE = "neutral_incompatible"
    WAITING_GESTURE = "waiting_gesture"
    RECOGNIZED_FLASH = "recognized_flash"
    APPROVED = "approved"
    FAILED = "failed"


class PreTestFailureAction(str, Enum):
    """Las 4 acciones ofrecidas al fallar 2 intentos en un botón durante la prueba previa."""

    RETRY_TEST = "retry_test"
    RECALIBRATE_BUTTON_UPDATE = "recalibrate_button_update"
    RECALIBRATE_BUTTON_NEW_VERSION = "recalibrate_button_new_version"
    RECALIBRATE_FULL = "recalibrate_full"


@dataclass(frozen=True)
class PreTestConfig:
    """Parámetros configurables de la prueba previa."""

    max_attempts_per_button: int = 2       # R8.4 [C]: 2 intentos máximos por botón
    attempt_timeout_s: float = 8.0         # Tiempo por intento antes de contar fallo
    recognized_flash_s: float = 0.85       # Duración de «¡Reconocido!» en verde (R8.9)
    min_successful_activations: int = 2    # Mínimo de 2 activaciones exitosas para liberar


@dataclass(frozen=True)
class PreTestStatus:
    """Instantánea inmutable del estado de la prueba previa."""

    phase: PreTestPhase
    profile_name: str
    step_index: int              # 0-based
    total_steps: int
    current_button: Optional[str]
    current_label: str
    attempts_used: int
    max_attempts: int
    successful_activations: int
    remaining_s: float
    message: str
    failed_button: Optional[str] = None
    neutral_result: Optional[NeutralCompatibilityResult] = None


class AttemptCounterStore:
    """Almacén persistente para cumplir R8.6 (cerrar/reabrir NO reinicia intentos).

    Si se proporciona `storage_path`, persiste automáticamente en JSON por cuenta/perfil
    para que los contadores sobrevivan incluso a cierres y reaperturas de la vista o app.
    """

    def __init__(self, storage_path: Optional[Path] = None) -> None:
        self._storage_path: Optional[Path] = Path(storage_path) if storage_path else None
        self._counts: dict[tuple[str, str], int] = {}
        self._load()

    def set_storage_path(self, storage_path: Optional[Path]) -> None:
        """Cambia el archivo de persistencia al cambiar de perfil/cuenta local."""
        self._storage_path = Path(storage_path) if storage_path else None
        self._counts.clear()
        self._load()

    def _load(self) -> None:
        if self._storage_path is None or not self._storage_path.exists():
            return
        try:
            with self._storage_path.open("r", encoding="utf-8") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                for prof_name, buttons in raw.items():
                    if isinstance(buttons, dict):
                        for btn, cnt in buttons.items():
                            val = int(cnt)
                            if val > 0:
                                self._counts[(str(prof_name), str(btn))] = val
        except Exception:
            pass

    def _save(self) -> None:
        if self._storage_path is None:
            return
        nested: dict[str, dict[str, int]] = {}
        for (prof_name, btn), val in self._counts.items():
            if val > 0:
                nested.setdefault(prof_name, {})[btn] = int(val)
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._storage_path.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(nested, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self._storage_path)

    def get(self, profile_name: str, button: str) -> int:
        return self._counts.get((profile_name, button), 0)

    def increment(self, profile_name: str, button: str) -> int:
        key = (profile_name, button)
        val = self._counts.get(key, 0) + 1
        self._counts[key] = val
        self._save()
        return val

    def clear_button(self, profile_name: str, button: str) -> None:
        """Limpia el contador únicamente cuando el botón fue recalibrado o aprobado."""
        if (profile_name, button) in self._counts:
            self._counts.pop((profile_name, button), None)
            self._save()

    def clear_profile(self, profile_name: str) -> None:
        to_del = [k for k in self._counts if k[0] == profile_name]
        if to_del:
            for k in to_del:
                self._counts.pop(k, None)
            self._save()


class PreTestController:
    """Máquina de estados desacoplada para la prueba previa obligatoria."""

    def __init__(
        self,
        profile_name: str,
        buttons: Sequence[tuple[str, str]],
        counter_store: Optional[AttemptCounterStore] = None,
        config: Optional[PreTestConfig] = None,
        require_neutral_check: bool = True,
    ) -> None:
        if not buttons:
            raise ValueError("La prueba previa requiere al menos un botón calibrado.")

        self.profile_name = profile_name
        self.config = config or PreTestConfig()
        self.counter_store = counter_store if counter_store is not None else AttemptCounterStore()

        # Garantizar al menos `min_successful_activations` pasos (p.ej. 2 si solo hay 1 botón)
        seq = list(buttons)
        while len(seq) < self.config.min_successful_activations:
            seq.append(buttons[len(seq) % len(buttons)])
        self._steps: list[tuple[str, str]] = seq

        self._step_index: int = 0
        self._successful: int = 0
        self._phase: PreTestPhase = (
            PreTestPhase.CHECKING_NEUTRAL
            if require_neutral_check
            else PreTestPhase.WAITING_GESTURE
        )
        self._step_start_s: Optional[float] = None
        self._flash_until_s: float = 0.0
        self._failed_button: Optional[str] = None
        self._neutral_result: Optional[NeutralCompatibilityResult] = None
        self._require_neutral_release: bool = False

    @property
    def phase(self) -> PreTestPhase:
        return self._phase

    @property
    def total_steps(self) -> int:
        return len(self._steps)

    @property
    def successful_activations(self) -> int:
        return self._successful

    @property
    def failed_button(self) -> Optional[str]:
        return self._failed_button

    def current_target(self) -> Optional[tuple[str, str]]:
        if 0 <= self._step_index < len(self._steps):
            return self._steps[self._step_index]
        return None

    def submit_neutral_check(
        self, result: NeutralCompatibilityResult, now_s: float
    ) -> PreTestStatus:
        """Registra la verificación de compatibilidad neutral (B7.3, R6.7, R6.9)."""
        self._neutral_result = result
        if not result.compatible:
            self._phase = PreTestPhase.NEUTRAL_INCOMPATIBLE
            return self.status(now_s)

        self._phase = PreTestPhase.WAITING_GESTURE
        self._step_start_s = now_s
        return self._check_preexisting_exhausted_attempts(now_s)

    def _check_preexisting_exhausted_attempts(self, now_s: float) -> PreTestStatus:
        """Verifica si el botón actual ya agotó sus 2 intentos antes de reabrir (R8.6)."""
        target = self.current_target()
        if target is not None:
            btn, _ = target
            used = self.counter_store.get(self.profile_name, btn)
            if used >= self.config.max_attempts_per_button:
                self._phase = PreTestPhase.FAILED
                self._failed_button = btn
        return self.status(now_s)

    def retry_test(self, now_s: float) -> PreTestStatus:
        """Opción 1: «Volver a intentar prueba» con la configuración actual sin bloquear al usuario.

        Reinicia los intentos de la prueba previa para el perfil actual y reanuda desde el primer paso.
        """
        self.counter_store.clear_profile(self.profile_name)
        self._step_index = 0
        self._successful = 0
        self._failed_button = None
        self._require_neutral_release = False
        self._phase = PreTestPhase.WAITING_GESTURE
        self._step_start_s = now_s
        return self.status(now_s)

    def register_failed_attempt(self, now_s: float) -> PreTestStatus:
        """Registra manualmente o por tiempo un intento fallido en el botón actual."""
        if self._phase != PreTestPhase.WAITING_GESTURE:
            return self.status(now_s)
        target = self.current_target()
        if target is None:
            return self.status(now_s)

        btn, _ = target
        used = self.counter_store.increment(self.profile_name, btn)
        if used >= self.config.max_attempts_per_button:
            self._phase = PreTestPhase.FAILED
            self._failed_button = btn
        else:
            self._step_start_s = now_s
        return self.status(now_s)

    def feed(self, action_state: ActionState, now_s: float) -> PreTestStatus:
        """Alimenta el estado actual de `ActionManager` durante la prueba previa."""
        if self._phase in (
            PreTestPhase.APPROVED,
            PreTestPhase.FAILED,
            PreTestPhase.NEUTRAL_INCOMPATIBLE,
            PreTestPhase.CHECKING_NEUTRAL,
        ):
            return self.status(now_s)

        if self._phase == PreTestPhase.RECOGNIZED_FLASH:
            if now_s >= self._flash_until_s:
                self._step_index += 1
                if self._step_index >= len(self._steps):
                    # Aprobada sin pantalla de resumen (R8.7): limpiar contadores de éxito
                    self.counter_store.clear_profile(self.profile_name)
                    self._phase = PreTestPhase.APPROVED
                else:
                    self._phase = PreTestPhase.WAITING_GESTURE
                    self._step_start_s = now_s
                    next_target = self.current_target()
                    next_btn = next_target[0] if next_target is not None else None
                    # Solo exigir soltar si el siguiente botón ya estaba activo en ese instante
                    self._require_neutral_release = (
                        next_btn is not None and next_btn in action_state.active_buttons
                    )
                    return self._check_preexisting_exhausted_attempts(now_s)
            return self.status(now_s)

        # Fase WAITING_GESTURE
        target = self.current_target()
        if target is None:
            self._phase = PreTestPhase.APPROVED
            return self.status(now_s)

        btn, _label = target
        # Verificar si ya tenía intentos agotados (R8.6)
        if self.counter_store.get(self.profile_name, btn) >= self.config.max_attempts_per_button:
            self._phase = PreTestPhase.FAILED
            self._failed_button = btn
            return self.status(now_s)

        if self._step_start_s is None:
            self._step_start_s = now_s

        # Evitar que mantener el gesto anterior dispare inmediatamente el siguiente paso
        if self._require_neutral_release:
            if btn not in action_state.active_buttons:
                self._require_neutral_release = False
            else:
                return self.status(now_s)

        # ¿Se reconoció el gesto esperado? (R8.9)
        if action_state.face_detected and btn in action_state.active_buttons:
            self._successful += 1
            self.counter_store.clear_button(self.profile_name, btn)
            self._phase = PreTestPhase.RECOGNIZED_FLASH
            self._flash_until_s = now_s + self.config.recognized_flash_s
            return self.status(now_s)

        # ¿Se agotó el tiempo del intento?
        elapsed = max(0.0, now_s - self._step_start_s)
        if elapsed >= self.config.attempt_timeout_s:
            return self.register_failed_attempt(now_s)

        return self.status(now_s)

    def status(self, now_s: float) -> PreTestStatus:
        target = self.current_target()
        btn = target[0] if target is not None else None
        lbl = target[1] if target is not None else ""
        used = self.counter_store.get(self.profile_name, btn) if btn else 0
        rem = 0.0

        if self._phase == PreTestPhase.CHECKING_NEUTRAL:
            msg = "Mira al frente en pose neutral para comprobar compatibilidad (B7.3)..."
        elif self._phase == PreTestPhase.NEUTRAL_INCOMPATIBLE:
            msg = (
                "La referencia neutral no coincide con tu rostro actual. "
                "Puedes recalibrar una configuración nueva (conservando la anterior), "
                "elegir otra configuración o cancelar (R6.9)."
            )
        elif self._phase == PreTestPhase.WAITING_GESTURE and btn is not None:
            start = self._step_start_s if self._step_start_s is not None else now_s
            rem = max(0.0, self.config.attempt_timeout_s - max(0.0, now_s - start))
            attempt_num = min(used + 1, self.config.max_attempts_per_button)
            msg = (
                f"Realiza el gesto para '{btn}' ({lbl}) — "
                f"Intento {attempt_num}/{self.config.max_attempts_per_button}"
            )
        elif self._phase == PreTestPhase.RECOGNIZED_FLASH and btn is not None:
            msg = f"¡Reconocido! ({btn})"
        elif self._phase == PreTestPhase.APPROVED:
            msg = "Prueba previa aprobada."
        else:
            fbtn = self._failed_button or btn or "Botón"
            msg = (
                f"No se pudo reconocer el gesto para [{fbtn}]. "
                "¿Deseas recalibrar este botón o probar con otra configuración?"
            )

        return PreTestStatus(
            phase=self._phase,
            profile_name=self.profile_name,
            step_index=min(self._step_index, len(self._steps)),
            total_steps=len(self._steps),
            current_button=btn,
            current_label=lbl,
            attempts_used=used,
            max_attempts=self.config.max_attempts_per_button,
            successful_activations=self._successful,
            remaining_s=rem,
            message=msg,
            failed_button=self._failed_button,
            neutral_result=self._neutral_result,
        )
