"""Revisión periódica: recordatorios automáticos y alertas de vencimiento (secciones 6 y 9)."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auditoria import registrar
from ..models import Asignacion, Notificacion, VersionAsignacion
from ..notificaciones import motor
from ..tiempo import ahora_utc
from . import configuracion, mensajes
from .alertas import crear_alerta
from .asignaciones import recalcular_estado

ESTADOS_ABIERTOS = ("sin_notificar", "modificada_sin_notificar", "notificada", "vencida_sin_confirmar")


def revisar(db: Session) -> dict[str, int]:
    ahora = ahora_utc()
    horas_alerta = int(configuracion.obtener(db, "alerta_vencimiento_horas"))
    auto = bool(configuracion.obtener(db, "recordatorios_automaticos_activos"))
    primer = int(configuracion.obtener(db, "recordatorio_primer_aviso_horas"))
    intervalo = max(1, int(configuracion.obtener(db, "recordatorio_intervalo_horas")))
    maximo = int(configuracion.obtener(db, "recordatorio_maximo"))
    org = configuracion.obtener(db, "nombre_organizacion")
    stats = {"alertas": 0, "recordatorios": 0}

    # Solo asignaciones abiertas con inicio entre hace 2 días y los próximos 30 (acota el trabajo).
    asignaciones = db.scalars(select(Asignacion).join(
        VersionAsignacion, VersionAsignacion.id == Asignacion.version_actual_id).where(
        Asignacion.estado.in_(ESTADOS_ABIERTOS),
        VersionAsignacion.inicio_utc >= ahora - timedelta(days=2),
        VersionAsignacion.inicio_utc <= ahora + timedelta(days=30))).all()

    for asig in asignaciones:
        estado = recalcular_estado(db, asig)
        v = asig.version_actual
        base = v.version_base_confirmacion
        nombre = asig.trabajador.nombre
        if estado == "vencida_sin_confirmar":
            # Sin confirmación al inicio: alerta, sin interpretarlo como rechazo ni ausencia (regla 9).
            if crear_alerta(db, tipo="vencida_sin_confirmar", clave=f"vencida:a{asig.id}:b{base}", severidad="alta",
                            asignacion_id=asig.id, trabajador_id=asig.trabajador_id,
                            mensaje=f"{nombre} no confirmó antes del inicio del turno ({mensajes.fecha_larga(v)} "
                                    f"{mensajes.horario(v)}). Requiere gestión manual."):
                stats["alertas"] += 1
            continue
        if ahora >= v.inicio_utc - timedelta(hours=horas_alerta):
            if crear_alerta(db, tipo="vencimiento_proximo", clave=f"proximo:a{asig.id}:b{base}", severidad="media",
                            asignacion_id=asig.id, trabajador_id=asig.trabajador_id,
                            mensaje=f"{nombre} aún no confirma y su turno comienza pronto "
                                    f"({mensajes.fecha_larga(v)} {mensajes.horario(v)})."):
                stats["alertas"] += 1

        if not auto or estado != "notificada":
            continue
        # Referencia: el último aviso enviado para la versión vigente (o posterior a la base).
        ultimo_envio = db.scalar(select(func.max(Notificacion.enviada_en)).where(
            Notificacion.asignacion_id == asig.id, Notificacion.estado == "enviada",
            Notificacion.tipo.in_(("asignacion", "modificacion")), Notificacion.numero_version >= base))
        if ultimo_envio is None:
            continue
        prefijo = f"recauto:a{asig.id}:b{base}:"
        enviados = db.scalar(select(func.count(Notificacion.id)).where(
            Notificacion.clave_idempotencia.like(prefijo + "%"))) or 0
        if enviados >= maximo:
            continue
        if ahora < ultimo_envio + timedelta(hours=primer + enviados * intervalo):
            continue
        asunto, cuerpo = mensajes.armar("recordatorio", org, asig.trabajador, asig, v)
        plan = motor.calcular_plan(asig.trabajador, "preferido", None, True)[0]
        _, nueva = motor.encolar(db, clave=f"{prefijo}n{enviados + 1}", trabajador_id=asig.trabajador_id,
                                 asignacion_id=asig.id, numero_version=v.numero_version, tipo="recordatorio",
                                 plan_canales=plan, permitir_alternativos=True, asunto=asunto, cuerpo=cuerpo)
        if nueva:
            stats["recordatorios"] += 1
            registrar(db, "recordatorio.automatico", entidad="asignacion", entidad_id=asig.id,
                      detalle={"numero": enviados + 1, "version": v.numero_version})
    db.commit()
    return stats
