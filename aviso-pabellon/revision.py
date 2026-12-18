"""Lo que hay que revisar en la tabla, agrupado y en palabras simples, y la parte final ordenada.

Solo presenta datos que el lector ya extrajo (nunca datos de pacientes). La única función que cambia
algo es aplicar_correcciones: usa la hora que el usuario corrigió en la app para los correos.
"""
from __future__ import annotations

import copy
import re
from typing import Any

import lector

# Orden e íconos de los grupos. "informativo": no requiere acción.
GRUPOS = [
    ("hora", "🕐", "Horas que no calzan", False),
    ("columnas", "🔀", "Nombres cruzados entre las columnas B y D", False),
    ("sin_pareja", "🧩", "Equipo o cirugía sin pareja", False),
    ("hora_no_reconocida", "❓", "Horas no reconocidas", False),
    ("insumos_omitidos", "🩺", "Insumos con posibles datos del paciente", False),
    ("por_confirmar", "⏳", "Cargos por confirmar", True),
]


def nombre_bonito(nombre: str) -> str:
    """'CRISTINA V.' -> 'Cristina V.'"""
    return " ".join(p[:1].upper() + p[1:].lower() for p in nombre.split())


def _frase(texto: str | None) -> str:
    texto = (texto or "").strip()
    return texto[:1].upper() + texto[1:].lower() if texto else ""


def _filas(filas: list[int]) -> str:
    if lector.id_de_fila(filas[0]):  # cirugía de la app: no tiene fila en el Excel
        id_registro = lector.id_de_fila(filas[0])
        return f"{'Editada en la app' if id_registro.startswith('E-') else 'Ingresada a mano'} ({id_registro})"
    return f"Fila {filas[0]}" if len(filas) == 1 else f"Filas {filas[0]}–{filas[-1]}"


def _titulo(o: dict[str, Any], con_procedimiento: bool = True) -> str:
    partes = [_filas(o["filas"]), o.get("pabellon") or ""]
    if con_procedimiento and o.get("procedimiento"):
        partes.append(_frase(o["procedimiento"]))
    return " · ".join(p for p in partes if p)


def _punto(texto: str) -> str:
    """Termina en un solo punto (los nombres abreviados ya traen uno: 'Paula R.')."""
    return texto if texto.endswith(".") else texto + "."


def _item(grupo: str, titulo: str, detalle: str, accion: str, personas: list[str] | None = None,
          **extra: Any) -> dict[str, Any]:
    return {"grupo": grupo, "titulo": titulo, "detalle": _punto(detalle), "accion": _punto(accion),
            "personas": [nombre_bonito(p) for p in (personas or [])], **extra}


def _cruzadas(obs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Une en un solo caso dos filas seguidas donde B y D tienen los mismos nombres intercambiados."""
    obs = sorted(obs, key=lambda o: o["filas"][0])
    items, i = [], 0
    norm = lector.normalizar
    while i < len(obs):
        a = obs[i]
        b = obs[i + 1] if i + 1 < len(obs) else None
        if (b and b["pabellon"] == a["pabellon"] and b["filas"][0] == a["filas"][0] + 1
                and norm(a["en_b"]) == norm(b["en_d"]) and norm(b["en_b"]) == norm(a["en_d"])):
            items.append(_item(
                "columnas", f"Filas {a['filas'][0]}–{b['filas'][0]} · {a['pabellon']}",
                f"En la columna B, {nombre_bonito(a['en_b'])} aparece como {a['cargo'].lower()} y "
                f"{nombre_bonito(b['en_b'])} como {b['cargo'].lower()}; en la columna D es al revés.",
                f"Se usó la columna D: {a['cargo'].lower()} = {nombre_bonito(a['en_d'])}, "
                f"{b['cargo'].lower()} = {nombre_bonito(b['en_d'])}",
                a["personas"] + b["personas"], filas_cruzadas=[a["filas"][0], b["filas"][0]],
                opcion_d=f"{a['cargo'].lower()} = {nombre_bonito(a['en_d'])}, {b['cargo'].lower()} = {nombre_bonito(b['en_d'])}",
                opcion_b=f"{a['cargo'].lower()} = {nombre_bonito(a['en_b'])}, {b['cargo'].lower()} = {nombre_bonito(b['en_b'])}"))
            i += 2
            continue
        items.append(_item("columnas", _titulo(a),
                           f"La columna B dice {nombre_bonito(a['en_b'])} como {a['cargo'].lower()}, "
                           f"pero la columna D dice {nombre_bonito(a['en_d'])}.",
                           f"Se usó la columna D ({nombre_bonito(a['en_d'])}).", a["personas"],
                           filas_cruzadas=[a["filas"][0]],
                           opcion_d=f"{a['cargo'].lower()} = {nombre_bonito(a['en_d'])}",
                           opcion_b=f"{a['cargo'].lower()} = {nombre_bonito(a['en_b'])}"))
        i += 1
    return items


def agrupar(datos: dict[str, Any]) -> list[dict[str, Any]]:
    """Grupos con sus casos: [{clave, icono, nombre, informativo, items: [...]}], solo los que tienen casos."""
    obs = datos.get("observaciones", [])
    items: list[dict[str, Any]] = []
    for o in obs:
        if o["tipo"] == "hora":
            items.append(_item("hora", _titulo(o),
                               f"La hora «{o['hora_texto']}» se leyó como {o['hora']}, pero la cirugía anterior "
                               f"del mismo pabellón es a las {o['anterior']}.",
                               f"Se usó {o['hora']}.", o["personas"], fila_hora=o["filas"][0], hora=o["hora"]))
        elif o["tipo"] == "equipo_sin_cirugia":
            items.append(_item("sin_pareja", _titulo(o), "Hay un equipo sin una cirugía con hora.",
                               "Se les avisa con el horario de turno sin hora.", o["personas"]))
        elif o["tipo"] == "sin_equipo":
            pista = next((x for x in obs if x["tipo"] == "equipo_sin_cirugia" and x["pabellon"] == o["pabellon"]), None)
            items.append(_item("sin_pareja", _titulo(o),
                               f"La cirugía de las «{o['hora_texto']}» no tiene equipo asignado."
                               + (f" Puede que el equipo de las {_filas(pista['filas']).lower()} sea el de esta cirugía."
                                  if pista else ""),
                               "Nadie recibe aviso por esta cirugía."))
        elif o["tipo"] == "hora_no_reconocida":
            items.append(_item("hora_no_reconocida", _titulo(o), f"No se entendió la hora «{o['hora_texto']}».",
                               "Se trató como cirugía sin hora (horario de turno)."))
        elif o["tipo"] == "insumos_omitidos":
            items.append(_item("insumos_omitidos", _titulo(o),
                               "La línea de insumos parece traer datos de salud del paciente (alergia, aislamiento…).",
                               "No se guardó ni se envía. Si hace falta, escriba solo los materiales en "
                               "«Ingreso de información» (ej.: «Insumos libres de látex»)."))
    items += _cruzadas([o for o in obs if o["tipo"] == "columnas"])
    for p in datos.get("pendientes", []):
        items.append(_item("por_confirmar", f"{_filas([p['fila']])} · {p['pabellon']}",
                           f"{p['cargo']}: {p['texto'].lower()}.", "No hay a quién avisar.", fila_vacante=p["fila"]))
    grupos = []
    for clave, icono, nombre, informativo in GRUPOS:
        del_grupo = [x for x in items if x["grupo"] == clave]
        if del_grupo:
            grupos.append({"clave": clave, "icono": icono, "nombre": nombre, "informativo": informativo,
                           "items": del_grupo})
    return grupos


def interpretar_correccion(texto: str) -> str | None:
    """'18:00', '18', '6H' -> '18:00'. None si no es una hora."""
    t = lector.interpretar_hora_tabla(texto or "")
    return t.strftime("%H:%M") if t else None


def aplicar_correcciones(datos: dict[str, Any], horas: dict[int, str] | None = None,
                         usar_b: set[int] | None = None, asignados: dict[int, str] | None = None) -> dict[str, Any]:
    """Copia de los datos con lo que el usuario corrigió en la app (el original no se toca):
    - horas: fila de la cirugía -> 'HH:MM'. Solo a quien tomaba la hora de esa cirugía (no a quien tiene
      un horario propio, ej. '(17-20)').
    - usar_b: filas con nombres cruzados en las que vale la columna B en vez de la D.
    - asignados: fila de un cargo «por confirmar» -> nombre de quien lo cubre (participa en ese equipo)."""
    if not (horas or usar_b or asignados):
        return datos
    nuevos = copy.deepcopy(datos)
    partes = nuevos["participaciones"]
    if usar_b:
        b_por_fila = {o["filas"][0]: o["en_b"] for o in datos.get("observaciones", []) if o["tipo"] == "columnas"}
        cambiadas = []
        for fila in usar_b:
            de_fila = [p for p in partes if p["fila"] == fila]
            if fila not in b_por_fila or not de_fila:
                continue
            # Una participación por cirugía, ahora con la(s) persona(s) de la columna B.
            por_cirugia = {p.get("fila_cirugia"): p for p in de_fila}
            for base in por_cirugia.values():
                for persona in lector.separar_personas(b_por_fila[fila]):
                    nueva = {**base, "nombre": persona["nombre"]}
                    if persona["inicio"] or persona["termino"]:
                        nueva.update(inicio=persona["inicio"].strftime("%H:%M") if persona["inicio"] else base["inicio"],
                                     termino=persona["termino"].strftime("%H:%M") if persona["termino"] else None)
                    cambiadas.append(nueva)
            partes[:] = [p for p in partes if p["fila"] != fila]
        partes += cambiadas
    for fila, nombre in (asignados or {}).items():
        nombre = " ".join(nombre.split()).upper()
        if nombre:
            partes += [{**v, "nombre": nombre} for v in datos.get("vacantes", []) if v["fila"] == fila]
    for p in partes:
        hora = (horas or {}).get(p.get("fila_cirugia"))
        if hora and p.get("hora_de_cirugia"):
            p["inicio"], p["sin_hora"] = hora, False
    return nuevos


# ---- Parte final de la tabla ----------------------------------------------------------

def _limpiar_valor(v: str) -> str:
    v = v.strip()
    if not v or set(v) <= set("/-—. "):
        return "(sin asignar)"
    v = nombre_bonito(v)
    v = re.sub(r"(\d{1,2})\s*°°", lambda m: f"{int(m.group(1)):02d}:00", v)
    v = re.sub(r"\(\s*-\s*(\d{1,2})\s*pm\s*\)", lambda m: f"(hasta las {int(m.group(1)) % 12 + 12}:00)", v, flags=re.I)
    v = re.sub(r"\((\d{1,2})\s*-\s*(\d{1,2})\)", lambda m: f"({int(m.group(1))}:00–{int(m.group(2))}:00)", v)
    return ", ".join(x.strip() for x in re.split(r"\s+-\s+", v) if x.strip())


def _solo_horario(v: str) -> bool:
    return bool(re.fullmatch(r"\(?[\d°:\s\-–hH]+\)?", v.strip()))


def _rotulo(texto: str, es_cargo: bool = False) -> str:
    """'ENFERMERA/O DIFERIDO: (11°° - 20°°)' -> 'Enfermera/o diferido (11:00–20:00)'; 'AUX. DE SERVICIO:' -> cargo."""
    texto = texto.strip()
    m = re.match(r"^(.*?):?\s*\((.*)\)\s*$", texto)
    if m:
        horas = [f"{int(h):02d}:00" for h in re.findall(r"(\d{1,2})\s*(?:°°|:00|h)?", m.group(2))]
        return f"{_frase(m.group(1))} ({'–'.join(horas)})" if horas else _frase(m.group(1))
    texto = texto.rstrip(":").strip()
    if es_cargo and lector.cargo_de(texto + ":"):
        return lector.cargo_de(texto + ":")           # nombre del cargo completo y con mayúscula inicial
    if texto.upper() == texto and len(texto) <= 5:   # siglas: TENS
        return texto
    return _frase(texto)


def ordenar_parte_final(no_importado: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Secciones [{titulo, lineas: [{rotulo, valor}]}] a partir de las filas de la parte final."""
    secciones: list[dict[str, Any]] = []
    for fila in no_importado:
        texto = fila["texto"]
        if "|" not in texto and lector.INICIO_SECCION_FINAL.match(lector.normalizar(texto)):
            secciones.append({"titulo": _frase(texto), "lineas": [], "filas": [fila["fila"]]})
            continue
        if not secciones:
            secciones.append({"titulo": "Parte final", "lineas": [], "filas": []})
        sec = secciones[-1]
        sec["filas"].append(fila["fila"])
        if texto.startswith("["):  # línea con datos de paciente omitida
            continue
        descriptor, cargo_pendiente = None, None
        for parte in [p.strip() for p in texto.split(" | ")]:
            if parte.endswith(":"):                      # "ENFERMERA/O:" -> el valor viene en la siguiente celda
                cargo_pendiente = parte
            elif ":" in parte and not _solo_horario(parte.split(":", 1)[1]) and lector.cargo_de(parte.split(":", 1)[0] + ":"):
                cargo, valor = parte.split(":", 1)       # "TENS: MAIRA Z. - CAMILA Y."
                sec["lineas"].append({"rotulo": _rotulo(cargo, es_cargo=True), "valor": _limpiar_valor(valor)})
            elif cargo_pendiente:
                rot = _rotulo(cargo_pendiente, es_cargo=True)
                if descriptor:
                    rot = descriptor if lector.normalizar(descriptor).startswith(lector.normalizar(rot).split("/")[0]) \
                        else f"{descriptor} · {rot}"
                sec["lineas"].append({"rotulo": rot, "valor": _limpiar_valor(parte)})
                cargo_pendiente = descriptor = None
            elif descriptor is None and not sec["lineas"] and "|" not in texto and len(texto.split(" - ")) > 1:
                sec["lineas"].append({"rotulo": "", "valor": _limpiar_valor(parte)})   # solo nombres
            else:
                descriptor = _rotulo(parte)               # "ENFERMERA/O TURNO", "PABELLÓN 1 AL 9"
        if cargo_pendiente:                              # cargo sin nombre
            sec["lineas"].append({"rotulo": descriptor or _rotulo(cargo_pendiente, es_cargo=True), "valor": "(sin asignar)"})
    return secciones
