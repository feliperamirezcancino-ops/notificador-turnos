"""Tabla del día guardada en disco: cirugías ingresadas a mano (y, más adelante, las importadas).

Un archivo por día, sin datos de pacientes:
- datos/tablas/AAAA-MM-DD.json            -> {"modelo", "fecha", "version", "cirugias": [registro, ...]}
- datos/tablas/AAAA-MM-DD.historial.jsonl -> un cambio por línea (solo se agrega, nunca se borra)

Registro de una cirugía:
{"id": "M-001", "pabellon": 4, "especialidad": str|None, "hora": "HH:MM"|None (None = turno sin hora),
 "procedimiento": str|None, "equipo": {cargo: "NOMBRE" | "NOMBRE - NOMBRE" | "POR CONFIRMAR" | ""},
 "es_otra": bool (el usuario confirmó que no es un duplicado), "borrador": bool, "eliminada": bool,
 "origen": "manual", "creada": {"cuando", "quien", "desde"}, "modificada": {...}}

Las cirugías se convierten a la «tabla del día» del lector (a_bloques/combinar) y pasan por las MISMAS
reglas que la planilla Excel (lector.armar_datos). Aquí solo hay reglas propias del ingreso manual
(campos obligatorios, posible duplicado, persona en dos pabellones a la misma hora).
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import lector

MODELO = 1
# Cargos de un equipo, en el mismo orden y con los mismos nombres que usa el lector.
CARGOS_EQUIPO = ["Anestesista", "Enfermera/o", "Auxiliar de anestesia", "Arsenalera/o", "Pabellonera/o",
                 "Auxiliar de servicio"]
PABELLONES = list(range(1, 19))  # D6: rango por confirmar con el usuario (hoy la tabla usa del 2 al 18)
POR_CONFIRMAR = "POR CONFIRMAR"

_candado = threading.Lock()  # dos personas guardando a la vez desde la red local (mismo proceso)


class ErrorTablaDia(Exception):
    """Problema al leer o guardar la tabla del día, con un mensaje entendible."""


# ---- Archivos -------------------------------------------------------------------------

def ruta_dia(carpeta: Path, fecha: str) -> Path:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha):
        raise ErrorTablaDia(f"Fecha no válida: {fecha}")
    return Path(carpeta) / f"{fecha}.json"


def leer_dia(carpeta: Path, fecha: str) -> dict[str, Any]:
    ruta = ruta_dia(carpeta, fecha)
    if not ruta.exists():
        return {"modelo": MODELO, "fecha": fecha, "version": 0, "cirugias": []}
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ErrorTablaDia(f"No se pudo leer la tabla guardada del {fecha} ({e.__class__.__name__}). "
                            f"El archivo {ruta.name} puede estar dañado: no lo borre y avise a soporte.") from e


def _escribir(carpeta: Path, dia: dict[str, Any]) -> None:
    """Escritura atómica: primero un archivo temporal y luego se reemplaza (nunca queda a medias)."""
    ruta = ruta_dia(carpeta, dia["fecha"])
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(dia, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ruta)


def _anotar_historial(carpeta: Path, fecha: str, evento: dict[str, Any]) -> None:
    ruta = Path(carpeta) / f"{fecha}.historial.jsonl"
    with ruta.open("a", encoding="utf-8") as f:
        f.write(json.dumps(evento, ensure_ascii=False) + "\n")


def leer_historial(carpeta: Path, fecha: str) -> list[dict[str, Any]]:
    ruta = Path(carpeta) / f"{fecha}.historial.jsonl"
    if not ruta.exists():
        return []
    return [json.loads(l) for l in ruta.read_text(encoding="utf-8").splitlines() if l.strip()]


def fechas_con_cirugias(carpeta: Path) -> list[str]:
    """Fechas (más reciente primero) que tienen al menos una cirugía activa ingresada a mano."""
    fechas = []
    for ruta in sorted(Path(carpeta).glob("????-??-??.json"), reverse=True):
        try:
            if activas(leer_dia(carpeta, ruta.stem)):
                fechas.append(ruta.stem)
        except ErrorTablaDia:
            continue
    return fechas


def activas(dia: dict[str, Any]) -> list[dict[str, Any]]:
    """Cirugías que generan avisos: ni borradores ni eliminadas."""
    return [r for r in dia["cirugias"] if not r.get("borrador") and not r.get("eliminada")]


# ---- Limpieza de lo ingresado -------------------------------------------------------------

def limpiar_nombre(texto: str | None) -> str:
    """'  ana p. ' -> 'ANA P.' (los nombres se guardan como en la tabla: en mayúsculas)."""
    return " ".join((texto or "").split()).upper()


def normalizar_registro(datos: dict[str, Any]) -> dict[str, Any]:
    hora = datos.get("hora") or None
    return {
        "pabellon": int(datos["pabellon"]) if str(datos.get("pabellon") or "").strip().isdigit() else datos.get("pabellon"),
        "especialidad": " ".join(str(datos.get("especialidad") or "").split()).upper() or None,
        "hora": hora,
        "procedimiento": " ".join(str(datos.get("procedimiento") or "").split()) or None,
        "equipo": {c: limpiar_nombre((datos.get("equipo") or {}).get(c)) for c in CARGOS_EQUIPO},
        "es_otra": bool(datos.get("es_otra")),
        "borrador": bool(datos.get("borrador")),
    }


# ---- Reglas del ingreso manual ------------------------------------------------------------

def _nombre_pab(n: Any) -> str:
    return f"Pabellón {n}"


def _personas(texto: str) -> list[str]:
    return [p["nombre"] for p in lector.separar_personas(texto or "")]


def _ocupacion_excel(tabla_excel: dict[str, Any] | None) -> tuple[list[dict], list[dict]]:
    """Cirugías (pabellón, hora, procedimiento) y participaciones de la planilla cargada, para comparar."""
    if not tabla_excel:
        return [], []
    cirugias = [{"pabellon": b["pabellon"], "hora": c["inicio"], "procedimiento": c["procedimiento"]}
                for b in tabla_excel.get("bloques", []) for c in b["cirugias"] if c["inicio"]]
    try:
        partes = lector.armar_datos(tabla_excel)["participaciones"]
    except lector.ErrorTabla:
        partes = []
    return cirugias, partes


def validar(reg: dict[str, Any], cirugias_dia: list[dict[str, Any]],
            tabla_excel: dict[str, Any] | None = None) -> dict[str, Any]:
    """Revisa una cirugía antes de guardarla.
    Devuelve {"errores": [...] (impiden guardar), "duplicado": str|None (se guarda solo si el usuario
    confirma que es otra cirugía), "avisos": [...], "faltan": [...], "estado": ...}."""
    errores: list[str] = []
    avisos: list[str] = []
    pab = reg.get("pabellon")
    if pab in (None, ""):
        errores.append("Elija el pabellón.")
    elif not (isinstance(pab, int) and pab in PABELLONES):
        errores.append(f"El pabellón debe ser un número del {PABELLONES[0]} al {PABELLONES[-1]}.")
    if reg.get("hora") and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", reg["hora"]):
        errores.append("La hora no es válida. Use el formato 24 horas, por ejemplo 17:00.")
    # Privacidad: nunca se guardan datos del paciente (RUT, ficha, edad).
    if reg.get("procedimiento") and lector.LINEA_PACIENTE.search(reg["procedimiento"]):
        errores.append("El procedimiento parece tener datos del paciente (RUT, ficha o edad). "
                       "Escriba solo el nombre del procedimiento.")

    otras = [r for r in cirugias_dia if r.get("id") != reg.get("id") and not r.get("eliminada") and not r.get("borrador")]
    cir_excel, partes_excel = _ocupacion_excel(tabla_excel)
    nombre_pab, hora = _nombre_pab(pab), reg.get("hora")

    # Posible duplicado: mismo pabellón y misma hora.
    duplicado = None
    if hora and not errores:
        for r in otras:
            # Si en la otra ya se confirmó que es una cirugía distinta, la confirmación vale para ambas.
            if r.get("pabellon") == pab and r.get("hora") == hora and not r.get("es_otra"):
                duplicado = (f"Ya hay una cirugía en el {nombre_pab} a las {hora}"
                             + (f" ({r['procedimiento']})" if r.get("procedimiento") else "") + f", ingresada a mano ({r['id']}).")
                break
        else:
            for c in cir_excel:
                if c["pabellon"] == nombre_pab and c["hora"] == hora:
                    duplicado = (f"La planilla Excel ya tiene una cirugía en el {nombre_pab} a las {hora}"
                                 + (f" ({c['procedimiento'].capitalize()})" if c.get("procedimiento") else "") + ".")
                    break
    if reg.get("es_otra"):
        duplicado = None

    # Persona en otro pabellón a la misma hora (reemplaza la marca de "duplicados" de la planilla).
    if hora and not errores:
        ocupadas: dict[str, str] = {}
        for r in otras:
            if r.get("hora") == hora and r.get("pabellon") != pab:
                for texto in (r.get("equipo") or {}).values():
                    for n in _personas(texto):
                        ocupadas.setdefault(lector.clave_alias(n), f"{_nombre_pab(r['pabellon'])} ({r['id']})")
        for p in partes_excel:
            if p["inicio"] == hora and p["pabellon"] != nombre_pab:
                ocupadas.setdefault(lector.clave_alias(p["nombre"]), f"{p['pabellon']} (planilla Excel)")
        for texto in (reg.get("equipo") or {}).values():
            for n in _personas(texto):
                if lector.clave_alias(n) in ocupadas:
                    avisos.append(f"{n} ya está en el {ocupadas[lector.clave_alias(n)]} a las {hora}.")

    equipo = reg.get("equipo") or {}
    faltan = [c for c in CARGOS_EQUIPO if not _personas(equipo.get(c, ""))]
    sin_equipo = len(faltan) == len(CARGOS_EQUIPO)
    if sin_equipo:
        avisos.append("Sin equipo: nadie recibirá aviso por esta cirugía.")

    if reg.get("borrador"):
        estado = "borrador"
    elif errores or duplicado or sin_equipo or avisos:
        estado = "para_revisar"
    elif faltan:
        estado = "pendiente"
    else:
        estado = "completa"
    return {"errores": errores, "duplicado": duplicado, "avisos": avisos, "faltan": faltan, "estado": estado}


ESTADOS = {"completa": "🟢 Completa", "pendiente": "🟠 Pendiente", "para_revisar": "🔴 Para revisar",
           "borrador": "⚪ Borrador"}


# ---- Guardar --------------------------------------------------------------------------

def _ahora() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def crear(carpeta: Path, fecha: str, datos: dict[str, Any], quien: str, desde: str = "",
          tabla_excel: dict[str, Any] | None = None) -> dict[str, Any]:
    """Valida y guarda una cirugía nueva. Lanza ErrorTablaDia si no se puede guardar."""
    quien = " ".join((quien or "").split())
    if not quien:
        raise ErrorTablaDia("Escriba su nombre en «¿Quién ingresa?»: queda registrado en el historial.")
    reg = normalizar_registro(datos)
    with _candado:
        dia = leer_dia(carpeta, fecha)
        v = validar(reg, dia["cirugias"], tabla_excel)
        if v["errores"] and not (reg["borrador"] and v["errores"] == ["Elija el pabellón."]):
            raise ErrorTablaDia(" ".join(v["errores"]))
        if v["duplicado"] and not reg["borrador"]:
            raise ErrorTablaDia(v["duplicado"] + " Si es otra cirugía, marque «Es otra cirugía» y vuelva a guardar.")
        numero = max((int(r["id"].split("-")[1]) for r in dia["cirugias"]), default=0) + 1
        sello = {"cuando": _ahora(), "quien": quien, "desde": desde}
        reg = {"id": f"M-{numero:03d}", **reg, "eliminada": False, "origen": "manual",
               "creada": sello, "modificada": sello}
        dia["cirugias"].append(reg)
        dia["version"] = dia.get("version", 0) + 1
        _escribir(carpeta, dia)
        _anotar_historial(carpeta, fecha, {**sello, "id": reg["id"], "accion": "crear_borrador" if reg["borrador"] else "crear",
                                           "valores": {k: reg[k] for k in ("pabellon", "especialidad", "hora",
                                                                           "procedimiento", "equipo", "es_otra")}})
    return reg


# ---- Hacia las reglas comunes (lector) ----------------------------------------------------

def a_bloques(cirugias: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Cada cirugía activa se convierte en un bloque de la tabla del día: un equipo y su cirugía.
    Las filas son ficticias (desde lector.FILA_MANUAL) para que las correcciones de la app las ubiquen."""
    bloques = []
    for r in cirugias:
        if r.get("borrador") or r.get("eliminada"):
            continue
        base = lector.fila_manual(r["id"])
        puestos = []
        for cargo in CARGOS_EQUIPO:
            texto = (r.get("equipo") or {}).get(cargo, "")
            if not texto:
                continue
            puestos.append({"fila": base, "cargo": cargo, "texto": texto,
                            "por_confirmar": lector.normalizar(texto) in ("por confirmar", "por definir"),
                            "personas": [{"nombre": p["nombre"], "inicio": p["inicio"].strftime("%H:%M") if p["inicio"] else None,
                                          "termino": p["termino"].strftime("%H:%M") if p["termino"] else None}
                                         for p in lector.separar_personas(texto)]})
        bloques.append({
            "pabellon": _nombre_pab(r["pabellon"]), "especialidad_pab": r.get("especialidad"), "seccion": None,
            "cirugias": [{"fila": base + 1, "hora_texto": r.get("hora") or "", "inicio": r.get("hora"),
                          "procedimiento": r.get("procedimiento")}],
            "equipos": [{"fila": base, "fila_fin": base, "puestos": puestos}] if puestos else [],
            "observaciones_lectura": [],
        })
    return bloques


def combinar(tabla_excel: dict[str, Any] | None, fecha: str, cirugias: list[dict[str, Any]],
             lugar: str | None = None) -> dict[str, Any]:
    """Tabla del día con lo de la planilla (si hay) más las cirugías ingresadas a mano."""
    base = tabla_excel or {"modelo": lector.MODELO, "fecha": fecha, "lugar": lugar, "bloques": [], "no_importado": []}
    return {**base, "bloques": list(base["bloques"]) + a_bloques(cirugias)}
