"""Lectura de la "tabla quirúrgica" (copiado del proyecto notificador; se mantiene independiente).

Lectura de la "tabla quirúrgica" diaria (formato por bloques, no tabular).

Estructura esperada (columnas A-D):
- Título: "TABLA QUIRÚRGICA <DÍA> <dd> DE <MES> DE <aaaa>" y, al lado, el lugar (ej. "PABELLÓN QX. CENTRAL").
- "PABELLÓN N" en B (y su especialidad en C); barras "PENSIONADO - ..." / "PROGRAMA - ..." en B.
- Cada cirugía parte en una fila con hora estimada en A ("8:00H", "17H", "17.15H", "2H").
  En B vienen paciente, diagnóstico, procedimiento, insumos y cirujanos.
- En C/D, el equipo: "CARGO:" y el nombre abreviado de la persona. Un equipo empieza en
  "ANESTESISTA:" (o cuando un cargo se repite) y cubre las cirugías siguientes del bloque.
- Al final hay secciones de formato libre (turnos de anestesia, recuperación, arco C...): no se importan.

Protección de datos del paciente (Ley 20.584 y Ley 19.628): de cada cirugía solo se conservan el
PROCEDIMIENTO, el CIRUJANO (personal, no paciente) y los INSUMOS (cajas, equipos, materiales). Nombre, RUT,
ficha, edad, diagnóstico e indicaciones clínicas nunca salen de esta función: si la línea de insumos parece
traer datos de salud del paciente (alergias, aislamiento, infecciones…), se omite entera y se avisa.
El Excel original no se guarda en el servidor.
"""
from __future__ import annotations

import io
import re
import unicodedata
from datetime import date, time
from typing import Any

import openpyxl


class ErrorTabla(Exception):
    """Problema con el archivo, con un mensaje entendible para el usuario."""


FORMATO = "tabla_quirurgica"

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
         "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}

# Cargos conocidos (clave normalizada -> nombre para mostrar).
CARGOS = [
    ("anestesista", "Anestesista"),
    ("enfermera", "Enfermera/o"), ("enfermero", "Enfermera/o"),
    ("aux anest", "Auxiliar de anestesia"),
    ("arsenalera", "Arsenalera/o"), ("arsenalero", "Arsenalera/o"),
    ("pabellonera", "Pabellonera/o"), ("pabellonero", "Pabellonera/o"),
    ("aux de servicio", "Auxiliar de servicio"), ("aux servicio", "Auxiliar de servicio"),
    ("tens", "TENS"),
]
# Valores de la columna de nombres que no son personas.
SIN_PERSONA = {"", "por confirmar", "por definir", "empresa externa"}
# Secciones finales de formato libre: desde aquí no se importa.
INICIO_SECCION_FINAL = re.compile(
    r"^(anestesistas? de turno|recuperacion|distribucion|pabellones (prolongados|diferidos)|resonador"
    r"|pensionado y programas|pre ?anestesia)")
# Líneas que identifican al paciente: nunca se conservan.
LINEA_PACIENTE = re.compile(r"\d{1,2}\.?\d{3}\.?\d{3}\s*-\s*[\dkK]|\bficha\b|\banos\b|\bedad\b|\brut\b", re.I)


def normalizar(v: Any) -> str:
    """Minúsculas sin tildes ni signos; '°' cuenta como separador (M°JOSE = M° JOSE)."""
    s = str(v or "").replace("°", " ").replace("º", " ")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def clave_alias(nombre: str) -> str:
    """Clave con que se recuerda la abreviatura de una persona ('DRA. LOPEZ.' = 'Dra. López')."""
    return normalizar(nombre)


def _texto(v: Any) -> str:
    if v is None:
        return ""
    return re.sub(r"\s+", " ", str(v).replace("\xa0", " ")).strip()


def es_tabla_quirurgica(contenido: bytes, extension: str) -> bool:
    if extension not in (".xlsx", ".xlsm"):
        return False
    try:
        ws = openpyxl.load_workbook(io.BytesIO(contenido), read_only=True, data_only=True).worksheets[0]
        for fila in ws.iter_rows(min_row=1, max_row=5, max_col=6, values_only=True):
            if any("tabla quirurgica" in normalizar(v) for v in fila if v is not None):
                return True
    except Exception:  # noqa: BLE001 - si no se puede abrir así, lo intentará el lector general
        return False
    return False


# ---- Interpretación de valores --------------------------------------------------------

def interpretar_hora_tabla(texto: str) -> time | None:
    """'8:00H' -> 08:00, '17H' -> 17:00, '17.15H' -> 17:15.
    Las horas de 1 a 7 son de la tarde ('2H' -> 14:00), según la práctica del pabellón."""
    m = re.fullmatch(r"(\d{1,2})(?:\s*[:.]\s*(\d{2}))?\s*(?:h|hrs?|horas?)?\.?", texto.strip().lower())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if 1 <= h <= 7:
        h += 12
    if h > 23 or mi > 59:
        return None
    return time(h, mi)


def _hora_suelta(texto: str, pm: bool = False) -> time | None:
    m = re.fullmatch(r"(\d{1,2})(?:\s*[:.]\s*(\d{2}))?\s*(?:h|hrs?)?", texto.strip().lower())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if pm and h < 12:
        h += 12
    return time(h, mi) if h <= 23 and mi <= 59 else None


def interpretar_rango(texto: str) -> tuple[time | None, time | None]:
    """Horario parcial entre paréntesis: '17-20' -> (17:00, 20:00); '-1PM' -> (None, 13:00)."""
    t = texto.lower().replace("°°", ":00").replace("hrs", "").replace("h", "").strip()
    pm = "pm" in t
    t = t.replace("pm", "").replace("am", "").strip()
    partes = [p.strip() for p in t.split("-")]
    if len(partes) != 2:
        return None, None
    return (_hora_suelta(partes[0], pm) if partes[0] else None), (_hora_suelta(partes[1], pm) if partes[1] else None)


def interpretar_fecha_titulo(texto: str) -> date | None:
    m = re.search(r"(\d{1,2}) de ([a-z]+) (?:de |del )?(\d{4})", normalizar(texto))
    if not m or m.group(2) not in MESES:
        return None
    try:
        return date(int(m.group(3)), MESES[m.group(2)], int(m.group(1)))
    except ValueError:
        return None


def cargo_de(texto: str) -> str | None:
    """Devuelve el cargo si la celda es una etiqueta de cargo ('ENFERMERA/O:')."""
    n = normalizar(texto)
    if not n:
        return None
    for clave, nombre in CARGOS:
        if n == clave or n.startswith(clave + " ") or n.startswith(clave):
            return nombre
    return None


def separar_personas(texto: str) -> list[dict[str, Any]]:
    """'VANESA M. - FRANCISCA G. (17-20)' -> dos personas; la segunda con horario parcial."""
    personas = []
    for parte in re.split(r"\s+-\s+|\s*/\s*(?=[A-ZÁÉÍÓÚÑ])", texto):
        rango = re.search(r"\(([^)]*)\)", parte)
        inicio = termino = None
        if rango:
            inicio, termino = interpretar_rango(rango.group(1))
        nombre = _texto(re.sub(r"\([^)]*\)", "", parte)).strip(" -")
        if not re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{2}", nombre) or normalizar(nombre) in SIN_PERSONA:
            continue
        personas.append({"nombre": nombre, "inicio": inicio, "termino": termino})
    return personas


def _es_cirujano(linea: str) -> bool:
    return bool(re.match(r"^dra?\b", normalizar(linea)))


# Palabras que delatan datos de salud del paciente en la línea de insumos (texto ya normalizado).
# Ante la duda se omite la línea completa: es preferible escribir los materiales a mano a guardar un dato de salud.
SALUD_PACIENTE = re.compile(
    r"\b(alergi\w*|alergic\w*|aislamiento|aislad[oa]s?|vih|vhb|vhc|hepatitis|tbc|tuberculosis|kpc|sarm|mrsa|"
    r"covid\w*|embarazad\w*|diabet\w*|hipertens\w*|anticoagulad\w*|marcapaso\w*|infeccion\w*|infectad\w*|"
    r"portador\w*|contagi\w*)\b")


def detalle_de(lineas: list[str]) -> tuple[str | None, str | None, bool]:
    """De las líneas de una cirugía: (cirujano, insumos, insumos_omitidos).
    Orden habitual: paciente, diagnóstico, procedimiento, insumos (1 o más líneas), cirujanos.
    Los insumos solo se toman si la estructura es clara (hay línea de paciente); si traen datos del
    paciente se omiten y insumos_omitidos es True."""
    if not lineas or normalizar(lineas[0]).startswith("paciente por informar"):
        return None, None, False
    cirujano = " / ".join(" ".join(x.split()) for x in lineas if _es_cirujano(x)) or None
    if not LINEA_PACIENTE.search(lineas[0]):
        return cirujano, None, False
    resto = [x for x in lineas if not LINEA_PACIENTE.search(x) and not _es_cirujano(x) and "***" not in x]
    insumos = " ".join(" ".join(x.split()) for x in resto[2:]) or None  # [0] diagnóstico, [1] procedimiento
    if insumos and (SALUD_PACIENTE.search(normalizar(insumos)) or LINEA_PACIENTE.search(insumos)):
        return cirujano, None, True
    return cirujano, insumos, False


def procedimiento_de(lineas: list[str]) -> str | None:
    """De las líneas de una cirugía deja SOLO el procedimiento.
    Orden habitual: paciente, diagnóstico, procedimiento, insumos/indicaciones, cirujanos.
    Ante cualquier duda devuelve None (es preferible omitir a mostrar un diagnóstico)."""
    if not lineas:
        return None
    if normalizar(lineas[0]).startswith("paciente por informar"):
        return None
    hubo_paciente = bool(LINEA_PACIENTE.search(lineas[0]))
    resto = [x for x in lineas if not LINEA_PACIENTE.search(x) and not _es_cirujano(x) and "***" not in x]
    if hubo_paciente:
        return resto[1] if len(resto) >= 2 else None  # [0] es el diagnóstico
    return resto[0] if resto else None


# ---- Tabla del día (modelo común) --------------------------------------------------------
#
# El lector trabaja en dos pasos para que el Excel y el ingreso manual compartan las mismas reglas:
#   1. leer_excel(contenido) -> "tabla del día": la estructura de la tabla (pabellones, cirugías,
#      equipos) SIN datos del paciente. De cada cirugía solo queda el procedimiento.
#   2. armar_datos(tabla)    -> participaciones, observaciones, vacantes y pendientes (lo que usan
#      la revisión y los avisos). Aquí viven las reglas; el ingreso manual entrará por este paso.
# extraer(contenido) hace ambos pasos y entrega exactamente lo mismo que antes.
#
# Forma de la tabla del día (todo serializable a JSON; horas como "HH:MM"):
# {"modelo": 1, "fecha": "AAAA-MM-DD", "lugar": str|None, "no_importado": [{fila, texto}],
#  "bloques": [{"pabellon", "especialidad_pab", "seccion",
#               "cirugias": [{"fila", "hora_texto", "inicio", "procedimiento", "cirujano", "insumos"}],
#               "equipos": [{"fila", "fila_fin",
#                            "puestos": [{"fila", "cargo", "texto", "por_confirmar",
#                                         "personas": [{"nombre", "inicio", "termino"}]}]}],
#               "observaciones_lectura": [{"aviso": str, "observacion": dict}]}]}

MODELO = 1
# Las cirugías ingresadas a mano no tienen fila en el Excel: se les da una fila ficticia desde aquí
# (M-001 -> equipo en 100010, cirugía en 100011), para que las correcciones de la app las ubiquen.
FILA_MANUAL = 100000
# Las cirugías de la planilla editadas en la app (E-001) se avisan con sus datos propios, desde aquí.
FILA_EDITADA = 500000


def fila_manual(id_registro: str) -> int:
    prefijo, numero = id_registro.split("-")
    return (FILA_EDITADA if prefijo == "E" else FILA_MANUAL) + int(numero) * 10


def id_de_fila(fila: int) -> str | None:
    """100011 -> 'M-001', 500011 -> 'E-001'; None si la fila es de la planilla Excel."""
    if fila >= FILA_EDITADA:
        return f"E-{(fila - FILA_EDITADA) // 10:03d}"
    return f"M-{(fila - FILA_MANUAL) // 10:03d}" if fila >= FILA_MANUAL else None


def _hhmm(t: time | None) -> str | None:
    return t.strftime("%H:%M") if t else None


def _a_hora(texto: str | None) -> time | None:
    return time.fromisoformat(texto) if texto else None


def leer_excel(contenido: bytes) -> dict[str, Any]:
    """Paso 1: lee el Excel y devuelve la tabla del día, sin datos del paciente."""
    try:
        ws = openpyxl.load_workbook(io.BytesIO(contenido), data_only=True).worksheets[0]
    except Exception as e:  # noqa: BLE001
        raise ErrorTabla(f"No se pudo abrir la tabla quirúrgica ({e.__class__.__name__}). ¿Está dañada o protegida?") from e

    fecha: date | None = None
    lugar: str | None = None
    bloques: list[dict[str, Any]] = []
    no_importado: list[dict[str, Any]] = []

    pabellon = especialidad_pab = seccion = None
    cirugias: list[dict[str, Any]] = []      # con sus líneas de texto mientras se lee el bloque
    equipos: list[dict[str, Any]] = []
    obs_lectura: list[dict[str, Any]] = []   # observaciones que se detectan fila a fila

    def cerrar_bloque() -> None:
        """Guarda el bloque leído (pabellón o sección) y deja de cada cirugía SOLO procedimiento, cirujano e insumos."""
        if cirugias or equipos or obs_lectura:
            leidas = []
            for c in cirugias:
                cirujano, insumos, omitidos = detalle_de(c["lineas"])
                if omitidos:
                    obs_lectura.append({
                        "aviso": f"Fila {c['fila']}: la línea de insumos parece traer datos del paciente; no se guardó.",
                        "observacion": {"tipo": "insumos_omitidos", "filas": [c["fila"]], "pabellon": pabellon,
                                        "hora_texto": c["hora_texto"], "personas": []}})
                leidas.append({"fila": c["fila"], "hora_texto": c["hora_texto"], "inicio": _hhmm(c["inicio"]),
                               "procedimiento": procedimiento_de(c["lineas"]), "cirujano": cirujano, "insumos": insumos})
            bloques.append({
                "pabellon": pabellon, "especialidad_pab": especialidad_pab, "seccion": seccion,
                "cirugias": leidas,
                "equipos": [{"fila": e["fila"], "fila_fin": e["fila_fin"], "puestos": e["puestos"]} for e in equipos],
                "observaciones_lectura": list(obs_lectura),
            })
        cirugias.clear()
        equipos.clear()
        obs_lectura.clear()

    seccion_final = False
    for fila in ws.iter_rows(min_row=1, max_col=4):
        n = fila[0].row
        a, b, c, d = (_texto(x.value) for x in fila[:4]) if len(fila) >= 4 else ("", "", "", "")
        if not (a or b or c or d):
            continue
        nb = normalizar(b)

        if fecha is None and "tabla quirurgica" in nb:
            fecha = interpretar_fecha_titulo(b)
            lugar = c or None
            continue
        if seccion_final or (pabellon and INICIO_SECCION_FINAL.match(nb) and not a):
            if not seccion_final:
                cerrar_bloque()
                seccion_final = True
            texto = " | ".join(x for x in (b, c, d) if x)
            if LINEA_PACIENTE.search(texto):
                texto = "[línea con datos de paciente omitida]"
            no_importado.append({"fila": n, "texto": texto})
            continue
        if re.match(r"^pabellon (n )?\d+", nb) and not a:
            cerrar_bloque()
            pabellon = "Pabellón " + re.search(r"\d+", nb).group(0)
            especialidad_pab, seccion = (c or None), None
            continue
        if re.match(r"^(pensionado|programa)\b", nb) and not a and not c:
            cerrar_bloque()
            seccion = b
            continue
        if pabellon is None:
            continue  # antes del primer pabellón solo hay encabezados

        if a:
            inicio = interpretar_hora_tabla(a)
            if inicio is None:
                obs_lectura.append({
                    "aviso": f"Fila {n}: hora '{a}' no reconocida; se trató como cirugía sin hora.",
                    "observacion": {"tipo": "hora_no_reconocida", "filas": [n], "pabellon": pabellon,
                                    "hora_texto": a, "personas": []}})
            cirugias.append({"fila": n, "hora_texto": a, "inicio": inicio, "lineas": [b] if b else []})
        elif b and cirugias and not (":" in b and cargo_de(b.split(":")[0])):
            cirugias[-1]["lineas"].append(b)  # líneas "CARGO: NOMBRE" en B no son parte de la cirugía

        cargo = cargo_de(c)
        if cargo:
            actual = equipos[-1] if equipos else None
            if actual is None or cargo == "Anestesista" or cargo in actual["cargos"]:
                actual = {"fila": n, "fila_fin": n, "puestos": [], "cargos": set()}
                equipos.append(actual)
            actual["cargos"].add(cargo)
            actual["fila_fin"] = n
            actual["puestos"].append({
                "fila": n, "cargo": cargo, "texto": d,
                "por_confirmar": normalizar(d) in ("por confirmar", "por definir"),
                "personas": [{**p, "inicio": _hhmm(p["inicio"]), "termino": _hhmm(p["termino"])}
                             for p in separar_personas(d)]})
            # En urgencias la columna B repite "CARGO: NOMBRE"; si no coincide con D, manda D.
            mb = re.match(r"^\s*([^:]+):\s*(.+)$", b)
            if mb and cargo_de(mb.group(1)) == cargo and d and normalizar(mb.group(2)) != normalizar(d):
                obs_lectura.append({
                    "aviso": f"Fila {n}: la columna B dice '{_texto(mb.group(2))}' como {cargo.lower()}, pero la "
                             f"columna D dice '{d}'. Se usó la columna D.",
                    "observacion": {"tipo": "columnas", "filas": [n], "pabellon": pabellon, "cargo": cargo,
                                    "en_b": _texto(mb.group(2)), "en_d": d,
                                    "personas": [p["nombre"] for p in separar_personas(d)]}})
    if not seccion_final:
        cerrar_bloque()

    if fecha is None:
        raise ErrorTabla("No se encontró la fecha en el título de la tabla quirúrgica "
                           "(se espera, por ejemplo, 'TABLA QUIRÚRGICA MARTES 15 DE DICIEMBRE DE 2026').")
    return {"modelo": MODELO, "fecha": fecha.isoformat(), "lugar": lugar, "bloques": bloques,
            "no_importado": no_importado}


def armar_datos(tabla: dict[str, Any]) -> dict[str, Any]:
    """Paso 2: aplica las reglas a la tabla del día y arma lo que usan la revisión y los avisos."""
    participaciones: list[dict[str, Any]] = []
    avisos: list[str] = []
    # Lo mismo que "avisos", pero ordenado (tipo, filas, pabellón, personas) para mostrarlo agrupado.
    observaciones: list[dict[str, Any]] = []
    # Cargos "por confirmar": dónde participaría quien se asigne (horas, pabellón, procedimiento), sin nombre.
    vacantes: list[dict[str, Any]] = []
    pendientes: list[dict[str, Any]] = []

    for bloque in tabla["bloques"]:
        pabellon, especialidad_pab, seccion = bloque["pabellon"], bloque["especialidad_pab"], bloque["seccion"]
        especialidad = seccion or especialidad_pab
        for o in bloque.get("observaciones_lectura", []):
            avisos.append(o["aviso"])
            observaciones.append(o["observacion"])

        # Miembros y vacantes de cada equipo, a partir de sus puestos (cargo + persona/s).
        equipos = []
        for e in bloque["equipos"]:
            miembros, vac = [], []
            for p in e["puestos"]:
                if p["por_confirmar"]:
                    pendientes.append({"fila": p["fila"], "cargo": p["cargo"], "pabellon": pabellon, "texto": p["texto"]})
                    vac.append({"fila": p["fila"], "cargo": p["cargo"]})
                for persona in p["personas"]:
                    miembros.append({"fila": p["fila"], "cargo": p["cargo"], "nombre": persona["nombre"],
                                     "inicio": _a_hora(persona["inicio"]), "termino": _a_hora(persona["termino"])})
            equipos.append({"fila": e["fila"], "fila_fin": e["fila_fin"], "miembros": miembros, "vacantes": vac,
                            "usado": False})

        # Cada cirugía usa el último equipo que empieza en su fila o antes.
        anterior: time | None = None
        for c in bloque["cirugias"]:
            inicio_c = _a_hora(c["inicio"])
            equipo = None
            for e in equipos:
                if e["fila"] <= c["fila"]:
                    equipo = e
            if inicio_c and anterior and inicio_c < anterior:
                avisos.append(f"Fila {c['fila']}: la hora '{c['hora_texto']}' ({inicio_c:%H:%M}) es anterior a la "
                              f"cirugía previa del bloque ({anterior:%H:%M}). Revise la hora en la tabla.")
                observaciones.append({"tipo": "hora", "filas": [c["fila"]], "pabellon": pabellon,
                                      "hora_texto": c["hora_texto"], "hora": f"{inicio_c:%H:%M}",
                                      "anterior": f"{anterior:%H:%M}", "procedimiento": c["procedimiento"],
                                      "personas": [m["nombre"] for m in (equipo or {}).get("miembros", [])]})
            anterior = inicio_c or anterior
            if equipo is None:
                avisos.append(f"Fila {c['fila']}: cirugía de las {c['hora_texto']} en {pabellon or 'pabellón sin nombre'} "
                              "sin equipo asignado.")
                observaciones.append({"tipo": "sin_equipo", "filas": [c["fila"]], "pabellon": pabellon,
                                      "hora_texto": c["hora_texto"], "procedimiento": c["procedimiento"],
                                      "personas": []})
                continue
            equipo["usado"] = True
            for v in equipo["vacantes"]:
                vacantes.append({**v, "pabellon": pabellon, "especialidad": especialidad, "inicio": inicio_c,
                                 "termino": None, "hora_texto": c["hora_texto"],
                                 "procedimiento": c["procedimiento"], "sin_hora": inicio_c is None,
                                 "cirujano": c.get("cirujano"), "insumos": c.get("insumos"),
                                 "fila_cirugia": c["fila"], "hora_de_cirugia": True})
            for m in equipo["miembros"]:
                participaciones.append({**m, "pabellon": pabellon, "especialidad": especialidad,
                                        "inicio": m["inicio"] or inicio_c, "termino": m["termino"],
                                        "hora_texto": c["hora_texto"], "procedimiento": c["procedimiento"],
                                        "cirujano": c.get("cirujano"), "insumos": c.get("insumos"),
                                        "sin_hora": inicio_c is None,
                                        # Para poder corregir la hora de esa cirugía desde la app:
                                        "fila_cirugia": c["fila"], "hora_de_cirugia": m["inicio"] is None})
        for e in equipos:
            if e["usado"]:
                continue
            # Equipo sin cirugía con hora (ej. pabellón de urgencia): usa el horario configurable.
            esperado = "urgencia" in normalizar(f"{especialidad_pab} {seccion}")
            if not esperado:
                avisos.append(f"Filas {e['fila']}–{e['fila_fin']}: equipo sin cirugía con hora en {pabellon}; "
                              "se usó el horario de turno sin hora.")
                observaciones.append({"tipo": "equipo_sin_cirugia", "filas": list(range(e["fila"], e["fila_fin"] + 1)),
                                      "pabellon": pabellon, "personas": [m["nombre"] for m in e["miembros"]]})
            for v in e["vacantes"]:
                vacantes.append({**v, "pabellon": pabellon, "especialidad": especialidad, "inicio": None,
                                 "termino": None, "hora_texto": None, "procedimiento": None, "sin_hora": True,
                                 "fila_cirugia": None, "hora_de_cirugia": False})
            for m in e["miembros"]:
                participaciones.append({**m, "pabellon": pabellon, "especialidad": especialidad, "inicio": m["inicio"],
                                        "termino": m["termino"], "hora_texto": None, "procedimiento": None,
                                        "sin_hora": True})

    if not participaciones:
        raise ErrorTabla("La tabla quirúrgica no tiene equipos reconocibles (columnas C y D con cargo y nombre).")

    return {
        "formato": FORMATO, "fecha": tabla["fecha"], "lugar": tabla["lugar"],
        "participaciones": [{**p, "inicio": _hhmm(p["inicio"]), "termino": _hhmm(p["termino"])} for p in participaciones],
        "avisos": avisos, "observaciones": observaciones, "pendientes": pendientes,
        "no_importado": tabla["no_importado"],
        "vacantes": [{**v, "inicio": _hhmm(v["inicio"])} for v in vacantes],
    }


def extraer(contenido: bytes) -> dict[str, Any]:
    """Lee la tabla y devuelve SOLO datos del personal (ver docstring del módulo).
    Es la suma de los dos pasos: leer_excel (estructura) + armar_datos (reglas)."""
    return armar_datos(leer_excel(contenido))
