"""Alertas para el encargado. La clave única impide duplicar la misma alerta."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Alerta


def crear_alerta(
    db: Session, *, tipo: str, clave: str, mensaje: str, severidad: str = "media",
    asignacion_id: int | None = None, trabajador_id: int | None = None, notificacion_id: int | None = None,
) -> Alerta | None:
    if db.scalar(select(Alerta.id).where(Alerta.clave == clave)) is not None:
        return None
    a = Alerta(tipo=tipo, clave=clave, mensaje=mensaje, severidad=severidad, asignacion_id=asignacion_id,
               trabajador_id=trabajador_id, notificacion_id=notificacion_id)
    db.add(a)
    db.flush()
    return a
