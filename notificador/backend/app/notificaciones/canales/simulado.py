"""Canal simulado: no envía nada; deja el mensaje en una bandeja local (data/bandeja_simulada.jsonl)
para probar el flujo completo, incluido abrir el enlace del portal.

Para probar fallos sin proveedor real:
- destino que contiene "0000000" -> error definitivo (dispara el canal alternativo).
- destino que contiene "9999999" -> error transitorio (dispara reintentos).
"""
from __future__ import annotations

import json
import threading
import uuid

from ...config import settings
from ...seguridad import enmascarar
from ...tiempo import ahora_utc, iso_utc
from .base import MensajeSaliente, ResultadoEnvio

_lock = threading.Lock()
RUTA_BANDEJA = settings.data_dir / "bandeja_simulada.jsonl"


class CanalSimulado:
    def __init__(self, nombre: str) -> None:
        self.nombre = nombre

    def enviar(self, mensaje: MensajeSaliente) -> ResultadoEnvio:
        if "0000000" in mensaje.destino:
            return ResultadoEnvio("error_definitivo", codigo_error="destino_invalido",
                                  detalle_error="Simulación: el proveedor rechazó el destino.")
        if "9999999" in mensaje.destino:
            return ResultadoEnvio("error_transitorio", codigo_error="proveedor_no_disponible",
                                  detalle_error="Simulación: el proveedor no respondió.")
        id_msg = f"sim-{self.nombre}-{uuid.uuid4().hex[:12]}"
        registro = {"id": id_msg, "canal": self.nombre, "destino": enmascarar(mensaje.destino),
                    "asunto": mensaje.asunto, "cuerpo": mensaje.cuerpo, "enviado_en": iso_utc(ahora_utc())}
        with _lock, RUTA_BANDEJA.open("a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False) + "\n")
        return ResultadoEnvio("exito", id_mensaje_proveedor=id_msg)


def leer_bandeja(limite: int = 100) -> list[dict]:
    if not RUTA_BANDEJA.exists():
        return []
    lineas = RUTA_BANDEJA.read_text(encoding="utf-8").splitlines()[-limite:]
    return [json.loads(x) for x in reversed(lineas)]
