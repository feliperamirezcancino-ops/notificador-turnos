"""Configuración de arranque leída desde variables de entorno (archivo .env opcional).

Los parámetros operativos (intervalos de recordatorio, modo de notificación de cambios,
canales con consentimiento obligatorio, etc.) NO viven aquí: se guardan en la tabla
`configuracion` para que el administrador los cambie desde la interfaz y quede auditado.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent  # carpeta backend/


def _cargar_env(ruta: Path) -> None:
    """Carga un .env sencillo (CLAVE=valor) sin pisar variables ya definidas."""
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))


_cargar_env(BASE_DIR / ".env")


def _secreto_persistente(ruta: Path) -> str:
    """Si no se define SECRET_KEY, genera una y la guarda para que sobreviva reinicios."""
    if ruta.exists():
        return ruta.read_text().strip()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    valor = secrets.token_urlsafe(48)
    ruta.write_text(valor)
    os.chmod(ruta, 0o600)
    return valor


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR", BASE_DIR / "data")))
    database_url: str = ""
    secret_key: str = ""
    # URL con la que los trabajadores abren el portal (ej. https://turnos.miempresa.cl)
    public_base_url: str = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000")
    zona_horaria: str = os.getenv("ZONA_HORARIA", "America/Santiago")
    duracion_sesion_horas: int = int(os.getenv("DURACION_SESION_HORAS", "8"))
    iniciar_scheduler: bool = os.getenv("INICIAR_SCHEDULER", "1") == "1"

    # Correo: "smtp" envía de verdad, "simulado" solo registra el envío
    email_modo: str = os.getenv("EMAIL_MODO", "simulado")
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_usuario: str = os.getenv("SMTP_USUARIO", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_remitente: str = os.getenv("SMTP_REMITENTE", "")
    smtp_starttls: bool = os.getenv("SMTP_STARTTLS", "1") == "1"
    smtp_ssl: bool = os.getenv("SMTP_SSL", "0") == "1"
    smtp_timeout: int = int(os.getenv("SMTP_TIMEOUT", "20"))

    def __post_init__(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "uploads").mkdir(exist_ok=True)
        (self.data_dir / "respaldos").mkdir(exist_ok=True)
        self.database_url = os.getenv("DATABASE_URL", f"sqlite:///{self.data_dir / 'notificador.db'}")
        self.secret_key = os.getenv("SECRET_KEY") or _secreto_persistente(self.data_dir / ".secret_key")


settings = Settings()
