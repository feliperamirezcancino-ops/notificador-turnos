"""Pruebas de «Revisar en la tabla» y de la parte final, con una tabla FICTICIA."""
import avisos
import lector
import revision
from tests.tabla_revision_ficticia import tabla_demo


def datos():
    return lector.extraer(tabla_demo())


def test_agrupa_casos_y_nunca_muestra_pacientes():
    grupos = {g["clave"]: g for g in revision.agrupar(datos())}
    assert list(grupos) == ["hora", "columnas", "sin_pareja", "por_confirmar"]
    assert grupos["por_confirmar"]["informativo"] and not grupos["hora"]["informativo"]

    hora = grupos["hora"]["items"][0]
    assert hora["fila_hora"] == 14 and hora["hora"] == "14:00" and "17:00" in hora["detalle"]
    assert hora["personas"] == ["Dra. Navarro", "Luis R.", "Sofía M.", "Tomás G."]

    cruzadas = grupos["columnas"]["items"]
    assert len(cruzadas) == 1 and cruzadas[0]["titulo"].startswith("Filas 4–5")   # dos filas, un solo caso
    assert "arsenalera/o = Cristina V." in cruzadas[0]["accion"] and ".." not in cruzadas[0]["accion"]

    sin_pareja = grupos["sin_pareja"]["items"]
    assert any("filas 22–24" in x["detalle"] for x in sin_pareja)                # sugiere el equipo huérfano

    texto = str(revision.agrupar(datos())) + str(revision.ordenar_parte_final(datos()["no_importado"]))
    assert "11.111.111" not in texto and "FICHA" not in texto.upper() and "DIAGNÓSTICO" not in texto.upper()


def test_corregir_hora_solo_cambia_esa_cirugia():
    d = datos()
    assert revision.interpretar_correccion("18") == "18:00" and revision.interpretar_correccion("abc") is None
    corregidos = revision.aplicar_correcciones(d, {14: "18:00"})
    horas = {(p["nombre"], p["inicio"]) for p in corregidos["participaciones"] if p.get("fila_cirugia") == 14}
    assert horas == {("DRA. NAVARRO", "18:00"), ("LUIS R.", "18:00"), ("SOFÍA M.", "18:00"), ("TOMÁS G.", "18:00")}
    assert all(p["inicio"] == "14:00" for p in d["participaciones"] if p.get("fila_cirugia") == 14)  # original intacto
    otras = [p for p in corregidos["participaciones"] if p.get("fila_cirugia") not in (14, None)]
    assert otras == [p for p in d["participaciones"] if p.get("fila_cirugia") not in (14, None)]
    luis = next(a for a in avisos.armar_avisos(corregidos, {}, [], "prueba") if a.nombre_en_tabla == "LUIS R.")
    assert "18:00 · Pabellón 9" in luis.cuerpo and "14:00" not in luis.cuerpo


def test_parte_final_ordenada():
    secciones = {s["titulo"]: s["lineas"] for s in revision.ordenar_parte_final(datos()["no_importado"])}
    assert list(secciones) == ["Anestesistas de turno", "Recuperación de anestesia", "Pabellones prolongados",
                               "Distribución auxiliares"]
    lineas = {(l["rotulo"], l["valor"]) for v in secciones.values() for l in v}
    assert ("", "Dra. Navarro, Dr. Fuentes") in lineas
    assert ("Enfermera/o", "M° José B. (hasta las 13:00), Carla L.") in lineas
    assert ("Enfermera/o diferido (11:00–20:00)", "Carmen T., Clara W.") in lineas
    assert ("Enfermera/o", "(sin asignar)") in lineas
    assert ("Pabellón 1 al 9 · Auxiliar de servicio", "Roberto N., Julia S.") in lineas


def test_columna_b_intercambia_cargos_solo_en_esas_filas():
    d = datos()
    item = next(it for g in revision.agrupar(d) if g["clave"] == "columnas" for it in g["items"])
    assert item["filas_cruzadas"] == [4, 5] and "Cristina V." in item["opcion_d"] and "Paula R." in item["opcion_b"]

    def cargos(datos_):
        return {(p["nombre"], p["cargo"]) for p in datos_["participaciones"] if p["fila"] in (4, 5)}
    assert cargos(d) == {("CRISTINA V.", "Arsenalera/o"), ("PAULA R.", "Pabellonera/o")}       # columna D
    con_b = revision.aplicar_correcciones(d, usar_b={4, 5})
    assert cargos(con_b) == {("PAULA R.", "Arsenalera/o"), ("CRISTINA V.", "Pabellonera/o")}   # columna B
    fuera = lambda x: [p for p in x["participaciones"] if p["fila"] not in (4, 5)]
    assert fuera(con_b) == fuera(d) and cargos(d) == {("CRISTINA V.", "Arsenalera/o"), ("PAULA R.", "Pabellonera/o")}
    paula = next(a for a in avisos.armar_avisos(con_b, {}, [], "prueba") if a.nombre_en_tabla == "PAULA R.")
    assert "Arsenalera/o" in paula.cuerpo and "Pabellonera/o" not in paula.cuerpo


def test_nombre_para_cargo_por_confirmar():
    d = datos()
    item = next(it for g in revision.agrupar(d) if g["clave"] == "por_confirmar" for it in g["items"])
    assert item["fila_vacante"] == 18
    sin_nombre = revision.aplicar_correcciones(d, asignados={18: "  "})       # vacío: no cambia nada
    assert sin_nombre["participaciones"] == d["participaciones"]
    con_nombre = revision.aplicar_correcciones(d, asignados={18: "nueva  persona z."})
    lista = avisos.armar_avisos(con_nombre, {}, [], "prueba")
    nueva = next(a for a in lista if a.nombre_en_tabla == "NUEVA PERSONA Z.")
    assert nueva.estado == "sin_correo" and nueva.cargos == ["Anestesista"]     # pedirá su correo en el paso 1
    assert "09:00 · Pabellón 15" in nueva.cuerpo and "Colecistectomía" in nueva.cuerpo
    assert len(lista) == len(avisos.armar_avisos(d, {}, [], "prueba")) + 1
