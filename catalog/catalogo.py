"""Catálogo integrado de referencia por consola y constantes de consolas (R3.5–R3.18, B16).

Reglas cubiertas:
- R3.5 [C]: Catálogo integrado por consola administrado por el equipo.
- R3.9 [C]: Ordena primero los títulos «Probado y aprobado», luego «No verificado» y «Incompatible».
- R3.11 / R3.12 [C]: Distingue explícitamente «Probado y aprobado», «No verificado» e «Incompatible».
  Ningún título sin validar con los 4 criterios de R3.13 se presenta como compatible/aprobado.
- R3.14 / R3.15 [C]: Solo contenido de licencia abierta (homebrew, freeware, dominio público);
  nunca ROMs comerciales ni archivos de BIOS sin derechos.
- C1: Sin dependencias de UI ni reconocimiento.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


ALL_CONSOLE_IDS: tuple[str, ...] = (
    "prototipo",
    "atari2600",
    "nes",
    "snes",
    "genesis",
)

CONSOLE_PILL_LABELS: dict[str, str] = {
    "prototipo": "Minijuegos / Control Cuadrado",
    "atari2600": "Atari 2600",
    "nes": "NES",
    "snes": "SNES",
    "genesis": "Sega Genesis",
}


class VerificationStatus(str, Enum):
    """Estados oficiales del catálogo (R3.11, R3.12 [C])."""

    PROBADO_Y_APROBADO = "Probado y aprobado"
    NO_VERIFICADO = "No verificado"
    INCOMPATIBLE = "Incompatible"


_STATUS_ORDER: dict[VerificationStatus, int] = {
    VerificationStatus.PROBADO_Y_APROBADO: 0,
    VerificationStatus.NO_VERIFICADO: 1,
    VerificationStatus.INCOMPATIBLE: 2,
}


@dataclass(frozen=True)
class CatalogGameEntry:
    """Entrada de referencia del catálogo integrado de MOVA (solo licencia abierta, R3.15)."""

    id: str
    console_id: str
    title: str
    status: VerificationStatus
    license_info: str
    inputs_required: str
    core_name: str
    download_url: str = ""
    notes: str = ""


# Catálogo de referencia en solo lectura con títulos homebrew / dominio público / freeware
# de licencia abierta (≥ 5 por consola según R3.14).
# Nota R3.11/R3.13b: los títulos retro sin la batería completa de 4 pruebas con gestos
# aparecen marcados explícitamente como «No verificado» (nunca como aprobados sin probar).
REFERENCE_CATALOG: dict[str, tuple[CatalogGameEntry, ...]] = {
    "prototipo": (
        CatalogGameEntry(
            id="snake",
            console_id="prototipo",
            title="La culebrita (Snake)",
            status=VerificationStatus.PROBADO_Y_APROBADO,
            license_info="MIT (MOVA integrado)",
            inputs_required="↑ ↓ ← → + Start (pausa)",
            core_name="Motor integrado MOVA",
            notes="Minijuego integrado del control cuadrado (6 entradas).",
        ),
        CatalogGameEntry(
            id="game_2048",
            console_id="prototipo",
            title="2048",
            status=VerificationStatus.PROBADO_Y_APROBADO,
            license_info="MIT (MOVA integrado)",
            inputs_required="↑ ↓ ← → + Start (pausa)",
            core_name="Motor integrado MOVA",
            notes="Minijuego integrado ideal para gestos discretos.",
        ),
        CatalogGameEntry(
            id="pong",
            console_id="prototipo",
            title="Pong",
            status=VerificationStatus.PROBADO_Y_APROBADO,
            license_info="MIT (MOVA integrado)",
            inputs_required="↑ ↓ + A (sacar) + Start (pausa)",
            core_name="Motor integrado MOVA",
            notes="Minijuego integrado de reacción vertical.",
        ),
        CatalogGameEntry(
            id="sokoban",
            console_id="prototipo",
            title="Sokoban",
            status=VerificationStatus.PROBADO_Y_APROBADO,
            license_info="MIT (MOVA integrado)",
            inputs_required="↑ ↓ ← → + A (reiniciar) + Start (pausa)",
            core_name="Motor integrado MOVA",
            notes="10 niveles progresivos verificados.",
        ),
        CatalogGameEntry(
            id="tictactoe",
            console_id="prototipo",
            title="Tres en raya (Triqui)",
            status=VerificationStatus.PROBADO_Y_APROBADO,
            license_info="MIT (MOVA integrado)",
            inputs_required="↑ ↓ ← → + Mantener A (600 ms) + Start",
            core_name="Motor integrado MOVA",
            notes="Confirmación por pulsación mantenida de 600 ms contra CPU básica.",
        ),
    ),
    "atari2600": (
        CatalogGameEntry(
            id="atari_sheep_it_up",
            console_id="atari2600",
            title="Sheep It Up!",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Homebrew gratuito (Dr. Ludos)",
            inputs_required="← → + Fuego + Pausa/Select",
            core_name="stella_libretro.dll",
            download_url="https://drludos.itch.io/sheep-it-up",
            notes="Juego vertical de licencia abierta para Atari 2600.",
        ),
        CatalogGameEntry(
            id="atari_cave_in",
            console_id="atari2600",
            title="Cave In (Demo Homebrew)",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Homebrew libre (AtariAge)",
            inputs_required="↑ ↓ ← → + Fuego + Pausa/Select",
            core_name="stella_libretro.dll",
            download_url="https://atariage.com",
            notes="Aventura homebrew compatible con control de 6 entradas.",
        ),
        CatalogGameEntry(
            id="atari_2048_2600",
            console_id="atari2600",
            title="2048 2600",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Homebrew código abierto",
            inputs_required="↑ ↓ ← → + Pausa/Select",
            core_name="stella_libretro.dll",
            download_url="https://atariage.com",
            notes="Versión homebrew de 2048 para Atari 2600.",
        ),
        CatalogGameEntry(
            id="atari_flappy_2600",
            console_id="atari2600",
            title="Flappy (Homebrew 2600)",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Homebrew dominio público",
            inputs_required="Fuego + Pausa/Select",
            core_name="stella_libretro.dll",
            download_url="https://atariage.com",
            notes="Requiere un único botón de acción; ideal para accesibilidad.",
        ),
        CatalogGameEntry(
            id="atari_sokoboo",
            console_id="atari2600",
            title="Sokoboo",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Homebrew gratuito (AtariAge)",
            inputs_required="↑ ↓ ← → + Fuego + Pausa/Select",
            core_name="stella_libretro.dll",
            download_url="https://atariage.com",
            notes="Rompecabezas tipo Sokoban para Atari 2600.",
        ),
    ),
    "nes": (
        CatalogGameEntry(
            id="nes_alter_ego",
            console_id="nes",
            title="Alter Ego",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Freeware / Código abierto (Shiru)",
            inputs_required="↑ ↓ ← → + A, B, Start, Select",
            core_name="fceumm_libretro.dll",
            download_url="https://shiru.untergrund.net/software.shtml",
            notes="Rompecabezas de plataformas homebrew de libre distribución.",
        ),
        CatalogGameEntry(
            id="nes_lawn_mower",
            console_id="nes",
            title="Lawn Mower",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Freeware / Código abierto (Shiru)",
            inputs_required="↑ ↓ ← → + Start",
            core_name="fceumm_libretro.dll",
            download_url="https://shiru.untergrund.net/software.shtml",
            notes="Arcade simple de 4 direcciones para NES.",
        ),
        CatalogGameEntry(
            id="nes_blade_buster",
            console_id="nes",
            title="Blade Buster",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Homebrew freeware (High Level Challenge)",
            inputs_required="↑ ↓ ← → + A, B, Start",
            core_name="fceumm_libretro.dll",
            download_url="https://hlc6502.web.fc2.com/Bbuster.htm",
            notes="Shooter arcade homebrew de 2 y 5 minutos.",
        ),
        CatalogGameEntry(
            id="nes_lan_master",
            console_id="nes",
            title="Lan Master",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Freeware / Código abierto (Shiru)",
            inputs_required="↑ ↓ ← → + A, B, Start",
            core_name="fceumm_libretro.dll",
            download_url="https://shiru.untergrund.net/software.shtml",
            notes="Rompecabezas de tuberías sin presión de reflejos.",
        ),
        CatalogGameEntry(
            id="nes_chase",
            console_id="nes",
            title="Chase",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Freeware / Código abierto (Shiru)",
            inputs_required="↑ ↓ ← → + A, Start",
            core_name="fceumm_libretro.dll",
            download_url="https://shiru.untergrund.net/software.shtml",
            notes="Juego de persecución en cuadrícula para NES.",
        ),
    ),
    "snes": (
        CatalogGameEntry(
            id="snes_super_boss_gaiden",
            console_id="snes",
            title="Super Boss Gaiden",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Homebrew libre (ChronoMoogle / Dieter)",
            inputs_required="↑ ↓ ← → + A, B, Y, Start",
            core_name="bsnes_libretro.dll",
            download_url="https://www.romhacking.net",
            notes="Acción homebrew SNES compatible con las 8 entradas de referencia.",
        ),
        CatalogGameEntry(
            id="snes_classic_kong",
            console_id="snes",
            title="Classic Kong Complete",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Freeware homebrew (Shiru)",
            inputs_required="↑ ↓ ← → + B, Start",
            core_name="bsnes_libretro.dll",
            download_url="https://shiru.untergrund.net/software.shtml",
            notes="Arcade clásico homebrew SNES sin requerir L, R ni X.",
        ),
        CatalogGameEntry(
            id="snes_uwol",
            console_id="snes",
            title="UWOL: Quest for Money",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Código abierto / Homebrew (Mojon Twins / Shiru)",
            inputs_required="↑ ↓ ← → + B, Start",
            core_name="bsnes_libretro.dll",
            download_url="https://shiru.untergrund.net/software.shtml",
            notes="Plataformas de pantalla fija sin botones L/R/X.",
        ),
        CatalogGameEntry(
            id="snes_mazezam",
            console_id="snes",
            title="MazezaM SNES",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Código abierto (Alekmaul / PVSnesLib)",
            inputs_required="↑ ↓ ← → + A, B, Start",
            core_name="bsnes_libretro.dll",
            download_url="https://github.com/alekmaul/pvsneslib",
            notes="Rompecabezas tipo Sokoban en código abierto.",
        ),
        CatalogGameEntry(
            id="snes_snes_chess_lr",
            console_id="snes",
            title="Demo L/R/X Test (Ejemplo Incompatible)",
            status=VerificationStatus.INCOMPATIBLE,
            license_info="Referencia técnica MOVA",
            inputs_required="Requiere L, R y X (fuera de alcance A3.1)",
            core_name="bsnes_libretro.dll",
            notes="Marcado Incompatible: exige entradas L, R o X excluidas del límite de 8.",
        ),
    ),
    "genesis": (
        CatalogGameEntry(
            id="genesis_cave_story_md",
            console_id="genesis",
            title="Cave Story MD (Port Homebrew)",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Freeware / Port código abierto (andwn)",
            inputs_required="↑ ↓ ← → + A, B, C, Start",
            core_name="blastem_libretro.dll",
            download_url="https://github.com/andwn/cave-story-md",
            notes="Port homebrew open-source para Sega Genesis / Mega Drive.",
        ),
        CatalogGameEntry(
            id="genesis_old_towers",
            console_id="genesis",
            title="Old Towers (Demo Libre)",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Homebrew gratuito (Retrosouls)",
            inputs_required="↑ ↓ ← → + A, B, Start",
            core_name="blastem_libretro.dll",
            download_url="https://retrosouls.itch.io/old-towers",
            notes="Rompecabezas de desplazamiento libre para Mega Drive.",
        ),
        CatalogGameEntry(
            id="genesis_misplaced",
            console_id="genesis",
            title="Misplaced",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Homebrew gratuito (Retrosouls)",
            inputs_required="↑ ↓ ← → + A, B, C, Start",
            core_name="blastem_libretro.dll",
            download_url="https://retrosouls.itch.io",
            notes="Aventura de rompecabezas homebrew para control de 3 botones.",
        ),
        CatalogGameEntry(
            id="genesis_gluf",
            console_id="genesis",
            title="GLUF",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Homebrew gratuito (Retrosouls)",
            inputs_required="↑ ↓ ← → + A, B, Start",
            core_name="blastem_libretro.dll",
            download_url="https://retrosouls.itch.io",
            notes="Acción / puzzle homebrew de licencia abierta.",
        ),
        CatalogGameEntry(
            id="genesis_2048_md",
            console_id="genesis",
            title="2048 Mega Drive",
            status=VerificationStatus.NO_VERIFICADO,
            license_info="Código abierto (SGDK Homebrew)",
            inputs_required="↑ ↓ ← → + Start",
            core_name="blastem_libretro.dll",
            download_url="https://github.com/Stephane-D/SGDK",
            notes="Versión homebrew de 2048 compilada con SGDK.",
        ),
    ),
}


def get_console_catalog(console_id: str) -> list[CatalogGameEntry]:
    """Devuelve el catálogo de referencia ordenado (aprobados primero, R3.9)."""
    cid = console_id.strip().lower()
    entries = list(REFERENCE_CATALOG.get(cid, ()))
    entries.sort(key=lambda e: (_STATUS_ORDER.get(e.status, 99), e.title.lower()))
    return entries
