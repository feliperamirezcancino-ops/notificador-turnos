"""Registro de auditoría (regla 10: trazabilidad de todas las operaciones)."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .models import Auditoria, Usuario


def registrar(
    db: Session,
    accion: str,
    *,
    usuario: Usuario | None = None,
    actor: str | None = None,
    entidad: str | None = None,
    entidad_id: int | None = None,
    detalle: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    """Agrega una entrada a la auditoría dentro de la transacción en curso
    (se confirma junto con la operación auditada, nunca por separado)."""
    db.add(Auditoria(
        usuario_id=usuario.id if usuario else None,
        actor=actor or (usuario.username if usuario else "sistema"),
        accion=accion, entidad=entidad, entidad_id=entidad_id,
        detalle=detalle or {}, ip=ip,
    ))
