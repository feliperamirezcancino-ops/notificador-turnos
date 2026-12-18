"""Pestaña «Ingreso de información»: crear y administrar las cirugías del día.

Tres vistas:
- «Cirugías del día»: resumen que filtra, buscador, filtro por pabellón, orden y tabla (o vista «Por pabellón»)
  con las cirugías ingresadas a mano y las de la planilla Excel guardada (que también se pueden editar). Selección múltiple para editar,
  duplicar, exportar a Excel, eliminar (con confirmación en la misma pantalla) y recuperar.
  Al marcar una sola fila aparece su detalle: problemas (con «Dejar como está (revisado)»), equipo e
  historial con «Deshacer» por cambio.
- «Nueva cirugía»: formulario. También se usa para editar una cirugía ingresada a mano.
- «Agregar varias»: pegar filas copiadas desde una planilla, con vista previa por fila.

Lo que se guarda pasa por las mismas reglas que la planilla Excel y aparece en «Enviar avisos».
Las reglas y el guardado están en tabla_dia.py; aquí solo está la pantalla.
"""
from __future__ import annotations

import copy
import io
import re
import zlib
from datetime import date, time
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

import lector
import tabla_dia

CARGOS = tabla_dia.CARGOS_EQUIPO
ESPECIALIDADES = ["URGENCIA", "CIRUGÍA GENERAL", "TRAUMATOLOGÍA", "UROLOGÍA", "GINECOLOGÍA", "OBSTETRICIA",
                  "CIRUGÍA VASCULAR", "NEUROCIRUGÍA", "CIRUGÍA DIGESTIVA", "COLOPROCTOLOGÍA", "CIRUGÍA DE TÓRAX",
                  "CIRUGÍA CARDIACA"]
CAMPOS = (["ing_pab", "ing_esp", "ing_hora", "ing_proc", "ing_ciru", "ing_insumos", "ing_es_otra"]
          + [f"ing_eq_{i}" for i in range(len(CARGOS))])
VISTAS = ["tabla", "resumen", "nueva", "varias"]
# Indicadores del resumen: al elegir uno se filtra la tabla.
FILTROS = {"total": "Total", "completa": "🟢 Completas", "pendiente": "🟠 Pendientes",
           "para_revisar": "🔴 Para revisar", "excel": "📄 Desde Excel", "manual": "✍️ A mano",
           "borrador": "⚪ Borradores", "eliminada": "🗑️ Eliminadas"}
ORDENES = ["Pabellón y hora", "Hora", "Estado", "Última modificación"]
ORDEN_ESTADO = {"para_revisar": 0, "pendiente": 1, "borrador": 2, "completa": 3, "eliminada": 4}


def _fecha() -> str:
    return st.session_state["ing_fecha"].isoformat()


def _fecha_corta(fecha: str) -> str:
    return date.fromisoformat(fecha).strftime("%d-%m-%Y")


def _plural(n: int, palabra: str, plural: str | None = None) -> str:
    return f"{n} {palabra if n == 1 else (plural or palabra + 's')}"


def _registro_del_formulario() -> dict[str, Any]:
    ss = st.session_state
    hora: time | None = ss.get("ing_hora")
    return tabla_dia.normalizar_registro({
        "pabellon": ss.get("ing_pab"), "especialidad": ss.get("ing_esp"),
        "hora": hora.strftime("%H:%M") if hora else None, "procedimiento": ss.get("ing_proc"),
        "cirujano": ss.get("ing_ciru"), "insumos": ss.get("ing_insumos"),
        "equipo": {c: ss.get(f"ing_eq_{i}") for i, c in enumerate(CARGOS)}, "es_otra": ss.get("ing_es_otra")})


def _limpiar(campos: list[str]) -> None:
    for k in campos:
        st.session_state[k] = False if k == "ing_es_otra" else None


def _terminar_edicion() -> None:
    st.session_state.pop("ing_editando", None)
    _limpiar(CAMPOS)


# ---- Acciones (se ejecutan antes de redibujar la pantalla) -----------------------------------

def _guardar(como: str, carpeta: Path, excel: dict | None, desde: str) -> None:
    """como: 'guardar' | 'otra' (guardar y crear otra) | 'borrador'."""
    ss = st.session_state
    datos = {**_registro_del_formulario(), "borrador": como == "borrador"}
    try:
        reg = tabla_dia.crear(carpeta, _fecha(), datos, ss.get("ing_quien"), desde, excel)
    except tabla_dia.ErrorTablaDia as e:
        ss["ing_msg"] = ("error", str(e))
        return
    ss["ing_msg"] = ("ok", f"Cirugía {reg['id']} guardada como borrador: no genera avisos hasta completarla."
                     if reg["borrador"] else
                     f"Cirugía {reg['id']} guardada. Ya aparece en «Enviar avisos» para el {_fecha_corta(_fecha())}.")
    if como == "otra":
        _limpiar(["ing_hora", "ing_proc", "ing_ciru", "ing_insumos", "ing_es_otra"])  # se mantienen pabellón, especialidad y equipo
    else:
        _limpiar(CAMPOS)


def _abrir_edicion(reg: dict[str, Any]) -> None:
    """Carga una cirugía ingresada a mano en el formulario para editarla."""
    ss = st.session_state
    ss["ing_pab"] = reg.get("pabellon") if reg.get("pabellon") in tabla_dia.PABELLONES else None
    ss["ing_esp"] = reg.get("especialidad")
    ss["ing_hora"] = time.fromisoformat(reg["hora"]) if reg.get("hora") else None
    ss["ing_proc"] = reg.get("procedimiento")
    ss["ing_ciru"] = reg.get("cirujano")
    ss["ing_insumos"] = reg.get("insumos")
    ss["ing_es_otra"] = bool(reg.get("es_otra"))
    for i, c in enumerate(CARGOS):
        ss[f"ing_eq_{i}"] = (reg.get("equipo") or {}).get(c) or None
    # Se guarda cómo estaba al abrirla: si otra persona la cambia entretanto, no se pisan sus cambios.
    ss["ing_editando"] = {"id": reg["id"], "fecha": _fecha(), "antes": copy.deepcopy(reg)}
    ss["ing_vista"] = "nueva"


def _guardar_edicion(borrador: bool, carpeta: Path, excel: dict | None, desde: str) -> None:
    ss = st.session_state
    ed = ss.get("ing_editando")
    if not ed:
        return
    datos = {**_registro_del_formulario(), "borrador": borrador}
    try:
        reg, cambios = tabla_dia.modificar(carpeta, _fecha(), ed["id"], datos, ss.get("ing_quien"), desde, excel,
                                           antes=ed["antes"])
    except tabla_dia.ErrorTablaDia as e:
        ss["ing_msg"] = ("error", str(e))
        return
    if not cambios:
        ss["ing_msg"] = ("info", f"No había cambios que guardar en {reg['id']}.")
    else:
        n_datos = len([c for c in cambios if c != "editada"])  # «editada» es una marca interna, no un dato
        ss["ing_msg"] = ("ok", f"Cambios guardados en {reg['id']} ({_plural(n_datos, 'dato')}). "
                         + ("Sigue como borrador: no genera avisos." if reg["borrador"]
                            else "Ya se refleja en «Enviar avisos»."))
    _terminar_edicion()
    ss["ing_vista"] = "tabla"


def _cancelar_edicion() -> None:
    _terminar_edicion()
    st.session_state["ing_vista"] = "tabla"


def _copiar_equipo(carpeta: Path, excel: dict | None) -> None:
    """Copia el equipo de la última cirugía de ese pabellón (a mano o de la planilla del mismo día)."""
    ss = st.session_state
    pab = ss.get("ing_pab")
    editando = (ss.get("ing_editando") or {}).get("id")
    equipo = None
    for r in reversed(tabla_dia.leer_dia(carpeta, _fecha())["cirugias"]):
        if (r.get("pabellon") == pab and not r.get("eliminada") and r["id"] != editando
                and any(r["equipo"].values())):
            equipo = r["equipo"]
            break
    if equipo is None and excel:
        for b in reversed(excel["bloques"]):
            if b["pabellon"] == f"Pabellón {pab}" and b["equipos"]:
                equipo = {p["cargo"]: p["texto"].upper() for p in b["equipos"][-1]["puestos"]}
                break
    if equipo is None:
        ss["ing_msg"] = ("info", f"No hay otra cirugía con equipo en el Pabellón {pab} para este día.")
        return
    for i, c in enumerate(CARGOS):
        ss[f"ing_eq_{i}"] = equipo.get(c) or None
    ss["ing_msg"] = ("info", f"Se copió el equipo de la cirugía anterior del Pabellón {pab}. Revíselo.")


def _duplicar(carpeta: Path, filas: list[dict[str, Any]], desde: str) -> None:
    ss = st.session_state
    try:
        copias = tabla_dia.duplicar(carpeta, _fecha(), [f["registro"] for f in filas], ss.get("ing_quien"), desde)
    except tabla_dia.ErrorTablaDia as e:
        ss["ing_msg"] = ("error", str(e))
        return
    ss["ing_msg"] = ("ok", f"Se {'creó' if len(copias) == 1 else 'crearon'} {_plural(len(copias), 'copia')} como borrador "
                     f"({', '.join(c['id'] for c in copias)}). Para que generen avisos, edítelas (otra hora u otro "
                     "pabellón) y presione «Guardar cambios».")
    ss["ing_filtro"] = "borrador"  # para que se vean las copias recién creadas


def _eliminar(carpeta: Path, ids: list[str], desde: str) -> None:
    ss = st.session_state
    try:
        hechas = tabla_dia.eliminar(carpeta, _fecha(), ids, ss.get("ing_quien"), desde)
    except tabla_dia.ErrorTablaDia as e:
        ss["ing_msg"] = ("error", str(e))  # se mantiene la confirmación abierta (por ejemplo, falta el nombre)
        return
    ss.pop("ing_confirmar", None)
    ss["ing_msg"] = ("ok", f"{'Se eliminó' if len(hechas) == 1 else 'Se eliminaron'} {', '.join(hechas)}. "
                     "Ya no generan avisos; puede recuperarlas desde «🗑️ Eliminadas».") if hechas else (
        "info", "Esas cirugías ya estaban eliminadas.")


def _recuperar(carpeta: Path, ids: list[str], excel: dict | None, desde: str) -> None:
    ss = st.session_state
    try:
        hechas = tabla_dia.recuperar(carpeta, _fecha(), ids, ss.get("ing_quien"), desde, excel)
    except tabla_dia.ErrorTablaDia as e:
        ss["ing_msg"] = ("error", str(e))
        return
    notas = [f"{i} {nota}" for i, nota in hechas if nota]
    ss["ing_msg"] = ("ok", f"{'Se recuperó' if len(hechas) == 1 else 'Se recuperaron'} {', '.join(i for i, _ in hechas)}."
                     + (" " + "; ".join(notas) + "." if notas else ""))
    ss["ing_filtro"] = "total"


def _agregar_pegadas(carpeta: Path, registros: list[dict[str, Any]], excel: dict | None, desde: str) -> None:
    ss = st.session_state
    try:
        creadas, problemas = tabla_dia.crear_pegadas(carpeta, _fecha(), registros, ss.get("ing_quien"), desde, excel)
    except tabla_dia.ErrorTablaDia as e:
        ss["ing_msg"] = ("error", str(e))
        return
    texto = (f"Se {'agregó' if len(creadas) == 1 else 'agregaron'} {_plural(len(creadas), 'cirugía')}"
             + (f" ({creadas[0]['id']} a {creadas[-1]['id']})." if len(creadas) > 1 else
                f" ({creadas[0]['id']})." if creadas else "."))
    if problemas:
        ss["ing_msg"] = ("error", texto + " No se agregaron: " + " · ".join(problemas))
    else:
        ss["ing_msg"] = ("ok", texto)
    ss["ing_pegado_n"] = ss.get("ing_pegado_n", 0) + 1  # tabla de pegado vacía
    ss["ing_vista"] = "tabla"
    ss["ing_filtro"] = "total"


def _marcar_revisado(carpeta: Path, id_registro: str, texto: str, excel: dict | None, desde: str) -> None:
    ss = st.session_state
    try:
        tabla_dia.marcar_revisado(carpeta, _fecha(), id_registro, texto, ss.get("ing_quien"), desde, excel)
    except tabla_dia.ErrorTablaDia as e:
        ss["ing_msg"] = ("error", str(e))
        ss["ing_toast"] = ("⚠️", str(e))
        return
    ss["ing_msg"] = ("ok", f"{id_registro}: problema marcado como revisado. Queda en el historial y se puede deshacer.")
    ss["ing_toast"] = ("✅", f"{id_registro}: marcado como revisado.")


def _deshacer(carpeta: Path, n: int, excel: dict | None, desde: str) -> None:
    ss = st.session_state
    try:
        reg, nota = tabla_dia.deshacer(carpeta, _fecha(), n, ss.get("ing_quien"), desde, excel)
    except tabla_dia.ErrorTablaDia as e:
        ss["ing_msg"] = ("error", str(e))
        ss["ing_toast"] = ("⚠️", str(e))
        return
    texto = f"Cambio deshecho en {reg['id']}" + (f": {nota}." if nota else ". Quedó anotado en el historial.")
    ss["ing_msg"] = ("ok", texto)
    ss["ing_toast"] = ("↩️", texto)


# ---- Filas de la tabla de administración ----------------------------------------------------

def _pab_txt(pab: Any) -> str:
    return f"Pabellón {pab}" if isinstance(pab, int) else str(pab or "Sin pabellón")


def _hora_txt(hora: str | None, hora_texto: str | None) -> str:
    """Hora usada; si se interpretó distinto de lo escrito (ej. «2H» -> 14:00), muestra también el original."""
    texto = (hora_texto or "").strip()
    if not hora:
        return f"Turno («{texto}»)" if texto else "Turno"
    m = re.match(r"\s*(\d{1,2})", texto)
    if m and int(m.group(1)) != int(hora[:2]):
        return f"{hora} («{texto}»)"
    return hora


def _filas_del_dia(dia: dict[str, Any], excel: dict | None) -> list[dict[str, Any]]:
    """Filas de la tabla: lo guardado (a mano y de la planilla) y, si el día no tiene planilla guardada, la
    planilla cargada en memoria (solo para ver)."""
    estados = tabla_dia.estados_del_dia(dia, excel)
    origen_manual = {"formulario": "✍️ A mano", "pegado": "📥 Pegada", "duplicado": "⧉ Copia"}
    en_memoria = [] if dia.get("excel") else tabla_dia.filas_excel(excel)
    filas = []
    for r, guardada in [(r, True) for r in dia["cirugias"]] + [(f, False) for f in en_memoria]:
        equipo = r.get("equipo") or {}
        origen = r.get("origen", "manual") if guardada else "excel"
        if guardada:
            m = r.get("modificada") or {}
            if origen == "excel":
                origen_txt = ("📄 Excel" + (" · editada" if r.get("editada") else "")
                              + (" · ya no está en la planilla" if r.get("fila_excel") is None else ""))
            else:
                origen_txt = origen_manual.get(r.get("como", "formulario"), "✍️ A mano")
            if r.get("duplicada_de"):
                origen_txt += f" de {r['duplicada_de']}"
            mod_txt, mod_cuando = f"{str(m.get('cuando', ''))[11:16]} · {m.get('quien', '')}", m.get("cuando", "")
        else:
            origen_txt, mod_txt, mod_cuando = "📄 Excel", "Planilla", ""
        filas.append({
            "id": r["id"], "origen": origen, "guardada": guardada, "pab": r.get("pabellon"), "esp": r.get("especialidad"),
            "hora": r.get("hora"), "proc": r.get("procedimiento"), "estado": estados[r["id"]],
            "equipo_n": sum(bool(tabla_dia._personas(equipo.get(c, ""))) for c in CARGOS),
            "hora_txt": _hora_txt(r.get("hora"), r.get("hora_texto")), "origen_txt": origen_txt,
            "mod_txt": mod_txt, "mod_cuando": mod_cuando, "registro": r,
            "buscar": lector.normalizar(" ".join([r["id"], r.get("procedimiento") or "", r.get("especialidad") or "",
                                                  r.get("cirujano") or "", r.get("insumos") or "", *equipo.values()])),
        })
    return filas


def _ordenar(filas: list[dict[str, Any]], orden: str) -> list[dict[str, Any]]:
    def pab(f):
        return (f["pab"] if isinstance(f["pab"], int) else 99, str(f["pab"]))

    def hora(f):
        return f["hora"] or "99:99"  # el turno sin hora va al final

    if orden == "Hora":
        return sorted(filas, key=lambda f: (hora(f), pab(f), f["id"]))
    if orden == "Estado":
        return sorted(filas, key=lambda f: (ORDEN_ESTADO.get(f["estado"], 9), pab(f), hora(f)))
    if orden == "Última modificación":
        return sorted(filas, key=lambda f: f["mod_cuando"], reverse=True)
    return sorted(filas, key=lambda f: (pab(f), hora(f), f["id"]))


def _a_tabla(filas: list[dict[str, Any]], con_pabellon: bool = True) -> pd.DataFrame:
    return pd.DataFrame([{
        "ID": f["id"],
        **({"Pabellón": _pab_txt(f["pab"]) + (f" · {f['esp']}" if f["esp"] else "")} if con_pabellon else {}),
        "Hora": f["hora_txt"], "Procedimiento": f["proc"] or "—", "Cirujano/a": f["registro"].get("cirujano") or "—",
        "Equipo": f"{f['equipo_n']} de 6",
        "Estado": tabla_dia.ESTADOS[f["estado"]], "Origen": f["origen_txt"], "Modificada": f["mod_txt"],
    } for f in filas])


def _a_excel(filas: list[dict[str, Any]]) -> bytes:
    """Planilla con las cirugías elegidas (sin datos de pacientes: no existen en la app)."""
    df = pd.DataFrame([{
        "ID": f["id"], "Origen": f["origen_txt"].split(" ", 1)[1], "Pabellón": f["pab"], "Especialidad": f["esp"] or "",
        "Hora": f["hora"] or "Turno", "Procedimiento": f["proc"] or "",
        "Cirujano/a": f["registro"].get("cirujano") or "", "Insumos": f["registro"].get("insumos") or "",
        **{c: (f["registro"].get("equipo") or {}).get(c, "") for c in CARGOS},
        "Estado": tabla_dia.ESTADOS[f["estado"]].split(" ", 1)[1],
    } for f in filas])
    buf = io.BytesIO()
    df.to_excel(buf, index=False, sheet_name="Cirugías")
    return buf.getvalue()


# ---- Vistas ---------------------------------------------------------------------------------

def _conteo(filas: list[dict[str, Any]]) -> dict[str, int]:
    """Cuántas cirugías hay en cada indicador del resumen (las eliminadas solo cuentan en «Eliminadas»)."""
    vivas = [f for f in filas if f["estado"] != "eliminada"]
    return {"total": len(vivas), "excel": sum(f["origen"] == "excel" for f in vivas),
            "manual": sum(f["origen"] == "manual" for f in vivas),
            "eliminada": len(filas) - len(vivas),
            **{k: sum(f["estado"] == k for f in vivas) for k in ("completa", "pendiente", "para_revisar", "borrador")}}


def _filtrar(filas: list[dict[str, Any]], filtro: str, pabs: list, buscar: str, orden: str) -> list[dict[str, Any]]:
    """Las cirugías que corresponden al indicador elegido, al pabellón y a la búsqueda, ordenadas."""
    vivas = [f for f in filas if f["estado"] != "eliminada"]
    if filtro == "eliminada":
        mostradas = [f for f in filas if f["estado"] == "eliminada"]
    elif filtro in ("excel", "manual"):
        mostradas = [f for f in vivas if f["origen"] == filtro]
    elif filtro == "total":
        mostradas = vivas
    else:
        mostradas = [f for f in vivas if f["estado"] == filtro]
    if pabs:
        mostradas = [f for f in mostradas if f["pab"] in pabs or str(f["pab"]) in pabs]
    if q := lector.normalizar(buscar):
        mostradas = [f for f in mostradas if q in f["buscar"]]
    return _ordenar(mostradas, orden)


def _vista_tabla(carpeta: Path, dia: dict[str, Any], excel: dict | None, desde: str) -> None:
    ss = st.session_state
    filas = _filas_del_dia(dia, excel)
    if not filas:
        st.info(f"Todavía no hay cirugías para el {_fecha_corta(_fecha())}. Use «＋ Nueva cirugía» o «Agregar varias», "
                "o cargue la planilla Excel en «Enviar avisos».")
        return

    conteo = _conteo(filas)
    ss.setdefault("ing_filtro", "total")
    filtro = st.segmented_control("Resumen (elija uno para filtrar)", list(FILTROS), key="ing_filtro", required=True,
                                  format_func=lambda k: f"{FILTROS[k]} · {conteo[k]}")

    c1, c2, c3, c4 = st.columns([2, 1.5, 1.3, 2.1], vertical_alignment="bottom")
    buscar = c1.text_input("Buscar", key="ing_buscar", placeholder="Persona, procedimiento, cirujano/a o ID")
    opciones_pab = tabla_dia.PABELLONES + sorted({str(f["pab"]) for f in filas if not isinstance(f["pab"], int)})
    pabs = c2.multiselect("Pabellón", opciones_pab, key="ing_f_pab", placeholder="Todos", format_func=_pab_txt)
    ss.setdefault("ing_orden", ORDENES[0])
    orden = c3.selectbox("Ordenar por", ORDENES, key="ing_orden")
    ss.setdefault("ing_modo", "Tabla")
    modo = c4.segmented_control("Vista", ["Tabla", "Desplegable", "Por pabellón"], key="ing_modo", required=True,
                                help="«Desplegable»: presione una cirugía para ver hacia abajo todo lo ingresado.")

    mostradas = _filtrar(filas, filtro, pabs, buscar, orden)
    if not mostradas:
        st.info("Ninguna cirugía coincide con el resumen, el pabellón o la búsqueda elegidos.")
        return

    if modo == "Desplegable":
        _vista_desplegable(carpeta, dia, excel, desde, mostradas)
        return
    if modo == "Por pabellón":
        grupos: dict[Any, list] = {}
        for f in _ordenar(mostradas, "Pabellón y hora"):
            grupos.setdefault(f["pab"], []).append(f)
        for pab, fs in grupos.items():
            esp = sorted({f["esp"] for f in fs if f["esp"]})
            st.markdown(f"**{_pab_txt(pab)}**" + (f" · {', '.join(esp)}" if esp else "")
                        + f" — {_plural(len(fs), 'cirugía')}")
            st.dataframe(_a_tabla(fs, con_pabellon=False), hide_index=True, width="stretch")
        st.caption("Para seleccionar cirugías y aplicar acciones, cambie a la vista «Tabla».")
        return

    # La clave cambia si cambian las filas mostradas: así una selección nunca apunta a otra fila.
    clave = "ing_tabla_" + str(zlib.crc32("|".join([_fecha(), *(f["id"] for f in mostradas)]).encode()))
    evento = st.dataframe(_a_tabla(mostradas), hide_index=True, width="stretch", key=clave, on_select="rerun",
                          selection_mode="multi-row", height=min(35 * (len(mostradas) + 1) + 3, 640),
                          column_config={"Procedimiento": st.column_config.TextColumn(width="large")})
    seleccion = [mostradas[i] for i in evento.selection.rows if i < len(mostradas)]
    _acciones(carpeta, excel, desde, seleccion, mostradas)
    if len(seleccion) == 1:
        _detalle(carpeta, seleccion[0], dia, excel, desde)


def _acciones(carpeta: Path, excel: dict | None, desde: str, seleccion: list[dict], mostradas: list[dict]) -> None:
    ss = st.session_state
    a_mano = [f for f in seleccion if f["guardada"] and f["estado"] != "eliminada"]  # editables
    eliminadas = [f for f in seleccion if f["estado"] == "eliminada"]
    vivas = [f for f in seleccion if f["estado"] != "eliminada"]
    if seleccion:
        ids = [f["id"] for f in seleccion]
        st.markdown(f"**{_plural(len(seleccion), 'seleccionada')}:** " + ", ".join(ids[:15]) + (" …" if len(ids) > 15 else ""))
    else:
        st.caption("Marque una fila (casilla a la izquierda) para ver su detalle e historial, o varias para duplicar o eliminar.")

    barra = st.container(horizontal=True, gap="small")
    una = a_mano[0] if len(seleccion) == 1 and len(a_mano) == 1 else None
    barra.button("✏️ Editar", disabled=una is None, on_click=_abrir_edicion, args=(una["registro"],) if una else None,
                 help="Seleccione una sola cirugía.")
    barra.button("⧉ Duplicar" + (f" ({len(vivas)})" if vivas else ""), disabled=not vivas, on_click=_duplicar,
                 args=(carpeta, vivas, desde), help="Las copias quedan como borrador: no generan avisos repetidos "
                                                    "hasta que les cambie la hora o el pabellón y las guarde.")
    exportar = seleccion or mostradas
    barra.download_button(f"⬇️ Exportar a Excel ({len(exportar)})", data=_a_excel(exportar),
                          file_name=f"cirugias_{_fecha()}.xlsx", on_click="ignore",
                          mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                          help="Exporta las seleccionadas; si no hay ninguna, todas las que se muestran.")
    barra.button("🗑️ Eliminar" + (f" ({len(a_mano)})" if a_mano else ""), disabled=not a_mano,
                 on_click=lambda ids=[f["id"] for f in a_mano]: ss.update(ing_confirmar=ids),
                 help="Pide confirmación. Se puede recuperar después.")
    if eliminadas:
        barra.button(f"↩️ Recuperar ({len(eliminadas)})", on_click=_recuperar,
                     args=(carpeta, [f["id"] for f in eliminadas], excel, desde))
    if any(not f["guardada"] for f in seleccion):
        st.caption("Las filas de la planilla Excel por ahora solo se pueden ver, duplicar y exportar: para cambiarlas, "
                   "corrija la planilla y vuelva a cargarla en «Enviar avisos».")

    _confirmar_eliminar(carpeta, desde)


def _confirmar_eliminar(carpeta: Path, desde: str) -> None:
    ss = st.session_state
    if ids := ss.get("ing_confirmar"):
        with st.container(border=True):
            st.warning(f"¿Eliminar {_plural(len(ids), 'cirugía')} ({', '.join(ids)})? Dejarán de generar avisos. "
                       "Podrá recuperarlas desde «🗑️ Eliminadas».")
            botones = st.container(horizontal=True, gap="small")
            botones.button("Sí, eliminar", type="primary", on_click=_eliminar, args=(carpeta, ids, desde))
            botones.button("Cancelar", key="ing_cancelar_eliminar", on_click=lambda: ss.pop("ing_confirmar", None))


# ---- Vista desplegable y Resumen del día ------------------------------------------------------

def _equipo_md(r: dict[str, Any], separador: str = "  \n") -> str:
    """El equipo cargo por cargo; lo que falta, en ámbar."""
    lineas = []
    for cargo in CARGOS:
        texto = (r.get("equipo") or {}).get(cargo, "")
        if tabla_dia._personas(texto):
            lineas.append(f"{cargo}: {_md(texto)}")
        else:
            lineas.append(f"{cargo}: :orange[**{_md(texto) if texto else 'Falta'}**]")
    return separador.join(lineas)


def _detalle_md(r: dict[str, Any]) -> str:
    """Cirujano/a e insumos (lo que va bajo cada cirugía en los correos)."""
    return (f"Cirujano/a: {_md(r.get('cirujano')) if r.get('cirujano') else ':gray[—]'}"
            f"  \nInsumos: {_md(r.get('insumos')) if r.get('insumos') else ':gray[—]'}")


def _problemas_de(f: dict[str, Any], excel: dict | None, ctx: tuple) -> list[str]:
    if f["estado"] == "eliminada":
        return []
    if f["guardada"]:
        return [p["texto"] for p in tabla_dia.problemas(f["registro"], *ctx) if not p["revisado"]]
    return tabla_dia.problemas_excel(f["registro"], excel)


def _vista_desplegable(carpeta: Path, dia: dict[str, Any], excel: dict | None, desde: str,
                       mostradas: list[dict[str, Any]]) -> None:
    """Una fila por cirugía; al presionarla se despliega hacia abajo todo lo ingresado y sus acciones."""
    ss = st.session_state
    todas = st.toggle("Desplegar todas", key="ing_desplegar_todas")
    ctx = tabla_dia.contexto(dia, excel)
    # La clave cambia con el interruptor: así todas las filas se abren (o cierran) de una vez.
    with st.container(key=f"ing_despl_{int(todas)}"):
        for f in mostradas:
            r = f["registro"]
            etiqueta = (f"**{f['id']}** · {_pab_txt(f['pab'])} · {_md(f['hora_txt'])} · "
                        f"{_md(f['proc']) if f['proc'] else 'Sin procedimiento'} — {tabla_dia.ESTADOS[f['estado']]}")
            with st.expander(etiqueta, expanded=todas):
                izq, der = st.columns([1.2, 1], gap="large")
                izq.markdown(f"**Cirugía**  \nEspecialidad: {_md(f['esp']) if f['esp'] else ':gray[—]'}  \n"
                             + _detalle_md(r))
                izq.caption(f"{f['origen_txt']}" + (f" · modificada {_md(f['mod_txt'])}" if f["guardada"] else ""))
                der.markdown(f"**Equipo** ({f['equipo_n']} de 6)  \n" + _equipo_md(r))
                for t in _problemas_de(f, excel, ctx):
                    st.warning(_md(t))
                if ss.get("ing_confirmar") == [f["id"]]:
                    _confirmar_eliminar(carpeta, desde)
                    continue
                botones = st.container(horizontal=True, gap="small")
                editable = f["guardada"] and f["estado"] != "eliminada"
                if f["estado"] == "eliminada":
                    botones.button("↩️ Recuperar", key=f"ing_d_rec_{f['id']}", on_click=_recuperar,
                                   args=(carpeta, [f["id"]], excel, desde))
                else:
                    botones.button("✏️ Editar", key=f"ing_d_edit_{f['id']}", disabled=not editable,
                                   on_click=_abrir_edicion, args=(r,))
                    botones.button("⧉ Duplicar", key=f"ing_d_dup_{f['id']}", on_click=_duplicar,
                                   args=(carpeta, [f], desde))
                    botones.button("🗑️ Eliminar", key=f"ing_d_del_{f['id']}", disabled=not editable,
                                   on_click=ss.update, kwargs={"ing_confirmar": [f["id"]]})
                if f["guardada"]:
                    st.caption("Historial completo: vista «Tabla», marcando esta fila.")


def _vista_resumen(dia: dict[str, Any], excel: dict | None) -> None:
    """Resumen del día para revisar de un vistazo: totales y, por pabellón, cada cirugía con su detalle y su
    equipo. Solo lectura (para cambiar algo, use «Cirugías del día»)."""
    filas = _filas_del_dia(dia, excel)
    if not filas:
        st.info(f"Todavía no hay cirugías para el {_fecha_corta(_fecha())}.")
        return
    conteo = _conteo(filas)
    try:
        datos = lector.armar_datos(tabla_dia.tabla_para_avisos(dia, tabla_excel=excel))
        personas = str(len({lector.clave_alias(p["nombre"]) for p in datos["participaciones"]}))
        por_confirmar = str(len(datos["pendientes"]))
    except lector.ErrorTabla:
        personas = por_confirmar = "—"
    if st.session_state.get("ing_movil"):  # en el teléfono, los totales en una línea (6 bloques serían muy largos)
        st.markdown(f"**{conteo['total']}** cirugías · 🟢 {conteo['completa']} · 🟠 {conteo['pendiente']} · "
                    f"🔴 {conteo['para_revisar']}  \n**{personas}** personas con aviso · ⏳ {por_confirmar} por confirmar")
    else:
        m = st.columns(6)
        m[0].metric("Cirugías", conteo["total"])
        m[1].metric("🟢 Completas", conteo["completa"])
        m[2].metric("🟠 Pendientes", conteo["pendiente"])
        m[3].metric("🔴 Para revisar", conteo["para_revisar"])
        m[4].metric("Personas con aviso", personas, help="Personas distintas que reciben correo por este día.")
        m[5].metric("⏳ Por confirmar", por_confirmar, help="Cargos que dicen «por confirmar»: no hay a quién avisar.")

    vivas = _ordenar([f for f in filas if f["estado"] != "eliminada"], "Pabellón y hora")
    grupos: dict[Any, list] = {}
    for f in vivas:
        grupos.setdefault(f["pab"], []).append(f)
    for pab, fs in grupos.items():
        esp = sorted({f["esp"] for f in fs if f["esp"]})
        with st.container(border=True):
            st.markdown(f"#### {_pab_txt(pab)}" + (f" · {_md(', '.join(esp))}" if esp else "")
                        + f" — {_plural(len(fs), 'cirugía')}")
            for f in fs:
                st.markdown(f"**{_md(f['hora_txt'])} · {_md(f['proc']) if f['proc'] else 'Sin procedimiento'}** — "
                            f"{tabla_dia.ESTADOS[f['estado']]} · :gray[{f['id']}]  \n" + _detalle_md(f["registro"]))
                st.markdown(_equipo_md(f["registro"], " · "))
    if conteo["eliminada"]:
        st.caption(f"No se muestran {_plural(conteo['eliminada'], 'cirugía eliminada', 'cirugías eliminadas')} "
                   "(están en «Cirugías del día» › «🗑️ Eliminadas»).")
    st.download_button(f"⬇️ Descargar el resumen en Excel ({len(vivas)})", data=_a_excel(vivas),
                       file_name=f"resumen_{_fecha()}.xlsx", on_click="ignore",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _md(texto: Any) -> str:
    """Texto tal cual en markdown: un nombre con * o _ no debe cambiar el formato."""
    return re.sub(r"([\\`*_\[\]<>#|~$])", r"\\\1", str(texto))


def _cuando_txt(cuando: str) -> str:
    """'2026-12-17 14:03:22' -> '17-12 14:03'."""
    return f"{cuando[8:10]}-{cuando[5:7]} {cuando[11:16]}" if len(cuando or "") >= 16 else (cuando or "")


def _detalle(carpeta: Path, f: dict[str, Any], dia: dict[str, Any], excel: dict | None, desde: str) -> None:
    """Detalle de la cirugía seleccionada: origen y estado, problemas, ubicación, equipo e historial.
    Las acciones (Editar, Duplicar, Eliminar, Recuperar) son los botones de justo arriba."""
    r = f["registro"]
    manual = f["guardada"]  # guardada (a mano o de la planilla): tiene problemas revisables e historial
    with st.container(border=True):
        st.markdown(f"#### {f['id']} · {_pab_txt(f['pab'])} · {_md(f['hora_txt'])} — {tabla_dia.ESTADOS[f['estado']]}")
        if manual:
            c, m = r.get("creada") or {}, r.get("modificada") or {}
            st.caption(f"{f['origen_txt']} · {'importada' if f['origen'] == 'excel' else 'creada'} el "
                       f"{_cuando_txt(c.get('cuando', ''))} por {_md(c.get('quien', ''))}"
                       + (f" · última modificación el {_cuando_txt(m.get('cuando', ''))} por {_md(m.get('quien', ''))}"
                          if m and m != c else ""))
            if f["origen"] == "excel":
                filas = r.get("filas") or []
                st.caption(f"Planilla «{_md(r.get('archivo') or '')}»"
                           + (f", filas {min(filas)} a {max(filas)}" if filas and r.get("fila_excel") is not None else "")
                           + (". Editada en la app: manda lo editado sobre la planilla." if r.get("editada") else
                              ". Ya no aparece en la planilla cargada" + ("." if r.get("eliminada") else ": se avisa con estos datos.")
                              if r.get("fila_excel") is None
                              else ". Se toma de la planilla: si la edita, manda lo editado."))
        else:
            filas = r.get("filas") or [r.get("fila")]
            st.caption(f"📄 Planilla Excel · {'fila' if len(filas) == 1 else 'filas'} {min(filas)}"
                       + (f" a {max(filas)}" if len(filas) > 1 else "")
                       + ". Para cambiarla, corrija la planilla y vuelva a cargarla en «Enviar avisos».")
        izq, der = st.columns([1.1, 1], gap="large")

        with izq:
            st.markdown("**Problemas**")
            if manual:
                if r.get("eliminada"):
                    st.caption("Eliminada: no genera avisos. Recupérela con «↩️ Recuperar» o con «Deshacer» en el historial.")
                    probs = []
                else:
                    if r.get("borrador"):
                        st.caption("Borrador: no genera avisos. Edítela y presione «Guardar cambios» para que los genere.")
                    probs = tabla_dia.problemas(r, *tabla_dia.contexto(dia, excel))
                    if not any(not p["revisado"] for p in probs):
                        st.caption("✅ Sin problemas por revisar.")
                for i, p in enumerate(probs):
                    if p["revisado"]:
                        st.caption(f"✔️ Revisado: {_md(p['texto'])}")
                        continue
                    (st.warning if p["tipo"] == "aviso" else st.error)(_md(p["texto"]))
                    st.caption("Sugerencia: " + p["sugerencia"])
                    if p["se_puede_dejar"]:
                        st.button("Dejar como está (revisado)", key=f"ing_rev_{f['id']}_{i}", on_click=_marcar_revisado,
                                  args=(carpeta, f["id"], p["texto"], excel, desde),
                                  help="El problema deja de contar para «Para revisar». Queda en el historial y se puede deshacer.")
            else:
                textos = tabla_dia.problemas_excel(r, excel)
                for t in textos:
                    st.warning(_md(t))
                st.caption("Sugerencia: revíselo en «Enviar avisos» › «Revisar en la tabla», o corrija la planilla y "
                           "vuelva a cargarla." if textos else "✅ Sin problemas por revisar.")

            st.markdown("**Ubicación y cirugía**")
            st.markdown(f"Pabellón: {_pab_txt(f['pab'])}" + (f" · {_md(f['esp'])}" if f["esp"] else "")
                        + f"  \nHora: {_md(f['hora_txt']) if f['hora'] else 'turno sin hora'}"
                        + f"  \nProcedimiento: {_md(f['proc']) if f['proc'] else '—'}"
                        + f"  \nCirujano/a: {_md(f['registro'].get('cirujano') or '—')}"
                        + f"  \nInsumos: {_md(f['registro'].get('insumos') or '—')}")

            st.markdown(f"**Equipo** ({f['equipo_n']} de 6)")
            lineas = []
            for cargo in CARGOS:
                texto = (r.get("equipo") or {}).get(cargo, "")
                if tabla_dia._personas(texto):
                    lineas.append(f"{cargo}: {_md(texto)}")
                else:  # lo que falta, en ámbar
                    lineas.append(f"{cargo}: :orange[**{_md(texto) if texto else 'Falta'}**]")
            st.markdown("  \n".join(lineas))

        with der:
            st.markdown("**Historial**")
            if not manual:
                st.caption("Las filas de la planilla no tienen historial aquí: sus cambios se hacen en la planilla.")
                return
            eventos = tabla_dia.historial_de(carpeta, _fecha(), f["id"])
            if not eventos:
                st.caption("Sin cambios registrados.")
            for e in eventos:
                texto, boton = st.columns([3.2, 1.3], vertical_alignment="center")
                texto.markdown(f"**{_cuando_txt(e['cuando'])}** · {_md(e['quien'])}  \n{_md(e['titulo'])}"
                               + "".join(f"  \n· {_md(d)}" for d in e["detalle"]))
                if e["deshacer"] == "si":
                    boton.button("↩️ Deshacer", key=f"ing_desh_{e['n']}", on_click=_deshacer,
                                 args=(carpeta, e["n"], excel, desde),
                                 help="Vuelve los datos a como estaban antes de este cambio. Queda anotado en el historial.")
                elif e["deshacer"] == "deshecho":
                    boton.caption("Deshecho")
                elif e["deshacer"] == "despues":
                    boton.caption("Cambiado después: deshaga primero lo más reciente")
                elif e["deshacer"] == "planilla":
                    boton.caption("La planilla se volvió a cargar después")


def _vista_formulario(carpeta: Path, dia: dict[str, Any], excel: dict | None, nombres_directorio: list[str],
                      desde: str) -> None:
    ss = st.session_state
    editando = ss.get("ing_editando")
    form, lado = st.columns([3, 2], gap="large")
    if ss.get("ing_movil"):
        form.button("‹ Volver", key="ing_volver_form",
                    on_click=_cancelar_edicion if editando else ss.update,
                    kwargs={} if editando else {"ing_vista": "tabla"})
    with form.container(border=True):
        if editando:
            a = editando["antes"]
            st.markdown(f"#### Editar {editando['id']}")
            st.caption(f"Creada por {a['creada']['quien']} el {_fecha_corta(a['creada']['cuando'][:10])} a las "
                       f"{a['creada']['cuando'][11:16]}" + (f" · copia de {a['duplicada_de']}" if a.get("duplicada_de") else "")
                       + (" · borrador" if a.get("borrador") else ""))
            if a.get("origen") == "excel" and not a.get("editada"):
                st.caption("Es una fila de la planilla: al guardar, lo editado reemplaza lo de la planilla para esta "
                           "cirugía. Si vuelve a cargar la planilla, por defecto se mantiene lo editado.")
        else:
            st.markdown("#### Nueva cirugía")
        st.markdown("**1 · Pabellón**")
        c1, c2 = st.columns([1, 2])
        c1.selectbox("Pabellón *", tabla_dia.PABELLONES, index=None, key="ing_pab", placeholder="Elegir…",
                     format_func=lambda n: f"Pabellón {n}")
        especialidades = sorted(set(ESPECIALIDADES) | {r["especialidad"] for r in dia["cirugias"] if r.get("especialidad")}
                                | ({ss["ing_esp"]} if ss.get("ing_esp") else set()))
        c2.selectbox("Especialidad o sección", especialidades, index=None, key="ing_esp", accept_new_options=True,
                     placeholder="Escriba o elija (opcional)")

        st.markdown("**2 · Cirugía**")
        c3, c4 = st.columns([1, 2])
        c3.time_input("Hora estimada", value=None, key="ing_hora", step=900,
                      help="Formato 24 horas. Vacía = turno sin hora (por ejemplo, urgencia).")
        c4.text_input("Procedimiento (opcional)", key="ing_proc", placeholder="Ej. Colecistectomía",
                      help="Solo el nombre del procedimiento: nunca datos del paciente.")

        st.markdown("**3 · Equipo**")
        usados = {v for i in range(len(CARGOS)) if (v := ss.get(f"ing_eq_{i}"))}
        opciones = [tabla_dia.POR_CONFIRMAR] + sorted(set(nombres_directorio) | usados - {tabla_dia.POR_CONFIRMAR})
        columnas = st.columns(2)
        for i, cargo in enumerate(CARGOS):
            columnas[i % 2].selectbox(cargo, opciones, index=None, key=f"ing_eq_{i}", accept_new_options=True,
                                      placeholder="Escriba o elija",
                                      help="Como aparece en la tabla (ej. ANA P.). Dos personas: «ANA P. - LUIS R.». "
                                           "Horario parcial: «ANA P. (17-20)».")
        st.button("Copiar el equipo de la cirugía anterior de este pabellón", disabled=not ss.get("ing_pab"),
                  on_click=_copiar_equipo, args=(carpeta, excel))

        st.markdown("**4 · Detalle de la cirugía**")
        st.text_input("Cirujano/a (opcional)", key="ing_ciru", placeholder="Ej. DR. PÉREZ",
                      help="Va en el correo de todo el equipo. No se le envía aviso al cirujano/a.")
        st.text_area("Insumos y equipamiento (opcional)", key="ing_insumos", height=80,
                     placeholder="Ej. Caja laparoscopía N°2 - Torre de video - Bipolar",
                     help="Cajas, equipos y materiales. Nunca datos de salud del paciente: en vez de «alergia al "
                          "látex», escriba «Insumos libres de látex».")

        reg = _registro_del_formulario()
        if editando:
            reg["id"] = editando["id"]  # para no compararla consigo misma
            reg["revisados"] = editando["antes"].get("revisados") or []
        tocado = editando or any(ss.get(k) for k in CAMPOS)
        v = tabla_dia.validar(reg, *tabla_dia.contexto(dia, excel, excluir=(editando["id"],) if editando else ()))
        if v["duplicado"] or ss.get("ing_es_otra"):
            st.checkbox("Es otra cirugía (no es un duplicado)", key="ing_es_otra")

        # En pantallas angostas pasan a la línea siguiente; en la vista de celular quedan fijos abajo.
        botones = st.container(horizontal=True, gap="small", key="ing_guardar")
        args = (carpeta, excel, desde)
        if editando:
            botones.button("Guardar cambios", type="primary", on_click=_guardar_edicion, args=(False, *args),
                           help="Si era borrador, desde ahora genera avisos.")
            botones.button("Guardar como borrador", on_click=_guardar_edicion, args=(True, *args),
                           help="Queda guardada pero no genera avisos.")
            botones.button("Cancelar", on_click=_cancelar_edicion, help="Descarta los cambios y vuelve a la tabla.")
        else:
            botones.button("Guardar", type="primary", on_click=_guardar, args=("guardar", *args))
            botones.button("Guardar y crear otra", on_click=_guardar, args=("otra", *args),
                           help="Mantiene el pabellón, la especialidad y el equipo; limpia la hora, el procedimiento "
                                "y el detalle.")
            botones.button("Guardar borrador", on_click=_guardar, args=("borrador", *args),
                           help="Queda guardada pero no genera avisos hasta completarla.")
            botones.button("Limpiar", on_click=_limpiar, args=(CAMPOS,))

    with lado:
        with st.container(border=True):
            st.markdown("#### Revisión")
            if not tocado:
                st.caption("Complete el formulario: aquí verá al instante si falta algo.")
            else:
                st.markdown(f"Quedaría: **{tabla_dia.ESTADOS[v['estado']]}**")
                for e in v["errores"]:
                    st.error(e)
                if v["duplicado"]:
                    st.error(v["duplicado"] + " Si es otra cirugía, marque «Es otra cirugía».")
                for a in v["avisos"]:
                    st.warning(a)
                if v["faltan"] and len(v["faltan"]) < len(CARGOS):
                    st.info("Falta: " + ", ".join(v["faltan"]) + ". El resto del equipo recibe su aviso igual.")
                personas = [p for texto in reg["equipo"].values() for p in tabla_dia._personas(texto)]
                if personas:
                    st.caption(f"Avisará a {_plural(len(personas), 'persona')}: " + ", ".join(personas))
                claves_dir = {lector.clave_alias(n) for n in nombres_directorio}
                nuevos = [p for p in personas if lector.clave_alias(p) not in claves_dir]
                if nuevos:
                    st.caption("Sin correo registrado (se pedirá en «Enviar avisos»): " + ", ".join(nuevos))


def _vista_varias(carpeta: Path, dia: dict[str, Any], excel: dict | None, desde: str) -> None:
    ss = st.session_state
    columnas = tabla_dia.COLUMNAS_PEGADO
    with st.container(border=True):
        st.markdown("#### Agregar varias cirugías")
        st.markdown("1. En su planilla, deje las columnas en este orden: **" + " · ".join(columnas) + "**.  \n"
                    "2. Seleccione las filas (sin los títulos) y cópielas con **Ctrl+C**.  \n"
                    "3. Haga clic en la primera celda de «Pabellón» aquí abajo y pegue con **Ctrl+V**.")
        st.caption("Hora en formato 24 horas (17:00). Como en la tabla quirúrgica, de 1 a 7 se entiende de la tarde. "
                   "Vacía = turno sin hora. Nunca pegue datos del paciente: esas filas se omiten.")
        n = ss.setdefault("ing_pegado_n", 0)
        base = pd.DataFrame([{c: "" for c in columnas} for _ in range(5)])
        editado = st.data_editor(base, key=f"ing_pegado_{n}", num_rows="dynamic", hide_index=True, width="stretch",
                                 column_config={c: st.column_config.TextColumn(c) for c in columnas})
    revision = tabla_dia.revisar_pegado(editado.to_dict("records"), *tabla_dia.contexto(dia, excel))
    if not revision:
        st.caption("Cuando pegue filas, aquí verá cuáles se agregarán y por qué se omiten las demás.")
        return

    validas = [r for r in revision if not r["motivo"]]
    st.markdown(f"**Vista previa:** se {'agregará' if len(validas) == 1 else 'agregarán'} {len(validas)} "
                f"de {_plural(len(revision), 'fila')}.")

    def resultado(r):
        if r["motivo"]:
            return "❌ Se omite: " + r["motivo"]
        return f"✅ Se agrega · {tabla_dia.ESTADOS[r['estado']]}" + (" · " + " ".join(r["avisos"]) if r["avisos"] else "")

    st.dataframe(pd.DataFrame([{
        "Fila": r["fila"], "Pabellón": _pab_txt(r["registro"]["pabellon"]) if r["registro"]["pabellon"] else "—",
        "Hora usada": _hora_txt(r["registro"]["hora"], r["hora_texto"]),
        "Procedimiento": r["registro"]["procedimiento"] or "—",
        "Equipo": f"{sum(bool(tabla_dia._personas(t)) for t in r['registro']['equipo'].values())} de 6",
        # Las omitidas primero: es lo que hay que corregir.
        "Resultado": resultado(r)} for r in sorted(revision, key=lambda r: (r["motivo"] is None, r["fila"]))]),
        hide_index=True, width="stretch",
        column_config={"Resultado": st.column_config.TextColumn(width="large")})
    botones = st.container(horizontal=True, gap="small")
    botones.button(f"Agregar {_plural(len(validas), 'cirugía')}", type="primary", disabled=not validas,
                   on_click=_agregar_pegadas, args=(carpeta, [r["registro"] for r in validas], excel, desde))
    botones.button("Vaciar lo pegado", on_click=lambda: ss.update(ing_pegado_n=n + 1))


# ---- Vista de celular (etapa 9) -------------------------------------------------------------------

MARCAS_CELULAR = ("iphone", "ipad", "ipod", "android", "mobile", "windows phone")

# Solo se aplica con la vista de celular activa. Las clases st-key-* corresponden a contenedores con key.
ESTILO_CELULAR = """<style>
/* Botones y campos de 48 px de alto, cómodos para el dedo (no los íconos de ayuda «?» ni los interruptores) */
.st-key-ing_celular button:not(label button), .st-key-ing_celular input:not([type="checkbox"]),
.st-key-ing_celular [data-baseweb="select"] > div { min-height: 48px; }
/* Filtros del resumen como «chips» en una sola línea que se desplaza de lado */
.st-key-ing_chips [data-testid="stButtonGroup"] > div { flex-wrap: nowrap !important; overflow-x: auto; scrollbar-width: none; }
.st-key-ing_chips [data-testid="stButtonGroup"] button { flex: 0 0 auto; white-space: nowrap; }
/* Barras fijas abajo: acciones del detalle y botones de guardar del formulario. Va en el envoltorio
   (stLayoutWrapper), porque el contenedor mide lo mismo que él y no tendría espacio para quedar fijo. */
[data-testid="stLayoutWrapper"]:has(> .st-key-ing_barra),
[data-testid="stLayoutWrapper"]:has(> .st-key-ing_guardar) { position: sticky; bottom: 0; z-index: 50;
  background: #FFFFFF; padding: .5rem 0 .75rem; border-top: 1px solid #D6E0E3; }
/* Botón flotante «＋ Nueva cirugía» */
.st-key-ing_flotante { position: fixed; right: 16px; bottom: 20px; z-index: 60; width: auto !important; }
.st-key-ing_celular .st-key-ing_flotante button { border-radius: 28px; min-height: 56px; padding: 0 1.25rem;
  box-shadow: 0 4px 14px rgba(15, 118, 110, .35); }
</style>"""


def _parece_celular() -> bool:
    """Se mira el navegador (User-Agent). Si se equivoca, el usuario usa el interruptor «Vista celular»."""
    try:
        agente = (st.context.headers.get("User-Agent") or "").lower()
    except Exception:  # sin encabezados (por ejemplo, en pruebas): vista de computador
        return False
    return any(m in agente for m in MARCAS_CELULAR)


def _motivo(f: dict[str, Any], excel: dict | None, ctx: tuple) -> str | None:
    """El primer problema sin revisar de una cirugía «Para revisar» (se muestra en su tarjeta)."""
    if f["estado"] != "para_revisar":
        return None
    if f["guardada"]:
        pendientes = [p["texto"] for p in tabla_dia.problemas(f["registro"], *ctx) if not p["revisado"]]
    else:
        pendientes = tabla_dia.problemas_excel(f["registro"], excel)
    return pendientes[0] if pendientes else None


def _tarjeta(f: dict[str, Any], motivo: str | None) -> None:
    with st.container(border=True):
        st.markdown(f"**{_pab_txt(f['pab'])} · {_md(f['hora_txt'])}** — {tabla_dia.ESTADOS[f['estado']]}")
        st.markdown(_md(f["proc"]) if f["proc"] else ":gray[Sin procedimiento]")
        if f["registro"].get("cirujano"):
            st.caption(f"Cirujano/a: {_md(f['registro']['cirujano'])}")
        st.caption(f"Equipo {f['equipo_n']} de 6 · {f['origen_txt']} · {f['id']}")
        if motivo:
            st.caption(f"⚠️ {_md(motivo)}")
        st.button("Ver detalle ›", key=f"ing_ver_{f['id']}", width="stretch",
                  on_click=st.session_state.update, kwargs={"ing_detalle_movil": f["id"]})


def _boton_flotante() -> None:
    with st.container(key="ing_flotante"):
        st.button("＋ Nueva cirugía", type="primary", key="ing_nueva_flotante",
                  on_click=st.session_state.update, kwargs={"ing_vista": "nueva"})


def _duplicar_celular(carpeta: Path, f: dict[str, Any], desde: str) -> None:
    _duplicar(carpeta, [f], desde)
    st.session_state.pop("ing_detalle_movil", None)  # vuelve a la lista, filtrada en los borradores (la copia)


def _detalle_celular(carpeta: Path, f: dict[str, Any], dia: dict[str, Any], excel: dict | None, desde: str) -> None:
    """Detalle en pantalla propia: «‹ Volver», el mismo detalle del computador y la barra de acciones fija abajo."""
    ss = st.session_state
    st.button("‹ Volver a la lista", key="ing_volver",
              on_click=lambda: (ss.pop("ing_detalle_movil", None), ss.pop("ing_confirmar", None)))
    _detalle(carpeta, f, dia, excel, desde)
    with st.container(key="ing_barra"):
        if ids := ss.get("ing_confirmar"):
            st.warning(f"¿Eliminar {', '.join(ids)}? Dejará de generar avisos. Podrá recuperarla desde «🗑️ Eliminadas».")
            fila = st.container(horizontal=True, gap="small")
            fila.button("Sí, eliminar", type="primary", on_click=_eliminar, args=(carpeta, ids, desde))
            fila.button("Cancelar", key="ing_cancelar_eliminar", on_click=lambda: ss.pop("ing_confirmar", None))
            return
        barra = st.container(horizontal=True, gap="small")
        editable = f["guardada"] and f["estado"] != "eliminada"
        if f["estado"] == "eliminada":
            barra.button("↩️ Recuperar", type="primary", on_click=_recuperar, args=(carpeta, [f["id"]], excel, desde))
        else:
            barra.button("✏️ Editar", disabled=not editable, on_click=_abrir_edicion, args=(f["registro"],))
            barra.button("⧉ Duplicar", on_click=_duplicar_celular, args=(carpeta, f, desde))
            barra.button("🗑️ Eliminar", disabled=not editable, on_click=ss.update, kwargs={"ing_confirmar": [f["id"]]})
        if not f["guardada"]:
            st.caption("Fila de una planilla sin guardar: solo se puede ver y duplicar.")


def _vista_tarjetas(carpeta: Path, dia: dict[str, Any], excel: dict | None, desde: str) -> None:
    """Lista para celular: chips de filtro, buscador, «Más filtros» y una tarjeta por cirugía.
    Sin selección múltiple ni pegado (poco prácticos en un teléfono)."""
    ss = st.session_state
    filas = _filas_del_dia(dia, excel)
    if elegida := ss.get("ing_detalle_movil"):
        f = next((x for x in filas if x["id"] == elegida), None)
        if f:
            _detalle_celular(carpeta, f, dia, excel, desde)
            return
        ss.pop("ing_detalle_movil", None)
    _boton_flotante()
    if not filas:
        st.info(f"Todavía no hay cirugías para el {_fecha_corta(_fecha())}. Use «＋ Nueva cirugía» o cargue la "
                "planilla Excel en «Enviar avisos».")
        return
    conteo = _conteo(filas)
    ss.setdefault("ing_filtro", "total")
    with st.container(key="ing_chips"):
        filtro = st.segmented_control("Resumen (elija uno para filtrar)", list(FILTROS), key="ing_filtro",
                                      required=True, format_func=lambda k: f"{FILTROS[k]} · {conteo[k]}")
    buscar = st.text_input("Buscar", key="ing_buscar", placeholder="Persona, procedimiento o ID")
    with st.expander("Más filtros"):
        opciones_pab = tabla_dia.PABELLONES + sorted({str(f["pab"]) for f in filas if not isinstance(f["pab"], int)})
        pabs = st.multiselect("Pabellón", opciones_pab, key="ing_f_pab", placeholder="Todos", format_func=_pab_txt)
        ss.setdefault("ing_orden", ORDENES[0])
        orden = st.selectbox("Ordenar por", ORDENES, key="ing_orden")
    mostradas = _filtrar(filas, filtro, pabs, buscar, orden)
    if not mostradas:
        st.info("Ninguna cirugía coincide con el resumen, el pabellón o la búsqueda elegidos.")
        return
    st.caption(_plural(len(mostradas), "cirugía"))
    ctx = tabla_dia.contexto(dia, excel)
    for f in mostradas:
        _tarjeta(f, _motivo(f, excel, ctx))


# ---- Al subir una planilla en «Enviar avisos» (etapa 8) ---------------------------------------------

# (categoría, título, columna de la casilla, ayuda). La casilla marcada = lo que se hace por defecto.
CATEGORIAS_CARGA = [
    ("distinta", "Con diferencias", "Usar la planilla nueva",
     "Marcada: se usa lo de la planilla nueva. Desmarcada: se mantiene lo guardado. Lo editado en la app viene desmarcado."),
    ("nueva", "Nuevas", "Agregar", "Desmarcada: no se agrega (queda en «Eliminadas», por si la necesita)."),
    ("no_aparece", "Ya no aparecen", "Eliminar",
     "Marcada: se elimina (se puede recuperar). Desmarcada: se mantiene y se sigue avisando con sus datos."),
]


def _clave_carga(carga: dict[str, Any], categoria: str) -> str:
    return f"carga_{carga['huella_guardada'][:12]}_{categoria}"


def _aplicar_carga(carpeta: Path, tabla: dict, archivo: str, carga: dict[str, Any], desde: str) -> None:
    """Aplica la planilla nueva con lo marcado en las casillas (lo no tocado queda con su opción por defecto)."""
    ss = st.session_state
    decisiones: dict[str, bool] = {}
    for cat, _, columna, _ in CATEGORIAS_CARGA:
        items = [c for c in carga["cambios"] if c["categoria"] == cat]
        cambiadas = (ss.get(_clave_carga(carga, cat)) or {}).get("edited_rows", {})
        for i, it in enumerate(items):
            fila = cambiadas.get(i) or cambiadas.get(str(i)) or {}
            decisiones[it["clave"]] = bool(fila.get(columna, it["por_defecto"]))
    try:
        cuenta = tabla_dia.aplicar_planilla(carpeta, tabla, archivo, decisiones, carga["huella_guardada"],
                                            ss.get("ing_quien") or "", desde)
    except tabla_dia.ErrorTablaDia as e:
        ss["carga_msg"] = ("error", str(e))
        return
    textos = {"actualizadas": ("actualizada", "actualizadas"), "mantenidas": ("mantenida como estaba", "mantenidas como estaban"),
              "agregadas": ("agregada", "agregadas"), "no_agregadas": ("no agregada", "no agregadas"),
              "eliminadas": ("eliminada", "eliminadas"),
              "se_mantienen": ("que ya no aparece se mantiene", "que ya no aparecen se mantienen")}
    partes = [f"{n} {textos[k][0] if n == 1 else textos[k][1]}" for k, n in cuenta.items() if n]
    ss["carga_msg"] = ("ok", "Se aplicó la planilla nueva" + (": " + ", ".join(partes) if partes else "")
                       + ". Los avisos ya la usan. Todo quedó en el historial de cada cirugía.")


def aviso_carga(carpeta: Path, tabla: dict, archivo: str, carga: dict[str, Any], desde: str) -> None:
    """Lo que se muestra bajo la carga de la planilla: que se guardó o, si ya había otra distinta para ese día,
    las diferencias para decidir qué hacer con cada cirugía antes de aplicarla."""
    ss = st.session_state
    if msg := ss.pop("carga_msg", None):
        (st.success if msg[0] == "ok" else st.error)(msg[1])
    fecha = _fecha_corta(tabla["fecha"])
    if carga["tipo"] == "importada":
        st.success(f"Planilla guardada como tabla del {fecha} ({_plural(carga['n'], 'cirugía')}, sin datos de "
                   "pacientes). Sus cirugías ya se pueden revisar y editar en «Ingreso de información».")
        return
    if carga["tipo"] == "actualizada":
        st.info("Esta planilla trae las mismas cirugías que la guardada (solo cambió el orden de las filas u otros "
                "detalles): se actualizó sola.")
        return
    g = carga["guardada"]
    cuando = f"{_cuando_txt(g['cargada']['cuando'])} por {_md(g['cargada']['quien'])}"
    if carga["tipo"] == "igual":
        st.caption(f"✅ Planilla guardada como tabla del {fecha} (cargada el {cuando}). Sus cirugías se pueden "
                   "editar en «Ingreso de información».")
        return

    cambios = carga["cambios"]
    with st.container(border=True):
        st.warning(f"Esta planilla trae cambios respecto de la guardada para el {fecha} («{_md(g['archivo'])}», cargada "
                   f"el {cuando}). Marque qué hacer con cada cirugía y presione «Aplicar». **Mientras no aplique, los "
                   "avisos de abajo siguen usando la planilla guardada.**")
        st.markdown(" · ".join([f"Iguales: {carga['iguales']} (no se tocan)"]
                               + [f"{titulo}: {n}" for cat, titulo, _, _ in CATEGORIAS_CARGA
                                  if (n := sum(c["categoria"] == cat for c in cambios))]))
        for cat, titulo, columna, ayuda in CATEGORIAS_CARGA:
            items = [c for c in cambios if c["categoria"] == cat]
            if not items:
                continue
            st.markdown(f"**{titulo}**")
            df = pd.DataFrame([{
                "Cirugía": (f"{it['id']} · " if it["id"] else "") + it["titulo"],
                "Qué cambió": ("✍️ Editada en la app. Si usa la planilla nueva: " if it["editada"] else "")
                              + " · ".join(it["detalle"]) or "—",
                columna: it["por_defecto"]} for it in items])
            st.data_editor(df, key=_clave_carga(carga, cat), hide_index=True, width="stretch",
                           disabled=["Cirugía", "Qué cambió"],
                           column_config={columna: st.column_config.CheckboxColumn(columna, help=ayuda, width="medium"),
                                          "Qué cambió": st.column_config.TextColumn(width="large")})
        st.button("Aplicar", type="primary", on_click=_aplicar_carga, args=(carpeta, tabla, archivo, carga, desde))
        st.caption("Lo editado en la app viene desmarcado: se mantiene, salvo que elija usar la planilla. Nada se "
                   "borra: lo eliminado se puede recuperar en «Ingreso de información».")


# ---- Pantalla ------------------------------------------------------------------------------

def mostrar(carpeta: Path, tabla_excel: dict | None, nombres_directorio: list[str], desde: str) -> None:
    ss = st.session_state
    ss.setdefault("ing_movil", _parece_celular())  # vista de celular según el navegador; se puede cambiar
    if ss["ing_movil"]:
        st.html(ESTILO_CELULAR)
    with st.container(key="ing_celular" if ss["ing_movil"] else "ing_escritorio"):
        _mostrar(carpeta, tabla_excel, nombres_directorio, desde)


def _mostrar(carpeta: Path, tabla_excel: dict | None, nombres_directorio: list[str], desde: str) -> None:
    ss = st.session_state
    if "ing_fecha" not in ss:
        ss["ing_fecha"] = date.fromisoformat(tabla_excel["fecha"]) if tabla_excel else date.today()
    # Al subir una planilla nueva (de cualquier día) se pasa a su fecha, salvo que se esté editando una cirugía.
    # Va antes del selector de fecha: después de dibujarlo, Streamlit no deja cambiar su valor.
    if tabla_excel and ss.get("ing_planilla_vista") != (h := tabla_dia.huella(tabla_excel)):
        ss["ing_planilla_vista"] = h
        if not ss.get("ing_editando") and tabla_excel["fecha"] != _fecha():
            ss["ing_fecha"] = date.fromisoformat(tabla_excel["fecha"])
            ss.pop("ing_vista", None)

    c_quien, c_fecha, c_nota = st.columns([2, 1.3, 2.5], vertical_alignment="bottom")
    c_quien.text_input("¿Quién ingresa? *", key="ing_quien", placeholder="Su nombre",
                       help="Queda registrado en el historial de cada cambio.")
    # Al cambiar de día se vuelve a elegir la vista: la tabla si ese día ya tiene cirugías, si no el formulario.
    c_fecha.date_input("Fecha de la tabla", key="ing_fecha", format="DD/MM/YYYY", on_change=lambda: ss.pop("ing_vista", None))
    if tabla_excel and tabla_excel["fecha"] != _fecha():
        c_nota.button(f"Usar la fecha de la planilla cargada ({_fecha_corta(tabla_excel['fecha'])})",
                      on_click=lambda: (ss.update(ing_fecha=date.fromisoformat(tabla_excel["fecha"])),
                                        ss.pop("ing_vista", None)))

    st.toggle("📱 Vista celular", key="ing_movil",
              help="Tarjetas y botones grandes. Se activa sola en un teléfono; aquí la puede cambiar.")
    try:
        dia = tabla_dia.leer_dia(carpeta, _fecha())
    except tabla_dia.ErrorTablaDia as e:
        st.error(str(e))
        return
    excel = tabla_excel if tabla_excel and tabla_excel["fecha"] == _fecha() else None
    if g := dia.get("excel"):
        c_nota.caption(f"Incluye la planilla «{_md(g['archivo'])}», cargada el {_cuando_txt(g['cargada']['cuando'])} "
                       f"por {_md(g['cargada']['quien'])}. Sus cirugías se pueden editar aquí.")
    elif excel:
        c_nota.caption("Incluye la planilla Excel cargada para este día (se ve en la tabla y se compara al ingresar).")

    # Si cambió la fecha mientras editaba, la edición ya no corresponde a esta tabla.
    if (ed := ss.get("ing_editando")) and ed["fecha"] != _fecha():
        _terminar_edicion()
        ss["ing_msg"] = ("info", f"Se canceló la edición de {ed['id']} porque cambió la fecha de la tabla.")
    if msg := ss.pop("ing_msg", None):
        {"ok": st.success, "error": st.error, "info": st.info}[msg[0]](msg[1])
    if toast := ss.pop("ing_toast", None):  # las acciones del detalle quedan abajo: se confirma también aquí
        st.toast(toast[1], icon=toast[0])

    n_dia = sum(not r.get("eliminada") for r in dia["cirugias"]) + (0 if dia.get("excel") else len(tabla_dia.filas_excel(excel)))
    # Si se acaba de cargar (o actualizar) la planilla de este día, se muestra la tabla con sus cirugías.
    huella_excel = (dia.get("excel") or {}).get("huella")
    if huella_excel and ss.get(f"ing_excel_visto_{_fecha()}") != huella_excel:
        ss[f"ing_excel_visto_{_fecha()}"] = huella_excel
        if not ss.get("ing_editando"):
            ss["ing_vista"] = "tabla"
    ss.setdefault("ing_vista", "tabla" if n_dia else "nueva")
    editando = ss.get("ing_editando")
    etiquetas = {"tabla": f"📋 Cirugías del día ({n_dia})", "resumen": "🧾 Resumen del día",
                 "nueva": f"✏️ Editar {editando['id']}" if editando else "＋ Nueva cirugía",
                 "varias": "📥 Agregar varias (pegar desde Excel)"}
    movil = ss.get("ing_movil")
    if movil and ss.get("ing_vista") == "varias":
        ss["ing_vista"] = "tabla"  # pegar desde Excel no se ofrece en el celular
    vista = st.segmented_control("Qué desea hacer", ["tabla", "resumen", "nueva"] if movil else VISTAS, key="ing_vista",
                                 required=True, format_func=etiquetas.get, label_visibility="collapsed")
    if vista == "nueva":
        _vista_formulario(carpeta, dia, excel, nombres_directorio, desde)
    elif vista == "varias":
        _vista_varias(carpeta, dia, excel, desde)
    elif vista == "resumen":
        _vista_resumen(dia, excel)
    elif movil:
        _vista_tarjetas(carpeta, dia, excel, desde)
    else:
        _vista_tabla(carpeta, dia, excel, desde)
