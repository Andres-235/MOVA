"""Utilidades centrales de plataforma y diagnóstico de entorno de MOVA."""

from .paths import (
    get_app_root,
    get_bundle_root,
    get_calibrations_dir,
    get_model_path,
    get_scores_path,
    is_frozen,
)
from .platform import (
    CheckItem,
    CheckStatus,
    EnvironmentReport,
    PlatformRequirements,
    run_environment_check,
)

__all__ = [
    "CheckItem",
    "CheckStatus",
    "EnvironmentReport",
    "PlatformRequirements",
    "get_app_root",
    "get_bundle_root",
    "get_calibrations_dir",
    "get_model_path",
    "get_scores_path",
    "is_frozen",
    "run_environment_check",
]
