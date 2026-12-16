"""Manejo de fechas: en la base todo se guarda en UTC sin zona (naive);
las fechas y horas de los turnos se interpretan en la zona horaria de la organización."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .config import settings

ZONA = ZoneInfo(settings.zona_horaria)


def ahora_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def local_a_utc(fecha: date, hora: time) -> datetime:
    """Convierte fecha+hora local (America/Santiago por defecto) a UTC naive.
    zoneinfo resuelve el cambio de horario de verano/invierno."""
    return datetime.combine(fecha, hora, tzinfo=ZONA).astimezone(timezone.utc).replace(tzinfo=None)


def utc_a_local(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).astimezone(ZONA)


def rango_turno_utc(fecha: date, inicio: time, termino: time) -> tuple[datetime, datetime]:
    """Un turno nocturno (término <= inicio, ej. 22:00-06:00) termina al día siguiente."""
    inicio_utc = local_a_utc(fecha, inicio)
    fecha_fin = fecha + timedelta(days=1) if termino <= inicio else fecha
    return inicio_utc, local_a_utc(fecha_fin, termino)


def iso_utc(dt: datetime | None) -> str | None:
    """Serializa un datetime UTC naive como ISO con zona, para que el navegador lo muestre bien."""
    return dt.replace(tzinfo=timezone.utc).isoformat() if dt else None
