"""Interfaces abstractas de la capa de inyección de entradas (Parte C1)."""

from __future__ import annotations

from abc import ABC, abstractmethod


class InputSink(ABC):
    """Interfaz abstracta para la inyección de entradas al control virtual/SO.

    Reglas:
    - C1: La capa de emulación no conoce el significado semántico de los botones.
    - R9.4 / R10.19: `release_all()` libera inmediatamente todas las entradas activas.
    - D-12: En v1 se usa emulación normal (press/release sostenido, R7.16);
      los modos de pulsación única o repetición quedan reservados para versiones posteriores.
    """

    @abstractmethod
    def press(self, button: str) -> None:
        """Presiona una entrada lógica (idempotente si ya está presionada)."""

    @abstractmethod
    def release(self, button: str) -> None:
        """Libera una entrada lógica si está actualmente presionada."""

    @abstractmethod
    def release_all(self) -> None:
        """Libera de inmediato todas las entradas actualmente presionadas."""

    @abstractmethod
    def pressed_buttons(self) -> set[str]:
        """Devuelve una copia del conjunto de entradas lógicas presionadas."""
