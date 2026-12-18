"""Lógica del aviso por correo: directorio de correos, un aviso por persona y registro de envíos.

Reglas (decididas por el usuario):
- Un correo por persona y día con todas sus cirugías (hora, pabellón, especialidad, cargo, procedimiento).
- Del paciente solo se usa el procedimiento (el lector descarta nombre, RUT, ficha y diagnóstico).
  Bajo cada cirugía van, si se conocen, el cirujano y los insumos (cajas, equipos, materiales).
- No se reenvía un correo idéntico; si la tabla cambió para esa persona, se puede enviar la actualización.
"""
from __future__ import annotations

import csv
import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import lector

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
CAMPOS_DIRECTORIO = ["clave", "nombre_en_tabla", "nombre", "correo"]
CAMPOS_ENVIOS = ["enviado_en", "fecha_tabla", "clave", "correo", "huella", "modo", "resultado"]
PATRON_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$")


def fecha_larga(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{DIAS[d.weekday()]} {d:%d-%m-%Y}"


# ---- Directorio de correos (CSV que también se puede abrir en Excel) ------------------

def leer_directorio(ruta: Path) -> dict[str, dict[str, str]]:
    if not ruta.exists():
        return {}
    with ruta.open(encoding="utf-8-sig", newline="") as f:
        return {fila["clave"]: fila for fila in csv.DictReader(f) if fila.get("clave")}


def guardar_directorio(ruta: Path, directorio: dict[str, dict[str, str]]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(".tmp")
    with temporal.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS_DIRECTORIO, extrasaction="ignore")
        w.writeheader()
        for fila in sorted(directorio.values(), key=lambda x: x["nombre_en_tabla"]):
            w.writerow(fila)
    temporal.replace(ruta)  # se reemplaza de una vez: nunca queda un archivo a medio escribir


def validar_correo(correo: str) -> str:
    correo = (correo or "").strip()
    if not PATRON_CORREO.match(correo):
        raise ValueError(f"El correo '{correo}' no parece válido (ej. nombre@hospital.cl).")
    return correo.lower()


def registrar_correos(ruta: Path, filas: list[dict[str, str]]) -> int:
    """Agrega o corrige correos. Cada fila: nombre_en_tabla, correo y (opcional) nombre."""
    directorio = leer_directorio(ruta)
    cambios = 0
    for fila in filas:
        texto = (fila.get("nombre_en_tabla") or "").strip()
        correo = (fila.get("correo") or "").strip()
        if not texto or not correo:
            continue
        clave = lector.clave_alias(texto)
        directorio[clave] = {"clave": clave, "nombre_en_tabla": texto,
                             "nombre": (fila.get("nombre") or "").strip(), "correo": validar_correo(correo)}
        cambios += 1
    guardar_directorio(ruta, directorio)
    return cambios


# ---- Registro de envíos ---------------------------------------------------------------

def leer_envios(ruta: Path) -> list[dict[str, str]]:
    if not ruta.exists():
        return []
    with ruta.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def anotar_envio(ruta: Path, aviso: "Aviso", modo: str, resultado: str) -> None:
    nuevo = not ruta.exists()
    with ruta.open("a", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS_ENVIOS)
        if nuevo:
            w.writeheader()
        w.writerow({"enviado_en": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "fecha_tabla": aviso.fecha,
                    "clave": aviso.clave, "correo": aviso.correo, "huella": aviso.huella, "modo": modo,
                    "resultado": resultado})


# ---- Armado de los avisos -------------------------------------------------------------

@dataclass
class Aviso:
    clave: str
    nombre_en_tabla: str
    nombre: str
    correo: str | None
    fecha: str
    lineas: list[str]
    cargos: list[str]
    primera_hora: str
    asunto: str = ""
    cuerpo: str = ""
    huella: str = ""
    estado: str = "listo"  # listo | sin_correo | ya_enviado | actualizacion
    filas: list[int] = field(default_factory=list)


ESTADOS = {"listo": "Listo para enviar", "sin_correo": "Falta el correo", "ya_enviado": "Ya enviado",
           "actualizacion": "Cambió: enviar actualización"}


def _linea(p: dict) -> str:
    if p["sin_hora"] and not p["inicio"]:
        hora = "Turno (sin hora en la tabla)"
    elif p["termino"]:
        hora = f"{p['inicio'] or '¿?'}–{p['termino']} (tramo)"
    else:
        hora = p["inicio"]
    partes = [hora, p["pabellon"] or "", (p["especialidad"] or "").capitalize(), p["cargo"]]
    if p.get("procedimiento") and not p["termino"]:
        partes.append(p["procedimiento"].capitalize())
    linea = " · ".join(x for x in partes if x)
    # Detalle de la cirugía, en líneas aparte para que se lea fácil en el celular.
    if p.get("cirujano") and not p["termino"]:
        linea += f"\n   Cirujano/a: {p['cirujano'].title()}"
    if p.get("insumos") and not p["termino"]:
        linea += f"\n   Insumos: {p['insumos']}"
    return linea


PREFIJO_CORRECCION = "CORRECCIÓN: "


def envios_de_la_tabla(envios: list[dict[str, str]], fecha: str, modo: str) -> list[dict[str, str]]:
    """Envíos exitosos ya hechos para la tabla de esa fecha (en ese modo)."""
    return [e for e in envios if e["fecha_tabla"] == fecha and e["modo"] == modo and e["resultado"] == "enviado"]


def asunto_de_envio(a: "Aviso") -> str:
    """A quien ya recibió este mismo aviso y se le reenvía a mano, el asunto dice CORRECCIÓN."""
    if a.estado == "ya_enviado" and not a.asunto.startswith(PREFIJO_CORRECCION):
        return PREFIJO_CORRECCION + a.asunto
    return a.asunto


def armar_avisos(datos: dict, directorio: dict[str, dict[str, str]], envios: list[dict[str, str]],
                 modo: str, como_nueva_desde: str | None = None) -> list[Aviso]:
    """como_nueva_desde ("AAAA-MM-DD HH:MM:SS"): se olvidan los envíos anteriores a ese momento
    (la planilla se trata como nueva) y a quienes los recibieron se les envía con asunto CORRECCIÓN.
    Lo enviado después de ese momento sí cuenta, para no duplicar correos."""
    grupos: dict[str, list[dict]] = {}
    for p in datos["participaciones"]:
        grupos.setdefault(lector.clave_alias(p["nombre"]), []).append(p)

    avisos = []
    for clave, parts in grupos.items():
        parts = sorted(parts, key=lambda p: (p["inicio"] or "", p["fila"]))
        lineas: list[str] = []
        for p in parts:
            linea = _linea(p)
            if linea not in lineas:
                lineas.append(linea)
        persona = directorio.get(clave, {})
        horas = [p["inicio"] for p in parts if p["inicio"]]
        a = Aviso(clave=clave, nombre_en_tabla=parts[0]["nombre"], nombre=persona.get("nombre") or "",
                  correo=persona.get("correo") or None, fecha=datos["fecha"], lineas=lineas,
                  cargos=sorted({p["cargo"] for p in parts}), primera_hora=min(horas) if horas else "turno",
                  filas=sorted({p["fila"] for p in parts}))
        _redactar(a, datos)
        # Solo cuenta como enviado si fue a la MISMA dirección: si el correo se corrigió, nunca le llegó.
        anteriores = [e for e in envios_de_la_tabla(envios, a.fecha, modo) if e["clave"] == clave
                      and (e.get("correo") or "").lower() == (a.correo or "").lower()]
        olvidados = []
        if como_nueva_desde:
            olvidados = [e for e in anteriores if e["enviado_en"] < como_nueva_desde]
            anteriores = [e for e in anteriores if e["enviado_en"] >= como_nueva_desde]
        if not a.correo:
            a.estado = "sin_correo"
        elif anteriores and anteriores[-1]["huella"] == a.huella:
            a.estado = "ya_enviado"
        elif anteriores:
            a.estado = "actualizacion"
            a.asunto = "ACTUALIZACIÓN: " + a.asunto
        elif olvidados:
            a.asunto = PREFIJO_CORRECCION + a.asunto  # planilla tratada como nueva: ya había recibido una versión
        avisos.append(a)
    # Orden: primero a quien le falta el correo, luego los pendientes y al final los ya enviados.
    orden = {"sin_correo": 0, "actualizacion": 1, "listo": 2, "ya_enviado": 3}
    return sorted(avisos, key=lambda x: (orden[x.estado], x.nombre_en_tabla))


def _redactar(a: Aviso, datos: dict) -> None:
    saludo = a.nombre.split()[0].capitalize() if a.nombre else a.nombre_en_tabla.title()
    dia = fecha_larga(a.fecha)
    a.asunto = f"Tu programación de pabellón – {dia}"
    a.cuerpo = "\n".join([
        f"Hola {saludo}:",
        "",
        f"Esta es tu programación en pabellón para el {dia} (horas estimadas):",
        "",
        *[f"• {x}" for x in a.lineas],
        "",
        f"Lugar: {(datos.get('lugar') or 'pabellón').title()}",
        "",
        "Si ves algún error o no puedes asistir, avisa a tu encargado/a.",
        "Este es un aviso automático; no respondas este correo.",
    ])
    # La huella identifica el contenido: si la tabla cambia para esta persona, cambia la huella.
    a.huella = hashlib.sha256(a.cuerpo.encode()).hexdigest()[:16]
