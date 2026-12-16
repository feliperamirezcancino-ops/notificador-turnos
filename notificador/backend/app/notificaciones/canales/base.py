"""Contrato común de los canales. Cada adaptador clasifica el resultado del proveedor en:

- exito: el proveedor aceptó el mensaje (eso NO es una confirmación del trabajador, regla 5).
- error_transitorio: vale la pena reintentar por el mismo canal (caída, timeout, límite de tasa).
- error_definitivo: reintentar no sirve (destino inválido, bloqueado); justifica pasar a otro canal.
- incierto: no se sabe si el mensaje salió; NO se reintenta para no duplicar (regla 3).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class ResultadoEnvio:
    resultado: str  # exito | error_transitorio | error_definitivo | incierto
    id_mensaje_proveedor: str | None = None
    codigo_error: str | None = None
    detalle_error: str | None = None


@dataclass
class MensajeSaliente:
    destino: str
    asunto: str
    cuerpo: str
    clave_idempotencia: str  # se envía al proveedor cuando lo soporta


class Canal(Protocol):
    nombre: str

    def enviar(self, mensaje: MensajeSaliente) -> ResultadoEnvio: ...
