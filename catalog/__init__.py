"""Catálogo de consolas y definiciones de controles de MOVA."""

from .catalogo import (
    ALL_CONSOLE_IDS,
    CONSOLE_PILL_LABELS,
    REFERENCE_CATALOG,
    CatalogGameEntry,
    VerificationStatus,
    get_console_catalog,
)
from .consolas import (
    CONSOLAS,
    CONTROL_PROTOTIPO,
    MAX_LOGICAL_INPUTS,
    ButtonDef,
    ControllerProfile,
    get_controller_profile,
    validate_gesture_label,
)

__all__ = [
    "ALL_CONSOLE_IDS",
    "CONSOLAS",
    "CONSOLE_PILL_LABELS",
    "CONTROL_PROTOTIPO",
    "MAX_LOGICAL_INPUTS",
    "REFERENCE_CATALOG",
    "ButtonDef",
    "CatalogGameEntry",
    "ControllerProfile",
    "VerificationStatus",
    "get_console_catalog",
    "get_controller_profile",
    "validate_gesture_label",
]
