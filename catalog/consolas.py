"""Definiciones de controles de referencia por consola y control prototipo.

Reglas de referencia:
- R3.1 [C]: 4 consolas objetivo (Atari 2600, NES, SNES, Sega Genesis / Mega Drive).
- R3.2 [C]: Máximo 8 entradas lógicas configurables por control.
- A3.1 [C]: Botones exactos de cada consola (incluye pausa en todos los controles, R10.17).
- A3.2 [C]: Control cuadrado del prototipo ratificado en 6 entradas:
  Arriba, Abajo, Izquierda, Derecha, A (confirmar), Start (pausa).
- B5.3 [C]: Validación de etiqueta recordatoria por botón (máx. 30 caracteres,
  solo letras, números, espacios, tildes y ñ; sin símbolos especiales).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_LOGICAL_INPUTS: int = 8

# B5.3 [C]: solo letras, números, espacios, tildes y ñ; 1..30 caracteres.
_LABEL_PATTERN = re.compile(r"^[A-Za-z0-9ÁÉÍÓÚáéíóúÜüÑñ ]{1,30}$")


@dataclass(frozen=True)
class ButtonDef:
    """Definición de una entrada lógica de un control."""

    name: str
    symbol: str
    default_key: str
    is_pause: bool = False
    description: str = ""


@dataclass(frozen=True)
class ControllerProfile:
    """Perfil inmutable de un control lógico (≤ 8 entradas, R3.2)."""

    id: str
    display_name: str
    buttons: tuple[ButtonDef, ...]
    is_prototype: bool = False

    def __post_init__(self) -> None:
        if len(self.buttons) > MAX_LOGICAL_INPUTS:
            raise ValueError(
                f"El control '{self.id}' excede el límite de {MAX_LOGICAL_INPUTS} entradas lógicas (R3.2)."
            )
        if not any(b.is_pause for b in self.buttons):
            raise ValueError(
                f"El control '{self.id}' debe incluir una entrada de pausa/despausa (R10.17, A3.1)."
            )

    @property
    def button_names(self) -> tuple[str, ...]:
        return tuple(b.name for b in self.buttons)

    @property
    def pause_button(self) -> str:
        for btn in self.buttons:
            if btn.is_pause:
                return btn.name
        raise RuntimeError(f"Sin botón de pausa en '{self.id}'")

    @property
    def default_key_map(self) -> dict[str, str]:
        return {b.name: b.default_key for b in self.buttons}

    def get_button(self, name: str) -> ButtonDef:
        for btn in self.buttons:
            if btn.name == name:
                return btn
        raise KeyError(f"Botón '{name}' no pertenece al control '{self.id}'.")


# Control cuadrado del prototipo — 6 entradas ratificadas (A3.2 [C], DP-07 resuelto)
CONTROL_PROTOTIPO = ControllerProfile(
    id="prototipo",
    display_name="Control Prototipo (6 entradas)",
    is_prototype=True,
    buttons=(
        ButtonDef("Arriba", "↑", "up", description="Dirección arriba"),
        ButtonDef("Abajo", "↓", "down", description="Dirección abajo"),
        ButtonDef("Izquierda", "←", "left", description="Dirección izquierda"),
        ButtonDef("Derecha", "→", "right", description="Dirección derecha"),
        ButtonDef("A", "A", "z", description="Confirmar / acción"),
        ButtonDef("Start", "ST", "enter", is_pause=True, description="Pausa / reanudar"),
    ),
)

# 4 consolas objetivo (R3.1 [C], A3.1 [C])
CONSOLAS: dict[str, ControllerProfile] = {
    "prototipo": CONTROL_PROTOTIPO,
    "atari2600": ControllerProfile(
        id="atari2600",
        display_name="Atari 2600",
        buttons=(
            ButtonDef("Arriba", "↑", "up"),
            ButtonDef("Abajo", "↓", "down"),
            ButtonDef("Izquierda", "←", "left"),
            ButtonDef("Derecha", "→", "right"),
            ButtonDef("Fuego", "F", "z"),
            ButtonDef("Pausa/Select", "ST", "enter", is_pause=True),
        ),
    ),
    "nes": ControllerProfile(
        id="nes",
        display_name="NES",
        buttons=(
            ButtonDef("Arriba", "↑", "up"),
            ButtonDef("Abajo", "↓", "down"),
            ButtonDef("Izquierda", "←", "left"),
            ButtonDef("Derecha", "→", "right"),
            ButtonDef("A", "A", "z"),
            ButtonDef("B", "B", "x"),
            ButtonDef("Start", "ST", "enter", is_pause=True),
            ButtonDef("Select", "SL", "rshift"),
        ),
    ),
    "snes": ControllerProfile(
        id="snes",
        display_name="SNES",
        buttons=(
            ButtonDef("Arriba", "↑", "up"),
            ButtonDef("Abajo", "↓", "down"),
            ButtonDef("Izquierda", "←", "left"),
            ButtonDef("Derecha", "→", "right"),
            ButtonDef("A", "A", "z"),
            ButtonDef("B", "B", "x"),
            ButtonDef("Y", "Y", "a"),
            ButtonDef("Start", "ST", "enter", is_pause=True),
        ),
    ),
    "genesis": ControllerProfile(
        id="genesis",
        display_name="Sega Genesis / Mega Drive",
        buttons=(
            ButtonDef("Arriba", "↑", "up"),
            ButtonDef("Abajo", "↓", "down"),
            ButtonDef("Izquierda", "←", "left"),
            ButtonDef("Derecha", "→", "right"),
            ButtonDef("A", "A", "z"),
            ButtonDef("B", "B", "x"),
            ButtonDef("C", "C", "c"),
            ButtonDef("Start", "ST", "enter", is_pause=True),
        ),
    ),
}


def get_controller_profile(console_id: str) -> ControllerProfile:
    """Obtiene el perfil de control por su identificador."""
    key = console_id.strip().lower()
    if key not in CONSOLAS:
        valid = ", ".join(sorted(CONSOLAS.keys()))
        raise KeyError(f"Control/consola desconocido '{console_id}'. Válidos: {valid}")
    return CONSOLAS[key]


def validate_gesture_label(label: str) -> tuple[bool, str]:
    """Valida la etiqueta recordatoria de un botón según B5.3 [C].

    Reglas:
    - Obligatoria (no vacía ni solo espacios).
    - Máximo 30 caracteres.
    - Solo letras, números, espacios, tildes y ñ (sin símbolos especiales).
    """
    cleaned = label.strip()
    if not cleaned:
        return False, "La etiqueta es obligatoria."
    if len(cleaned) > 30:
        return False, "La etiqueta no puede superar los 30 caracteres."
    if not _LABEL_PATTERN.match(cleaned):
        return (
            False,
            "Solo se permiten letras, números, espacios, tildes y ñ (sin símbolos especiales).",
        )
    return True, cleaned
