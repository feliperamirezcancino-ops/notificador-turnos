"""Contraseñas, sesiones (JWT) y tokens de enlace para trabajadores."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt

from .config import settings

# OWASP recomienda >= 600.000 iteraciones para PBKDF2-HMAC-SHA256.
ITERACIONES = int(os.getenv("PBKDF2_ITER", "600000"))


def hashear_password(password: str) -> str:
    sal = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), sal, ITERACIONES)
    return f"pbkdf2_sha256${ITERACIONES}${base64.b64encode(sal).decode()}${base64.b64encode(dk).decode()}"


def verificar_password(password: str, almacenado: str) -> bool:
    try:
        _, iteraciones, sal_b64, dk_b64 = almacenado.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(sal_b64), int(iteraciones))
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except (ValueError, TypeError):
        return False


def crear_jwt(usuario_id: int, rol: str) -> str:
    ahora = datetime.now(timezone.utc)
    datos = {"sub": str(usuario_id), "rol": rol, "iat": ahora,
             "exp": ahora + timedelta(hours=settings.duracion_sesion_horas)}
    return jwt.encode(datos, settings.secret_key, algorithm="HS256")


def leer_jwt(token: str) -> dict | None:
    try:
        return jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


def nuevo_token_enlace() -> tuple[str, str]:
    """Devuelve (token en claro para el enlace, hash para guardar). 256 bits de entropía."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def enmascarar(destino: str | None) -> str | None:
    """Para mostrar/registrar destinos sin exponer el dato completo: fe***@dominio.cl, +569****1234."""
    if not destino:
        return destino
    if "@" in destino:
        usuario, dominio = destino.split("@", 1)
        return f"{usuario[:2]}***@{dominio}"
    return f"{destino[:4]}****{destino[-4:]}" if len(destino) > 8 else "****"
