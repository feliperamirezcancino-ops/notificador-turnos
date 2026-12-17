"""Pestaña «Ingreso de información»: crear cirugías a mano (etapa 5: formulario).

Lo que se guarda pasa por las mismas reglas que la planilla Excel y aparece en «Enviar avisos».
Las reglas y el guardado están en tabla_dia.py; aquí solo está la pantalla.
"""
from __future__ import annotations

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
CAMPOS = ["ing_pab", "ing_esp", "ing_hora", "ing_proc", "ing_es_otra"] + [f"ing_eq_{i}" for i in range(len(CARGOS))]


def _fecha() -> str:
    return st.session_state["ing_fecha"].isoformat()


def _registro_del_formulario() -> dict[str, Any]:
    ss = st.session_state
    hora: time | None = ss.get("ing_hora")
    return tabla_dia.normalizar_registro({
        "pabellon": ss.get("ing_pab"), "especialidad": ss.get("ing_esp"),
        "hora": hora.strftime("%H:%M") if hora else None, "procedimiento": ss.get("ing_proc"),
        "equipo": {c: ss.get(f"ing_eq_{i}") for i, c in enumerate(CARGOS)}, "es_otra": ss.get("ing_es_otra")})


def _limpiar(campos: list[str]) -> None:
    for k in campos:
        st.session_state[k] = False if k == "ing_es_otra" else None


# ---- Acciones (se ejecutan antes de redibujar la pantalla) -----------------------------------

def _guardar(como: str, carpeta: Path, tabla_excel: dict | None, desde: str) -> None:
    """como: 'guardar' | 'otra' (guardar y crear otra) | 'borrador'."""
    ss = st.session_state
    datos = {**_registro_del_formulario(), "borrador": como == "borrador"}
    excel = tabla_excel if tabla_excel and tabla_excel["fecha"] == _fecha() else None
    try:
        reg = tabla_dia.crear(carpeta, _fecha(), datos, ss.get("ing_quien"), desde, excel)
    except tabla_dia.ErrorTablaDia as e:
        ss["ing_msg"] = ("error", str(e))
        return
    ss["ing_msg"] = ("ok", f"Cirugía {reg['id']} guardada como borrador: no genera avisos hasta completarla."
                     if reg["borrador"] else
                     f"Cirugía {reg['id']} guardada. Ya aparece en «Enviar avisos» para el {_fecha_corta(_fecha())}.")
    if como == "otra":
        _limpiar(["ing_hora", "ing_proc", "ing_es_otra"])  # se mantienen pabellón, especialidad y equipo
    else:
        _limpiar(CAMPOS)


def _copiar_equipo(carpeta: Path, tabla_excel: dict | None) -> None:
    """Copia el equipo de la última cirugía de ese pabellón (a mano o de la planilla del mismo día)."""
    ss = st.session_state
    pab = ss.get("ing_pab")
    equipo = None
    for r in reversed(tabla_dia.leer_dia(carpeta, _fecha())["cirugias"]):
        if r.get("pabellon") == pab and not r.get("eliminada") and any(r["equipo"].values()):
            equipo = r["equipo"]
            break
    if equipo is None and tabla_excel and tabla_excel["fecha"] == _fecha():
        for b in reversed(tabla_excel["bloques"]):
            if b["pabellon"] == f"Pabellón {pab}" and b["equipos"]:
                equipo = {p["cargo"]: p["texto"].upper() for p in b["equipos"][-1]["puestos"]}
                break
    if equipo is None:
        ss["ing_msg"] = ("info", f"No hay otra cirugía con equipo en el Pabellón {pab} para este día.")
        return
    for i, c in enumerate(CARGOS):
        ss[f"ing_eq_{i}"] = equipo.get(c) or None
    ss["ing_msg"] = ("info", f"Se copió el equipo de la cirugía anterior del Pabellón {pab}. Revíselo.")


def _fecha_corta(fecha: str) -> str:
    return date.fromisoformat(fecha).strftime("%d-%m-%Y")


# ---- Pantalla ------------------------------------------------------------------------------

def mostrar(carpeta: Path, tabla_excel: dict | None, nombres_directorio: list[str], desde: str) -> None:
    ss = st.session_state
    if "ing_fecha" not in ss:
        ss["ing_fecha"] = date.fromisoformat(tabla_excel["fecha"]) if tabla_excel else date.today()

    c_quien, c_fecha, c_nota = st.columns([2, 1.3, 2.5], vertical_alignment="bottom")
    c_quien.text_input("¿Quién ingresa? *", key="ing_quien", placeholder="Su nombre",
                       help="Queda registrado en el historial de cada cambio.")
    c_fecha.date_input("Fecha de la tabla", key="ing_fecha", format="DD/MM/YYYY")
    if tabla_excel and tabla_excel["fecha"] != _fecha():
        c_nota.button(f"Usar la fecha de la planilla cargada ({_fecha_corta(tabla_excel['fecha'])})",
                      on_click=lambda: ss.update(ing_fecha=date.fromisoformat(tabla_excel["fecha"])))
    elif tabla_excel:
        c_nota.caption("Se compara con la planilla Excel cargada para este día (duplicados y personas en dos pabellones).")

    try:
        dia = tabla_dia.leer_dia(carpeta, _fecha())
    except tabla_dia.ErrorTablaDia as e:
        st.error(str(e))
        return
    excel = tabla_excel if tabla_excel and tabla_excel["fecha"] == _fecha() else None

    if msg := ss.pop("ing_msg", None):
        {"ok": st.success, "error": st.error, "info": st.info}[msg[0]](msg[1])

    form, lado = st.columns([3, 2], gap="large")
    with form.container(border=True):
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

        reg = _registro_del_formulario()
        tocado = any(ss.get(k) for k in CAMPOS)
        v = tabla_dia.validar(reg, dia["cirugias"], excel)
        if v["duplicado"] or ss.get("ing_es_otra"):
            st.checkbox("Es otra cirugía (no es un duplicado)", key="ing_es_otra")

        botones = st.container(horizontal=True, gap="small")  # en pantallas angostas pasan a la línea siguiente
        args = (carpeta, excel, desde)
        botones.button("Guardar", type="primary", on_click=_guardar, args=("guardar", *args))
        botones.button("Guardar y crear otra", on_click=_guardar, args=("otra", *args),
                       help="Mantiene el pabellón, la especialidad y el equipo; limpia la hora y el procedimiento.")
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
                    st.caption(f"Avisará a {len(personas)} persona{'s' if len(personas) != 1 else ''}: " + ", ".join(personas))
                claves_dir = {lector.clave_alias(n) for n in nombres_directorio}
                nuevos = [p for p in personas if lector.clave_alias(p) not in claves_dir]
                if nuevos:
                    st.caption("Sin correo registrado (se pedirá en «Enviar avisos»): " + ", ".join(nuevos))

    cirugias = dia["cirugias"]
    # Lista a lo ancho, debajo del formulario (en la columna lateral no caben sus columnas).
    with st.container(border=True):
        st.markdown(f"#### Ingresadas a mano para el {_fecha_corta(_fecha())} ({len(cirugias)})")
        if not cirugias:
            st.caption("Todavía no hay cirugías ingresadas a mano para este día.")
        else:
            filas = []
            for r in sorted(cirugias, key=lambda r: (r.get("pabellon") or 99, r.get("hora") or "99")):
                est = tabla_dia.validar(r, cirugias, excel)["estado"] if not r.get("eliminada") else None
                filas.append({"ID": r["id"], "Pabellón": r.get("pabellon"), "Hora": r.get("hora") or "Turno",
                              "Procedimiento": r.get("procedimiento") or "—",
                              "Equipo": f"{sum(bool(lector.separar_personas(t)) for t in r['equipo'].values())} de 6",
                              "Estado": "Eliminada" if r.get("eliminada") else tabla_dia.ESTADOS[est],
                              "Ingresó": f"{r['creada']['quien']} · {r['creada']['cuando'][11:16]}"})
            st.dataframe(pd.DataFrame(filas), hide_index=True, width="stretch")
            st.caption("Editar, duplicar y eliminar llegan en la siguiente etapa (tabla de administración).")
