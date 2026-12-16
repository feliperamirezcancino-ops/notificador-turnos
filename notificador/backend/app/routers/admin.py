"""Autenticación, usuarios, catálogos, configuración, auditoría y respaldos."""
from __future__ import annotations

from datetime import datetime, time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import serial
from ..auditoria import registrar
from ..config import settings
from ..db import get_db
from ..deps import ip_cliente, solo_admin, usuario_actual
from ..models import ROLES, Auditoria, Departamento, TipoTurno, Ubicacion, Usuario
from ..notificaciones import motor
from ..notificaciones.canales.simulado import leer_bandeja
from ..seguridad import crear_jwt, hashear_password, verificar_password
from ..services import configuracion, respaldos

router = APIRouter(prefix="/api")


# ---- Autenticación ----------------------------------------------------------------------

class LoginIn(BaseModel):
    username: str
    password: str


@router.post("/auth/login")
def login(datos: LoginIn, request: Request, db: Session = Depends(get_db)):
    u = db.scalar(select(Usuario).where(Usuario.username == datos.username.strip().lower()))
    if u is None or not u.activo or not verificar_password(datos.password, u.password_hash):
        registrar(db, "auth.login_fallido", actor=datos.username[:80], ip=ip_cliente(request))
        db.commit()
        raise HTTPException(401, "Usuario o contraseña incorrectos.")
    registrar(db, "auth.login", usuario=u, ip=ip_cliente(request))
    db.commit()
    return {"token": crear_jwt(u.id, u.rol), "usuario": {"id": u.id, "username": u.username, "nombre": u.nombre, "rol": u.rol}}


@router.get("/auth/yo")
def yo(u: Usuario = Depends(usuario_actual)):
    return {"id": u.id, "username": u.username, "nombre": u.nombre, "rol": u.rol}


class CambioPasswordIn(BaseModel):
    actual: str
    nueva: str = Field(min_length=10)


@router.post("/auth/cambiar-password")
def cambiar_password(datos: CambioPasswordIn, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    if not verificar_password(datos.actual, u.password_hash):
        raise HTTPException(400, "La contraseña actual no es correcta.")
    u.password_hash = hashear_password(datos.nueva)
    registrar(db, "usuario.cambio_password", usuario=u, entidad="usuario", entidad_id=u.id)
    db.commit()
    return {"ok": True}


# ---- Usuarios (solo admin) ------------------------------------------------------------

class UsuarioIn(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    nombre: str = Field(min_length=2)
    rol: str = "encargado"
    password: str = Field(min_length=10)


class UsuarioUpd(BaseModel):
    nombre: str | None = None
    rol: str | None = None
    activo: bool | None = None
    password: str | None = Field(default=None, min_length=10)


def _usuario_json(u: Usuario) -> dict:
    return {"id": u.id, "username": u.username, "nombre": u.nombre, "rol": u.rol, "activo": u.activo}


@router.get("/usuarios")
def listar_usuarios(_: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    return [_usuario_json(u) for u in db.scalars(select(Usuario).order_by(Usuario.username))]


@router.post("/usuarios")
def crear_usuario(datos: UsuarioIn, admin: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    if datos.rol not in ROLES:
        raise HTTPException(400, "Rol no válido.")
    username = datos.username.strip().lower()
    if db.scalar(select(Usuario.id).where(Usuario.username == username)):
        raise HTTPException(400, "Ya existe un usuario con ese nombre.")
    u = Usuario(username=username, nombre=datos.nombre.strip(), rol=datos.rol, password_hash=hashear_password(datos.password))
    db.add(u)
    db.flush()
    registrar(db, "usuario.creado", usuario=admin, entidad="usuario", entidad_id=u.id, detalle={"username": username, "rol": u.rol})
    db.commit()
    return _usuario_json(u)


@router.put("/usuarios/{uid}")
def actualizar_usuario(uid: int, datos: UsuarioUpd, admin: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    u = db.get(Usuario, uid)
    if u is None:
        raise HTTPException(404, "Usuario no encontrado.")
    cambios = {}
    if datos.rol is not None:
        if datos.rol not in ROLES:
            raise HTTPException(400, "Rol no válido.")
        cambios["rol"] = [u.rol, datos.rol]
        u.rol = datos.rol
    if datos.nombre is not None:
        u.nombre = datos.nombre.strip()
    if datos.activo is not None:
        if u.id == admin.id and not datos.activo:
            raise HTTPException(400, "No puede desactivar su propio usuario.")
        cambios["activo"] = [u.activo, datos.activo]
        u.activo = datos.activo
    if datos.password:
        u.password_hash = hashear_password(datos.password)
        cambios["password"] = "restablecida"
    registrar(db, "usuario.actualizado", usuario=admin, entidad="usuario", entidad_id=u.id, detalle=cambios)
    db.commit()
    return _usuario_json(u)


# ---- Catálogos ------------------------------------------------------------------------

class DepartamentoIn(BaseModel):
    nombre: str = Field(min_length=1)
    activo: bool = True


class UbicacionIn(BaseModel):
    nombre: str = Field(min_length=1)
    direccion: str | None = None
    departamento_id: int | None = None
    activo: bool = True


class TurnoIn(BaseModel):
    codigo: str = Field(min_length=1, max_length=40)
    nombre: str = Field(min_length=1)
    hora_inicio: time | None = None
    hora_termino: time | None = None
    activo: bool = True


CATALOGOS = {
    "departamentos": (Departamento, DepartamentoIn),
    "ubicaciones": (Ubicacion, UbicacionIn),
    "tipos-turno": (TipoTurno, TurnoIn),
}


def _catalogo_json(obj) -> dict:
    d = {c.name: getattr(obj, c.name) for c in obj.__table__.columns}
    return {k: (v.strftime("%H:%M") if isinstance(v, time) else v) for k, v in d.items()}


def _modelo_catalogo(nombre: str):
    if nombre not in CATALOGOS:
        raise HTTPException(404, "Catálogo no encontrado.")
    return CATALOGOS[nombre]


@router.get("/catalogos/{nombre}")
def listar_catalogo(nombre: str, _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    modelo, _esq = _modelo_catalogo(nombre)
    return [_catalogo_json(x) for x in db.scalars(select(modelo).order_by(modelo.id))]


@router.post("/catalogos/{nombre}")
async def crear_catalogo(nombre: str, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    modelo, esquema = _modelo_catalogo(nombre)
    datos = esquema(**(await request.json()))
    obj = modelo(**datos.model_dump())
    db.add(obj)
    try:
        db.flush()
    except IntegrityError:  # nombre/código duplicado
        db.rollback()
        raise HTTPException(400, "Ya existe un registro con ese nombre o código.") from None
    registrar(db, f"catalogo.{nombre}.creado", usuario=u, entidad=nombre, entidad_id=obj.id, detalle=_catalogo_json(obj))
    db.commit()
    return _catalogo_json(obj)


@router.put("/catalogos/{nombre}/{oid}")
async def actualizar_catalogo(nombre: str, oid: int, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    modelo, esquema = _modelo_catalogo(nombre)
    obj = db.get(modelo, oid)
    if obj is None:
        raise HTTPException(404, "Registro no encontrado.")
    antes = _catalogo_json(obj)
    for k, v in esquema(**(await request.json())).model_dump().items():
        setattr(obj, k, v)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "Ya existe un registro con ese nombre o código.") from None
    registrar(db, f"catalogo.{nombre}.actualizado", usuario=u, entidad=nombre, entidad_id=oid,
              detalle={"antes": antes, "despues": _catalogo_json(obj)})
    db.commit()
    return _catalogo_json(obj)


# ---- Configuración ----------------------------------------------------------------------

@router.get("/configuracion")
def ver_configuracion(_: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    return {
        "parametros": configuracion.todas(db),
        "sistema": {"url_publica": settings.public_base_url, "zona_horaria": settings.zona_horaria,
                    "email_modo": settings.email_modo, "canales": motor.canales_activos(),
                    "smtp_configurado": bool(settings.smtp_host and settings.smtp_remitente)},
    }


class ParametroIn(BaseModel):
    valor: object


@router.put("/configuracion/{clave}")
def cambiar_parametro(clave: str, datos: ParametroIn, admin: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    try:
        configuracion.actualizar(db, clave, datos.valor, admin)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    return {"clave": clave, "valor": configuracion.obtener(db, clave)}


@router.get("/respaldos")
def listar_respaldos(_: Usuario = Depends(solo_admin)):
    return respaldos.listar()


@router.post("/respaldos")
def crear_respaldo(admin: Usuario = Depends(solo_admin), db: Session = Depends(get_db)):
    try:
        ruta = respaldos.crear_respaldo("manual")
    except RuntimeError as e:
        raise HTTPException(400, str(e)) from None
    registrar(db, "respaldo.creado", usuario=admin, detalle={"archivo": ruta.name})
    db.commit()
    return {"archivo": ruta.name}


@router.get("/bandeja-simulada")
def bandeja_simulada(_: Usuario = Depends(usuario_actual)):
    """Mensajes 'enviados' por los canales simulados (solo para pruebas)."""
    return leer_bandeja()


# ---- Auditoría ----------------------------------------------------------------------------

@router.get("/auditoria")
def ver_auditoria(
    entidad: str | None = None, entidad_id: int | None = None, accion: str | None = None,
    actor: str | None = None, desde: datetime | None = None, hasta: datetime | None = None,
    pagina: int = 1, por_pagina: int = 50,
    _: Usuario = Depends(usuario_actual), db: Session = Depends(get_db),
):
    q = select(Auditoria)
    if entidad:
        q = q.where(Auditoria.entidad == entidad)
    if entidad_id:
        q = q.where(Auditoria.entidad_id == entidad_id)
    if accion:
        q = q.where(Auditoria.accion.like(f"{accion}%"))
    if actor:
        q = q.where(Auditoria.actor.like(f"%{actor}%"))
    if desde:
        q = q.where(Auditoria.creado_en >= desde)
    if hasta:
        q = q.where(Auditoria.creado_en <= hasta)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    por_pagina = min(max(por_pagina, 1), 200)
    filas = db.scalars(q.order_by(Auditoria.id.desc()).offset((max(pagina, 1) - 1) * por_pagina).limit(por_pagina))
    return {"total": total, "items": [serial.auditoria(r) for r in filas]}
