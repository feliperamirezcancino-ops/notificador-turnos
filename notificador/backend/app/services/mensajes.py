"""Textos de los mensajes. El cuerpo guardado usa el marcador {enlace}: el token real solo
existe en el mensaje enviado, nunca en la base de datos."""
from __future__ import annotations

from ..models import Asignacion, Trabajador, VersionAsignacion

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
NOMBRES_CAMPOS = {
    "fecha": "fecha", "hora_inicio": "hora de inicio", "hora_termino": "hora de término",
    "tipo_turno_id": "turno", "departamento_id": "departamento", "ubicacion_id": "lugar de trabajo",
    "observaciones": "observaciones",
}


def fecha_larga(v: VersionAsignacion) -> str:
    return f"{DIAS[v.fecha.weekday()]} {v.fecha.strftime('%d-%m-%Y')}"


def horario(v: VersionAsignacion) -> str:
    return f"{v.hora_inicio.strftime('%H:%M')} a {v.hora_termino.strftime('%H:%M')}"


def lugar(v: VersionAsignacion) -> str:
    if not v.ubicacion:
        return "(sin lugar indicado)"
    return f"{v.ubicacion.nombre}{' – ' + v.ubicacion.direccion if v.ubicacion.direccion else ''}"


def primer_nombre(t: Trabajador) -> str:
    return (t.nombre or "").split()[0] if t.nombre else ""


def armar(tipo: str, org: str, t: Trabajador, asig: Asignacion, v: VersionAsignacion) -> tuple[str, str]:
    """Devuelve (asunto, cuerpo largo con {enlace})."""
    f = fecha_larga(v)
    if tipo == "modificacion":
        cambios = ", ".join(NOMBRES_CAMPOS.get(c, c) for c in v.campos_modificados) or "datos"
        asunto = f"Cambio en tu turno del {f}"
        intro = f"Tu asignación fue modificada (cambió: {cambios}). Esta es la versión vigente:"
    elif tipo == "cancelacion":
        asunto = f"Turno cancelado: {f}"
        intro = "Tu siguiente asignación fue CANCELADA. No debes presentarte a este turno:"
    elif tipo == "recordatorio":
        asunto = f"Recordatorio: confirma tu turno del {f}"
        intro = "Aún no registramos tu confirmación para esta asignación:"
    else:
        asunto = f"Tu turno del {f}: {horario(v)}"
        intro = "Tienes la siguiente asignación de trabajo:"

    lineas = [f"Hola {primer_nombre(t)},", "", intro, "",
              f"Fecha: {f}", f"Horario: {horario(v)}"]
    if v.tipo_turno:
        lineas.append(f"Turno: {v.tipo_turno.nombre}")
    if v.departamento:
        lineas.append(f"Departamento: {v.departamento.nombre}")
    lineas.append(f"Lugar: {lugar(v)}")
    if v.observaciones:
        lineas.append(f"Observaciones: {v.observaciones}")
    lineas.append("")
    if tipo == "cancelacion":
        lineas.append("Puedes ver el detalle aquí: {enlace}")
    else:
        lineas += ["Confirma que recibiste y revisaste esta información antes del inicio del turno.",
                   "Si tienes un problema con la asignación, infórmalo en el mismo enlace:", "{enlace}"]
    lineas += ["", org]
    return asunto, "\n".join(lineas)


def armar_sms(tipo: str, org: str, v: VersionAsignacion) -> str:
    """Versión corta para SMS (idealmente < 160 caracteres sin contar el enlace)."""
    f = v.fecha.strftime("%d-%m")
    base = f"{org}: "
    texto = {
        "modificacion": f"CAMBIO turno {f} {horario(v)}, {v.ubicacion.nombre if v.ubicacion else ''}. Confirma: ",
        "cancelacion": f"Turno {f} CANCELADO. Detalle: ",
        "recordatorio": f"Recuerda confirmar turno {f} {horario(v)}: ",
    }.get(tipo, f"Turno {f} {horario(v)}, {v.ubicacion.nombre if v.ubicacion else ''}. Confirma: ")
    return base + texto + "{enlace}"
