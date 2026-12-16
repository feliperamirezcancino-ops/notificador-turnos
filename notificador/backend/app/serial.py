"""Conversión de modelos a JSON para la API."""
from __future__ import annotations

from typing import Any

from .models import (
    Alerta,
    Asignacion,
    Auditoria,
    Confirmacion,
    Envio,
    Importacion,
    Notificacion,
    NotificacionIntento,
    Trabajador,
    VersionAsignacion,
)
from .tiempo import iso_utc


def trabajador(t: Trabajador) -> dict[str, Any]:
    return {
        "id": t.id, "rut": t.rut, "id_interno": t.id_interno, "nombre": t.nombre, "email": t.email,
        "telefono": t.telefono, "whatsapp": t.whatsapp, "departamento_id": t.departamento_id,
        "departamento": t.departamento.nombre if t.departamento else None,
        "canal_preferido": t.canal_preferido, "canales_alternativos": t.canales_alternativos or [],
        "activo": t.activo,
    }


def version(v: VersionAsignacion) -> dict[str, Any]:
    return {
        "id": v.id, "numero_version": v.numero_version, "fecha": v.fecha.isoformat(),
        "hora_inicio": v.hora_inicio.strftime("%H:%M"), "hora_termino": v.hora_termino.strftime("%H:%M"),
        "tipo_turno_id": v.tipo_turno_id, "turno": v.tipo_turno.nombre if v.tipo_turno else None,
        "departamento_id": v.departamento_id, "departamento": v.departamento.nombre if v.departamento else None,
        "ubicacion_id": v.ubicacion_id, "ubicacion": v.ubicacion.nombre if v.ubicacion else None,
        "observaciones": v.observaciones, "inicio_utc": iso_utc(v.inicio_utc), "termino_utc": iso_utc(v.termino_utc),
        "campos_modificados": v.campos_modificados, "cambio_relevante": v.cambio_relevante,
        "version_base_confirmacion": v.version_base_confirmacion, "motivo_cambio": v.motivo_cambio,
        "creado_por_id": v.creado_por_id, "creado_en": iso_utc(v.creado_en),
    }


def asignacion(a: Asignacion) -> dict[str, Any]:
    t = a.trabajador
    return {
        "id": a.id, "estado": a.estado, "numero_version": a.numero_version_actual,
        "trabajador_id": t.id, "trabajador": t.nombre, "rut": t.rut,
        "importacion_id": a.importacion_id, "creado_en": iso_utc(a.creado_en),
        "cancelada_en": iso_utc(a.cancelada_en), "motivo_cancelacion": a.motivo_cancelacion,
        **{f"v_{k}": val for k, val in version(a.version_actual).items() if k not in ("id",)},
    }


def intento(i: NotificacionIntento) -> dict[str, Any]:
    return {
        "id": i.id, "numero": i.numero, "canal": i.canal, "destino": i.destino_enmascarado,
        "resultado": i.resultado, "id_mensaje_proveedor": i.id_mensaje_proveedor,
        "codigo_error": i.codigo_error, "detalle_error": i.detalle_error,
        "iniciado_en": iso_utc(i.iniciado_en), "finalizado_en": iso_utc(i.finalizado_en),
    }


def notificacion(n: Notificacion, detalle: bool = False) -> dict[str, Any]:
    d = {
        "id": n.id, "tipo": n.tipo, "estado": n.estado, "asignacion_id": n.asignacion_id,
        "numero_version": n.numero_version, "trabajador_id": n.trabajador_id,
        "trabajador": n.trabajador.nombre if n.trabajador else None, "envio_id": n.envio_id,
        "plan_canales": n.plan_canales, "canal_actual": n.plan_canales[n.indice_canal] if n.plan_canales else None,
        "canal_entrega": n.canal_entrega, "intentos": n.intentos, "motivo": n.motivo,
        "proximo_intento_en": iso_utc(n.proximo_intento_en), "enviada_en": iso_utc(n.enviada_en),
        "creado_en": iso_utc(n.creado_en), "asunto": n.asunto,
    }
    if detalle:
        d["cuerpo"] = n.cuerpo
        d["clave_idempotencia"] = n.clave_idempotencia
        d["intentos_detalle"] = [intento(i) for i in n.intentos_detalle]
    return d


def envio(e: Envio, detalle: bool = False) -> dict[str, Any]:
    d = {
        "id": e.id, "tipo": e.tipo, "descripcion": e.descripcion, "estado": e.estado, "origen": e.origen,
        "modo_canal": e.modo_canal, "canal": e.canal, "permitir_alternativos": e.permitir_alternativos,
        "es_reenvio": e.es_reenvio, "programado_para": iso_utc(e.programado_para), "nota": e.nota,
        "creado_por_id": e.creado_por_id, "creado_en": iso_utc(e.creado_en),
        "autorizado_por_id": e.autorizado_por_id, "autorizado_en": iso_utc(e.autorizado_en),
        "cancelado_en": iso_utc(e.cancelado_en), "ejecutado_en": iso_utc(e.ejecutado_en),
        "total_items": len(e.items), "items_pendientes": sum(1 for i in e.items if i.estado == "pendiente"),
    }
    if detalle:
        d["items"] = [{"id": i.id, "asignacion_id": i.asignacion_id, "trabajador_id": i.trabajador_id,
                       "numero_version": i.numero_version, "estado": i.estado, "motivo": i.motivo} for i in e.items]
    return d


def confirmacion(c: Confirmacion) -> dict[str, Any]:
    return {"id": c.id, "asignacion_id": c.asignacion_id, "trabajador_id": c.trabajador_id,
            "numero_version": c.numero_version, "accion": c.accion, "resultado": c.resultado,
            "mensaje": c.mensaje, "creado_en": iso_utc(c.creado_en)}


def alerta(a: Alerta) -> dict[str, Any]:
    return {"id": a.id, "tipo": a.tipo, "severidad": a.severidad, "mensaje": a.mensaje,
            "asignacion_id": a.asignacion_id, "trabajador_id": a.trabajador_id, "notificacion_id": a.notificacion_id,
            "creado_en": iso_utc(a.creado_en), "resuelta_en": iso_utc(a.resuelta_en),
            "resuelta_por_id": a.resuelta_por_id, "nota_resolucion": a.nota_resolucion}


def auditoria(r: Auditoria) -> dict[str, Any]:
    return {"id": r.id, "actor": r.actor, "usuario_id": r.usuario_id, "accion": r.accion, "entidad": r.entidad,
            "entidad_id": r.entidad_id, "detalle": r.detalle, "ip": r.ip, "creado_en": iso_utc(r.creado_en)}


def importacion(i: Importacion) -> dict[str, Any]:
    return {"id": i.id, "nombre_archivo": i.nombre_archivo, "hoja": i.hoja, "estado": i.estado,
            "columnas": i.columnas, "mapeo": i.mapeo, "total_filas": i.total_filas,
            "filas_validas": i.filas_validas, "filas_con_error": i.filas_con_error,
            "asignaciones_creadas": i.asignaciones_creadas, "creado_por_id": i.creado_por_id,
            "creado_en": iso_utc(i.creado_en), "resuelta_en": iso_utc(i.resuelta_en)}
