"""Parámetros operativos editables desde la interfaz (cada cambio queda auditado)."""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from ..auditoria import registrar
from ..models import Configuracion, Usuario
from ..tiempo import ahora_utc

# Valor por defecto y descripción de cada parámetro.
DEFAULTS: dict[str, dict[str, Any]] = {
    "nombre_organizacion": {"valor": "Mi organización", "desc": "Nombre que aparece en los mensajes y en el portal."},
    "modo_notificacion_cambios": {
        "valor": "con_autorizacion",
        "desc": "Automático: el aviso sale apenas se guarda el cambio. "
                "Con autorización: el aviso se prepara y espera la aprobación del encargado.",
    },
    "campos_relevantes": {
        "valor": ["fecha", "hora_inicio", "hora_termino", "tipo_turno_id", "ubicacion_id"],
        "desc": "Campos cuyo cambio invalida la confirmación anterior y exige confirmar de nuevo.",
    },
    "consentimiento_requerido": {
        "valor": {"email": False, "whatsapp": True, "sms": True},
        "desc": "Canales que solo se usan si el trabajador tiene consentimiento vigente registrado.",
    },
    "recordatorios_automaticos_activos": {
        "valor": False,
        "desc": "Al activarlo, el encargado autoriza de forma permanente los recordatorios automáticos.",
    },
    "recordatorio_primer_aviso_horas": {"valor": 12, "desc": "Horas desde el envío sin confirmar antes del primer recordatorio."},
    "recordatorio_intervalo_horas": {"valor": 12, "desc": "Horas entre recordatorios automáticos."},
    "recordatorio_maximo": {"valor": 3, "desc": "Máximo de recordatorios automáticos por versión."},
    "alerta_vencimiento_horas": {"valor": 2, "desc": "Horas antes del inicio del turno para alertar si sigue sin confirmar."},
    "reintentos_por_canal": {"valor": 3, "desc": "Intentos ante errores transitorios antes de dar el canal por fallido."},
    "espera_reintento_minutos": {"valor": [1, 5, 15], "desc": "Espera entre reintentos (minutos)."},
    "dias_vigencia_enlace": {"valor": 2, "desc": "Días que el enlace sigue activo después del término del turno."},
    "respaldo_diario_activo": {"valor": True, "desc": "Crear un respaldo diario automático de la base de datos."},
    "respaldos_a_conservar": {"valor": 14, "desc": "Cantidad de respaldos automáticos que se conservan."},
    "tabla_qx_duracion_cirugia_min": {
        "valor": 120,
        "desc": "Tabla quirúrgica: duración estimada de cada cirugía (minutos), para calcular la hora de término.",
    },
    "tabla_qx_turno_sin_hora_inicio": {
        "valor": "08:00", "desc": "Tabla quirúrgica: inicio del turno de los equipos sin hora (ej. pabellones de urgencia).",
    },
    "tabla_qx_turno_sin_hora_termino": {
        "valor": "20:00", "desc": "Tabla quirúrgica: término del turno de los equipos sin hora.",
    },
}


def obtener(db: Session, clave: str) -> Any:
    fila = db.get(Configuracion, clave)
    if fila is not None:
        return fila.valor
    return DEFAULTS[clave]["valor"]


def todas(db: Session) -> list[dict[str, Any]]:
    return [{"clave": k, "valor": obtener(db, k), "descripcion": v["desc"]} for k, v in DEFAULTS.items()]


def validar(clave: str, valor: Any) -> Any:
    """Valida tipo y rango para no dejar el sistema en un estado inconsistente."""
    if clave not in DEFAULTS:
        raise ValueError(f"El parámetro '{clave}' no existe.")
    defecto = DEFAULTS[clave]["valor"]
    if clave == "modo_notificacion_cambios" and valor not in ("automatica", "con_autorizacion"):
        raise ValueError("El modo debe ser 'automatica' o 'con_autorizacion'.")
    if clave.startswith("tabla_qx_turno_sin_hora") and not (isinstance(valor, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", valor.strip())):
        raise ValueError("Use el formato HH:MM, por ejemplo 08:00.")
    if isinstance(defecto, bool):
        if not isinstance(valor, bool):
            raise ValueError("Debe ser verdadero o falso.")
    elif isinstance(defecto, int):
        if not isinstance(valor, int) or isinstance(valor, bool) or valor < 0:
            raise ValueError("Debe ser un número entero mayor o igual a cero.")
    elif isinstance(defecto, str):
        if not isinstance(valor, str) or not valor.strip():
            raise ValueError("No puede quedar vacío.")
    elif isinstance(defecto, list):
        if not isinstance(valor, list):
            raise ValueError("Debe ser una lista.")
    elif isinstance(defecto, dict):
        if not isinstance(valor, dict) or set(valor) != set(defecto):
            raise ValueError(f"Debe indicar los canales: {', '.join(defecto)}.")
    return valor


def actualizar(db: Session, clave: str, valor: Any, usuario: Usuario) -> None:
    valor = validar(clave, valor)
    anterior = obtener(db, clave)
    fila = db.get(Configuracion, clave)
    if fila is None:
        fila = Configuracion(clave=clave)
        db.add(fila)
    fila.valor = valor
    fila.actualizado_en = ahora_utc()
    fila.actualizado_por_id = usuario.id
    registrar(db, "configuracion.cambio", usuario=usuario, entidad="configuracion",
              detalle={"clave": clave, "anterior": anterior, "nuevo": valor})
