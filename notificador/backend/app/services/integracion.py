"""Conecta el motor de notificaciones (independiente) con las reglas de asignaciones."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import Asignacion, Notificacion, VersionAsignacion
from ..notificaciones import motor
from ..tiempo import ahora_utc
from . import configuracion, mensajes
from .alertas import crear_alerta
from .asignaciones import recalcular_estado
from .portal import emitir_token, url_portal


def validar(db: Session, n: Notificacion) -> tuple[bool, str | None]:
    """Última barrera antes de enviar (sección 6: nada a canceladas ni a versiones reemplazadas)."""
    asig = db.get(Asignacion, n.asignacion_id)
    if n.tipo == "cancelacion":
        return (True, None) if asig.estado == "cancelada" else (False, "la asignación ya no está cancelada")
    if asig.estado == "cancelada":
        return False, "asignacion_cancelada"
    if n.numero_version != asig.numero_version_actual:
        return False, "version_reemplazada"
    if ahora_utc() >= asig.version_actual.inicio_utc:
        return False, "el turno ya comenzó"
    if n.tipo == "recordatorio":
        recalcular_estado(db, asig)
        if asig.estado in ("confirmada", "problema_reportado"):
            return False, "el trabajador ya respondió"
    return True, None


def preparar(db: Session, n: Notificacion, canal: str) -> tuple[str, str, int | None]:
    """Crea un token nuevo por intento y arma el texto final para el canal."""
    asig = db.get(Asignacion, n.asignacion_id)
    version = db.query(VersionAsignacion).filter_by(asignacion_id=asig.id, numero_version=n.numero_version).one()
    crudo, tok = emitir_token(db, asig, n.numero_version)
    enlace = url_portal(crudo)
    if canal == "sms":
        cuerpo = mensajes.armar_sms(n.tipo, configuracion.obtener(db, "nombre_organizacion"), version)
    else:
        cuerpo = n.cuerpo
    return n.asunto, cuerpo.replace("{enlace}", enlace), tok.id


def eventos(db: Session, n: Notificacion, evento: str) -> None:
    asig = db.get(Asignacion, n.asignacion_id)
    if evento == "enviada":
        recalcular_estado(db, asig)
    elif evento == "fallida":
        crear_alerta(db, tipo="fallo_envio", clave=f"fallo:n{n.id}:i{n.intentos}", severidad="alta",
                     asignacion_id=asig.id, trabajador_id=asig.trabajador_id, notificacion_id=n.id,
                     mensaje=f"No se pudo notificar a {asig.trabajador.nombre} ({n.tipo}, asignación #{asig.id}): {n.motivo}")
    elif evento == "incierta":
        crear_alerta(db, tipo="resultado_incierto", clave=f"incierto:n{n.id}:i{n.intentos}", severidad="media",
                     asignacion_id=asig.id, trabajador_id=asig.trabajador_id, notificacion_id=n.id,
                     mensaje=f"No se sabe si el mensaje a {asig.trabajador.nombre} salió (asignación #{asig.id}). "
                             "Revise antes de reintentar para no duplicar.")


def inicializar() -> None:
    motor.configurar_canales()
    motor.registrar_hooks(validar, preparar, eventos)
