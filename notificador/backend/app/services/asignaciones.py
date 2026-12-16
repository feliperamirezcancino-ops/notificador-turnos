"""Gestión de asignaciones con versionado inmutable."""
from __future__ import annotations

from datetime import date, time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auditoria import registrar
from ..models import (
    Asignacion,
    Confirmacion,
    Envio,
    ItemEnvio,
    Notificacion,
    Trabajador,
    Usuario,
    VersionAsignacion,
)
from ..tiempo import ahora_utc, rango_turno_utc
from . import configuracion

CAMPOS_EDITABLES = ("fecha", "hora_inicio", "hora_termino", "tipo_turno_id", "departamento_id", "ubicacion_id", "observaciones")
ESTADOS_FINALES = ("cancelada",)


class ErrorNegocio(Exception):
    """Error con mensaje entendible para el usuario final."""


def _valor_serializable(v: Any) -> Any:
    return v.isoformat() if isinstance(v, (date, time)) else v


def version_actual(asig: Asignacion) -> VersionAsignacion:
    return asig.version_actual  # type: ignore[return-value]


def crear_asignacion(
    db: Session, trabajador: Trabajador, datos: dict[str, Any], usuario: Usuario | None,
    importacion_id: int | None = None,
) -> Asignacion:
    if not trabajador.activo:
        raise ErrorNegocio(f"El trabajador {trabajador.nombre} está inactivo.")
    if not (trabajador.rut or trabajador.id_interno):
        raise ErrorNegocio("El trabajador no tiene RUT ni identificador interno; no se puede asignar.")
    inicio_utc, termino_utc = rango_turno_utc(datos["fecha"], datos["hora_inicio"], datos["hora_termino"])
    asig = Asignacion(trabajador_id=trabajador.id, importacion_id=importacion_id,
                      creado_por_id=usuario.id if usuario else None, estado="sin_notificar")
    db.add(asig)
    db.flush()
    v = VersionAsignacion(
        numero_version=1,
        fecha=datos["fecha"], hora_inicio=datos["hora_inicio"], hora_termino=datos["hora_termino"],
        tipo_turno_id=datos.get("tipo_turno_id"), departamento_id=datos.get("departamento_id"),
        ubicacion_id=datos.get("ubicacion_id"), observaciones=datos.get("observaciones"),
        inicio_utc=inicio_utc, termino_utc=termino_utc,
        campos_modificados=[], cambio_relevante=True, version_base_confirmacion=1,
        motivo_cambio="Creación", creado_por_id=usuario.id if usuario else None,
    )
    asig.versiones.append(v)
    db.flush()
    asig.version_actual_id = v.id
    asig.version_actual = v
    asig.numero_version_actual = 1
    registrar(db, "asignacion.creada", usuario=usuario, entidad="asignacion", entidad_id=asig.id,
              detalle={"trabajador_id": trabajador.id, "importacion_id": importacion_id,
                       "datos": {k: _valor_serializable(datos.get(k)) for k in CAMPOS_EDITABLES}})
    return asig


def fue_notificada(db: Session, asig: Asignacion) -> bool:
    """¿El trabajador ya recibió (o pudo recibir) algún mensaje de esta asignación?
    'revision' = resultado incierto: por prudencia se asume que pudo llegar."""
    return db.scalar(select(Notificacion.id).where(
        Notificacion.asignacion_id == asig.id, Notificacion.estado.in_(("enviada", "revision"))
    ).limit(1)) is not None


def confirmacion_vigente(db: Session, asig: Asignacion) -> Confirmacion | None:
    """Última acción válida (confirmar o reportar problema) para la versión vigente.
    Solo cuentan acciones sobre versiones >= versión base (regla 6)."""
    v = version_actual(asig)
    return db.scalar(
        select(Confirmacion).where(
            Confirmacion.asignacion_id == asig.id,
            Confirmacion.resultado == "registrada",
            Confirmacion.numero_version >= v.version_base_confirmacion,
        ).order_by(Confirmacion.id.desc()).limit(1)
    )


def recalcular_estado(db: Session, asig: Asignacion) -> str:
    """El estado se deriva de hechos registrados; nunca del simple paso del tiempo como
    confirmación (regla 9) ni de una entrega como confirmación (regla 5)."""
    if asig.estado == "cancelada":
        return asig.estado
    v = version_actual(asig)
    conf = confirmacion_vigente(db, asig)
    if conf is not None:
        nuevo = "confirmada" if conf.accion == "confirmar" else "problema_reportado"
    elif ahora_utc() >= v.inicio_utc:
        nuevo = "vencida_sin_confirmar"  # sigue SIN confirmación; no es rechazo ni ausencia
    elif db.scalar(select(Notificacion.id).where(
        Notificacion.asignacion_id == asig.id, Notificacion.estado.in_(("enviada", "revision")),
        Notificacion.numero_version >= v.version_base_confirmacion,
    ).limit(1)) is not None:
        nuevo = "notificada"
    elif fue_notificada(db, asig):
        # Recibió una versión anterior, pero aún no la vigente (cambio relevante sin aviso enviado).
        nuevo = "modificada_sin_notificar"
    else:
        nuevo = "sin_notificar"
    if nuevo != asig.estado:
        asig.estado = nuevo
        asig.actualizado_en = ahora_utc()
    return nuevo


def _cancelar_notificaciones_en_cola(db: Session, asig: Asignacion, motivo: str) -> int:
    """Anula mensajes aún no enviados (estado 'pendiente') de esta asignación."""
    pendientes = db.scalars(select(Notificacion).where(
        Notificacion.asignacion_id == asig.id, Notificacion.estado == "pendiente")).all()
    for n in pendientes:
        n.estado, n.motivo, n.actualizado_en = "cancelada", motivo, ahora_utc()
    return len(pendientes)


def _actualizar_envios_pendientes(db: Session, asig: Asignacion, usuario: Usuario, relevante: bool) -> list[int]:
    """Sección 10: si la asignación está en un envío aún no ejecutado, el contenido se
    actualiza (se genera al ejecutar) y, si el cambio es relevante, vuelve a autorización."""
    items = db.scalars(select(ItemEnvio).join(Envio).where(
        ItemEnvio.asignacion_id == asig.id, ItemEnvio.estado == "pendiente",
        Envio.estado.in_(("pendiente_autorizacion", "autorizado")),
    )).all()
    devueltos: list[int] = []
    for item in items:
        item.numero_version = asig.numero_version_actual
        envio = item.envio
        if relevante and envio.estado == "autorizado":
            envio.estado = "pendiente_autorizacion"
            envio.autorizado_por_id = None
            envio.autorizado_en = None
            devueltos.append(envio.id)
            registrar(db, "envio.vuelve_a_autorizacion", usuario=usuario, entidad="envio", entidad_id=envio.id,
                      detalle={"motivo": f"Se modificó la asignación #{asig.id}", "asignacion_id": asig.id})
    return devueltos


def _crear_aviso_por_cambio(db: Session, asig: Asignacion, tipo: str, usuario: Usuario, modo: str) -> Envio:
    from .envios import crear_envio_interno  # import diferido: envios depende de este módulo

    autorizado = modo == "automatica"
    return crear_envio_interno(
        db, usuario=usuario, tipo=tipo, asignaciones=[asig],
        descripcion=f"Aviso de {tipo} – asignación #{asig.id} v{asig.numero_version_actual}",
        origen="cambio_automatico" if autorizado else "cambio_con_autorizacion",
        autorizado=autorizado,
    )


def modificar_asignacion(
    db: Session, asig: Asignacion, cambios: dict[str, Any], usuario: Usuario,
    motivo: str | None = None, modo_notificacion: str | None = None, forzar_relevante: bool = False,
) -> dict[str, Any]:
    """forzar_relevante: el cambio exige nueva confirmación aunque solo cambien las observaciones
    (se usa al reimportar la tabla quirúrgica, donde el detalle de cirugías vive en observaciones)."""
    if asig.estado == "cancelada":
        raise ErrorNegocio("La asignación está cancelada; no se puede modificar.")
    anterior = version_actual(asig)
    nuevos = {c: getattr(anterior, c) for c in CAMPOS_EDITABLES}
    for campo, valor in cambios.items():
        if campo not in CAMPOS_EDITABLES:
            raise ErrorNegocio(f"El campo '{campo}' no se puede modificar.")
        nuevos[campo] = valor
    modificados = [c for c in CAMPOS_EDITABLES if nuevos[c] != getattr(anterior, c)]
    if not modificados:
        raise ErrorNegocio("No hay cambios respecto de la versión vigente.")

    relevantes = set(configuracion.obtener(db, "campos_relevantes"))
    relevante = forzar_relevante or any(c in relevantes for c in modificados)
    numero = anterior.numero_version + 1
    inicio_utc, termino_utc = rango_turno_utc(nuevos["fecha"], nuevos["hora_inicio"], nuevos["hora_termino"])
    nueva = VersionAsignacion(
        numero_version=numero, **nuevos,
        inicio_utc=inicio_utc, termino_utc=termino_utc,
        campos_modificados=modificados, cambio_relevante=relevante,
        # Cambio relevante => la confirmación previa deja de valer para la versión vigente.
        version_base_confirmacion=numero if relevante else anterior.version_base_confirmacion,
        motivo_cambio=motivo, creado_por_id=usuario.id,
    )
    asig.versiones.append(nueva)
    db.flush()
    asig.version_actual_id = nueva.id
    asig.version_actual = nueva
    asig.numero_version_actual = numero
    asig.actualizado_en = ahora_utc()
    registrar(db, "asignacion.modificada", usuario=usuario, entidad="asignacion", entidad_id=asig.id, detalle={
        "version_anterior": anterior.numero_version, "version_nueva": numero, "relevante": relevante,
        "motivo": motivo,
        "cambios": {c: {"antes": _valor_serializable(getattr(anterior, c)), "despues": _valor_serializable(nuevos[c])}
                    for c in modificados},
    })

    ya_notificada = fue_notificada(db, asig)
    en_cola = _cancelar_notificaciones_en_cola(db, asig, "version_reemplazada")
    devueltos = _actualizar_envios_pendientes(db, asig, usuario, relevante)
    modo = modo_notificacion or configuracion.obtener(db, "modo_notificacion_cambios")
    aviso = None
    if ya_notificada:
        aviso = _crear_aviso_por_cambio(db, asig, "modificacion", usuario, modo)
    elif en_cola:
        # El mensaje original nunca salió: se reemplaza por uno con la versión nueva.
        aviso = _crear_aviso_por_cambio(db, asig, "asignacion", usuario, modo)
    recalcular_estado(db, asig)
    return {"version": numero, "relevante": relevante, "campos_modificados": modificados,
            "envio_aviso_id": aviso.id if aviso else None,
            "envio_aviso_estado": aviso.estado if aviso else None,
            "envios_devueltos_a_autorizacion": devueltos}


def cancelar_asignacion(
    db: Session, asig: Asignacion, usuario: Usuario, motivo: str, notificar: bool = True,
    modo_notificacion: str | None = None,
) -> dict[str, Any]:
    if asig.estado == "cancelada":
        raise ErrorNegocio("La asignación ya estaba cancelada.")
    ya_notificada = fue_notificada(db, asig)
    _cancelar_notificaciones_en_cola(db, asig, "asignacion_cancelada")
    items = db.scalars(select(ItemEnvio).join(Envio).where(
        ItemEnvio.asignacion_id == asig.id, ItemEnvio.estado == "pendiente",
        Envio.estado.in_(("pendiente_autorizacion", "autorizado")))).all()
    for item in items:
        item.estado, item.motivo = "omitido", "asignacion_cancelada"
    asig.estado = "cancelada"
    asig.cancelada_en = ahora_utc()
    asig.cancelada_por_id = usuario.id
    asig.motivo_cancelacion = motivo
    registrar(db, "asignacion.cancelada", usuario=usuario, entidad="asignacion", entidad_id=asig.id,
              detalle={"motivo": motivo, "notificar": notificar})
    aviso = None
    if notificar and ya_notificada:
        modo = modo_notificacion or configuracion.obtener(db, "modo_notificacion_cambios")
        aviso = _crear_aviso_por_cambio(db, asig, "cancelacion", usuario, modo)
    return {"envio_aviso_id": aviso.id if aviso else None, "envio_aviso_estado": aviso.estado if aviso else None}
