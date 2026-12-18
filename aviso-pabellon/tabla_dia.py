"""Tabla del día guardada en disco: cirugías de la planilla Excel cargada y cirugías ingresadas a mano.

Un archivo por día, sin datos de pacientes:
- datos/tablas/AAAA-MM-DD.json            -> {"modelo", "fecha", "version", "cirugias": [registro, ...],
                                              "excel": {"archivo", "cargada", "huella", "tabla"} (si se cargó planilla)}
- datos/tablas/AAAA-MM-DD.historial.jsonl -> un cambio por línea (solo se agrega, nunca se borra)

Registro de una cirugía:
{"id": "M-001", "pabellon": 4, "especialidad": str|None, "hora": "HH:MM"|None (None = turno sin hora),
 "procedimiento": str|None, "equipo": {cargo: "NOMBRE" | "NOMBRE - NOMBRE" | "POR CONFIRMAR" | ""},
 "es_otra": bool (el usuario confirmó que no es un duplicado), "borrador": bool, "eliminada": bool,
 "origen": "manual", "como": "formulario" | "pegado" | "duplicado", "duplicada_de": id (solo copias),
 "revisados": [texto del problema, ...] (problemas que el usuario dejó como están),
 Solo en las de la planilla (id "E-001"): "origen": "excel", "como": "planilla", "archivo", "tipo": "cirugia" | "equipo"
 (equipo sin cirugía = turno), "clave_excel" (pabellón|hora|tipo|orden, para comparar al volver a cargar),
 "fila_excel" (fila en la planilla guardada; None = ya no aparece en ella), "filas", "hora_texto",
 "sin_equipo_asignado", "editada" (la app manda sobre la planilla en esa cirugía).

Los avisos de las filas de la planilla que nadie tocó se arman desde la planilla guardada, exactamente como
antes (tabla_para_avisos). Las editadas, las que ya no aparecen y las ingresadas a mano se agregan como bloques
propios; las eliminadas y los borradores se quitan de la planilla.
 "creada": {"cuando", "quien", "desde"}, "modificada": {...}}

Las cirugías se convierten a la «tabla del día» del lector (a_bloques/combinar) y pasan por las MISMAS
reglas que la planilla Excel (lector.armar_datos). Aquí solo hay reglas propias del ingreso manual
(campos obligatorios, posible duplicado, persona en dos pabellones a la misma hora).
"""
from __future__ import annotations

import copy
import hashlib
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
        "cirujano": " ".join(str(datos.get("cirujano") or "").split()).upper() or None,
        "insumos": " ".join(str(datos.get("insumos") or "").split()) or None,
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
            tabla_excel: dict[str, Any] | None = None, ocupacion: tuple | None = None) -> dict[str, Any]:
    """Revisa una cirugía antes de guardarla.
    Devuelve {"errores": [...] (impiden guardar), "duplicado": str|None (se guarda solo si el usuario
    confirma que es otra cirugía), "avisos": [...], "faltan": [...], "estado": ...}.
    ocupacion: resultado de _ocupacion_excel(tabla_excel) ya calculado (para revisar muchas cirugías de una vez)."""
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
    if reg.get("cirujano") and lector.LINEA_PACIENTE.search(reg["cirujano"]):
        errores.append("El campo cirujano/a parece tener datos del paciente. Escriba solo el nombre del cirujano/a.")
    if reg.get("insumos") and (lector.SALUD_PACIENTE.search(lector.normalizar(reg["insumos"]))
                               or lector.LINEA_PACIENTE.search(reg["insumos"])):
        errores.append("Los insumos parecen tener datos de salud del paciente (alergia, aislamiento, infección…). "
                       "Escriba solo los materiales, por ejemplo «Insumos libres de látex».")

    otras = [r for r in cirugias_dia if r.get("id") != reg.get("id") and not r.get("eliminada") and not r.get("borrador")]
    cir_excel, partes_excel = ocupacion if ocupacion is not None else _ocupacion_excel(tabla_excel)
    nombre_pab, hora = _nombre_pab(pab), reg.get("hora")

    # Posible duplicado: mismo pabellón y misma hora.
    duplicado = None
    if hora and not errores:
        for r in otras:
            # Si en la otra ya se confirmó que es una cirugía distinta, la confirmación vale para ambas.
            if r.get("pabellon") == pab and r.get("hora") == hora and not r.get("es_otra"):
                duplicado = (f"Ya hay una cirugía en el {nombre_pab} a las {hora}"
                             + (f" ({r['procedimiento']})" if r.get("procedimiento") else "")
                             + (f", de la planilla Excel ({r['id']})." if r.get("origen") == "excel"
                                else f", ingresada a mano ({r['id']})."))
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

    # Lo que el usuario dejó como está («revisado») ya no deja la cirugía «Para revisar».
    revisados = set(reg.get("revisados") or [])
    por_revisar = [a for a in avisos if a not in revisados]
    if reg.get("borrador"):
        estado = "borrador"
    elif errores or duplicado or por_revisar:
        estado = "para_revisar"
    elif faltan:
        estado = "pendiente"
    else:
        estado = "completa"
    return {"errores": errores, "duplicado": duplicado, "avisos": avisos, "faltan": faltan, "estado": estado}


ESTADOS = {"completa": "🟢 Completa", "pendiente": "🟠 Pendiente", "para_revisar": "🔴 Para revisar",
           "borrador": "⚪ Borrador", "eliminada": "🗑️ Eliminada"}


# ---- Guardar --------------------------------------------------------------------------

def _ahora() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _quien(quien: str | None) -> str:
    quien = " ".join((quien or "").split())
    if not quien:
        raise ErrorTablaDia("Escriba su nombre en «¿Quién ingresa?»: queda registrado en el historial.")
    return quien


def _revisar_antes_de_guardar(reg: dict[str, Any], cirugias: list[dict[str, Any]],
                              tabla_excel: dict[str, Any] | None) -> None:
    """Lo que impide guardar: errores (salvo un borrador sin pabellón) y un posible duplicado no confirmado."""
    v = validar(reg, cirugias, tabla_excel)
    if v["errores"] and not (reg["borrador"] and v["errores"] == ["Elija el pabellón."]):
        raise ErrorTablaDia(" ".join(v["errores"]))
    if v["duplicado"] and not reg["borrador"]:
        raise ErrorTablaDia(v["duplicado"] + " Si es otra cirugía, marque «Es otra cirugía» y vuelva a guardar.")


def _siguiente_numero(dia: dict[str, Any], prefijo: str = "M") -> int:
    # Los números no se reutilizan: una cirugía eliminada conserva el suyo. M = a mano, E = de la planilla.
    return max((int(r["id"].split("-")[1]) for r in dia["cirugias"] if r["id"].startswith(prefijo + "-")),
               default=0) + 1


VALORES = ("pabellon", "especialidad", "hora", "procedimiento", "equipo", "es_otra")


def crear(carpeta: Path, fecha: str, datos: dict[str, Any], quien: str, desde: str = "",
          tabla_excel: dict[str, Any] | None = None, como: str = "formulario") -> dict[str, Any]:
    """Valida y guarda una cirugía nueva. Lanza ErrorTablaDia si no se puede guardar.
    como: "formulario" o "pegado" (queda en el registro y en el historial)."""
    quien = _quien(quien)
    reg = normalizar_registro(datos)
    with _candado:
        dia = leer_dia(carpeta, fecha)
        _revisar_antes_de_guardar(reg, *contexto(dia, tabla_excel))
        sello = {"cuando": _ahora(), "quien": quien, "desde": desde}
        reg = {"id": f"M-{_siguiente_numero(dia):03d}", **reg, "eliminada": False, "origen": "manual", "como": como,
               "creada": sello, "modificada": sello}
        dia["cirugias"].append(reg)
        dia["version"] = dia.get("version", 0) + 1
        _escribir(carpeta, dia)
        _anotar_historial(carpeta, fecha, {**sello, "id": reg["id"], "accion": "crear_borrador" if reg["borrador"] else "crear",
                                           "como": como, "valores": {k: reg[k] for k in VALORES}})
    return reg


# ---- Administrar lo guardado (etapa 6) ---------------------------------------------------------

def _buscar(dia: dict[str, Any], id_registro: str) -> dict[str, Any]:
    for r in dia["cirugias"]:
        if r["id"] == id_registro:
            return r
    raise ErrorTablaDia(f"No se encontró la cirugía {id_registro} en la tabla del {dia['fecha']}. "
                        "Puede que la fecha haya cambiado: revise la fecha de la tabla.")


def _cambios(actual: dict[str, Any], nuevo: dict[str, Any]) -> dict[str, list]:
    """Campo -> [antes, después]; el equipo se compara cargo por cargo para que el historial se lea fácil."""
    cambios: dict[str, list] = {}
    for campo in ("pabellon", "especialidad", "hora", "procedimiento", "cirujano", "insumos", "es_otra", "borrador"):
        if actual.get(campo) != nuevo.get(campo):
            cambios[campo] = [actual.get(campo), nuevo.get(campo)]
    for cargo in CARGOS_EQUIPO:
        antes, despues = (actual.get("equipo") or {}).get(cargo, ""), (nuevo.get("equipo") or {}).get(cargo, "")
        if antes != despues:
            cambios[f"equipo.{cargo}"] = [antes, despues]
    return cambios


def modificar(carpeta: Path, fecha: str, id_registro: str, datos: dict[str, Any], quien: str, desde: str = "",
              tabla_excel: dict[str, Any] | None = None,
              antes: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, list]]:
    """Guarda los cambios de una cirugía ingresada a mano, con las mismas reglas que al crearla.
    antes: la cirugía tal como estaba al abrirla para editar. Si otra persona la cambió entretanto,
    no se guardan los cambios (para no pisar los de la otra persona).
    Devuelve (cirugía, cambios); cambios vacío = no había nada que guardar."""
    quien = _quien(quien)
    nuevo = normalizar_registro(datos)
    with _candado:
        dia = leer_dia(carpeta, fecha)
        actual = _buscar(dia, id_registro)
        if antes is not None and actual != antes:
            m = actual.get("modificada") or {}
            raise ErrorTablaDia(f"{m.get('quien', 'Otra persona')} cambió la cirugía {id_registro} a las "
                                f"{str(m.get('cuando', ''))[11:16]}, mientras usted la editaba. Sus cambios no se guardaron: "
                                "presione «Cancelar», vuelva a abrirla y aplique sus cambios sobre los datos actuales.")
        if actual.get("eliminada"):
            raise ErrorTablaDia(f"La cirugía {id_registro} está eliminada: recupérela antes de editarla.")
        cambios = _cambios(actual, nuevo)
        if not cambios:
            return actual, {}
        _revisar_antes_de_guardar({**nuevo, "id": id_registro}, *contexto(dia, tabla_excel, excluir=(id_registro,)))
        # Una fila de la planilla editada aquí deja de tomarse de la planilla: manda lo editado.
        if actual.get("origen") == "excel" and not actual.get("editada"):
            cambios["editada"] = [False, True]
            actual["editada"] = True
        sello = {"cuando": _ahora(), "quien": quien, "desde": desde}
        actual.update(nuevo)
        actual["modificada"] = sello
        dia["version"] = dia.get("version", 0) + 1
        _escribir(carpeta, dia)
        _anotar_historial(carpeta, fecha, {**sello, "id": id_registro, "accion": "modificar", "cambios": cambios})
    return actual, cambios


def duplicar(carpeta: Path, fecha: str, originales: list[dict[str, Any]], quien: str,
             desde: str = "") -> list[dict[str, Any]]:
    """Copia cirugías (ingresadas a mano o de la planilla Excel). Cada copia queda como BORRADOR:
    tiene el mismo pabellón y hora que el original, así que no genera avisos repetidos hasta que
    se edite (otra hora u otro pabellón) y se guarde."""
    quien = _quien(quien)
    copias = []
    with _candado:
        dia = leer_dia(carpeta, fecha)
        sello = {"cuando": _ahora(), "quien": quien, "desde": desde}
        for o in originales:
            reg = {"id": f"M-{_siguiente_numero(dia):03d}",
                   **normalizar_registro({**o, "es_otra": False, "borrador": True}),
                   "eliminada": False, "origen": "manual", "como": "duplicado", "duplicada_de": o["id"],
                   "creada": sello, "modificada": sello}
            dia["cirugias"].append(reg)
            copias.append(reg)
        if not copias:
            return []
        dia["version"] = dia.get("version", 0) + 1
        _escribir(carpeta, dia)
        for reg in copias:
            _anotar_historial(carpeta, fecha, {**sello, "id": reg["id"], "accion": "duplicar",
                                               "de": reg["duplicada_de"], "valores": {k: reg[k] for k in VALORES}})
    return copias


def eliminar(carpeta: Path, fecha: str, ids: list[str], quien: str, desde: str = "") -> list[str]:
    """Eliminación lógica: la cirugía deja de generar avisos, pero se conserva y se puede recuperar."""
    quien = _quien(quien)
    with _candado:
        dia = leer_dia(carpeta, fecha)
        sello = {"cuando": _ahora(), "quien": quien, "desde": desde}
        hechas = []
        for i in ids:
            r = _buscar(dia, i)
            if not r.get("eliminada"):
                r["eliminada"] = True
                r["modificada"] = sello
                hechas.append(i)
        if hechas:
            dia["version"] = dia.get("version", 0) + 1
            _escribir(carpeta, dia)
            for i in hechas:
                _anotar_historial(carpeta, fecha, {**sello, "id": i, "accion": "eliminar"})
    return hechas


def recuperar(carpeta: Path, fecha: str, ids: list[str], quien: str, desde: str = "",
              tabla_excel: dict[str, Any] | None = None) -> list[tuple[str, str | None]]:
    """Deshace una eliminación. Si mientras tanto se ingresó otra cirugía igual (mismo pabellón y hora),
    vuelve como borrador para no generar avisos repetidos. Devuelve [(id, nota o None)]."""
    quien = _quien(quien)
    with _candado:
        dia = leer_dia(carpeta, fecha)
        sello = {"cuando": _ahora(), "quien": quien, "desde": desde}
        hechas: list[tuple[str, str | None]] = []
        for i in ids:
            r = _buscar(dia, i)
            if not r.get("eliminada"):
                continue
            r["eliminada"] = False
            r["modificada"] = sello
            nota = None
            if not r.get("borrador") and not _vinculada(r) and validar(r, *contexto(dia, tabla_excel, excluir=(i,)))["duplicado"]:
                r["borrador"] = True
                nota = "volvió como borrador porque ahora hay otra cirugía en el mismo pabellón y hora"
            hechas.append((i, nota))
        if hechas:
            dia["version"] = dia.get("version", 0) + 1
            _escribir(carpeta, dia)
            for i, nota in hechas:
                # Los cambios quedan explícitos para poder deshacer la recuperación (incluido el paso a borrador).
                cambios = {"eliminada": [True, False], **({"borrador": [False, True]} if nota else {})}
                _anotar_historial(carpeta, fecha, {**sello, "id": i, "accion": "recuperar", "cambios": cambios,
                                                   **({"nota": nota} if nota else {})})
    return hechas


# ---- Detalle, revisión e historial (etapa 7) -------------------------------------------------------

SUGERENCIA_DUPLICADO = "Si es la misma cirugía, elimine una de las dos. Si es otra, déjela como está."
SUGERENCIA_SIN_EQUIPO = "Edite la cirugía y agregue el equipo, o déjela así si es correcto."
SUGERENCIA_OTRO_PABELLON = ("Revise si la persona está bien asignada. Si de verdad participa en ambas "
                            "(por ejemplo, una después de la otra), déjelo como está.")
SUGERENCIA_EXCEL = ("Corríjalo en «Enviar avisos» › «Revisar en la tabla», edite la cirugía aquí o, si está bien, "
                    "déjela como está.")


def problemas(reg: dict[str, Any], cirugias_dia: list[dict[str, Any]], tabla_excel: dict[str, Any] | None = None,
              ocupacion: tuple | None = None) -> list[dict[str, Any]]:
    """Lo que deja «Para revisar» una cirugía ingresada a mano, cada uno con la acción sugerida.
    [{"tipo": "error" | "duplicado" | "aviso", "texto", "sugerencia", "revisado": bool, "se_puede_dejar": bool}].
    Un error no se puede «dejar como está»: hay que editar la cirugía.
    Una fila de la planilla que nadie editó se revisa con las observaciones del lector (problemas_excel);
    cirugias_dia y tabla_excel vienen de contexto(dia)."""
    revisados = set(reg.get("revisados") or [])
    if _vinculada(reg):
        return [{"tipo": "aviso", "texto": t, "sugerencia": SUGERENCIA_EXCEL, "revisado": t in revisados,
                 "se_puede_dejar": True} for t in problemas_excel(reg, tabla_excel)]
    v = validar(reg, cirugias_dia, tabla_excel, ocupacion)
    lista = [{"tipo": "error", "texto": e, "sugerencia": "Edite la cirugía para corregirlo.", "revisado": False,
              "se_puede_dejar": False} for e in v["errores"]]
    if v["duplicado"]:
        lista.append({"tipo": "duplicado", "texto": v["duplicado"], "sugerencia": SUGERENCIA_DUPLICADO,
                      "revisado": False, "se_puede_dejar": True})
    for a in v["avisos"]:
        lista.append({"tipo": "aviso", "texto": a,
                      "sugerencia": SUGERENCIA_SIN_EQUIPO if a.startswith("Sin equipo") else SUGERENCIA_OTRO_PABELLON,
                      "revisado": a in revisados, "se_puede_dejar": True})
    return lista


def _observaciones(tabla_excel: dict[str, Any] | None) -> list[dict[str, Any]]:
    try:
        return lector.armar_datos(tabla_excel)["observaciones"] if tabla_excel else []
    except lector.ErrorTabla:
        return []


def problemas_excel(fila: dict[str, Any], tabla_excel: dict[str, Any] | None,
                    obs: list[dict[str, Any]] | None = None) -> list[str]:
    """Observaciones del lector sobre una fila de la planilla (las mismas de «Revisar en la tabla»), en palabras.
    obs: _observaciones(tabla_excel) ya calculadas (para revisar muchas filas de una vez)."""
    obs = _observaciones(tabla_excel) if obs is None else obs
    textos = []
    for o in obs:
        # Lo que es de la cirugía (su hora, que no tenga equipo) se ve solo en su propia fila; lo que es del
        # equipo (nombres cruzados, equipo sin cirugía), en todas las cirugías que usan ese equipo.
        if o["tipo"] in ("hora", "hora_no_reconocida", "sin_equipo", "insumos_omitidos"):
            if fila.get("fila") not in o.get("filas", []) and fila.get("fila_excel") not in o.get("filas", []):
                continue
        elif not set(o.get("filas", [])).intersection(fila["filas"]):
            continue
        if o["tipo"] == "hora":
            textos.append(f"La hora «{o['hora_texto']}» se leyó como {o['hora']}, pero la cirugía anterior del "
                          f"mismo pabellón es a las {o['anterior']}.")
        elif o["tipo"] == "hora_no_reconocida":
            textos.append(f"La hora «{o['hora_texto']}» no se reconoció: se trató como turno sin hora.")
        elif o["tipo"] == "sin_equipo":
            textos.append("La cirugía no tiene equipo asignado: nadie recibe aviso por ella.")
        elif o["tipo"] == "insumos_omitidos":
            textos.append("La línea de insumos de la planilla parece traer datos de salud del paciente: no se guardó. "
                          "Si hace falta, edite la cirugía y escriba solo los materiales.")
        elif o["tipo"] == "equipo_sin_cirugia":
            textos.append("Hay un equipo sin una cirugía con hora: se le avisa con el horario de turno sin hora.")
        elif o["tipo"] == "columnas":
            textos.append(f"La columna B dice «{o['en_b']}» como {o['cargo'].lower()}, pero la columna D dice "
                          f"«{o['en_d']}». Se usó la columna D.")
    faltan = [c for c in CARGOS_EQUIPO if not _personas(fila["equipo"][c])]
    if len(faltan) == len(CARGOS_EQUIPO) and not fila["sin_equipo_asignado"]:
        textos.append("Sin equipo: nadie recibirá aviso por esta cirugía.")
    return textos


# Campos que puede tocar un cambio del historial. "equipo.Cargo" es un cargo del equipo.
NOMBRES_CAMPO = {"pabellon": "Pabellón", "especialidad": "Especialidad", "hora": "Hora", "procedimiento": "Procedimiento",
                 "cirujano": "Cirujano/a", "insumos": "Insumos",
                 "es_otra": "Es otra cirugía", "borrador": "Borrador", "eliminada": "Eliminada",
                 "revisados": "Problemas revisados", "editada": "Editada en la app"}


def nombre_campo(campo: str) -> str:
    return campo.split(".", 1)[1] if campo.startswith("equipo.") else NOMBRES_CAMPO.get(campo, campo)


def _valor(reg: dict[str, Any], campo: str) -> Any:
    if campo.startswith("equipo."):
        return (reg.get("equipo") or {}).get(campo.split(".", 1)[1], "")
    if campo in ("es_otra", "borrador", "eliminada", "editada"):
        return bool(reg.get(campo))
    if campo == "revisados":
        return list(reg.get("revisados") or [])
    return reg.get(campo)


def _poner(reg: dict[str, Any], campo: str, valor: Any) -> None:
    if campo.startswith("equipo."):
        reg.setdefault("equipo", {})[campo.split(".", 1)[1]] = valor
    else:
        reg[campo] = valor


def _guardar_cambios(carpeta: Path, dia: dict[str, Any], reg: dict[str, Any], cambios: dict[str, list],
                     evento: dict[str, Any], quien: str, desde: str) -> None:
    """Aplica cambios {campo: [antes, después]} a una cirugía y los anota en el historial (con el candado tomado)."""
    sello = {"cuando": _ahora(), "quien": quien, "desde": desde}
    for campo, (_, despues) in cambios.items():
        _poner(reg, campo, despues)
    reg["modificada"] = sello
    dia["version"] = dia.get("version", 0) + 1
    _escribir(carpeta, dia)
    _anotar_historial(carpeta, dia["fecha"], {**sello, "id": reg["id"], **evento, "cambios": cambios})


def marcar_revisado(carpeta: Path, fecha: str, id_registro: str, texto: str, quien: str, desde: str = "",
                    tabla_excel: dict[str, Any] | None = None) -> dict[str, Any]:
    """«Dejar como está (revisado)»: ese problema deja de contar para «Para revisar» y queda en el historial.
    Un posible duplicado se resuelve marcando «Es otra cirugía» (vale también para la otra cirugía)."""
    quien = _quien(quien)
    with _candado:
        dia = leer_dia(carpeta, fecha)
        reg = _buscar(dia, id_registro)
        if reg.get("eliminada"):
            raise ErrorTablaDia(f"La cirugía {id_registro} está eliminada: recupérela antes de revisarla.")
        probs = problemas(reg, *contexto(dia, tabla_excel))
        p = next((x for x in probs if x["texto"] == texto and x["se_puede_dejar"]), None)
        if p and p["tipo"] == "duplicado":
            cambios = {"es_otra": [_valor(reg, "es_otra"), True]}
        elif p:
            antes = _valor(reg, "revisados")
            if texto in antes:
                return reg
            # Se descartan las revisiones de problemas que ya no existen (por ejemplo, tras cambiar la hora).
            vigentes = {x["texto"] for x in probs if x["tipo"] == "aviso"}
            cambios = {"revisados": [antes, [t for t in antes if t in vigentes] + [texto]]}
        else:
            raise ErrorTablaDia("Ese problema ya no está en la cirugía (puede que alguien la haya cambiado). "
                                "Revise el detalle actualizado.")
        _guardar_cambios(carpeta, dia, reg, cambios, {"accion": "revisar", "problema": texto}, quien, desde)
    return reg


def _cambios_evento(evento: dict[str, Any]) -> dict[str, list]:
    """Cambios {campo: [antes, después]} de un evento del historial. Crear una cirugía equivale a que
    deje de estar eliminada (deshacerla la elimina); los eventos antiguos de eliminar/recuperar no los traían."""
    if evento.get("cambios"):
        return evento["cambios"]
    accion = evento.get("accion")
    if accion == "eliminar":
        return {"eliminada": [False, True]}
    if accion in ("crear", "crear_borrador", "duplicar", "recuperar", "importar"):
        return {"eliminada": [True, False]}
    return {}  # «reimportar» sin cambios de eliminación: lo trajo la planilla, no se deshace aquí


def _recargada_despues(historial: list[dict[str, Any]], n: int, id_registro: str) -> bool:
    """¿La planilla se volvió a cargar después del cambio n y tocó esa cirugía? Entonces ese cambio ya no se
    deshace: sus datos «de antes» corresponden a la planilla anterior."""
    return any(e.get("id") == id_registro and e.get("accion") == "reimportar" for e in historial[n + 1:])


def deshacer(carpeta: Path, fecha: str, n: int, quien: str, desde: str = "",
             tabla_excel: dict[str, Any] | None = None) -> tuple[dict[str, Any], str | None]:
    """Deshace el cambio número n del historial del día (su línea, desde 0). No borra historia: anota un
    evento nuevo «deshacer», que a su vez también se puede deshacer.
    Solo se puede si la cirugía sigue como la dejó ese cambio: si alguien cambió después esos mismos datos,
    hay que deshacer primero lo más reciente (así nunca se pisa un cambio posterior).
    Devuelve (cirugía, nota o None)."""
    quien = _quien(quien)
    with _candado:
        historial = leer_historial(carpeta, fecha)
        if not 0 <= n < len(historial):
            raise ErrorTablaDia("No se encontró ese cambio en el historial. Actualice la página e intente de nuevo.")
        evento = historial[n]
        cambios = _cambios_evento(evento)
        if not cambios:
            raise ErrorTablaDia("Ese cambio no se puede deshacer.")
        dia = leer_dia(carpeta, fecha)
        reg = _buscar(dia, evento["id"])
        if reg.get("eliminada") and "eliminada" not in cambios:
            raise ErrorTablaDia(f"La cirugía {reg['id']} está eliminada: recupérela antes de deshacer sus cambios.")
        if _recargada_despues(historial, n, reg["id"]):
            raise ErrorTablaDia(f"No se puede deshacer: la planilla se volvió a cargar después y actualizó la cirugía "
                                f"{reg['id']}. Si hace falta, edítela.")
        distintos = [c for c, (_, despues) in cambios.items() if _valor(reg, c) != despues]
        if distintos:
            if all(_valor(reg, c) == antes for c, (antes, _) in cambios.items()):
                raise ErrorTablaDia("Ese cambio ya está deshecho.")
            raise ErrorTablaDia("No se puede deshacer: " + ", ".join(nombre_campo(c) for c in distintos)
                                + " se volvió a cambiar después. Deshaga primero los cambios más recientes de "
                                  f"la cirugía {reg['id']}.")
        nuevos = {c: [despues, antes] for c, (antes, despues) in cambios.items()}
        # Mismas reglas que al guardar: lo que quedaría no puede tener errores ni duplicar otra cirugía.
        prueba = copy.deepcopy(reg)
        for c, (_, valor) in nuevos.items():
            _poner(prueba, c, valor)
        nota = None
        # Una fila que vuelve a tomarse de la planilla se revisa con las reglas del lector, no aquí.
        if not prueba.get("eliminada") and not _vinculada(prueba):
            v = validar(prueba, *contexto(dia, tabla_excel, excluir=(reg["id"],)))
            if v["errores"] and not (prueba.get("borrador") and v["errores"] == ["Elija el pabellón."]):
                raise ErrorTablaDia("No se puede deshacer: " + " ".join(v["errores"]))
            if v["duplicado"] and not prueba.get("borrador"):
                nuevos["borrador"] = [_valor(reg, "borrador"), True]
                nota = "quedó como borrador porque ahora hay otra cirugía en el mismo pabellón y hora"
        _guardar_cambios(carpeta, dia, reg, nuevos, {"accion": "deshacer", "deshace": n,
                                                     **({"nota": nota} if nota else {})}, quien, desde)
    return reg, nota


def _valor_txt(campo: str, valor: Any) -> str:
    if isinstance(valor, bool):
        return "sí" if valor else "no"
    if campo == "hora" and not valor:
        return "turno sin hora"
    if campo == "pabellon" and isinstance(valor, int):
        return f"Pabellón {valor}"
    return str(valor) if valor not in (None, "") else "(vacío)"


def _detalle_cambios(cambios: dict[str, list]) -> list[str]:
    lineas = []
    for campo, (antes, despues) in cambios.items():
        if campo == "revisados":
            lineas += [f"Revisado: {t}" for t in despues if t not in antes]
            lineas += [f"Vuelve a contar: {t}" for t in antes if t not in despues]
        elif campo not in ("eliminada", "editada"):
            lineas.append(f"{nombre_campo(campo)}: {_valor_txt(campo, antes)} → {_valor_txt(campo, despues)}")
    return lineas


def _titulo_evento(e: dict[str, Any], historial: list[dict[str, Any]]) -> str:
    accion = e.get("accion")
    como = {"pegado": " (pegada desde Excel)", "formulario": ""}.get(e.get("como", ""), "")
    if accion == "crear":
        return "Creó la cirugía" + como
    if accion == "crear_borrador":
        return "La creó como borrador" + como
    if accion == "duplicar":
        return f"La creó como copia de {e.get('de')} (borrador)"
    if accion == "modificar":
        n = len([c for c in e.get("cambios", {}) if c != "editada"])  # «editada» es una marca interna
        return "Modificó " + (f"{n} datos" if n != 1 else "1 dato")
    if accion == "eliminar":
        return "La eliminó"
    if accion == "recuperar":
        return "La recuperó" + (f": {e['nota']}" if e.get("nota") else "")
    if accion == "revisar":
        return "La dejó como está (revisado)" if "es_otra" not in e.get("cambios", {}) else \
            "Marcó que es otra cirugía (no es un duplicado)"
    if accion == "importar":
        return (f"Se importó desde la planilla {e.get('archivo') or ''}".rstrip()
                + (" (se eligió no agregarla: queda eliminada)" if e.get("cambios") else ""))
    if accion == "reimportar":
        return {"actualizada": "Se actualizó con la planilla nueva",
                "mantenida": "La planilla nueva traía cambios: se mantuvo lo guardado",
                "eliminada": "Ya no aparece en la planilla nueva: se eliminó",
                "se_mantiene": "Ya no aparece en la planilla nueva: se mantiene"}.get(e.get("resultado"), "Planilla nueva") \
            + (f" ({e['archivo']})" if e.get("archivo") else "")
    if accion == "deshacer":
        n = e.get("deshace")
        previo = historial[n] if isinstance(n, int) and 0 <= n < len(historial) else {}
        texto = f"Deshizo «{_titulo_evento(previo, historial)}» de las {str(previo.get('cuando', ''))[11:16]}"
        if e.get("cambios", {}).get("eliminada") == [False, True]:
            texto += ": la cirugía quedó eliminada"
        elif e.get("cambios", {}).get("eliminada") == [True, False]:
            texto += ": la cirugía volvió"
        return texto + (f"; {e['nota']}" if e.get("nota") else "")
    return accion or "Cambio"


def historial_de(carpeta: Path, fecha: str, id_registro: str) -> list[dict[str, Any]]:
    """Historial de una cirugía, del más reciente al más antiguo, en palabras:
    [{"n", "cuando", "quien", "accion", "titulo", "detalle": [str],
      "deshacer": "si" | "deshecho" | "despues" | "planilla" | "no"}].
    "deshacer" dice si hoy se puede deshacer ese cambio o por qué no."""
    historial = leer_historial(carpeta, fecha)
    try:
        reg = _buscar(leer_dia(carpeta, fecha), id_registro)
    except ErrorTablaDia:
        return []
    salida = []
    for n, e in enumerate(historial):
        if e.get("id") != id_registro:
            continue
        cambios = _cambios_evento(e)
        if not cambios:
            estado = "no"
        elif reg.get("eliminada") and "eliminada" not in cambios:
            estado = "no"
        elif _recargada_despues(historial, n, id_registro):
            estado = "planilla"
        elif all(_valor(reg, c) == d for c, (_, d) in cambios.items()):
            estado = "si"
        elif all(_valor(reg, c) == a for c, (a, _) in cambios.items()):
            estado = "deshecho"
        else:
            estado = "despues"
        if reg.get("eliminada") and estado != "si":
            estado = "no"  # eliminada: lo único que se puede deshacer es la eliminación
        salida.append({"n": n, "cuando": e.get("cuando", ""), "quien": e.get("quien", ""), "accion": e.get("accion"),
                       "titulo": _titulo_evento(e, historial),
                       "detalle": ([f"Problema: {e.get('problema')}"] if e.get("accion") == "revisar"
                                   else _detalle_cambios(e.get("cambios") or e.get("diferencias") or {})),
                       "deshacer": estado})
    return list(reversed(salida))


# ---- Pegar varias filas desde Excel -------------------------------------------------------------

# Orden fijo de las columnas al pegar (9): así se copian tal cual desde una planilla.
COLUMNAS_PEGADO = ["Pabellón", "Hora", "Procedimiento", *CARGOS_EQUIPO]


def _celda(v: Any) -> str:
    if v is None or (isinstance(v, float) and v != v):  # vacía o NaN
        return ""
    return " ".join(str(v).split())


def _hora_pegada(texto: str) -> tuple[str | None, str | None]:
    """(hora HH:MM o None, error o None). Vacía = turno sin hora.
    Usa la misma regla que la planilla: las horas de 1 a 7 son de la tarde ('2' o '2H' -> 14:00)."""
    if not texto:
        return None, None
    t = re.sub(r"^(\d{1,2}[:.]\d{2})[:.]\d{2}$", r"\1", texto)  # '17:00:00' (celda con formato de hora)
    h = lector.interpretar_hora_tabla(t)
    if h is None:
        return None, f"Hora «{texto}» no reconocida: corríjala (ej. 17:00) o déjela vacía si es turno sin hora."
    return h.strftime("%H:%M"), None


def revisar_pegado(filas: list[dict[str, Any]], cirugias_dia: list[dict[str, Any]],
                   tabla_excel: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Vista previa de las filas pegadas: cuáles se agregarían y por qué se omiten las demás.
    Las filas totalmente vacías se ignoran. Una fila igual a otra ya ingresada (o a otra fila pegada)
    se omite: si de verdad es otra cirugía, se ingresa con el formulario marcando «Es otra cirugía»."""
    ocupacion = _ocupacion_excel(tabla_excel)
    resultado: list[dict[str, Any]] = []
    aceptadas: list[dict[str, Any]] = []
    for n, fila in enumerate(filas, 1):
        valores = {c: _celda(fila.get(c)) for c in COLUMNAS_PEGADO}
        if not any(valores.values()):
            continue
        motivos = []
        m = re.search(r"\d+", valores["Pabellón"])
        pab = int(m.group()) if m else None
        if not valores["Pabellón"]:
            motivos.append("Falta el pabellón.")
        elif pab is None:
            motivos.append(f"Pabellón «{valores['Pabellón']}» no reconocido: escriba solo el número.")
        hora, error_hora = _hora_pegada(valores["Hora"])
        if error_hora:
            motivos.append(error_hora)
        reg = normalizar_registro({"pabellon": pab, "hora": hora, "procedimiento": valores["Procedimiento"],
                                   "equipo": {c: valores[c] for c in CARGOS_EQUIPO}})
        v = validar({**reg, "id": f"fila {n} de lo pegado"}, cirugias_dia + aceptadas, tabla_excel, ocupacion)
        motivos += [e for e in v["errores"] if e != "Elija el pabellón."]
        if v["duplicado"] and not motivos:
            motivos.append(v["duplicado"] + " Si es otra cirugía, ingrésela con el formulario marcando «Es otra cirugía».")
        if not motivos:
            aceptadas.append({**reg, "id": f"fila {n} de lo pegado"})
        resultado.append({"fila": n, "registro": reg, "hora_texto": valores["Hora"], "estado": v["estado"],
                          "avisos": v["avisos"], "motivo": " ".join(motivos) or None})
    return resultado


def crear_pegadas(carpeta: Path, fecha: str, registros: list[dict[str, Any]], quien: str, desde: str = "",
                  tabla_excel: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """Guarda las filas válidas de lo pegado (cada una con las reglas de siempre).
    Devuelve (creadas, problemas): una fila puede fallar si otra persona guardó una igual entretanto."""
    creadas, problemas = [], []
    for reg in registros:
        try:
            creadas.append(crear(carpeta, fecha, reg, quien, desde, tabla_excel, como="pegado"))
        except ErrorTablaDia as e:
            if "«¿Quién ingresa?»" in str(e):
                raise
            problemas.append(f"Pabellón {reg.get('pabellon')} {reg.get('hora') or 'turno'}: {e}")
    return creadas, problemas


# ---- Vista de administración: todas las cirugías del día --------------------------------------------

def filas_excel(tabla_excel: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Cirugías de la planilla Excel cargada, con el mismo formato que las ingresadas a mano (solo lectura).
    Cada cirugía lleva el equipo que le asigna el lector (el último que empieza en su fila o antes);
    un equipo sin cirugía con hora aparece como turno sin hora, igual que en los avisos."""
    filas: list[dict[str, Any]] = []
    for b in (tabla_excel or {}).get("bloques", []):
        m = re.search(r"\d+", b.get("pabellon") or "")
        pab = int(m.group()) if m else b.get("pabellon")

        def equipo_de(e: dict[str, Any] | None) -> dict[str, str]:
            equipo = {c: "" for c in CARGOS_EQUIPO}
            for p in (e or {}).get("puestos", []):
                if p["cargo"] in equipo:
                    texto = " ".join(p["texto"].split()).upper()
                    equipo[p["cargo"]] = f"{equipo[p['cargo']]} - {texto}" if equipo[p["cargo"]] else texto
            return equipo

        usados = set()
        for c in b["cirugias"]:
            e = None
            for eq in b["equipos"]:
                if eq["fila"] <= c["fila"]:
                    e = eq
            if e:
                usados.add(e["fila"])
            filas.append({"id": f"Fila {c['fila']}", "fila": c["fila"], "pabellon": pab, "tipo": "cirugia",
                          "especialidad": b.get("seccion") or b.get("especialidad_pab"), "hora": c["inicio"],
                          "hora_texto": c["hora_texto"], "procedimiento": c["procedimiento"],
                          "cirujano": c.get("cirujano"), "insumos": c.get("insumos"), "equipo": equipo_de(e),
                          "origen": "excel", "sin_equipo_asignado": e is None,
                          "filas": [c["fila"], *(range(e["fila"], e["fila_fin"] + 1) if e else [])]})
        for e in b["equipos"]:
            if e["fila"] not in usados:
                filas.append({"id": f"Fila {e['fila']}", "fila": e["fila"], "pabellon": pab, "tipo": "equipo",
                              "especialidad": b.get("seccion") or b.get("especialidad_pab"), "hora": None,
                              "hora_texto": "", "procedimiento": None, "equipo": equipo_de(e),
                              "origen": "excel", "sin_equipo_asignado": False,
                              "filas": list(range(e["fila"], e["fila_fin"] + 1))})
    # Clave para reconocer la misma cirugía al volver a cargar la planilla: pabellón, hora y orden
    # (no la fila, que cambia si se agregan filas arriba).
    conteo: dict[str, int] = {}
    for f in filas:
        base = f"{f['pabellon']}|{f['hora'] or 'sin hora'}|{f['tipo']}"
        conteo[base] = conteo.get(base, 0) + 1
        f["clave"] = f"{base}|{conteo[base]}"
    return filas


def _estado_excel(fila: dict[str, Any], tabla_excel: dict[str, Any] | None, obs: list[dict[str, Any]]) -> str:
    """Una fila de la planilla queda «Para revisar» si el lector dejó una observación en sus filas (la misma que
    aparece en «Revisar en la tabla» al enviar) que no se dejó como está; si no, se ve si su equipo está completo."""
    revisados = set(fila.get("revisados") or [])
    if fila.get("borrador"):
        return "borrador"
    if [t for t in problemas_excel(fila, tabla_excel, obs) if t not in revisados] or fila.get("sin_equipo_asignado"):
        return "para_revisar"
    return "pendiente" if any(not _personas(fila["equipo"][c]) for c in CARGOS_EQUIPO) else "completa"


def estados_del_dia(dia: dict[str, Any], tabla_excel: dict[str, Any] | None = None) -> dict[str, str]:
    """Estado de cada cirugía del día (a mano y de la planilla), calculado de una vez: id -> estado.
    tabla_excel: planilla cargada pero no guardada (solo se usa si el día no tiene planilla guardada)."""
    otras, excel = contexto(dia, tabla_excel)
    ocupacion = _ocupacion_excel(excel)
    obs = _observaciones(excel)
    res = {}
    for r in dia["cirugias"]:
        if r.get("eliminada"):
            res[r["id"]] = "eliminada"
        elif _vinculada(r):
            res[r["id"]] = _estado_excel(r, excel, obs)
        else:
            res[r["id"]] = validar(r, otras, excel, ocupacion)["estado"]
    if not dia.get("excel"):
        for f in filas_excel(tabla_excel):
            res[f["id"]] = _estado_excel(f, tabla_excel, obs)
    return res


def estados(cirugias: list[dict[str, Any]], tabla_excel: dict[str, Any] | None = None) -> dict[str, str]:
    """Igual que estados_del_dia, para una lista de cirugías a mano y una planilla en memoria."""
    return estados_del_dia({"cirugias": cirugias}, tabla_excel)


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
                          "procedimiento": r.get("procedimiento"), "cirujano": r.get("cirujano"),
                          "insumos": r.get("insumos")}],
            "equipos": [{"fila": base, "fila_fin": base, "puestos": puestos}] if puestos else [],
            "observaciones_lectura": [],
        })
    return bloques


def combinar(tabla_excel: dict[str, Any] | None, fecha: str, cirugias: list[dict[str, Any]],
             lugar: str | None = None) -> dict[str, Any]:
    """Tabla del día con lo de la planilla (si hay) más las cirugías ingresadas a mano."""
    base = tabla_excel or {"modelo": lector.MODELO, "fecha": fecha, "lugar": lugar, "bloques": [], "no_importado": []}
    return {**base, "bloques": list(base["bloques"]) + a_bloques(cirugias)}


# ---- Planilla guardada como tabla del día (etapa 8) ---------------------------------------------------

def _vinculada(reg: dict[str, Any]) -> bool:
    """Fila de la planilla que se sigue tomando de la planilla guardada (nadie la editó y sigue apareciendo)."""
    return reg.get("origen") == "excel" and reg.get("fila_excel") is not None and not reg.get("editada")


def _equipo_asignado(cirugia: dict[str, Any], equipos: list[dict[str, Any]]) -> dict[str, Any] | None:
    # Misma regla que el lector: el último equipo que empieza en la fila de la cirugía o antes.
    elegido = None
    for e in equipos:
        if e["fila"] <= cirugia["fila"]:
            elegido = e
    return elegido


def _excel_efectiva(dia: dict[str, Any], excluir: tuple = ()) -> dict[str, Any]:
    """La planilla guardada sin las filas que ya no se toman de ella: eliminadas, borradores, editadas en la
    app (y las de `excluir`, por ejemplo la que se está editando). Al quitar una cirugía se quita también su
    equipo si ninguna otra lo usa: si no, el lector lo trataría como turno sin hora y avisaría igual."""
    tabla = dia["excel"]["tabla"]
    quitar_cir, quitar_eq = set(), set()
    for r in dia["cirugias"]:
        if r.get("origen") != "excel" or r.get("fila_excel") is None:
            continue
        if r.get("eliminada") or r.get("borrador") or r.get("editada") or r["id"] in excluir:
            (quitar_eq if r.get("tipo") == "equipo" else quitar_cir).add(r["fila_excel"])
    if not quitar_cir and not quitar_eq:
        return tabla
    bloques = []
    for b in tabla["bloques"]:
        cirugias = [c for c in b["cirugias"] if c["fila"] not in quitar_cir]
        usados_antes = {e["fila"] for c in b["cirugias"] if (e := _equipo_asignado(c, b["equipos"]))}
        usados_ahora = {e["fila"] for c in cirugias if (e := _equipo_asignado(c, b["equipos"]))}
        equipos = [e for e in b["equipos"] if e["fila"] not in quitar_eq
                   and not (e["fila"] in usados_antes and e["fila"] not in usados_ahora)]
        quitadas = ({c["fila"] for c in b["cirugias"] if c["fila"] in quitar_cir}
                    | {n for e in b["equipos"] if e not in equipos for n in range(e["fila"], e["fila_fin"] + 1)})
        observaciones = [o for o in b.get("observaciones_lectura", [])
                         if not (o["observacion"].get("filas") and set(o["observacion"]["filas"]) <= quitadas)]
        bloques.append({**b, "cirugias": cirugias, "equipos": equipos, "observaciones_lectura": observaciones})
    return {**tabla, "bloques": bloques}


def contexto(dia: dict[str, Any], tabla_excel: dict[str, Any] | None = None,
             excluir: tuple = ()) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Con qué se compara una cirugía al validarla: (otras cirugías, planilla).
    Con planilla guardada, sus filas sin editar se representan con la planilla (como siempre) y no como
    registros, para no compararlas dos veces. Sin planilla guardada se usa la que esté cargada en memoria."""
    if dia.get("excel"):
        return [r for r in dia["cirugias"] if not _vinculada(r) or r["id"] in excluir], _excel_efectiva(dia, excluir)
    return list(dia["cirugias"]), tabla_excel


def tabla_para_avisos(dia: dict[str, Any], lugar: str | None = None,
                      tabla_excel: dict[str, Any] | None = None) -> dict[str, Any]:
    """Tabla del día para lector.armar_datos: la planilla guardada (sin lo que ya no se toma de ella) más las
    cirugías propias de la app. Si nadie tocó nada, es idéntica a la planilla más lo ingresado a mano."""
    if not dia.get("excel"):
        return combinar(tabla_excel, dia["fecha"], activas(dia), lugar)
    base = _excel_efectiva(dia)
    propias = [r for r in activas(dia) if not _vinculada(r)]
    return {**base, "bloques": list(base["bloques"]) + a_bloques(propias)}


def huella(tabla: dict[str, Any]) -> str:
    """Identifica el contenido de una planilla leída (para saber si se volvió a subir la misma)."""
    return hashlib.sha256(json.dumps(tabla, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _contenido(f: dict[str, Any]) -> tuple:
    # Lo que se compara entre dos versiones de la misma fila (la hora ya es parte de la clave).
    return (f.get("especialidad"), f.get("procedimiento"), f.get("cirujano"), f.get("insumos"),
            tuple(sorted((f.get("equipo") or {}).items())))


def _desde_planilla(f: dict[str, Any]) -> dict[str, Any]:
    """Campos de una cirugía tomados de una fila de la planilla, limpios igual que al ingresarlos a mano."""
    return {k: v for k, v in normalizar_registro(f).items() if k not in ("es_otra", "borrador")}


def _registro_excel(dia: dict[str, Any], f: dict[str, Any], archivo: str, sello: dict[str, str]) -> dict[str, Any]:
    return {"id": f"E-{_siguiente_numero(dia, 'E'):03d}", **_desde_planilla(f), "es_otra": False, "borrador": False,
            "eliminada": False, "origen": "excel", "como": "planilla", "archivo": archivo, "tipo": f["tipo"],
            "clave_excel": f["clave"], "fila_excel": f["fila"], "filas": f["filas"], "hora_texto": f["hora_texto"],
            "sin_equipo_asignado": f["sin_equipo_asignado"], "editada": False, "creada": sello, "modificada": sello}


def _titulo_fila(f: dict[str, Any]) -> str:
    pab = f"Pabellón {f['pabellon']}" if isinstance(f["pabellon"], int) else str(f["pabellon"] or "Sin pabellón")
    return " · ".join([pab, f["hora"] or "turno sin hora", f.get("procedimiento") or "—"])


def _diferencias(antes: dict[str, Any], despues: dict[str, Any]) -> dict[str, list]:
    """Campo -> [antes, después] entre dos versiones de una fila (mismo formato que el historial)."""
    a, d = _desde_planilla(antes), _desde_planilla(despues)
    return _cambios(a, d)


def _registros_por_clave(dia: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Registros de la planilla por su clave: los vinculados y también los que dejaron de aparecer pero se
    mantuvieron (si la fila vuelve en una planilla posterior, se reconoce y no se duplica)."""
    por_clave = {r["clave_excel"]: r for r in dia["cirugias"]
                 if r.get("origen") == "excel" and r.get("fila_excel") is None and not r.get("eliminada")}
    por_clave.update({r["clave_excel"]: r for r in dia["cirugias"]
                      if r.get("origen") == "excel" and r.get("fila_excel") is not None})
    return por_clave


def comparar_planilla(carpeta: Path, tabla: dict[str, Any]) -> dict[str, Any]:
    """Compara una planilla recién leída con la guardada para su fecha.
    {"tipo": "nueva" | "igual" | "diferencias", "huella_guardada", "guardada": {...}, "iguales": n,
     "cambios": [{"clave", "categoria": "distinta" | "nueva" | "no_aparece", "id", "editada", "titulo",
                  "detalle": [str], "por_defecto": bool}]}
    por_defecto: usar la planilla nueva (distinta), agregar (nueva) o eliminar (no_aparece). En lo editado
    en la app, por defecto se mantiene lo editado (D9)."""
    dia = leer_dia(carpeta, tabla["fecha"])
    guardada = dia.get("excel")
    if not guardada:
        return {"tipo": "nueva"}
    if guardada["huella"] == huella(tabla):
        return {"tipo": "igual", "guardada": guardada}
    viejas = {f["clave"]: f for f in filas_excel(guardada["tabla"])}
    nuevas = {f["clave"]: f for f in filas_excel(tabla)}
    registros = _registros_por_clave(dia)
    cambios, iguales = [], 0
    for clave, f in nuevas.items():
        r = registros.get(clave, {})
        if clave not in viejas and not r:
            cambios.append({"clave": clave, "categoria": "nueva", "id": None, "editada": False,
                            "titulo": _titulo_fila(f), "detalle": [], "por_defecto": True})
            continue
        # Versión anterior: la de la planilla guardada o, si había dejado de aparecer, la que quedó guardada.
        vieja = viejas.get(clave) or r
        suelta = clave not in viejas
        if _contenido(vieja) == _contenido(f) and not suelta:
            iguales += 1
        elif _contenido(vieja) == _contenido(f):
            cambios.append({"clave": clave, "categoria": "distinta", "id": r.get("id"), "editada": False,
                            "titulo": _titulo_fila(f), "detalle": ["Vuelve a aparecer en la planilla, sin cambios."],
                            "por_defecto": True})
        else:
            editada = bool(r.get("editada")) or suelta
            # En lo editado se muestra qué se perdería al usar la planilla nueva (lo guardado -> lo nuevo);
            # en lo demás, qué cambió entre la planilla anterior y la nueva.
            cambios.append({"clave": clave, "categoria": "distinta", "id": r.get("id"), "editada": editada,
                            "titulo": _titulo_fila(r if r else f),
                            "detalle": (["Vuelve a aparecer en la planilla."] if suelta else [])
                            + _detalle_cambios(_diferencias(r if editada else vieja, f)), "por_defecto": not editada})
    for clave, f in viejas.items():
        r = registros.get(clave, {})
        if clave not in nuevas and not r.get("eliminada"):
            cambios.append({"clave": clave, "categoria": "no_aparece", "id": r.get("id"), "editada": bool(r.get("editada")),
                            "titulo": _titulo_fila(f), "detalle": [], "por_defecto": not r.get("editada")})
    return {"tipo": "diferencias", "huella_guardada": guardada["huella"], "guardada": guardada,
            "iguales": iguales, "cambios": cambios}


def importar(carpeta: Path, tabla: dict[str, Any], archivo: str, quien: str = "", desde: str = "") -> list[dict[str, Any]]:
    """Primera carga de la planilla de un día: se guarda la tabla del día y cada fila queda como registro E-NNN."""
    quien = " ".join((quien or "").split()) or "Carga de planilla"
    with _candado:
        dia = leer_dia(carpeta, tabla["fecha"])
        if dia.get("excel"):
            raise ErrorTablaDia("Ya hay una planilla guardada para este día: se compara en vez de cargarla de nuevo.")
        sello = {"cuando": _ahora(), "quien": quien, "desde": desde}
        creados = []
        for f in filas_excel(tabla):
            r = _registro_excel(dia, f, archivo, sello)
            dia["cirugias"].append(r)
            creados.append(r)
        dia["excel"] = {"archivo": archivo, "cargada": sello, "huella": huella(tabla), "tabla": tabla}
        dia["version"] = dia.get("version", 0) + 1
        _escribir(carpeta, dia)
        for r in creados:
            _anotar_historial(carpeta, dia["fecha"], {**sello, "id": r["id"], "accion": "importar", "archivo": archivo})
    return creados


def aplicar_planilla(carpeta: Path, tabla: dict[str, Any], archivo: str, decisiones: dict[str, bool],
                     huella_guardada: str | None, quien: str = "", desde: str = "") -> dict[str, int]:
    """Aplica una planilla nueva sobre la guardada, con lo que el usuario decidió por fila (decisiones:
    clave -> bool; si falta una, se usa la opción por defecto). Nada se borra: lo que ya no aparece se
    elimina de forma lógica (se puede recuperar) o se mantiene. Devuelve cuántas filas quedaron en cada caso."""
    quien = " ".join((quien or "").split()) or "Carga de planilla"
    with _candado:
        dia = leer_dia(carpeta, tabla["fecha"])
        guardada = dia.get("excel")
        if not guardada:
            raise ErrorTablaDia("No hay planilla guardada para este día.")
        if huella_guardada and guardada["huella"] != huella_guardada:
            raise ErrorTablaDia("Mientras usted revisaba, otra persona cargó otra planilla para este día. "
                                "Revise de nuevo las diferencias antes de aplicar.")
        viejas = {f["clave"]: f for f in filas_excel(guardada["tabla"])}
        registros = _registros_por_clave(dia)
        sello = {"cuando": _ahora(), "quien": quien, "desde": desde}
        eventos: list[dict[str, Any]] = []
        cuenta = {"actualizadas": 0, "mantenidas": 0, "agregadas": 0, "no_agregadas": 0, "eliminadas": 0, "se_mantienen": 0}
        nuevas = filas_excel(tabla)
        claves_nuevas = {f["clave"] for f in nuevas}
        for f in nuevas:
            reg = registros.get(f["clave"])
            if reg is None:
                agregar = decisiones.get(f["clave"], True)
                reg = _registro_excel(dia, f, archivo, sello)
                reg["eliminada"] = not agregar
                dia["cirugias"].append(reg)
                eventos.append({"id": reg["id"], "accion": "importar", "archivo": archivo,
                                **({} if agregar else {"cambios": {"eliminada": [False, True]}})})
                cuenta["agregadas" if agregar else "no_agregadas"] += 1
                continue
            # Misma cirugía: se actualiza su ubicación en la planilla nueva.
            suelta = reg.get("fila_excel") is None
            reg.update({"fila_excel": f["fila"], "filas": f["filas"], "hora_texto": f["hora_texto"],
                        "sin_equipo_asignado": f["sin_equipo_asignado"], "archivo": archivo})
            vieja = viejas.get(f["clave"]) or reg
            if _contenido(vieja) == _contenido(f) and not suelta:
                continue
            if suelta and _contenido(vieja) == _contenido(f):
                reg["editada"] = False  # volvió igual: otra vez se toma de la planilla
                reg["modificada"] = sello
                eventos.append({"id": reg["id"], "accion": "reimportar", "resultado": "actualizada", "archivo": archivo,
                                "diferencias": {}})
                cuenta["actualizadas"] += 1
                continue
            if decisiones.get(f["clave"], not (reg.get("editada") or suelta)):
                dif = _cambios(reg, {**reg, **_desde_planilla(f)})
                reg.update(_desde_planilla(f))
                reg["editada"] = False
                reg["modificada"] = sello
                eventos.append({"id": reg["id"], "accion": "reimportar", "resultado": "actualizada", "archivo": archivo,
                                "diferencias": dif})
                cuenta["actualizadas"] += 1
            else:
                # Se mantiene lo guardado: desde ahora manda la app en esta cirugía.
                reg["editada"] = True
                reg["modificada"] = sello
                eventos.append({"id": reg["id"], "accion": "reimportar", "resultado": "mantenida", "archivo": archivo,
                                "diferencias": _cambios(reg, {**reg, **_desde_planilla(f)})})
                cuenta["mantenidas"] += 1
        for clave, reg in registros.items():
            if clave in claves_nuevas or clave not in viejas:
                continue
            reg["fila_excel"] = None  # ya no está en la planilla: si sigue activa, se avisa con sus propios datos
            if reg.get("eliminada"):
                continue
            reg["modificada"] = sello
            if decisiones.get(clave, not reg.get("editada")):
                reg["eliminada"] = True
                eventos.append({"id": reg["id"], "accion": "reimportar", "resultado": "eliminada", "archivo": archivo,
                                "cambios": {"eliminada": [False, True]}})
                cuenta["eliminadas"] += 1
            else:
                eventos.append({"id": reg["id"], "accion": "reimportar", "resultado": "se_mantiene", "archivo": archivo})
                cuenta["se_mantienen"] += 1
        dia["excel"] = {"archivo": archivo, "cargada": sello, "huella": huella(tabla), "tabla": tabla}
        dia["version"] = dia.get("version", 0) + 1
        _escribir(carpeta, dia)
        for e in eventos:
            _anotar_historial(carpeta, dia["fecha"], {**sello, **e})
    return cuenta


def cargar_planilla(carpeta: Path, tabla: dict[str, Any], archivo: str, quien: str = "",
                    desde: str = "") -> dict[str, Any]:
    """Lo que pasa al subir una planilla en «Enviar avisos» (se llama en cada recarga de la página):
    - día sin planilla guardada -> se guarda ({"tipo": "importada", "n"});
    - la misma ya guardada -> nada ({"tipo": "igual"});
    - distinta, pero sin cambios en las cirugías (solo filas corridas, la parte final, etc.) -> se actualiza sola
      ({"tipo": "actualizada"});
    - con cambios en las cirugías -> no se toca nada hasta que el usuario decida ({"tipo": "diferencias", ...})."""
    comp = comparar_planilla(carpeta, tabla)
    if comp["tipo"] == "nueva":
        return {"tipo": "importada", "n": len(importar(carpeta, tabla, archivo, quien, desde))}
    if comp["tipo"] == "diferencias" and not comp["cambios"]:
        aplicar_planilla(carpeta, tabla, archivo, {}, comp["huella_guardada"], quien, desde)
        return {"tipo": "actualizada"}
    return comp
