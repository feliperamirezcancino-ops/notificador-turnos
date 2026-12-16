"""Respaldos de la base SQLite con la API de backup (copia consistente aunque haya escrituras)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from ..config import settings
from ..tiempo import ahora_utc

CARPETA = settings.data_dir / "respaldos"


def ruta_db() -> Path | None:
    url = settings.database_url
    return Path(url.replace("sqlite:///", "", 1)) if url.startswith("sqlite:///") else None


def crear_respaldo(prefijo: str = "manual") -> Path:
    origen = ruta_db()
    if origen is None or not origen.exists():
        raise RuntimeError("Los respaldos automáticos solo están disponibles con SQLite.")
    destino = CARPETA / f"{prefijo}_{ahora_utc().strftime('%Y%m%d_%H%M%S')}.db"
    with sqlite3.connect(origen) as src, sqlite3.connect(destino) as dst:
        src.backup(dst)
    destino.chmod(0o600)
    return destino


def rotar(prefijo: str, conservar: int) -> None:
    archivos = sorted(CARPETA.glob(f"{prefijo}_*.db"))
    for viejo in archivos[:-conservar] if conservar > 0 else []:
        viejo.unlink(missing_ok=True)


def listar() -> list[dict]:
    return [{"archivo": p.name, "bytes": p.stat().st_size} for p in sorted(CARPETA.glob("*.db"), reverse=True)]
