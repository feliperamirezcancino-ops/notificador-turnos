"""Envío de correos. En modo prueba no sale nada: los correos se guardan en datos/bandeja_prueba.txt."""
from __future__ import annotations

import os
import re
import shutil
import smtplib
import socket
from datetime import datetime
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path

BASE = Path(__file__).resolve().parent


def leer_config() -> dict[str, str]:
    """Lee el archivo .env (CLAVE=valor). Sin archivo: modo prueba."""
    config = {"MODO": "prueba", "SMTP_PUERTO": "587", "SMTP_SSL": "no"}
    ruta = BASE / ".env"
    if ruta.exists():
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                config[k.strip()] = v.strip().strip('"').strip("'")
    if "gmail" in config.get("SMTP_SERVIDOR", "").lower():
        # Google muestra la contraseña de aplicación en grupos ("abcd efgh ..."); se usa sin espacios.
        config["SMTP_CLAVE"] = "".join(config.get("SMTP_CLAVE", "").split())
    config["MODO"] = "real" if config.get("MODO", "").lower() == "real" else "prueba"
    if config["MODO"] == "real":
        faltan = [k for k in ("SMTP_SERVIDOR", "SMTP_USUARIO", "SMTP_CLAVE", "SMTP_REMITENTE") if not config.get(k)]
        if faltan:
            config["MODO"] = "prueba"
            config["ADVERTENCIA"] = f"El archivo .env indica MODO=real, pero faltan: {', '.join(faltan)}. Se usa modo prueba."
    return config


# Datos de conexión de los proveedores habituales (STARTTLS por el puerto 587).
PROVEEDORES = {
    "Gmail": {"SMTP_SERVIDOR": "smtp.gmail.com", "SMTP_PUERTO": "587", "SMTP_SSL": "no"},
    "Outlook / Microsoft 365": {"SMTP_SERVIDOR": "smtp.office365.com", "SMTP_PUERTO": "587", "SMTP_SSL": "no"},
}


def actualizar_env(valores: dict[str, str], ruta: Path | None = None) -> None:
    """Cambia esas líneas del .env (o las agrega) y deja el resto igual. Respalda antes; solo lo lee este usuario."""
    ruta = ruta or BASE / ".env"
    lineas = ruta.read_text(encoding="utf-8").splitlines() if ruta.exists() else []
    if ruta.exists():
        respaldo = ruta.with_name(".env.respaldo")
        shutil.copy2(ruta, respaldo)
        os.chmod(respaldo, 0o600)
    vistos = set()
    for i, linea in enumerate(lineas):
        clave = linea.split("=", 1)[0].strip()
        if not linea.lstrip().startswith("#") and clave in valores:
            lineas[i] = f"{clave}={valores[clave]}"
            vistos.add(clave)
    lineas += [f"{k}={v}" for k, v in valores.items() if k not in vistos]
    tmp = ruta.with_name(".env.tmp")
    tmp.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(ruta)


def probar_cuenta(config: dict[str, str]) -> None:
    """Se conecta e inicia sesión sin enviar nada. Si falla, RuntimeError con un mensaje entendible."""
    with Enviador(dict(config, MODO="real"), Path(os.devnull)):
        pass


def guardar_cuenta(proveedor: str, cuenta: str, clave: str, nombre_remitente: str = "Aviso de pabellón",
                   ruta: Path | None = None) -> None:
    """Prueba la cuenta y, solo si funciona, la guarda en .env y activa el envío real."""
    cuenta = (cuenta or "").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", cuenta):
        raise ValueError("Escriba la cuenta de correo completa, por ejemplo nombre@gmail.com.")
    clave = "".join((clave or "").split()) if proveedor == "Gmail" else (clave or "").strip()
    if not clave:
        raise ValueError("Falta la contraseña.")
    if proveedor == "Gmail" and not re.fullmatch(r"[A-Za-z]{16}", clave):
        raise ValueError("La contraseña de aplicación de Gmail tiene 16 letras. Revise que la copió completa.")
    nombre = " ".join((nombre_remitente or "").split()) or "Aviso de pabellón"
    valores = {"MODO": "real", **PROVEEDORES[proveedor], "SMTP_USUARIO": cuenta, "SMTP_CLAVE": clave,
               "SMTP_REMITENTE": f"{nombre} <{cuenta}>"}
    probar_cuenta(valores)
    actualizar_env(valores, ruta)


def _respuesta(e: Exception) -> str:
    """Texto breve de la respuesta del servidor (sin datos de la cuenta)."""
    detalle = getattr(e, "smtp_error", None)
    if isinstance(detalle, bytes):
        detalle = detalle.decode(errors="replace")
    return " ".join(str(detalle or e or "sin detalle").split())[:200]


class Enviador:
    """Abre una sola conexión para todo el lote (más rápido y evita bloqueos del proveedor)."""

    def __init__(self, config: dict[str, str], bandeja: Path) -> None:
        self.config, self.bandeja, self.smtp = config, bandeja, None

    def __enter__(self) -> "Enviador":
        if self.config["MODO"] == "real":
            c = self.config
            paso = "conectar"  # se informa en qué paso falló, para poder diagnosticar
            try:
                if c.get("SMTP_SSL", "no").lower() in ("si", "sí", "yes", "true", "1"):
                    self.smtp = smtplib.SMTP_SSL(c["SMTP_SERVIDOR"], int(c["SMTP_PUERTO"]), timeout=30)
                else:
                    self.smtp = smtplib.SMTP(c["SMTP_SERVIDOR"], int(c["SMTP_PUERTO"]), timeout=30)
                    paso = "cifrar la conexión"
                    self.smtp.starttls()
                paso = "iniciar sesión"
                self.smtp.ehlo_or_helo_if_needed()
                if "LOGIN" in self.smtp.esmtp_features.get("auth", "").upper().split():
                    # Con AUTH PLAIN, Gmail a veces corta la conexión en vez de decir "clave incorrecta";
                    # con LOGIN responde el motivo real, y así el mensaje al usuario es el correcto.
                    self.smtp.esmtp_features["auth"] = "LOGIN"
                self.smtp.login(c["SMTP_USUARIO"], c["SMTP_CLAVE"])
            except smtplib.SMTPAuthenticationError as e:
                raise RuntimeError("El servidor de correo rechazó el usuario o la contraseña. Si es Gmail, use una "
                                   f"'contraseña de aplicación'. (Respuesta: {_respuesta(e)})") from e
            except (OSError, smtplib.SMTPException) as e:
                raise RuntimeError(f"Falló la conexión con el servidor de correo al {paso} "
                                   f"({e.__class__.__name__}: {_respuesta(e)}).") from e
        return self

    def __exit__(self, *_) -> None:
        if self.smtp is not None:
            try:
                self.smtp.quit()
            except (OSError, smtplib.SMTPException):
                pass

    def enviar(self, destino: str, asunto: str, cuerpo: str) -> None:
        if self.smtp is None:  # modo prueba
            self.bandeja.parent.mkdir(parents=True, exist_ok=True)
            with self.bandeja.open("a", encoding="utf-8") as f:
                f.write(f"===== {datetime.now():%Y-%m-%d %H:%M:%S} · PARA: {destino}\nASUNTO: {asunto}\n\n{cuerpo}\n\n")
            return
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = self.config["SMTP_REMITENTE"], destino, asunto
        m["Message-ID"] = make_msgid()
        m.set_content(cuerpo)
        try:
            self.smtp.send_message(m)
        except smtplib.SMTPRecipientsRefused as e:
            raise RuntimeError(f"El servidor rechazó la dirección {destino}.") from e
        except (OSError, smtplib.SMTPException, socket.timeout) as e:
            raise RuntimeError(f"No se pudo enviar a {destino} ({e.__class__.__name__}).") from e


def enviar_prueba(config: dict[str, str], bandeja: Path, destino: str) -> None:
    """Un solo correo a quien configura, para comprobar que la cuenta funciona (no avisa a nadie más)."""
    cuerpo = "\n".join([
        "Hola:",
        "",
        "Este es un correo de prueba de la app “Aviso de pabellón”.",
        "Si lo recibiste, la cuenta de correo quedó bien configurada y ya se pueden enviar los avisos.",
        "",
        "Así se verá cada línea del aviso real (ejemplo ficticio):",
        "• 08:00 · Pabellón 2 · Traumatología · Enfermera/o · Osteosíntesis de tobillo",
        "",
        f"Enviado el {datetime.now():%d-%m-%Y a las %H:%M}.",
    ])
    with Enviador(config, bandeja) as enviador:
        enviador.enviar(destino, "Prueba: Aviso de pabellón", cuerpo)
