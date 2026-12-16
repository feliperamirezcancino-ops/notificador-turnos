"""Importaciones, asignaciones, envíos, notificaciones, seguimiento, alertas y dashboard."""
from __future__ import annotations

from datetime import date, datetime, time, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import serial
from ..auditoria import registrar
from ..db import get_db
from ..deps import usuario_actual
from ..models import (
    Alerta,
    Asignacion,
    Confirmacion,
    Envio,
    FilaImportacion,
    Importacion,
    Notificacion,
    NotificacionIntento,
    Trabajador,
    Usuario,
    VersionAsignacion,
)
from ..notificaciones import motor
from ..services import asignaciones as svc_asig
from ..services import envios as svc_envios
from ..services import importacion as svc_imp
from ..services.asignaciones import ErrorNegocio
from ..tiempo import ahora_utc, local_a_utc

router = APIRouter(prefix="/api")


def _a_utc(dt: datetime | None) -> datetime | None:
    """Fechas que llegan desde el navegador: con zona -> UTC; sin zona -> hora local de la organización."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return local_a_utc(dt.date(), dt.time())
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


# ---- Importaciones ------------------------------------------------------------------------

@router.post("/importaciones")
async def subir_planilla(archivo: UploadFile = File(...), hoja: str | None = Form(None),
                         u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    imp = svc_imp.subir(db, archivo.filename or "planilla", await archivo.read(), u, hoja)
    hojas = getattr(imp, "_hojas", [])
    try:
        res = svc_imp.validar(db, imp)
    except ErrorNegocio as e:
        res = {"error_mapeo": str(e)}  # el usuario debe asociar columnas manualmente
    db.commit()
    return {"importacion": serial.importacion(imp), "hojas": hojas, "campos": svc_imp.CAMPOS, "resumen": res}


@router.get("/importaciones")
def listar_importaciones(_: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    return [serial.importacion(i) for i in db.scalars(select(Importacion).order_by(Importacion.id.desc()).limit(200))]


@router.get("/importaciones/{iid}")
def ver_importacion(iid: int, estado: str | None = None, _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    imp = db.get(Importacion, iid)
    if imp is None:
        raise HTTPException(404, "Importación no encontrada.")
    filas = [f for f in imp.filas if not estado or f.estado == estado]
    return {"importacion": serial.importacion(imp), "campos": svc_imp.CAMPOS, "resumen": svc_imp.resumen(db, imp),
            "filas": [{"id": f.id, "numero_fila": f.numero_fila, "estado": f.estado, "mensajes": f.mensajes,
                       "datos_originales": f.datos_originales, "datos_interpretados": f.datos_interpretados,
                       "trabajador_id": f.trabajador_id, "asignacion_id": f.asignacion_id} for f in filas]}


class MapeoIn(BaseModel):
    mapeo: dict[str, str | None]
    hoja: str | None = None


@router.put("/importaciones/{iid}/mapeo")
def cambiar_mapeo(iid: int, datos: MapeoIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    imp = db.get(Importacion, iid)
    if imp is None or imp.estado != "vista_previa":
        raise HTTPException(400, "La importación no está en vista previa.")
    if datos.hoja and datos.hoja != imp.hoja:
        from pathlib import Path
        _, columnas, _ = svc_imp.leer_tabla(Path(imp.ruta_archivo), datos.hoja)
        imp.hoja, imp.columnas = datos.hoja, columnas
    imp.mapeo = {k: v for k, v in datos.mapeo.items() if v}
    registrar(db, "importacion.mapeo", usuario=u, entidad="importacion", entidad_id=iid, detalle={"mapeo": imp.mapeo, "hoja": imp.hoja})
    res = svc_imp.validar(db, imp)
    db.commit()
    return {"importacion": serial.importacion(imp), "resumen": res}


@router.post("/importaciones/{iid}/crear-catalogos")
def crear_catalogos(iid: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    imp = db.get(Importacion, iid)
    if imp is None or imp.estado != "vista_previa":
        raise HTTPException(400, "La importación no está en vista previa.")
    creados = svc_imp.crear_catalogos_faltantes(db, imp, u)
    res = svc_imp.validar(db, imp)
    db.commit()
    return {"creados": creados, "resumen": res}


class AliasIn(BaseModel):
    asociaciones: list[dict]


@router.post("/importaciones/{iid}/alias")
def asociar_nombres(iid: int, datos: AliasIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """Tabla quirúrgica: guarda a qué trabajador corresponde cada nombre abreviado y revalida."""
    imp = db.get(Importacion, iid)
    if imp is None:
        raise HTTPException(404, "Importación no encontrada.")
    guardados = svc_imp.guardar_alias(db, imp, datos.asociaciones, u)
    res = svc_imp.validar(db, imp)
    db.commit()
    return {"guardados": guardados, "resumen": res}


@router.post("/importaciones/{iid}/aprobar")
def aprobar_importacion(iid: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    imp = db.get(Importacion, iid)
    if imp is None:
        raise HTTPException(404, "Importación no encontrada.")
    res = svc_imp.aprobar(db, imp, u)
    db.commit()
    return res


@router.post("/importaciones/{iid}/descartar")
def descartar_importacion(iid: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    imp = db.get(Importacion, iid)
    if imp is None:
        raise HTTPException(404, "Importación no encontrada.")
    svc_imp.descartar(db, imp, u)
    db.commit()
    return {"ok": True}


# ---- Asignaciones -------------------------------------------------------------------------

def _filtrar_asignaciones(q, *, trabajador_id=None, departamento_id=None, ubicacion_id=None, tipo_turno_id=None,
                          desde=None, hasta=None, estado=None, texto=None, importacion_id=None):
    q = q.join(VersionAsignacion, VersionAsignacion.id == Asignacion.version_actual_id).join(
        Trabajador, Trabajador.id == Asignacion.trabajador_id)
    if trabajador_id:
        q = q.where(Asignacion.trabajador_id == trabajador_id)
    if departamento_id:
        q = q.where(VersionAsignacion.departamento_id == departamento_id)
    if ubicacion_id:
        q = q.where(VersionAsignacion.ubicacion_id == ubicacion_id)
    if tipo_turno_id:
        q = q.where(VersionAsignacion.tipo_turno_id == tipo_turno_id)
    if desde:
        q = q.where(VersionAsignacion.fecha >= desde)
    if hasta:
        q = q.where(VersionAsignacion.fecha <= hasta)
    if estado:
        q = q.where(Asignacion.estado.in_(estado.split(",")))
    if importacion_id:
        q = q.where(Asignacion.importacion_id == importacion_id)
    if texto:
        q = q.where(or_(Trabajador.nombre.ilike(f"%{texto}%"), Trabajador.rut.ilike(f"%{texto}%")))
    return q


@router.get("/asignaciones")
def listar_asignaciones(
    trabajador_id: int | None = None, departamento_id: int | None = None, ubicacion_id: int | None = None,
    tipo_turno_id: int | None = None, desde: date | None = None, hasta: date | None = None,
    estado: str | None = None, q: str | None = None, importacion_id: int | None = None,
    pagina: int = 1, por_pagina: int = 100,
    _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db),
):
    consulta = _filtrar_asignaciones(select(Asignacion), trabajador_id=trabajador_id, departamento_id=departamento_id,
                                     ubicacion_id=ubicacion_id, tipo_turno_id=tipo_turno_id, desde=desde, hasta=hasta,
                                     estado=estado, texto=q, importacion_id=importacion_id)
    total = db.scalar(select(func.count()).select_from(consulta.subquery()))
    por_pagina = min(max(por_pagina, 1), 500)
    filas = db.scalars(consulta.order_by(VersionAsignacion.inicio_utc, Trabajador.nombre)
                       .offset((max(pagina, 1) - 1) * por_pagina).limit(por_pagina))
    return {"total": total, "items": [serial.asignacion(a) for a in filas]}


@router.get("/asignaciones/{aid}")
def ver_asignacion(aid: int, _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    a = db.get(Asignacion, aid)
    if a is None:
        raise HTTPException(404, "Asignación no encontrada.")
    svc_asig.recalcular_estado(db, a)
    db.commit()
    notifs = db.scalars(select(Notificacion).where(Notificacion.asignacion_id == aid).order_by(Notificacion.id))
    confs = db.scalars(select(Confirmacion).where(Confirmacion.asignacion_id == aid).order_by(Confirmacion.id))
    return {**serial.asignacion(a),
            "versiones": [serial.version(v) for v in a.versiones],
            "notificaciones": [serial.notificacion(n, detalle=True) for n in notifs],
            "confirmaciones": [serial.confirmacion(c) for c in confs]}


class AsignacionIn(BaseModel):
    trabajador_id: int
    fecha: date
    hora_inicio: time
    hora_termino: time
    tipo_turno_id: int | None = None
    departamento_id: int | None = None
    ubicacion_id: int
    observaciones: str | None = None


@router.post("/asignaciones")
def crear_asignacion(datos: AsignacionIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    t = db.get(Trabajador, datos.trabajador_id)
    if t is None:
        raise HTTPException(404, "Trabajador no encontrado.")
    if datos.hora_inicio == datos.hora_termino:
        raise HTTPException(400, "La hora de inicio y la de término no pueden ser iguales.")
    a = svc_asig.crear_asignacion(db, t, datos.model_dump(exclude={"trabajador_id"}), u)
    db.commit()
    return serial.asignacion(a)


class ModificacionIn(BaseModel):
    cambios: dict[str, object]
    motivo: str | None = None
    modo_notificacion: str | None = Field(default=None, description="automatica | con_autorizacion (por defecto: configuración)")


def _convertir_cambios(cambios: dict[str, object]) -> dict[str, object]:
    convertidos: dict[str, object] = {}
    for k, v in cambios.items():
        if k == "fecha":
            convertidos[k] = date.fromisoformat(str(v))
        elif k in ("hora_inicio", "hora_termino"):
            convertidos[k] = time.fromisoformat(str(v)).replace(second=0, microsecond=0)
        elif k.endswith("_id"):
            convertidos[k] = int(v) if v not in (None, "") else None
        else:
            convertidos[k] = (str(v).strip() or None) if v is not None else None
    return convertidos


@router.put("/asignaciones/{aid}")
def modificar_asignacion(aid: int, datos: ModificacionIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    a = db.get(Asignacion, aid)
    if a is None:
        raise HTTPException(404, "Asignación no encontrada.")
    if datos.modo_notificacion not in (None, "automatica", "con_autorizacion"):
        raise HTTPException(400, "Modo de notificación no válido.")
    try:
        cambios = _convertir_cambios(datos.cambios)
    except ValueError:
        raise HTTPException(400, "Formato de fecha u hora no válido.") from None
    inicio = cambios.get("hora_inicio", a.version_actual.hora_inicio)
    termino = cambios.get("hora_termino", a.version_actual.hora_termino)
    if inicio == termino:
        raise HTTPException(400, "La hora de inicio y la de término no pueden ser iguales.")
    res = svc_asig.modificar_asignacion(db, a, cambios, u, datos.motivo, datos.modo_notificacion)
    db.commit()
    return res


class CancelacionIn(BaseModel):
    motivo: str = Field(min_length=3)
    notificar: bool = True
    modo_notificacion: str | None = None


@router.post("/asignaciones/{aid}/cancelar")
def cancelar_asignacion(aid: int, datos: CancelacionIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    a = db.get(Asignacion, aid)
    if a is None:
        raise HTTPException(404, "Asignación no encontrada.")
    res = svc_asig.cancelar_asignacion(db, a, u, datos.motivo, datos.notificar, datos.modo_notificacion)
    db.commit()
    return res


# ---- Envíos ----------------------------------------------------------------------------------

class EnvioIn(BaseModel):
    tipo: str = "asignacion"
    asignacion_ids: list[int] = []
    # Alternativa a la lista: todas las asignaciones que cumplan filtros (p. ej. pendientes de una fecha).
    filtros: dict[str, object] | None = None
    modo_canal: str = "preferido"
    canal: str | None = None
    permitir_alternativos: bool = True
    es_reenvio: bool = False
    descripcion: str | None = None
    # Solo para envíos individuales: crear y autorizar en un paso. Los masivos exigen autorizar aparte.
    autorizar_ahora: bool = False
    programado_para: datetime | None = None


@router.post("/envios")
def crear_envio(datos: EnvioIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    ids = list(datos.asignacion_ids)
    if datos.filtros:
        f = {k: v for k, v in datos.filtros.items() if v not in (None, "")}
        consulta = _filtrar_asignaciones(
            select(Asignacion.id), trabajador_id=f.get("trabajador_id"), departamento_id=f.get("departamento_id"),
            ubicacion_id=f.get("ubicacion_id"), tipo_turno_id=f.get("tipo_turno_id"),
            desde=date.fromisoformat(f["desde"]) if f.get("desde") else None,
            hasta=date.fromisoformat(f["hasta"]) if f.get("hasta") else None,
            estado=f.get("estado"), texto=f.get("q"), importacion_id=f.get("importacion_id"))
        ids += list(db.scalars(consulta))
    e, excluidas = svc_envios.crear_envio(
        db, u, tipo=datos.tipo, asignacion_ids=ids, modo_canal=datos.modo_canal, canal=datos.canal,
        permitir_alternativos=datos.permitir_alternativos, es_reenvio=datos.es_reenvio, descripcion=datos.descripcion)
    if datos.autorizar_ahora:
        if len(e.items) > 1:
            raise ErrorNegocio("Los envíos a más de una persona deben revisarse y autorizarse en un paso aparte.")
        svc_envios.autorizar(db, e, u, _a_utc(datos.programado_para))
    db.commit()
    return {"envio": serial.envio(e, detalle=True), "excluidas": excluidas}


@router.get("/envios")
def listar_envios(estado: str | None = None, tipo: str | None = None,
                  _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    q = select(Envio)
    if estado:
        q = q.where(Envio.estado.in_(estado.split(",")))
    if tipo:
        q = q.where(Envio.tipo == tipo)
    return [serial.envio(e) for e in db.scalars(q.order_by(Envio.id.desc()).limit(300))]


@router.get("/envios/{eid}")
def ver_envio(eid: int, _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    e = db.get(Envio, eid)
    if e is None:
        raise HTTPException(404, "Envío no encontrado.")
    d = serial.envio(e, detalle=True)
    nombres = {t.id: t.nombre for t in db.scalars(select(Trabajador).where(Trabajador.id.in_([i.trabajador_id for i in e.items])))}
    for it in d["items"]:
        it["trabajador"] = nombres.get(it["trabajador_id"])
    d["notificaciones"] = [serial.notificacion(n) for n in db.scalars(select(Notificacion).where(Notificacion.envio_id == eid))]
    return d


class AutorizacionIn(BaseModel):
    programado_para: datetime | None = None


def _envio(db: Session, eid: int) -> Envio:
    e = db.get(Envio, eid)
    if e is None:
        raise HTTPException(404, "Envío no encontrado.")
    return e


@router.post("/envios/{eid}/autorizar")
def autorizar_envio(eid: int, datos: AutorizacionIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    e = _envio(db, eid)
    svc_envios.autorizar(db, e, u, _a_utc(datos.programado_para))
    db.commit()
    return serial.envio(e)


@router.post("/envios/{eid}/reprogramar")
def reprogramar_envio(eid: int, datos: AutorizacionIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    e = _envio(db, eid)
    svc_envios.reprogramar(db, e, u, _a_utc(datos.programado_para))
    db.commit()
    return serial.envio(e)


class MotivoIn(BaseModel):
    motivo: str | None = None


@router.post("/envios/{eid}/cancelar")
def cancelar_envio(eid: int, datos: MotivoIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    e = _envio(db, eid)
    svc_envios.cancelar(db, e, u, datos.motivo)
    db.commit()
    return serial.envio(e)


@router.delete("/envios/{eid}/items/{aid}")
def quitar_item(eid: int, aid: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    e = _envio(db, eid)
    svc_envios.quitar_item(db, e, aid, u)
    db.commit()
    return serial.envio(e, detalle=True)


# ---- Notificaciones ----------------------------------------------------------------------

@router.get("/notificaciones")
def listar_notificaciones(estado: str | None = None, tipo: str | None = None, asignacion_id: int | None = None,
                          trabajador_id: int | None = None, pagina: int = 1, por_pagina: int = 100,
                          _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    q = select(Notificacion)
    if estado:
        q = q.where(Notificacion.estado.in_(estado.split(",")))
    if tipo:
        q = q.where(Notificacion.tipo == tipo)
    if asignacion_id:
        q = q.where(Notificacion.asignacion_id == asignacion_id)
    if trabajador_id:
        q = q.where(Notificacion.trabajador_id == trabajador_id)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    por_pagina = min(max(por_pagina, 1), 500)
    filas = db.scalars(q.order_by(Notificacion.id.desc()).offset((max(pagina, 1) - 1) * por_pagina).limit(por_pagina))
    return {"total": total, "items": [serial.notificacion(n) for n in filas]}


@router.get("/notificaciones/{nid}")
def ver_notificacion(nid: int, _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    n = db.get(Notificacion, nid)
    if n is None:
        raise HTTPException(404, "Notificación no encontrada.")
    return serial.notificacion(n, detalle=True)


class ReintentoIn(BaseModel):
    canal: str | None = None


@router.post("/notificaciones/{nid}/reintentar")
def reintentar(nid: int, datos: ReintentoIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    n = db.get(Notificacion, nid)
    if n is None:
        raise HTTPException(404, "Notificación no encontrada.")
    ok, motivo = (True, None)
    from ..services.integracion import validar
    ok, motivo = validar(db, n)
    if not ok:
        raise HTTPException(400, f"No corresponde reintentar: {motivo}.")
    try:
        motor.reintentar_manual(db, n, datos.canal)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    registrar(db, "notificacion.reintento_manual", usuario=u, entidad="notificacion", entidad_id=nid, detalle={"canal": datos.canal})
    db.commit()
    return serial.notificacion(n)


@router.get("/errores-proveedor")
def errores_proveedor(_: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    filas = db.scalars(select(NotificacionIntento).where(
        NotificacionIntento.resultado.in_(("error_transitorio", "error_definitivo", "incierto")))
        .order_by(NotificacionIntento.id.desc()).limit(300))
    return [{**serial.intento(i), "notificacion_id": i.notificacion_id} for i in filas]


# ---- Seguimiento y alertas --------------------------------------------------------------------

@router.get("/confirmaciones")
def listar_confirmaciones(asignacion_id: int | None = None, resultado: str | None = None,
                          _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    q = select(Confirmacion, Trabajador.nombre).join(Trabajador, Trabajador.id == Confirmacion.trabajador_id)
    if asignacion_id:
        q = q.where(Confirmacion.asignacion_id == asignacion_id)
    if resultado:
        q = q.where(Confirmacion.resultado == resultado)
    return [{**serial.confirmacion(c), "trabajador": nombre} for c, nombre in db.execute(q.order_by(Confirmacion.id.desc()).limit(500))]


@router.get("/alertas")
def listar_alertas(abiertas: bool = True, tipo: str | None = None,
                   _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    q = select(Alerta)
    if abiertas:
        q = q.where(Alerta.resuelta_en.is_(None))
    if tipo:
        q = q.where(Alerta.tipo == tipo)
    return [serial.alerta(a) for a in db.scalars(q.order_by(Alerta.id.desc()).limit(500))]


class ResolucionIn(BaseModel):
    nota: str = Field(min_length=3, description="Qué se hizo (ej. 'se llamó por teléfono, confirma asistencia')")


@router.post("/alertas/{aid}/resolver")
def resolver_alerta(aid: int, datos: ResolucionIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    a = db.get(Alerta, aid)
    if a is None:
        raise HTTPException(404, "Alerta no encontrada.")
    if a.resuelta_en:
        raise HTTPException(400, "La alerta ya estaba resuelta.")
    a.resuelta_en, a.resuelta_por_id, a.nota_resolucion = ahora_utc(), u.id, datos.nota.strip()
    registrar(db, "alerta.resuelta", usuario=u, entidad="alerta", entidad_id=aid, detalle={"nota": a.nota_resolucion})
    db.commit()
    return serial.alerta(a)


# ---- Dashboard -----------------------------------------------------------------------------------

@router.get("/dashboard")
def dashboard(
    trabajador_id: int | None = None, departamento_id: int | None = None, ubicacion_id: int | None = None,
    tipo_turno_id: int | None = None, desde: date | None = None, hasta: date | None = None, estado: str | None = None,
    _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db),
):
    filtros = dict(trabajador_id=trabajador_id, departamento_id=departamento_id, ubicacion_id=ubicacion_id,
                   tipo_turno_id=tipo_turno_id, desde=desde, hasta=hasta, estado=estado)
    base = _filtrar_asignaciones(select(Asignacion.id, Asignacion.estado, Asignacion.trabajador_id), **filtros).subquery()
    por_estado = dict(db.execute(select(base.c.estado, func.count()).group_by(base.c.estado)).all())
    ids = select(base.c.id)
    notificados = db.scalar(select(func.count(func.distinct(Notificacion.trabajador_id))).where(
        Notificacion.asignacion_id.in_(ids), Notificacion.estado == "enviada")) or 0
    fallidas = db.scalar(select(func.count()).where(Notificacion.asignacion_id.in_(ids),
                                                     Notificacion.estado.in_(("fallida", "revision")))) or 0
    ahora = ahora_utc()
    proximos = db.scalars(select(Envio).where(Envio.estado == "autorizado", Envio.programado_para > ahora)
                          .order_by(Envio.programado_para).limit(10)).all()
    pendientes_aut = db.scalars(select(Envio).where(Envio.estado == "pendiente_autorizacion").order_by(Envio.id.desc()).limit(20)).all()
    alertas = db.scalars(select(Alerta).where(Alerta.resuelta_en.is_(None)).order_by(Alerta.id.desc()).limit(20)).all()
    total = sum(por_estado.values())
    return {
        "total_asignaciones": total,
        "por_estado": por_estado,
        "trabajadores_notificados": notificados,
        "confirmaciones_recibidas": por_estado.get("confirmada", 0),
        "pendientes_confirmacion": por_estado.get("notificada", 0),
        "sin_notificar": por_estado.get("sin_notificar", 0) + por_estado.get("modificada_sin_notificar", 0),
        "problemas_reportados": por_estado.get("problema_reportado", 0),
        "vencidas_sin_confirmar": por_estado.get("vencida_sin_confirmar", 0),
        "notificaciones_fallidas": fallidas,
        "proximos_envios": [serial.envio(e) for e in proximos],
        "pendientes_autorizacion": [serial.envio(e) for e in pendientes_aut],
        "alertas": [serial.alerta(a) for a in alertas],
        "alertas_abiertas": db.scalar(select(func.count()).where(Alerta.resuelta_en.is_(None))) or 0,
    }


@router.get("/importaciones/{iid}/filas/{fid}")
def ver_fila(iid: int, fid: int, _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    f = db.get(FilaImportacion, fid)
    if f is None or f.importacion_id != iid:
        raise HTTPException(404, "Fila no encontrada.")
    return {"id": f.id, "estado": f.estado, "mensajes": f.mensajes, "datos_originales": f.datos_originales,
            "datos_interpretados": f.datos_interpretados}
