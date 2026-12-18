"""Aviso de pabellón: subir la tabla quirúrgica, revisar y avisar a cada persona por correo.

Ejecutar con:  ./iniciar.sh   (o: streamlit run app.py)
"""
from __future__ import annotations

import hashlib
from datetime import date, datetime
import logging
import os
import socket
from pathlib import Path

import pandas as pd
import streamlit as st

import avisos
import correo
import interfaz
import lector
import ingreso
import revision
import tabla_dia

BASE = Path(__file__).resolve().parent
DATOS = Path(os.environ.get("AVISO_DATOS") or BASE / "datos")  # otra carpeta solo para pruebas
DIRECTORIO = DATOS / "directorio.csv"
ENVIOS = DATOS / "envios.csv"
BANDEJA = DATOS / "bandeja_prueba.txt"
TABLAS = DATOS / "tablas"  # tabla del día guardada (planilla y cirugías ingresadas a mano), sin datos de pacientes

st.set_page_config(page_title="Aviso de pabellón", page_icon="📋", layout="wide")
config = correo.leer_config()
registro = logging.getLogger("aviso_pabellon")  # queda en el log del servidor (sin claves ni contenidos)
registro.setLevel(logging.INFO)
if not registro.handlers:  # Streamlit vuelve a ejecutar el script: se agrega una sola vez
    DATOS.mkdir(parents=True, exist_ok=True)
    _h = logging.FileHandler(DATOS / "registro.log", encoding="utf-8")
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    registro.addHandler(_h)
modo = config["MODO"]
DESDE = st.context.ip_address or "este computador"  # se anota en el historial de cada cambio

interfaz.aplicar_estilos()
# Nombre que aparece en el encabezado: se puede definir en .env (NOMBRE_SERVICIO=...).
interfaz.encabezado(config.get("NOMBRE_SERVICIO") or "Pabellón Quirúrgico",
                    avisos.fecha_larga(date.today().isoformat()), modo)
if config.get("ADVERTENCIA"):
    st.warning(config["ADVERTENCIA"])
if aviso_cuenta := st.session_state.pop("aviso_cuenta", None):
    st.toast(aviso_cuenta, icon="✅")


@st.cache_resource
def _ips_de_este_computador() -> set[str]:
    """Direcciones propias del equipo (para reconocer cuando se abre la app desde él mismo)."""
    ips = {"127.0.0.1", "::1"}
    try:
        ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no envía nada: solo averigua la IP de la red local
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    return ips


def es_este_computador() -> bool:
    ip = st.context.ip_address  # None = abierto como "localhost"
    return ip is None or ip in _ips_de_este_computador()


# ---- Barra lateral: cuenta de correo ---------------------------------------------------
with st.sidebar:
    st.subheader("✉️ Cuenta de correo")
    if modo == "real":
        st.success(f"**Envío real activo**  \n{config.get('SMTP_USUARIO')}")
    else:
        st.warning("**Modo prueba:** los correos no salen.")

    with st.expander("Configurar cuenta", expanded=modo != "real"):
        if not es_este_computador():
            # En la red local cualquiera podría abrir la app: la cuenta solo se cambia desde el propio equipo.
            st.info("Por seguridad, la cuenta solo se puede configurar desde el computador donde está "
                    "instalada la app.")
        else:
            # Si hay un error se conserva lo escrito; si se guarda, el formulario se recrea vacío.
            with st.form(f"form_cuenta_{st.session_state.get('vuelta_cuenta', 0)}", border=False):
                proveedor = st.selectbox("Proveedor", list(correo.PROVEEDORES))
                cuenta = st.text_input("Cuenta que envía", value=config.get("SMTP_USUARIO", ""),
                                       placeholder="nombre@gmail.com")
                clave = st.text_input("Contraseña de aplicación", type="password",
                                      help="Gmail: 16 letras, se crea en myaccount.google.com/apppasswords "
                                           "(requiere verificación en 2 pasos). Queda guardada solo en este "
                                           "computador y no se vuelve a mostrar.")
                nombre_remitente = st.text_input("Nombre que verá quien recibe", value="Aviso de pabellón")
                guardar = st.form_submit_button("Probar y guardar", type="primary", width="stretch")
            st.caption("Se prueba la conexión (sin enviar correos) y solo se guarda si funciona.")
            if guardar:
                with st.spinner("Probando la cuenta…"):
                    try:
                        correo.guardar_cuenta(proveedor, cuenta, clave, nombre_remitente)
                    except (ValueError, RuntimeError) as e:
                        registro.warning("Configurar cuenta: ERROR · %s", e)
                        st.error(str(e))
                    else:
                        registro.info("Configurar cuenta: guardada (%s)", proveedor)
                        st.session_state["aviso_cuenta"] = "Cuenta guardada. El envío real quedó activo."
                        st.session_state["vuelta_cuenta"] = st.session_state.get("vuelta_cuenta", 0) + 1
                        st.rerun()
            if modo == "real" and st.button("Volver a modo prueba", width="stretch"):
                correo.actualizar_env({"MODO": "prueba"})
                registro.info("Configurar cuenta: vuelta a modo prueba")
                st.session_state["aviso_cuenta"] = "Modo prueba activado: los correos ya no salen."
                st.rerun()

    with st.expander("Enviarme un correo de prueba"):
        st.caption("Un solo correo a su dirección, para comprobar la cuenta. No avisa a nadie del personal.")
        destino_prueba = st.text_input("Su correo", placeholder="nombre@ejemplo.cl")
        if st.button("Enviarme una prueba", width="stretch"):
            try:
                destino_ok = avisos.validar_correo(destino_prueba)
                correo.enviar_prueba(config, BANDEJA, destino_ok)
            except (ValueError, RuntimeError) as e:
                registro.warning("Prueba de cuenta (modo %s): ERROR · %s", modo, e)
                st.error(str(e))
            else:
                registro.info("Prueba de cuenta (modo %s): enviada", modo)
                if modo == "real":
                    st.success(f"Correo enviado a {destino_ok}. Revise su bandeja (y la carpeta de spam).")
                else:
                    st.warning("Está en **modo prueba**: el correo no salió; quedó en la pestaña “Correos de prueba”.")

pest_enviar, pest_ingreso, pest_directorio, pest_registro, *pest_prueba = st.tabs(
    ["Enviar avisos", "Ingreso de información", "Directorio de correos", "Envíos realizados"]
    + (["Correos de prueba"] if modo == "prueba" else []))


@st.cache_data(show_spinner="Leyendo la tabla…")
def leer_tabla(contenido: bytes) -> dict:
    # El archivo se procesa en memoria y no se guarda: contiene datos de pacientes.
    # Devuelve la «tabla del día» (sin datos del paciente); las reglas se aplican con lector.armar_datos.
    return lector.leer_excel(contenido)


# ---- Enviar avisos --------------------------------------------------------------------
with pest_enviar:
    archivo = st.file_uploader("Suba la tabla quirúrgica del día (Excel .xlsx)", type=["xlsx", "xlsm"])
    tabla_excel = fecha_tabla = datos = None
    if archivo is not None:
        contenido = archivo.getvalue()
        if not lector.es_tabla_quirurgica(contenido, ".xlsx"):
            st.error("No parece una tabla quirúrgica: no se encontró el título “TABLA QUIRÚRGICA …” en las primeras filas.")
        else:
            try:
                tabla_excel = leer_tabla(contenido)
                fecha_tabla = tabla_excel["fecha"]
            except lector.ErrorTabla as e:
                st.error(str(e))
        if tabla_excel:
            # La planilla se guarda como «tabla del día» (sin datos del paciente). Si ya había una distinta
            # para ese día, no se cambia nada hasta que el usuario revise las diferencias y presione «Aplicar».
            try:
                carga = tabla_dia.cargar_planilla(TABLAS, tabla_excel, archivo.name,
                                                  st.session_state.get("ing_quien") or "", DESDE)
                ingreso.aviso_carga(TABLAS, tabla_excel, archivo.name, carga, DESDE)
            except tabla_dia.ErrorTablaDia as e:
                st.error(str(e))
    else:
        # Sin planilla: se puede usar una tabla del día ya guardada (planilla cargada antes o ingresada a mano).
        fechas_manual = tabla_dia.fechas_con_cirugias(TABLAS)
        if fechas_manual:
            fecha_tabla = st.selectbox("…o use una tabla del día ya guardada:", [None] + fechas_manual,
                                       format_func=lambda f: "Elegir un día…" if f is None else avisos.fecha_larga(f))
    st.session_state["tabla_excel"] = tabla_excel  # para comparar en «Ingreso de información» (sin datos del paciente)
    manuales, editadas = [], []
    if fecha_tabla:
        try:
            dia = tabla_dia.leer_dia(TABLAS, fecha_tabla)
            manuales = [r for r in tabla_dia.activas(dia) if r.get("origen", "manual") == "manual"]
            editadas = [r for r in tabla_dia.activas(dia) if r.get("origen") == "excel" and r.get("editada")]
            # Las filas de la planilla que nadie tocó salen de la planilla guardada, igual que siempre.
            datos = lector.armar_datos(tabla_dia.tabla_para_avisos(dia, lugar=config.get("NOMBRE_SERVICIO"),
                                                                   tabla_excel=tabla_excel))
        except (lector.ErrorTabla, tabla_dia.ErrorTablaDia) as e:
            st.error(str(e))
    if datos is not None:

        # ¿Esta planilla (misma fecha) ya se envió? Se pregunta qué hacer con quienes ya recibieron el correo.
        envios = avisos.leer_envios(ENVIOS)
        previos = avisos.envios_de_la_tabla(envios, datos["fecha"], modo)
        clave_nueva = f"como_nueva_{datos['fecha']}_{modo}"
        if previos:
            personas = len({e["clave"] for e in previos})
            st.warning(f"Esta planilla ({avisos.fecha_larga(datos['fecha'])}) ya se envió antes a **{personas} "
                       f"persona{'s' if personas != 1 else ''}** (último envío: {previos[-1]['enviado_en'][:16]}).")
            opcion = st.radio("¿Qué hago con quienes ya recibieron el correo?",
                              ["Mantener lo enviado: solo enviar a pendientes y a quienes tengan cambios",
                               "Tratarla como nueva: volver a enviar a todos, con asunto «CORRECCIÓN»"],
                              key=f"radio_{clave_nueva}")
            if opcion.startswith("Tratarla"):
                # Se olvida solo lo enviado ANTES de este momento: lo que se envíe después sí cuenta.
                st.session_state.setdefault(clave_nueva, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            else:
                st.session_state.pop(clave_nueva, None)
        # Horas corregidas en la app («Revisar en la tabla»): se leen antes de armar los correos.
        # Lo corregido en «Revisar en la tabla» (hora, columna B o nombre para un cargo por confirmar)
        # se lee antes de armar los correos. Dura mientras la página esté abierta.
        grupos = revision.agrupar(datos)
        correcciones, usar_b, asignados = {}, set(), {}
        for g in grupos:
            for it in g["items"]:
                if it.get("fila_hora"):
                    hora = revision.interpretar_correccion(st.session_state.get(f"corr_{datos['fecha']}_{it['fila_hora']}", ""))
                    if hora:
                        correcciones[it["fila_hora"]] = hora
                if it.get("filas_cruzadas") and st.session_state.get(f"col_{datos['fecha']}_{it['filas_cruzadas'][0]}", "D") == "B":
                    usar_b.update(it["filas_cruzadas"])
                if it.get("fila_vacante"):
                    nombre = " ".join(st.session_state.get(f"vac_{datos['fecha']}_{it['fila_vacante']}", "").split())
                    if nombre:
                        asignados[it["fila_vacante"]] = nombre
        lista = avisos.armar_avisos(revision.aplicar_correcciones(datos, correcciones, usar_b, asignados),
                                    avisos.leer_directorio(DIRECTORIO), envios, modo,
                                    como_nueva_desde=st.session_state.get(clave_nueva))
        # Personas que aparecen en algo "para revisar" (se marcan con ⚠️ en el paso 2).
        afectados = {lector.clave_alias(n) for g in grupos if not g["informativo"] for it in g["items"]
                     for n in it["personas"]}
        # Resumen de la tabla
        with st.container(border=True):
            st.markdown(" · ".join(x for x in [
                f"**Tabla del {avisos.fecha_larga(datos['fecha'])}**", (datos.get("lugar") or "").title(),
                f"✍️ incluye {len(manuales)} cirugía{'s' if len(manuales) != 1 else ''} ingresada"
                f"{'s' if len(manuales) != 1 else ''} a mano" if manuales else "",
                f"✏️ {len(editadas)} de la planilla editada{'s' if len(editadas) != 1 else ''} en la app"
                if editadas else ""] if x)
                        + "  \n:gray[Del paciente solo se usa el procedimiento; el archivo no se guarda.]")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Personas", len(lista))
            m2.metric("Por enviar", sum(a.estado in ("listo", "actualizacion") for a in lista))
            m3.metric("Ya enviados", sum(a.estado == "ya_enviado" for a in lista))
            m4.metric("Sin correo", sum(a.estado == "sin_correo" for a in lista))
        # Revisar en la tabla: agrupado por tipo, con qué hizo la app y a quién afecta
        if grupos:
            n_rev = sum(len(g["items"]) for g in grupos if not g["informativo"])
            n_inf = sum(len(g["items"]) for g in grupos if g["informativo"])
            titulo = "Revisar en la tabla · " + " · ".join(x for x in [
                f"⚠️ {n_rev} para revisar" if n_rev else "", f"ℹ️ {n_inf} informativo{'s' if n_inf != 1 else ''}" if n_inf else ""] if x)
            with st.expander(titulo, expanded=n_rev > 0):
                if n_rev:
                    st.caption("Las personas afectadas aparecen con ⚠️ en el paso 2: revise su correo antes de enviar.")
                for g in grupos:
                    if g["informativo"]:
                        continue
                    st.markdown(f"**{g['icono']} {g['nombre']} ({len(g['items'])})**")
                    for it in g["items"]:
                        with st.container(border=True):
                            accion = it["accion"]
                            if it.get("fila_hora") in correcciones:
                                accion = f"Corregida a {correcciones[it['fila_hora']]} (en la tabla dice «{it.get('hora')}»)."
                            elif it.get("filas_cruzadas") and it["filas_cruzadas"][0] in usar_b:
                                accion = f"Corregido: se usa la columna B ({it['opcion_b']})."
                            st.markdown(f"**{it['titulo']}**  \n{it['detalle']}  \n:green[→ {accion}]")
                            if it["personas"]:
                                st.caption("Afecta a: " + ", ".join(it["personas"]))
                            if it.get("fila_hora"):
                                clave = f"corr_{datos['fecha']}_{it['fila_hora']}"
                                c_hora, c_msg = st.columns([1, 3], vertical_alignment="bottom")
                                c_hora.text_input("Hora correcta (opcional)", key=clave, placeholder="ej. 18:00")
                                if it["fila_hora"] in correcciones:
                                    c_msg.markdown(f":green[✅ Los correos de estas personas usarán las **{correcciones[it['fila_hora']]}**.]")
                                elif st.session_state.get(clave, "").strip():
                                    c_msg.markdown(":red[No se entiende esa hora. Escríbala como 18:00.]")
                            if it.get("filas_cruzadas"):
                                st.radio("¿Cuál columna es la correcta?", ["D", "B"], horizontal=False,
                                         key=f"col_{datos['fecha']}_{it['filas_cruzadas'][0]}",
                                         format_func=lambda x, it=it: (f"Columna D (como ahora): {it['opcion_d']}" if x == "D"
                                                                       else f"Columna B: {it['opcion_b']}"))
                for g in grupos:
                    if g["informativo"]:
                        st.markdown(f"**{g['icono']} {g['nombre']} ({len(g['items'])})** · :gray[opcional: si ya sabe quién "
                                    "lo cubre, escriba su nombre; si no, déjelo vacío]")
                        for it in g["items"]:
                            c_txt, c_nombre = st.columns([3, 2], vertical_alignment="center")
                            asignado = asignados.get(it.get("fila_vacante"))
                            c_txt.markdown(f"**{it['titulo']}** · {it['detalle']}  \n"
                                           + (f":green[→ Se avisará a **{revision.nombre_bonito(asignado)}** en este cargo.]"
                                              if asignado else ":gray[No hay a quién avisar.]"))
                            if it.get("fila_vacante"):
                                c_nombre.text_input("Nombre (opcional)", key=f"vac_{datos['fecha']}_{it['fila_vacante']}",
                                                    placeholder="Vacío = sigue por confirmar", label_visibility="collapsed")
        # Parte final: se muestra ordenada, pero no va en los correos
        if datos["no_importado"]:
            secciones = revision.ordenar_parte_final(datos["no_importado"])
            with st.expander("Parte final de la tabla: turnos y distribución · no va en los correos"):
                columnas = st.columns(2)
                for i, sec in enumerate(secciones):
                    with columnas[i % 2].container(border=True):
                        st.markdown(f"**{sec['titulo']}**")
                        st.markdown("\n".join(
                            f"- **{l['rotulo']}** → {l['valor']}" if l["rotulo"] else f"- {l['valor']}"
                            for l in sec["lineas"]) or ":gray[(sin datos)]")
                if st.toggle("Ver filas originales de la tabla", key="final_original"):
                    st.dataframe(pd.DataFrame(datos["no_importado"]), hide_index=True, width="stretch")

        # Paso 1: correos que faltan
        faltan = [a for a in lista if a.estado == "sin_correo"]
        with st.container(border=True):
            interfaz.encabezado_paso(1, f"Correos que faltan ({len(faltan)})" if faltan else "Correos del personal",
                                     listo=not faltan, detalle="" if faltan else "Todos tienen correo registrado.")
            if faltan:
                st.caption("Escriba el correo de cada persona. Se guarda y las próximas tablas lo usarán solas. "
                           "Puede dejar en blanco a quien no corresponda avisar.")
                tabla = st.data_editor(
                    pd.DataFrame([{"nombre_en_tabla": a.nombre_en_tabla, "cargo": ", ".join(a.cargos), "nombre": "",
                                   "correo": ""} for a in faltan]),
                    column_config={"nombre_en_tabla": st.column_config.TextColumn("Nombre en la tabla", disabled=True),
                                   "cargo": st.column_config.TextColumn("Cargo", disabled=True),
                                   "nombre": st.column_config.TextColumn("Nombre completo (opcional)"),
                                   "correo": st.column_config.TextColumn("Correo")},
                    hide_index=True, width="stretch", key=f"faltan-{datos['fecha']}-{len(faltan)}")
                if st.button("Guardar correos", type="primary"):
                    filas = tabla.fillna("").to_dict("records")
                    try:
                        n = avisos.registrar_correos(DIRECTORIO, filas)
                    except ValueError as e:
                        st.error(str(e))
                    else:
                        st.toast(f"Se guardaron {n} correos.")
                        st.rerun()

        # Paso 2: revisar
        enviables = ("listo", "actualizacion")
        with st.container(border=True):
            interfaz.encabezado_paso(2, "Revise los avisos")
            # Columna "Enviar": por defecto vienen marcados todos los que se pueden enviar.
            # La clave del editor depende de la lista: si cambia (p. ej. al guardar correos), se vuelve a lo marcado por defecto.
            firma = hashlib.sha256("|".join(f"{a.clave}:{a.estado}" for a in lista).encode()).hexdigest()[:12]
            st.session_state.setdefault("marcar", {})
            modo_marca = st.session_state["marcar"].get(firma, "pendientes")  # pendientes | todos | ninguno
            ya = sum(a.estado == "ya_enviado" for a in lista)
            c1 = c2 = c3 = st.container(horizontal=True, vertical_alignment="center", gap="small")
            # El interruptor se reinicia (apagado) cada vez que cambia la lista, p. ej. después de enviar.
            incluir = c3.toggle(f"Incluir ya enviados ({ya})", key=f"incluir_{firma}") if ya else False
            if c1.button(f"Marcar todos (incluye {ya} ya enviado{'s' if ya != 1 else ''})" if incluir else "Marcar todos"):
                st.session_state["marcar"][firma] = modo_marca = "todos" if incluir else "pendientes"
                st.session_state["vuelta_sel"] = st.session_state.get("vuelta_sel", 0) + 1
            if c2.button("Desmarcar todos"):
                st.session_state["marcar"][firma] = modo_marca = "ninguno"
                st.session_state["vuelta_sel"] = st.session_state.get("vuelta_sel", 0) + 1
            if ya:
                st.caption((f"Los {ya} «Ya enviado» (al final de la lista) quedan sin marcar para no repetirles el correo. " if ya != 1 else
                            "La persona «Ya enviado» (al final de la lista) queda sin marcar para no repetirle el correo. ")
                           + "Para reenviarles, active «Incluir ya enviados» y presione «Marcar todos», o márquelos a mano: "
                           "su correo saldrá con el asunto «CORRECCIÓN: …».")

            def marcado_por_defecto(a) -> bool:
                if modo_marca == "todos":
                    return a.estado != "sin_correo"
                return modo_marca == "pendientes" and a.estado in enviables
            estados = [a.estado for a in lista]
            tabla_avisos = pd.DataFrame([{"Enviar": marcado_por_defecto(a),
                                          "Nombre en la tabla": ("⚠️ " if a.clave in afectados else "") + a.nombre_en_tabla,
                                          "Correo": a.correo or "—",
                                          "Cargo": ", ".join(a.cargos), "Desde": a.primera_hora,
                                          "Cirugías / turnos": len(a.lineas),
                                          "Estado": interfaz.ETIQUETAS_COLOR[a.estado]} for a in lista])
            seleccion = st.data_editor(
                tabla_avisos.style.apply(lambda fila: [interfaz.COLOR_FILA.get(estados[fila.name], "")] * len(fila), axis=1),
                column_config={"Enviar": st.column_config.CheckboxColumn(
                    "Enviar", help="Desmarque a quien no quiera enviarle el correo")},
                disabled=["Nombre en la tabla", "Correo", "Cargo", "Desde", "Cirugías / turnos", "Estado"],
                hide_index=True, width="stretch", key=f"sel_{firma}_{st.session_state.get('vuelta_sel', 0)}")
            # Simbología de la tabla
            st.caption(("⚠️ Aparece en «Revisar en la tabla»: revise su correo antes de enviar. · " if afectados else "")
                       + "🟢 Listo para enviar · 🔵 Actualización: la tabla cambió desde el último envío · "
                       "⚪ Ya enviado (sin marcar) · 🟠 Falta el correo")
            marcados = [a for i, a in enumerate(lista) if bool(seleccion.loc[i, "Enviar"])]
            # Quien ya recibió este mismo aviso viene desmarcado; si se marca a mano, se le reenvía.
            sin_correo_marcados = [a for a in marcados if a.estado == "sin_correo"]
            if sin_correo_marcados:
                st.warning(f"{len(sin_correo_marcados)} marcados no se enviarán porque les falta el correo "
                           "(agréguelo en el paso 1 o en “Directorio de correos”): "
                           + ", ".join(a.nombre_en_tabla for a in sin_correo_marcados))
            # Se elige por clave (no el aviso mismo): así la vista previa siempre muestra el correo actualizado,
            # aunque después se corrija una hora, una columna o un nombre.
            por_clave = {a.clave: a for a in lista}
            clave_elegida = st.selectbox("Ver el correo de:", list(por_clave),
                                         format_func=lambda c: ("⚠️ " if c in afectados else "")
                                         + f"{por_clave[c].nombre_en_tabla} ({avisos.ESTADOS[por_clave[c].estado]})")
            elegido = por_clave.get(clave_elegida)
            if elegido:
                st.html(interfaz.tarjeta_correo(elegido.cuerpo, avisos.asunto_de_envio(elegido),
                                                config.get("SMTP_REMITENTE") or "Aviso de pabellón",
                                                elegido.correo or "(falta el correo)", elegido.estado == "ya_enviado"))

        # Paso 3: enviar
        por_enviar = [a for a in marcados if a.estado != "sin_correo"]
        reenvios = sum(a.estado == "ya_enviado" for a in por_enviar)
        correcciones = sum(avisos.asunto_de_envio(a).startswith(avisos.PREFIJO_CORRECCION) for a in por_enviar)
        desmarcados = sum(a.estado in enviables for a in lista) - (len(por_enviar) - reenvios)
        n_txt = f"{len(por_enviar)} correo{'s' if len(por_enviar) != 1 else ''}"
        with st.container(border=True, key="zona_envio"):
            interfaz.encabezado_paso(3, "Enviar")
            if not por_enviar:
                st.write("No hay correos marcados para enviar." if desmarcados else
                         "No hay correos pendientes de envío para esta tabla.")
            else:
                act = sum(a.estado == "actualizacion" for a in por_enviar)
                s_ = "s" if len(por_enviar) != 1 else ""
                st.html(f'<div class="grande"><span class="num-grande">{len(por_enviar)}</span> '
                        f'correo{s_} listo{s_} para enviar</div>')
                detalle = " ".join(x for x in [
                    f"{act} {'es actualización' if act == 1 else 'son actualizaciones'} porque la tabla cambió." if act else "",
                    f"**{correcciones} {'lleva' if correcciones == 1 else 'llevan'} «CORRECCIÓN» en el asunto** "
                    f"(ya había{'n' if correcciones != 1 else ''} recibido una versión)." if correcciones else "",
                    f"**{desmarcados} desmarcado{'s' if desmarcados != 1 else ''} no se enviará{'n' if desmarcados != 1 else ''}.**" if desmarcados else "",
                    "Las personas sin correo no recibirán aviso." if faltan else ""] if x)
                if detalle:
                    st.markdown(detalle)
                ok = st.checkbox(f"Revisé la lista y quiero enviar {n_txt}"
                                 + (f" ({correcciones} como corrección)" if correcciones else "")
                                 + (" (modo prueba)" if modo == "prueba" else ""))
                if st.button(f"✉️  Enviar {n_txt}", type="primary", disabled=not ok, width="stretch"):
                    errores, enviados = [], 0
                    barra = st.progress(0.0, text="Enviando…")
                    try:
                        with correo.Enviador(config, BANDEJA) as enviador:
                            for i, a in enumerate(por_enviar, 1):
                                try:
                                    enviador.enviar(a.correo, avisos.asunto_de_envio(a), a.cuerpo)
                                    avisos.anotar_envio(ENVIOS, a, modo, "enviado")
                                    enviados += 1
                                except RuntimeError as e:
                                    avisos.anotar_envio(ENVIOS, a, modo, f"error: {e}")
                                    errores.append(str(e))
                                barra.progress(i / len(por_enviar), text=f"Enviando… {i}/{len(por_enviar)}")
                    except RuntimeError as e:
                        st.error(str(e))
                    else:
                        barra.empty()
                        interfaz.resumen_envio(enviados, len(errores), max(desmarcados, 0), modo)
                        for e in errores:
                            st.error(e)
                        st.button("Actualizar estados")

# ---- Ingreso de información ----------------------------------------------------------------
with pest_ingreso:
    ingreso.mostrar(TABLAS, st.session_state.get("tabla_excel"),
                    [v["nombre_en_tabla"] for v in avisos.leer_directorio(DIRECTORIO).values()],
                    desde=DESDE)

# ---- Directorio -------------------------------------------------------------------------
with pest_directorio:
    st.caption("Cómo aparece cada persona en la tabla y su correo. Puede corregir, agregar filas o borrarlas. "
               "Una misma abreviatura corresponde siempre a la misma persona.")
    directorio = avisos.leer_directorio(DIRECTORIO)
    df = pd.DataFrame([{k: v[k] for k in ("nombre_en_tabla", "nombre", "correo")} for v in directorio.values()],
                      columns=["nombre_en_tabla", "nombre", "correo"])
    editado = st.data_editor(df, num_rows="dynamic", hide_index=True, width="stretch",
                             column_config={"nombre_en_tabla": st.column_config.TextColumn("Nombre en la tabla", required=True),
                                            "nombre": st.column_config.TextColumn("Nombre completo"),
                                            "correo": st.column_config.TextColumn("Correo", required=True)},
                             key="directorio")
    if st.button("Guardar directorio"):
        filas = editado.fillna("").to_dict("records")
        try:
            for f in filas:
                if f["nombre_en_tabla"].strip():
                    avisos.validar_correo(f["correo"])
        except ValueError as e:
            st.error(str(e))
        else:
            if DIRECTORIO.exists():  # respaldo antes de sobrescribir
                DIRECTORIO.with_suffix(".respaldo.csv").write_bytes(DIRECTORIO.read_bytes())
            avisos.guardar_directorio(DIRECTORIO, {})
            n = avisos.registrar_correos(DIRECTORIO, filas)
            st.toast(f"Directorio guardado ({n} personas).")
            st.rerun()

# ---- Registro ---------------------------------------------------------------------------
with pest_registro:
    envios = avisos.leer_envios(ENVIOS)
    if not envios:
        st.write("Aún no se han enviado correos.")
    else:
        st.dataframe(pd.DataFrame(envios[::-1]), hide_index=True, width="stretch")

if pest_prueba:
    with pest_prueba[0]:
        if BANDEJA.exists():
            st.code(BANDEJA.read_text(encoding="utf-8")[-30000:], language=None)
        else:
            st.write("Todavía no hay correos de prueba.")
