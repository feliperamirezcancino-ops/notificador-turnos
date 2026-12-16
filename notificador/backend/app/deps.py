"""Dependencias de FastAPI: sesión de BD, usuario autenticado y permisos."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .db import get_db
from .models import Usuario
from .seguridad import leer_jwt

_bearer = HTTPBearer(auto_error=False)


def usuario_actual(
    cred: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db),
) -> Usuario:
    if cred is None:
        raise HTTPException(401, "Debe iniciar sesión.")
    datos = leer_jwt(cred.credentials)
    if not datos:
        raise HTTPException(401, "La sesión expiró. Vuelva a iniciar sesión.")
    u = db.get(Usuario, int(datos["sub"]))
    if u is None or not u.activo:
        raise HTTPException(401, "Usuario inexistente o desactivado.")
    return u


def solo_admin(u: Usuario = Depends(usuario_actual)) -> Usuario:
    if u.rol != "admin":
        raise HTTPException(403, "Esta acción requiere perfil de administrador.")
    return u


def ip_cliente(request: Request) -> str | None:
    return request.client.host if request.client else None
