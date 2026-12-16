"""Portal del trabajador: enlaces individuales con token y registro de confirmaciones."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from ..auditoria import registrar
from ..config import settings
from ..models import Asignacion, Confirmacion, TokenAcceso
from ..seguridad import hash_token, nuevo_token_enlace
from ..tiempo import ahora_utc, iso_utc
from . import configuracion, mensajes
from .alertas import crear_alerta
from .asignaciones import ErrorNegocio, confirmacion_vigente, recalcular_estado

ACCIONES = ("confirmar", "reportar_problema")


def emitir_token(db: Session, asig: Asignacion, numero_version: int) -> tuple[str, TokenAcceso]:
    """El enlace vence N días después del término del turno (configurable)."""
    dias = int(configuracion.obtener(db, "dias_vigencia_enlace"))
    crudo, h = nuevo_token_enlace()
    tok = TokenAcceso(token_hash=h, trabajador_id=asig.trabajador_id, asignacion_id=asig.id,
                      numero_version_emitida=numero_version,
                      expira_en=asig.version_actual.termino_utc + timedelta(days=dias))
    db.add(tok)
    db.flush()
    return crudo, tok


def url_portal(token: str) -> str:
    return f"{settings.public_base_url.rstrip('/')}/p/{token}"


def resolver_token(db: Session, token: str) -> TokenAcceso:
    tok = db.query(TokenAcceso).filter(TokenAcceso.token_hash == hash_token(token)).one_or_none()
    if tok is None or tok.revocado_en is not None:
        raise ErrorNegocio("El enlace no es válido. Pide al encargado que te lo reenvíe.")
    if ahora_utc() > tok.expira_en:
        raise ErrorNegocio("El enlace venció. Si necesitas revisar tu asignación, contacta al encargado.")
    return tok


def vista(db: Session, tok: TokenAcceso) -> dict[str, Any]:
    tok.ultimo_uso_en, tok.usos = ahora_utc(), tok.usos + 1
    asig = db.get(Asignacion, tok.asignacion_id)
    recalcular_estado(db, asig)
    v = asig.version_actual
    conf = confirmacion_vigente(db, asig)
    # Campos cambiados desde la versión que recibió el trabajador en este enlace.
    cambiados: list[str] = []
    for ver in asig.versiones:
        if ver.numero_version > tok.numero_version_emitida:
            cambiados += [c for c in ver.campos_modificados if c not in cambiados]
    abierta = asig.estado != "cancelada" and ahora_utc() < v.inicio_utc
    return {
        "organizacion": configuracion.obtener(db, "nombre_organizacion"),
        "trabajador": mensajes.primer_nombre(asig.trabajador),
        "asignacion_id": asig.id,
        "estado": asig.estado,
        "version": v.numero_version,
        "fecha": v.fecha.isoformat(),
        "fecha_texto": mensajes.fecha_larga(v),
        "hora_inicio": v.hora_inicio.strftime("%H:%M"),
        "hora_termino": v.hora_termino.strftime("%H:%M"),
        "turno": v.tipo_turno.nombre if v.tipo_turno else None,
        "departamento": v.departamento.nombre if v.departamento else None,
        "lugar": v.ubicacion.nombre if v.ubicacion else None,
        "direccion": v.ubicacion.direccion if v.ubicacion else None,
        "observaciones": v.observaciones,
        "plazo_confirmacion": iso_utc(v.inicio_utc),
        "modificada_desde_aviso": asig.numero_version_actual > tok.numero_version_emitida,
        "campos_cambiados": [mensajes.NOMBRES_CAMPOS.get(c, c) for c in cambiados],
        "respuesta_vigente": {"accion": conf.accion, "fecha": iso_utc(conf.creado_en), "mensaje": conf.mensaje} if conf else None,
        "puede_responder": abierta,
        "cancelada": asig.estado == "cancelada",
    }


def registrar_accion(
    db: Session, tok: TokenAcceso, accion: str, numero_version: int, mensaje: str | None,
    ip: str | None, user_agent: str | None,
) -> dict[str, Any]:
    if accion not in ACCIONES:
        raise ErrorNegocio("Acción no válida.")
    if accion == "reportar_problema" and not (mensaje or "").strip():
        raise ErrorNegocio("Cuéntanos brevemente cuál es el problema.")
    asig = db.get(Asignacion, tok.asignacion_id)
    v = asig.version_actual
    ahora = ahora_utc()

    # El resultado queda registrado SIEMPRE, también cuando la acción no se acepta.
    if asig.estado == "cancelada":
        resultado = "asignacion_cancelada"
    elif numero_version != asig.numero_version_actual:
        resultado = "version_no_vigente"  # vio una versión antigua: debe revisar la nueva
    elif ahora >= v.inicio_utc:
        resultado = "fuera_de_plazo"
    else:
        resultado = "registrada"

    if resultado == "registrada" and accion == "confirmar":
        previa = confirmacion_vigente(db, asig)
        if previa is not None and previa.accion == "confirmar":
            return {"resultado": "registrada", "mensaje": "Tu confirmación ya estaba registrada. ¡Gracias!"}

    c = Confirmacion(trabajador_id=asig.trabajador_id, asignacion_id=asig.id, numero_version=numero_version,
                     accion=accion, resultado=resultado, mensaje=(mensaje or "").strip()[:2000] or None,
                     token_id=tok.id, ip=ip, user_agent=(user_agent or "")[:300])
    db.add(c)
    db.flush()
    registrar(db, f"portal.{accion}", actor=f"trabajador#{asig.trabajador_id}", entidad="asignacion",
              entidad_id=asig.id, ip=ip, detalle={"version": numero_version, "resultado": resultado, "confirmacion_id": c.id})
    if resultado == "registrada" and accion == "reportar_problema":
        crear_alerta(db, tipo="problema_reportado", clave=f"problema:c{c.id}", severidad="alta",
                     asignacion_id=asig.id, trabajador_id=asig.trabajador_id,
                     mensaje=f"{asig.trabajador.nombre} informó un problema con la asignación #{asig.id}: {c.mensaje}")
    recalcular_estado(db, asig)

    textos = {
        ("registrada", "confirmar"): "¡Listo! Registramos que recibiste y revisaste tu asignación.",
        ("registrada", "reportar_problema"): "Registramos tu mensaje. El encargado se pondrá en contacto contigo.",
        ("version_no_vigente", None): "La asignación cambió mientras la revisabas. Revisa la versión actualizada y confirma de nuevo.",
        ("fuera_de_plazo", None): "El plazo para responder venció (inicio del turno). Comunícate directamente con el encargado.",
        ("asignacion_cancelada", None): "Esta asignación fue cancelada; no es necesario confirmar.",
    }
    texto = textos.get((resultado, accion)) or textos.get((resultado, None))
    return {"resultado": resultado, "mensaje": texto}
