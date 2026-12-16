"""API pública del portal del trabajador (sin sesión; acceso solo con el token del enlace)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import ip_cliente
from ..services import portal as svc

router = APIRouter(prefix="/api/portal")


@router.get("/{token}")
def ver(token: str, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    tok = svc.resolver_token(db, token)
    datos = svc.vista(db, tok)
    db.commit()
    return datos


class AccionIn(BaseModel):
    accion: str
    version: int
    mensaje: str | None = Field(default=None, max_length=2000)


@router.post("/{token}/accion")
def accion(token: str, datos: AccionIn, request: Request, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    tok = svc.resolver_token(db, token)
    res = svc.registrar_accion(db, tok, datos.accion, datos.version, datos.mensaje,
                               ip_cliente(request), request.headers.get("user-agent"))
    db.commit()
    return {**res, "asignacion": svc.vista(db, tok)}
