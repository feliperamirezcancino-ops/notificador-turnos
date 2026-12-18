"""Tabla del día guardada en disco: cirugías ingresadas a mano (y, más adelante, las importadas).

Un archivo por día, sin datos de pacientes:
- datos/tablas/AAAA-MM-DD.json            -> {"modelo", "fecha", "version", "cirugias": [registro, ...]}
- datos/tablas/AAAA-MM-DD.historial.jsonl -> un cambio por línea (solo se agrega, nunca se borra)

Registro de una cirugía:
{"id": "M-001", "pabellon": 4, "especialidad": str|None, "hora": "HH:MM"|None (None = turno sin hora),
 "procedimiento": str|None, "equipo": {cargo: "NOMBRE" | "NOMBRE - NOMBRE" | "POR CONFIRMAR" | ""},
 "es_otra": bool (el usuario confirmó que no es un duplicado), "borrador": bool, "eliminada": bool,
 "origen": "manual", "como": "formulario" | "pegado" | "duplicado", "duplicada_de": id (solo copias),
 "revisados": [texto del problema, ...] (problemas que el usuario dejó como están),
 "creada": {"cuando", "quien", "desde"}, "modificada": {...}}

Las cirugías se convierten a la «tabla del día» del lector (a_bloques/combinar) y pasan por las MISMAS
reglas que la planilla Excel (lector.armar_datos). Aquí solo hay reglas propias del ingreso manual
(campos obligatorios, posible duplicado, persona en dos pabellones a la misma hora).
"""
from __future__ import annotations

import copy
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


def _siguiente_numero(dia: dict[str, Any]) -> int:
    # Los números no se reutilizan: una cirugía eliminada conserva el suyo.
    return max((int(r["id"].split("-")[1]) for r in dia["cirugias"]), default=0) + 1


VALORES = ("pabellon", "especialidad", "hora", "procedimiento", "equipo", "es_otra")


def crear(carpeta: Path, fecha: str, datos: dict[str, Any], quien: str, desde: str = "",
          tabla_excel: dict[str, Any] | None = None, como: str = "formulario") -> dict[str, Any]:
    """Valida y guarda una cirugía nueva. Lanza ErrorTablaDia si no se puede guardar.
    como: "formulario" o "pegado" (queda en el registro y en el historial)."""
    quien = _quien(quien)
    reg = normalizar_registro(datos)
    with _candado:
        dia = leer_dia(carpeta, fecha)
        _revisar_antes_de_guardar(reg, dia["cirugias"], tabla_excel)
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
    for campo in ("pabellon", "especialidad", "hora", "procedimiento", "es_otra", "borrador"):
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
        _revisar_antes_de_guardar({**nuevo, "id": id_registro}, dia["cirugias"], tabla_excel)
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
            if not r.get("borrador") and validar(r, dia["cirugias"], tabla_excel)["duplicado"]:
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


def problemas(reg: dict[str, Any], cirugias_dia: list[dict[str, Any]], tabla_excel: dict[str, Any] | None = None,
              ocupacion: tuple | None = None) -> list[dict[str, Any]]:
    """Lo que deja «Para revisar» una cirugía ingresada a mano, cada uno con la acción sugerida.
    [{"tipo": "error" | "duplicado" | "aviso", "texto", "sugerencia", "revisado": bool, "se_puede_dejar": bool}].
    Un error no se puede «dejar como está»: hay que editar la cirugía."""
    v = validar(reg, cirugias_dia, tabla_excel, ocupacion)
    revisados = set(reg.get("revisados") or [])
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


def problemas_excel(fila: dict[str, Any], tabla_excel: dict[str, Any] | None) -> list[str]:
    """Observaciones del lector sobre una fila de la planilla (las mismas de «Revisar en la tabla»), en palabras."""
    try:
        obs = lector.armar_datos(tabla_excel)["observaciones"] if tabla_excel else []
    except lector.ErrorTabla:
        obs = []
    textos = []
    for o in obs:
        if not set(o.get("filas", [])).intersection(fila["filas"]):
            continue
        if o["tipo"] == "hora":
            textos.append(f"La hora «{o['hora_texto']}» se leyó como {o['hora']}, pero la cirugía anterior del "
                          f"mismo pabellón es a las {o['anterior']}.")
        elif o["tipo"] == "hora_no_reconocida":
            textos.append(f"La hora «{o['hora_texto']}» no se reconoció: se trató como turno sin hora.")
        elif o["tipo"] == "sin_equipo":
            textos.append("La cirugía no tiene equipo asignado: nadie recibe aviso por ella.")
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
                 "es_otra": "Es otra cirugía", "borrador": "Borrador", "eliminada": "Eliminada",
                 "revisados": "Problemas revisados"}


def nombre_campo(campo: str) -> str:
    return campo.split(".", 1)[1] if campo.startswith("equipo.") else NOMBRES_CAMPO.get(campo, campo)


def _valor(reg: dict[str, Any], campo: str) -> Any:
    if campo.startswith("equipo."):
        return (reg.get("equipo") or {}).get(campo.split(".", 1)[1], "")
    if campo in ("es_otra", "borrador", "eliminada"):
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
        v = validar(reg, dia["cirugias"], tabla_excel)
        if v["duplicado"] == texto:
            cambios = {"es_otra": [_valor(reg, "es_otra"), True]}
        elif texto in v["avisos"]:
            antes = _valor(reg, "revisados")
            if texto in antes:
                return reg
            # Se descartan las revisiones de problemas que ya no existen (por ejemplo, tras cambiar la hora).
            cambios = {"revisados": [antes, [t for t in antes if t in v["avisos"]] + [texto]]}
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
    if accion in ("crear", "crear_borrador", "duplicar", "recuperar"):
        return {"eliminada": [True, False]}
    return {}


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
        if not prueba.get("eliminada"):
            v = validar(prueba, dia["cirugias"], tabla_excel)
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
        elif campo != "eliminada":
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
        return "Modificó " + (f"{len(e['cambios'])} datos" if len(e.get("cambios", {})) != 1 else "1 dato")
    if accion == "eliminar":
        return "La eliminó"
    if accion == "recuperar":
        return "La recuperó" + (f": {e['nota']}" if e.get("nota") else "")
    if accion == "revisar":
        return "La dejó como está (revisado)" if "es_otra" not in e.get("cambios", {}) else \
            "Marcó que es otra cirugía (no es un duplicado)"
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
    [{"n", "cuando", "quien", "accion", "titulo", "detalle": [str], "deshacer": "si" | "deshecho" | "despues" | "no"}].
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
                                   else _detalle_cambios(e.get("cambios") or {})),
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
            filas.append({"id": f"Fila {c['fila']}", "fila": c["fila"], "pabellon": pab,
                          "especialidad": b.get("seccion") or b.get("especialidad_pab"), "hora": c["inicio"],
                          "hora_texto": c["hora_texto"], "procedimiento": c["procedimiento"], "equipo": equipo_de(e),
                          "origen": "excel", "sin_equipo_asignado": e is None,
                          "filas": [c["fila"], *(range(e["fila"], e["fila_fin"] + 1) if e else [])]})
        for e in b["equipos"]:
            if e["fila"] not in usados:
                filas.append({"id": f"Fila {e['fila']}", "fila": e["fila"], "pabellon": pab,
                              "especialidad": b.get("seccion") or b.get("especialidad_pab"), "hora": None,
                              "hora_texto": "", "procedimiento": None, "equipo": equipo_de(e),
                              "origen": "excel", "sin_equipo_asignado": False,
                              "filas": list(range(e["fila"], e["fila_fin"] + 1))})
    return filas


def estados(cirugias: list[dict[str, Any]], tabla_excel: dict[str, Any] | None = None) -> dict[str, str]:
    """Estado de cada cirugía del día (a mano y de la planilla), calculado de una vez: id -> estado.
    Una fila de la planilla queda «Para revisar» si el lector dejó una observación en sus filas (la misma que
    aparece en «Revisar en la tabla» al enviar); si no, se ve si su equipo está completo."""
    ocupacion = _ocupacion_excel(tabla_excel)
    try:
        observadas = {n for o in lector.armar_datos(tabla_excel)["observaciones"] for n in o.get("filas", [])} if tabla_excel else set()
    except lector.ErrorTabla:
        observadas = set()
    res = {}
    for r in cirugias:
        res[r["id"]] = "eliminada" if r.get("eliminada") else validar(r, cirugias, tabla_excel, ocupacion)["estado"]
    for f in filas_excel(tabla_excel):
        faltan = [c for c in CARGOS_EQUIPO if not _personas(f["equipo"][c])]
        res[f["id"]] = ("para_revisar" if len(faltan) == len(CARGOS_EQUIPO) or f["sin_equipo_asignado"]
                        or observadas.intersection(f["filas"]) else "pendiente" if faltan else "completa")
    return res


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
