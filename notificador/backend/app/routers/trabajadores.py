"""Gestión de trabajadores, consentimientos y carga masiva de la nómina."""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import serial
from ..auditoria import registrar
from ..db import get_db
from ..deps import usuario_actual
from ..models import CANALES, AliasTrabajador, Asignacion, Consentimiento, Departamento, Trabajador, Usuario
from ..rut import es_rut_valido, normalizar_rut
from ..services.importacion import leer_tabla, normalizar_texto, vacio
from ..tiempo import iso_utc

router = APIRouter(prefix="/api/trabajadores")

RE_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalizar_telefono(v: str | None) -> str | None:
    """Formato E.164 chileno: +569XXXXXXXX. Acepta 9XXXXXXXX, 569XXXXXXXX, +56 9 ..."""
    if not v or not str(v).strip():
        return None
    d = re.sub(r"\D", "", str(v))
    if len(d) == 9:
        d = "56" + d
    if not (8 <= len(d) <= 15):
        raise ValueError(f"Teléfono no válido: {v}")
    return "+" + d


class TrabajadorIn(BaseModel):
    rut: str | None = None
    id_interno: str | None = None
    nombre: str = Field(min_length=2)
    email: str | None = None
    telefono: str | None = None
    whatsapp: str | None = None
    departamento_id: int | None = None
    canal_preferido: str = "email"
    canales_alternativos: list[str] = []
    activo: bool = True

    @field_validator("rut")
    @classmethod
    def _rut(cls, v):
        if v in (None, ""):
            return None
        if not es_rut_valido(v):
            raise ValueError("RUT inválido (revise el dígito verificador).")
        return normalizar_rut(v)

    @field_validator("email")
    @classmethod
    def _email(cls, v):
        if not v:
            return None
        v = v.strip().lower()
        if not RE_EMAIL.match(v):
            raise ValueError("Correo no válido.")
        return v

    @field_validator("telefono", "whatsapp")
    @classmethod
    def _tel(cls, v):
        return normalizar_telefono(v)

    @field_validator("canal_preferido")
    @classmethod
    def _canal(cls, v):
        if v not in CANALES:
            raise ValueError("Canal no válido.")
        return v

    @field_validator("canales_alternativos")
    @classmethod
    def _alts(cls, v):
        if any(c not in CANALES for c in v):
            raise ValueError("Canal alternativo no válido.")
        return list(dict.fromkeys(v))

    @field_validator("id_interno")
    @classmethod
    def _id(cls, v):
        return v.strip() if v and v.strip() else None


def _verificar_unicos(db: Session, datos: TrabajadorIn, excluir_id: int | None = None) -> None:
    if not (datos.rut or datos.id_interno):
        raise HTTPException(400, "Debe indicar RUT o identificador interno (se usan para identificar al trabajador).")
    for campo, valor in (("rut", datos.rut), ("id_interno", datos.id_interno)):
        if valor:
            otro = db.scalar(select(Trabajador).where(getattr(Trabajador, campo) == valor))
            if otro and otro.id != excluir_id:
                raise HTTPException(400, f"Ya existe un trabajador con ese {'RUT' if campo == 'rut' else 'identificador'}: {otro.nombre}.")


def _consentimientos(db: Session, tid: int) -> dict[str, dict | None]:
    res: dict[str, dict | None] = {}
    for canal in CANALES:
        c = db.scalar(select(Consentimiento).where(Consentimiento.trabajador_id == tid, Consentimiento.canal == canal)
                      .order_by(Consentimiento.id.desc()).limit(1))
        res[canal] = {"otorgado": c.otorgado, "fuente": c.fuente, "registrado_en": iso_utc(c.registrado_en)} if c else None
    return res


@router.get("")
def listar(q: str | None = None, departamento_id: int | None = None, activo: bool | None = None,
           _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    consulta = select(Trabajador)
    if q:
        patron = f"%{q.strip()}%"
        rut = normalizar_rut(q)
        consulta = consulta.where(or_(Trabajador.nombre.ilike(patron), Trabajador.id_interno.ilike(patron),
                                      Trabajador.rut.ilike(f"%{rut or q.strip()}%")))
    if departamento_id:
        consulta = consulta.where(Trabajador.departamento_id == departamento_id)
    if activo is not None:
        consulta = consulta.where(Trabajador.activo == activo)
    return [serial.trabajador(t) for t in db.scalars(consulta.order_by(Trabajador.nombre).limit(1000))]


@router.get("/{tid}")
def detalle(tid: int, _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    t = db.get(Trabajador, tid)
    if t is None:
        raise HTTPException(404, "Trabajador no encontrado.")
    historial = db.scalars(select(Consentimiento).where(Consentimiento.trabajador_id == tid).order_by(Consentimiento.id.desc()))
    asigs = db.scalars(select(Asignacion).where(Asignacion.trabajador_id == tid).order_by(Asignacion.id.desc()).limit(100))
    return {**serial.trabajador(t), "consentimientos": _consentimientos(db, tid),
            "historial_consentimientos": [{"canal": c.canal, "otorgado": c.otorgado, "fuente": c.fuente,
                                           "registrado_en": iso_utc(c.registrado_en)} for c in historial],
            "asignaciones": [serial.asignacion(a) for a in asigs],
            "alias": [{"id": a.id, "texto": a.texto_original} for a in
                      db.scalars(select(AliasTrabajador).where(AliasTrabajador.trabajador_id == tid).order_by(AliasTrabajador.texto_original))]}


@router.delete("/{tid}/alias/{aid}")
def quitar_alias(tid: int, aid: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """Olvida un nombre de la tabla quirúrgica asociado por error (la próxima tabla lo preguntará de nuevo)."""
    a = db.get(AliasTrabajador, aid)
    if a is None or a.trabajador_id != tid:
        raise HTTPException(404, "Ese nombre no está asociado a este trabajador.")
    registrar(db, "alias.eliminado", usuario=u, entidad="trabajador", entidad_id=tid, detalle={"alias": a.texto_original})
    db.delete(a)
    db.commit()
    return {"ok": True}


@router.post("")
def crear(datos: TrabajadorIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    _verificar_unicos(db, datos)
    t = Trabajador(**datos.model_dump())
    db.add(t)
    db.flush()
    registrar(db, "trabajador.creado", usuario=u, entidad="trabajador", entidad_id=t.id, detalle={"nombre": t.nombre})
    db.commit()
    return serial.trabajador(t)


@router.put("/{tid}")
def actualizar(tid: int, datos: TrabajadorIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    t = db.get(Trabajador, tid)
    if t is None:
        raise HTTPException(404, "Trabajador no encontrado.")
    _verificar_unicos(db, datos, excluir_id=tid)
    nuevos = datos.model_dump()
    # Se auditan los nombres de los campos cambiados, no los valores (datos personales).
    cambiados = [k for k, v in nuevos.items() if getattr(t, k) != v]
    for k, v in nuevos.items():
        setattr(t, k, v)
    registrar(db, "trabajador.actualizado", usuario=u, entidad="trabajador", entidad_id=t.id, detalle={"campos": cambiados})
    db.commit()
    return serial.trabajador(t)


class ConsentimientoIn(BaseModel):
    canal: str
    otorgado: bool
    fuente: str = Field(min_length=3, description="Cómo se obtuvo: formulario, correo, contrato, etc.")


@router.post("/{tid}/consentimientos")
def registrar_consentimiento(tid: int, datos: ConsentimientoIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    if db.get(Trabajador, tid) is None:
        raise HTTPException(404, "Trabajador no encontrado.")
    if datos.canal not in CANALES:
        raise HTTPException(400, "Canal no válido.")
    db.add(Consentimiento(trabajador_id=tid, canal=datos.canal, otorgado=datos.otorgado, fuente=datos.fuente.strip(),
                          registrado_por_id=u.id))
    registrar(db, "trabajador.consentimiento", usuario=u, entidad="trabajador", entidad_id=tid,
              detalle={"canal": datos.canal, "otorgado": datos.otorgado, "fuente": datos.fuente})
    db.commit()
    return _consentimientos(db, tid)


# ---- Carga masiva de la nómina -------------------------------------------------------------

COLUMNAS_NOMINA = {
    "rut": ["rut", "run"], "id_interno": ["id", "id interno", "codigo", "ficha", "legajo"],
    "nombre": ["nombre", "nombre completo", "trabajador"], "email": ["email", "correo", "e mail", "mail"],
    "telefono": ["telefono", "celular", "movil", "fono"], "whatsapp": ["whatsapp", "wsp"],
    "departamento": ["departamento", "depto", "area"], "canal_preferido": ["canal", "canal preferido"],
    "consentimiento": ["consentimiento", "acepta mensajes"],
}


@router.post("/carga-masiva")
async def carga_masiva(archivo: UploadFile = File(...), confirmar: bool = False,
                       u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """Sin confirmar: devuelve la vista previa. Con confirmar=true: crea o actualiza (por RUT o ID).
    La columna 'consentimiento' (si/no) registra consentimiento para los canales con dato de contacto."""
    sufijo = Path(archivo.filename or "nomina.csv").suffix.lower()
    with tempfile.NamedTemporaryFile(suffix=sufijo, delete=True) as tmp:
        tmp.write(await archivo.read())
        tmp.flush()
        datos, columnas, _ = leer_tabla(Path(tmp.name))
    mapeo = {}
    for campo, sinonimos in COLUMNAS_NOMINA.items():
        for col in columnas:
            if normalizar_texto(col) in sinonimos:
                mapeo[campo] = col
                break
    if "nombre" not in mapeo or not ({"rut", "id_interno"} & set(mapeo)):
        raise HTTPException(400, "La planilla debe tener columna 'nombre' y 'rut' o 'id'.")
    deptos = {normalizar_texto(d.nombre): d for d in db.scalars(select(Departamento))}
    resultado = []
    vistos: dict[str, int] = {}  # RUT/ID ya presentes en la misma planilla
    for reg in datos.to_dict("records"):
        fila = reg.pop("__fila__")
        bruto = {k: (None if vacio(reg.get(c)) else str(reg.get(c)).strip()) for k, c in mapeo.items()}
        if not any(bruto.values()):
            continue
        errores = []
        depto_id = None
        if bruto.get("departamento"):
            d = deptos.get(normalizar_texto(bruto["departamento"]))
            if d is None:
                errores.append(f"Departamento '{bruto['departamento']}' no existe.")
            else:
                depto_id = d.id
        datos_t = None
        try:
            datos_t = TrabajadorIn(rut=bruto.get("rut"), id_interno=bruto.get("id_interno"), nombre=bruto.get("nombre") or "",
                                   email=bruto.get("email"), telefono=bruto.get("telefono"), whatsapp=bruto.get("whatsapp"),
                                   departamento_id=depto_id, canal_preferido=(bruto.get("canal_preferido") or "email").lower())
        except Exception as e:  # noqa: BLE001 - errores de validación de pydantic
            errores += [err["msg"].replace("Value error, ", "") for err in getattr(e, "errors", lambda: [{"msg": str(e)}])()]
        existente = None
        if datos_t and not errores:
            for clave in filter(None, (datos_t.rut, datos_t.id_interno)):
                if clave in vistos:
                    errores.append(f"Repetido en la planilla (fila {vistos[clave]}).")
                vistos.setdefault(clave, fila)
        if datos_t and not errores:
            por_rut = db.scalar(select(Trabajador).where(Trabajador.rut == datos_t.rut)) if datos_t.rut else None
            por_id = db.scalar(select(Trabajador).where(Trabajador.id_interno == datos_t.id_interno)) if datos_t.id_interno else None
            if por_rut and por_id and por_rut.id != por_id.id:
                errores.append("El RUT y el ID corresponden a trabajadores distintos.")
            existente = por_rut or por_id
        accion = "error" if errores else ("actualizar" if existente else "crear")
        resultado.append({"fila": fila, "nombre": bruto.get("nombre"), "accion": accion, "errores": errores})
        if confirmar and accion != "error":
            if existente:
                for k, v in datos_t.model_dump(exclude={"canales_alternativos", "activo"}).items():
                    if v is not None:
                        setattr(existente, k, v)
                t = existente
            else:
                t = Trabajador(**datos_t.model_dump())
                db.add(t)
            db.flush()
            if (bruto.get("consentimiento") or "").lower() in ("si", "sí", "s", "1", "true", "x"):
                for canal, dato in (("email", t.email), ("whatsapp", t.whatsapp or t.telefono), ("sms", t.telefono)):
                    if dato:
                        db.add(Consentimiento(trabajador_id=t.id, canal=canal, otorgado=True,
                                              fuente=f"carga masiva '{archivo.filename}'", registrado_por_id=u.id))
    if confirmar:
        registrar(db, "trabajador.carga_masiva", usuario=u, detalle={
            "archivo": archivo.filename, "creados": sum(r["accion"] == "crear" for r in resultado),
            "actualizados": sum(r["accion"] == "actualizar" for r in resultado),
            "con_error": sum(r["accion"] == "error" for r in resultado)})
        db.commit()
    return {"confirmado": confirmar, "mapeo": mapeo, "filas": resultado}
