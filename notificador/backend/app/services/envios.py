"""Envíos (campañas): agrupan asignaciones a notificar. Flujo:
pendiente_autorizacion --autorizar(inmediato | programado_para)--> autorizado --scheduler--> completado
Cualquier estado no ejecutado puede cancelarse. Nada sale sin autorización (regla 2)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auditoria import registrar
from ..models import CANALES, Asignacion, Envio, ItemEnvio, Notificacion, Usuario
from ..notificaciones import motor
from ..tiempo import ahora_utc
from . import configuracion, mensajes
from .alertas import crear_alerta
from .asignaciones import ErrorNegocio, recalcular_estado

TIPOS = ("asignacion", "modificacion", "cancelacion", "recordatorio")
MODOS = ("preferido", "canal_especifico", "todos_los_canales")


def motivo_exclusion(db: Session, asig: Asignacion, tipo: str, es_reenvio: bool) -> str | None:
    """Devuelve por qué una asignación no puede incluirse en un envío (o None si puede)."""
    t = asig.trabajador
    v = asig.version_actual
    if not t.activo:
        return "trabajador inactivo"
    if not (t.rut or t.id_interno):
        return "trabajador sin identificación (regla 1)"
    if tipo == "cancelacion":
        return None if asig.estado == "cancelada" else "la asignación no está cancelada"
    if asig.estado == "cancelada":
        return "asignación cancelada"
    if ahora_utc() >= v.inicio_utc:
        return "el turno ya comenzó"
    if tipo == "recordatorio":
        if asig.estado in ("confirmada", "problema_reportado"):
            return "el trabajador ya respondió para la versión vigente"
        if asig.estado in ("sin_notificar", "modificada_sin_notificar"):
            return "aún no se le ha enviado la versión vigente"
    if tipo == "asignacion" and not es_reenvio:
        ya = db.scalar(select(Notificacion.id).where(
            Notificacion.asignacion_id == asig.id, Notificacion.numero_version == asig.numero_version_actual,
            Notificacion.tipo.in_(("asignacion", "modificacion")),
            Notificacion.estado.in_(("pendiente", "enviando", "enviada", "revision"))).limit(1))
        if ya is not None:
            return "ya fue enviada o está en cola (marque 'reenvío' si quiere enviarla otra vez)"
        en_envio = db.scalar(select(ItemEnvio.envio_id).join(Envio).where(
            ItemEnvio.asignacion_id == asig.id, ItemEnvio.estado == "pendiente",
            Envio.tipo == "asignacion", Envio.estado.in_(("pendiente_autorizacion", "autorizado"))).limit(1))
        if en_envio is not None:
            return f"ya está incluida en el envío #{en_envio}"
    return None


def crear_envio_interno(
    db: Session, *, usuario: Usuario | None, tipo: str, asignaciones: list[Asignacion], descripcion: str | None = None,
    modo_canal: str = "preferido", canal: str | None = None, permitir_alternativos: bool = True,
    es_reenvio: bool = False, origen: str = "manual", autorizado: bool = False,
) -> Envio:
    e = Envio(tipo=tipo, descripcion=descripcion, modo_canal=modo_canal, canal=canal,
              permitir_alternativos=permitir_alternativos, es_reenvio=es_reenvio, origen=origen,
              creado_por_id=usuario.id if usuario else None,
              estado="autorizado" if autorizado else "pendiente_autorizacion")
    if autorizado:
        e.autorizado_por_id, e.autorizado_en = (usuario.id if usuario else None), ahora_utc()
    db.add(e)
    db.flush()
    for a in asignaciones:
        e.items.append(ItemEnvio(asignacion_id=a.id, trabajador_id=a.trabajador_id,
                                 numero_version=a.numero_version_actual))
    db.flush()
    registrar(db, "envio.creado", usuario=usuario, entidad="envio", entidad_id=e.id, detalle={
        "tipo": tipo, "origen": origen, "asignaciones": [a.id for a in asignaciones], "modo_canal": modo_canal,
        "canal": canal, "autorizado_automaticamente": autorizado})
    return e


def crear_envio(
    db: Session, usuario: Usuario, *, tipo: str, asignacion_ids: list[int], modo_canal: str = "preferido",
    canal: str | None = None, permitir_alternativos: bool = True, es_reenvio: bool = False,
    descripcion: str | None = None,
) -> tuple[Envio, list[dict[str, Any]]]:
    if tipo not in TIPOS:
        raise ErrorNegocio("Tipo de envío no válido.")
    if modo_canal not in MODOS:
        raise ErrorNegocio("Modo de canal no válido.")
    if modo_canal == "canal_especifico" and canal not in CANALES:
        raise ErrorNegocio("Debe elegir el canal (email, whatsapp o sms).")
    if not asignacion_ids:
        raise ErrorNegocio("Seleccione al menos una asignación.")
    incluidas, excluidas = [], []
    for aid in dict.fromkeys(asignacion_ids):  # sin repetidos, respetando el orden
        asig = db.get(Asignacion, aid)
        if asig is None:
            excluidas.append({"asignacion_id": aid, "motivo": "no existe"})
            continue
        motivo = motivo_exclusion(db, asig, tipo, es_reenvio)
        if motivo:
            excluidas.append({"asignacion_id": aid, "trabajador": asig.trabajador.nombre, "motivo": motivo})
        else:
            incluidas.append(asig)
    if not incluidas:
        raise ErrorNegocio("Ninguna de las asignaciones seleccionadas se puede enviar: "
                           + "; ".join(f"#{x['asignacion_id']}: {x['motivo']}" for x in excluidas[:5]))
    e = crear_envio_interno(db, usuario=usuario, tipo=tipo, asignaciones=incluidas, descripcion=descripcion,
                            modo_canal=modo_canal, canal=canal, permitir_alternativos=permitir_alternativos,
                            es_reenvio=es_reenvio, origen="manual")
    return e, excluidas


def autorizar(db: Session, e: Envio, usuario: Usuario, programado_para: datetime | None = None) -> None:
    if e.estado != "pendiente_autorizacion":
        raise ErrorNegocio("Solo se pueden autorizar envíos pendientes de autorización.")
    if programado_para is not None and programado_para <= ahora_utc():
        raise ErrorNegocio("La fecha programada debe ser futura.")
    e.estado, e.autorizado_por_id, e.autorizado_en = "autorizado", usuario.id, ahora_utc()
    e.programado_para = programado_para
    registrar(db, "envio.autorizado", usuario=usuario, entidad="envio", entidad_id=e.id,
              detalle={"programado_para": programado_para.isoformat() if programado_para else "inmediato",
                       "destinatarios": len(e.items)})


def reprogramar(db: Session, e: Envio, usuario: Usuario, programado_para: datetime | None) -> None:
    if e.estado not in ("pendiente_autorizacion", "autorizado"):
        raise ErrorNegocio("El envío ya fue ejecutado o cancelado; no se puede reprogramar.")
    if programado_para is not None and programado_para <= ahora_utc():
        raise ErrorNegocio("La fecha programada debe ser futura.")
    anterior = e.programado_para
    e.programado_para = programado_para
    registrar(db, "envio.reprogramado", usuario=usuario, entidad="envio", entidad_id=e.id, detalle={
        "anterior": anterior.isoformat() if anterior else None,
        "nuevo": programado_para.isoformat() if programado_para else "inmediato"})


def cancelar(db: Session, e: Envio, usuario: Usuario, motivo: str | None = None) -> None:
    if e.estado not in ("pendiente_autorizacion", "autorizado"):
        raise ErrorNegocio("El envío ya fue ejecutado o cancelado.")
    e.estado, e.cancelado_por_id, e.cancelado_en, e.nota = "cancelado", usuario.id, ahora_utc(), motivo
    for it in e.items:
        if it.estado == "pendiente":
            it.estado, it.motivo = "omitido", "envío cancelado"
    registrar(db, "envio.cancelado", usuario=usuario, entidad="envio", entidad_id=e.id, detalle={"motivo": motivo})


def quitar_item(db: Session, e: Envio, asignacion_id: int, usuario: Usuario) -> None:
    if e.estado not in ("pendiente_autorizacion", "autorizado"):
        raise ErrorNegocio("El envío ya fue ejecutado o cancelado.")
    for it in e.items:
        if it.asignacion_id == asignacion_id and it.estado == "pendiente":
            it.estado, it.motivo = "omitido", "quitado por el encargado"
            registrar(db, "envio.item_quitado", usuario=usuario, entidad="envio", entidad_id=e.id,
                      detalle={"asignacion_id": asignacion_id})
            return
    raise ErrorNegocio("La asignación no está pendiente en este envío.")


def _generar_notificaciones(db: Session, e: Envio, it: ItemEnvio, org: str) -> int:
    asig = db.get(Asignacion, it.asignacion_id)
    v = asig.version_actual
    asunto, cuerpo = mensajes.armar(e.tipo, org, asig.trabajador, asig, v)
    creadas = 0
    for plan in motor.calcular_plan(asig.trabajador, e.modo_canal, e.canal, e.permitir_alternativos):
        sufijo = plan[0] if e.modo_canal == "todos_los_canales" else "auto"
        # La clave identifica el mensaje lógico: reintentos o re-ejecuciones del scheduler no duplican.
        clave = f"{e.tipo}:a{asig.id}:v{asig.numero_version_actual}:e{e.id}:{sufijo}"
        _, nueva = motor.encolar(db, clave=clave, trabajador_id=asig.trabajador_id, asignacion_id=asig.id,
                                 numero_version=asig.numero_version_actual, tipo=e.tipo, plan_canales=plan,
                                 permitir_alternativos=e.permitir_alternativos and e.modo_canal != "todos_los_canales",
                                 asunto=asunto, cuerpo=cuerpo, envio_id=e.id)
        creadas += int(nueva)
    return creadas


def ejecutar_vencidos(db: Session) -> int:
    """Convierte en notificaciones los envíos autorizados cuya hora llegó.
    Todo ocurre en una transacción por envío y con claves idempotentes: si el proceso se cae,
    al reiniciar se retoma sin perder ni duplicar (regla 8)."""
    ahora = ahora_utc()
    envios = db.scalars(select(Envio).where(Envio.estado == "autorizado").where(
        (Envio.programado_para.is_(None)) | (Envio.programado_para <= ahora))).all()
    org = configuracion.obtener(db, "nombre_organizacion")
    total = 0
    for e in envios:
        for it in e.items:
            if it.estado != "pendiente":
                continue
            asig = db.get(Asignacion, it.asignacion_id)
            recalcular_estado(db, asig)
            motivo = motivo_exclusion(db, asig, e.tipo, es_reenvio=True)
            if motivo is None and e.tipo != "cancelacion" and it.numero_version != asig.numero_version_actual:
                motivo = "la versión cambió después de la autorización"
            if motivo:
                it.estado, it.motivo = "omitido", motivo
                if motivo == "el turno ya comenzó":
                    crear_alerta(db, tipo="fallo_envio", clave=f"envio_tarde:e{e.id}:a{asig.id}", severidad="alta",
                                 asignacion_id=asig.id, trabajador_id=asig.trabajador_id,
                                 mensaje=f"El envío #{e.id} se ejecutó después del inicio del turno; "
                                         f"{asig.trabajador.nombre} no fue notificado(a).")
                continue
            total += _generar_notificaciones(db, e, it, org)
            it.estado = "generado"
        e.estado, e.ejecutado_en = "completado", ahora
        registrar(db, "envio.ejecutado", entidad="envio", entidad_id=e.id,
                  detalle={"generados": sum(1 for i in e.items if i.estado == "generado"),
                           "omitidos": sum(1 for i in e.items if i.estado == "omitido")})
        db.commit()
    return total
