"""Etapa 8: la planilla se guarda como tabla del día; editar sus filas y volver a cargarla.
Todos los datos son FICTICIOS (nombres inventados, RUT 11.111.111-1 de ejemplo que nunca se guarda)."""
import io
import json

import openpyxl
import pytest

import avisos
import lector
import revision
import tabla_dia
from tests.test_ingreso import FECHA, cirugia

QUIEN = "Operadora Ficticia"
ETIQUETAS = ["ANESTESISTA:", "ENFERMERA/O:", "AUX. ANEST:", "ARSENALERA:", "PABELLONERA:", "AUX. DE SERVICIO:"]


def planilla(bloques, filas_vacias_arriba=0) -> bytes:
    """Planilla con el formato de la tabla quirúrgica: por pabellón, cirugías (hora en A, paciente ficticio,
    diagnóstico, procedimiento y cirujano en B) y un equipo (cargo en C, nombre en D)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([None, "TABLA QUIRÚRGICA JUEVES 17 DE DICIEMBRE DE 2026", "PABELLON QX. CENTRAL"])
    for _ in range(filas_vacias_arriba):
        ws.append([None])
    for pab, esp, cirugias, equipo in bloques:
        ws.append([None, f"PABELLON {pab}", esp])
        filas = []
        for hora, proc in cirugias:
            filas += [[hora, "PACIENTE FICTICIO 11.111.111-1 FICHA 1 40 AÑOS"], [None, "DIAGNÓSTICO FICTICIO"],
                      [None, proc], [None, "DR. CIRUJANO"]]
        while len(filas) < len(equipo):
            filas.append([None, None])
        for i, nombre in enumerate(equipo):
            filas[i] = filas[i][:2] + [ETIQUETAS[i], nombre]
        for f in filas:
            ws.append(f)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def eq(p):
    return [f"ANEST {p}", f"ENF {p}", f"AUXA {p}", f"ARS {p}", f"PAB {p}", f"AUXS {p}"]


# P4: dos cirugías con el mismo equipo · P6: urgencia (equipo sin cirugía = turno)
# P7: «2H» después de «17H» (queda para revisar) · P8: una sola cirugía
BASE = [(4, "CIRUGÍA GENERAL", [("8:00H", "COLECISTECTOMÍA"), ("10:00H", "HERNIOPLASTÍA")], eq("P4")),
        (6, "URGENCIA", [], eq("P6")),
        (7, "TRAUMATOLOGÍA", [("17H", "OSTEOSÍNTESIS"), ("2H", "ARTROSCOPÍA")], eq("P7")),
        (8, "UROLOGÍA", [("9:00H", "RTU")], eq("P8"))]


def leer(bloques=BASE, **kw):
    return lector.leer_excel(planilla(bloques, **kw))


def correos(datos):
    return {a.clave: (a.asunto, a.cuerpo) for a in avisos.armar_avisos(datos, {}, [], "prueba")}


def datos_guardados(carpeta):
    return lector.armar_datos(tabla_dia.tabla_para_avisos(tabla_dia.leer_dia(carpeta, FECHA)))


def por_clave(carpeta):
    return {r["clave_excel"]: r for r in tabla_dia.leer_dia(carpeta, FECHA)["cirugias"] if r.get("origen") == "excel"}


def participaciones(datos, pabellon):
    return sorted((p["nombre"], p["inicio"]) for p in datos["participaciones"] if p["pabellon"] == f"Pabellón {pabellon}")


def test_importar_guarda_sin_paciente_y_da_los_mismos_avisos(tmp_path):
    tabla_dia.crear(tmp_path, FECHA, cirugia(pabellon=9, hora="11:00"), QUIEN)      # una ingresada a mano antes
    tabla = leer()
    manual = tabla_dia.activas(tabla_dia.leer_dia(tmp_path, FECHA))
    antes = lector.armar_datos(tabla_dia.combinar(tabla, FECHA, manual))            # como se armaban hasta hoy
    r = tabla_dia.cargar_planilla(tmp_path, tabla, "tabla_ficticia.xlsx", QUIEN)
    assert r == {"tipo": "importada", "n": 6}
    despues = datos_guardados(tmp_path)
    assert correos(despues) == correos(antes) and len(correos(antes)) == 30
    assert despues["observaciones"] == antes["observaciones"]
    regs = tabla_dia.leer_dia(tmp_path, FECHA)["cirugias"]
    assert [r["id"] for r in regs] == ["M-001", "E-001", "E-002", "E-003", "E-004", "E-005", "E-006"]
    assert all(r["origen"] == "excel" and not r["editada"] for r in regs[1:])
    # Nada del paciente en disco (el Excel trae nombre, RUT, ficha, edad y diagnóstico ficticios).
    texto = "".join(p.read_text(encoding="utf-8") for p in tmp_path.iterdir())
    for dato in ("PACIENTE", "11.111.111", "FICHA", "DIAGNÓSTICO"):
        assert dato not in texto
    assert all(r["cirujano"] == "DR. CIRUJANO" for r in regs if r.get("tipo") == "cirugia")  # el cirujano sí se guarda
    # Subir la misma planilla otra vez no cambia nada.
    version = tabla_dia.leer_dia(tmp_path, FECHA)["version"]
    assert tabla_dia.cargar_planilla(tmp_path, leer(), "copia.xlsx", QUIEN)["tipo"] == "igual"
    assert tabla_dia.leer_dia(tmp_path, FECHA)["version"] == version
    assert tabla_dia.fechas_con_cirugias(tmp_path) == [FECHA]


def test_estados_de_la_planilla_guardada(tmp_path):
    tabla_dia.importar(tmp_path, leer(), "t.xlsx", QUIEN)
    est = tabla_dia.estados_del_dia(tabla_dia.leer_dia(tmp_path, FECHA))
    ids = {k: r["id"] for k, r in por_clave(tmp_path).items()}
    # Solo la cirugía con la hora dudosa queda para revisar (no la de las 17:00, aunque compartan equipo).
    assert est[ids["7|14:00|cirugia|1"]] == "para_revisar" and est[ids["7|17:00|cirugia|1"]] == "completa"
    reg = por_clave(tmp_path)["7|14:00|cirugia|1"]
    otras, excel = tabla_dia.contexto(tabla_dia.leer_dia(tmp_path, FECHA))
    probs = tabla_dia.problemas(reg, otras, excel)
    assert [p["texto"] for p in probs] == [
        "La hora «2H» se leyó como 14:00, pero la cirugía anterior del mismo pabellón es a las 17:00."]
    tabla_dia.marcar_revisado(tmp_path, FECHA, reg["id"], probs[0]["texto"], QUIEN)
    assert tabla_dia.estados_del_dia(tabla_dia.leer_dia(tmp_path, FECHA))[reg["id"]] == "completa"


def test_editar_una_fila_de_la_planilla(tmp_path):
    tabla_dia.importar(tmp_path, leer(), "t.xlsx", QUIEN)
    original = datos_guardados(tmp_path)
    reg = por_clave(tmp_path)["4|10:00|cirugia|1"]
    nuevo, cambios = tabla_dia.modificar(tmp_path, FECHA, reg["id"], {**reg, "hora": "11:00"}, QUIEN, antes=reg)
    assert cambios == {"hora": ["10:00", "11:00"], "editada": [False, True]}
    datos = datos_guardados(tmp_path)
    # La de las 08:00 sigue desde la planilla con su equipo; la editada avisa a las 11:00. Nadie queda repetido.
    p4 = participaciones(datos, 4)
    assert len(p4) == 12 and p4.count(("ANEST P4", "08:00")) == 1 and p4.count(("ANEST P4", "11:00")) == 1
    assert participaciones(datos, 7) == participaciones(original, 7)
    # Deshacer la edición: vuelve a tomarse de la planilla y los avisos son los de siempre.
    n = tabla_dia.historial_de(tmp_path, FECHA, reg["id"])[0]["n"]
    tabla_dia.deshacer(tmp_path, FECHA, n, QUIEN)
    assert por_clave(tmp_path)["4|10:00|cirugia|1"]["editada"] is False
    assert correos(datos_guardados(tmp_path)) == correos(original)


def test_editada_aparece_asi_en_revisar_en_la_tabla(tmp_path):
    tabla_dia.importar(tmp_path, leer(), "t.xlsx", QUIEN)
    reg = por_clave(tmp_path)["8|09:00|cirugia|1"]
    tabla_dia.modificar(tmp_path, FECHA, reg["id"], {**reg, "equipo": {**reg["equipo"], "Arsenalera/o": "POR CONFIRMAR"}},
                        QUIEN, antes=reg)
    pc = next(g for g in revision.agrupar(datos_guardados(tmp_path)) if g["clave"] == "por_confirmar")["items"]
    assert pc[0]["titulo"].startswith(f"Editada en la app ({reg['id']})")
    assert lector.fila_manual("E-003") == 500030 and lector.id_de_fila(500031) == "E-003"
    assert lector.id_de_fila(100011) == "M-001" and lector.id_de_fila(25) is None


def test_eliminar_filas_de_la_planilla(tmp_path):
    tabla_dia.importar(tmp_path, leer(), "t.xlsx", QUIEN)
    original = datos_guardados(tmp_path)
    k = {c: r["id"] for c, r in por_clave(tmp_path).items()}
    # Única cirugía de su equipo: su equipo no debe quedar avisado como turno sin hora.
    tabla_dia.eliminar(tmp_path, FECHA, [k["8|09:00|cirugia|1"], k["6|sin hora|equipo|1"], k["7|17:00|cirugia|1"]], QUIEN)
    datos = datos_guardados(tmp_path)
    assert participaciones(datos, 8) == [] and participaciones(datos, 6) == []
    assert participaciones(datos, 7) == sorted((n, "14:00") for n in eq("P7"))    # la otra cirugía conserva el equipo
    assert not any(o["tipo"] == "equipo_sin_cirugia" for o in datos["observaciones"])
    tabla_dia.recuperar(tmp_path, FECHA, [k["8|09:00|cirugia|1"], k["6|sin hora|equipo|1"], k["7|17:00|cirugia|1"]], QUIEN)
    assert correos(datos_guardados(tmp_path)) == correos(original)


def test_crear_a_mano_se_compara_con_la_planilla_guardada(tmp_path):
    tabla_dia.importar(tmp_path, leer(), "t.xlsx", QUIEN)
    with pytest.raises(tabla_dia.ErrorTablaDia, match="planilla Excel ya tiene una cirugía en el Pabellón 4 a las 08:00"):
        tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)
    k = por_clave(tmp_path)
    tabla_dia.eliminar(tmp_path, FECHA, [k["4|08:00|cirugia|1"]["id"]], QUIEN)
    assert tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)["id"] == "M-001"   # ya no choca: la de la planilla se eliminó


V2 = [(4, "CIRUGÍA GENERAL", [("8:00H", "COLECISTECTOMÍA LAPAROSCÓPICA"), ("10:00H", "HERNIOPLASTÍA")], eq("P4")),
      (6, "URGENCIA", [], eq("P6")),
      (7, "TRAUMATOLOGÍA", [("17H", "OSTEOSÍNTESIS"), ("2H", "ARTROSCOPÍA")], eq("P7")[:4] + ["PAB NUEVA", "AUXS P7"]),
      (10, "GINECOLOGÍA", [("12:00H", "HISTERECTOMÍA")], eq("P10"))]               # P8 ya no aparece


def _importar_y_editar(carpeta):
    tabla_dia.importar(carpeta, leer(), "v1.xlsx", QUIEN)
    reg = por_clave(carpeta)["4|08:00|cirugia|1"]
    tabla_dia.modificar(carpeta, FECHA, reg["id"], {**reg, "equipo": {**reg["equipo"], "Anestesista": "DRA. EDITADA"}},
                        QUIEN, antes=reg)
    return reg["id"]


def test_volver_a_cargar_con_diferencias_por_defecto(tmp_path):
    id_editada = _importar_y_editar(tmp_path)
    r = tabla_dia.cargar_planilla(tmp_path, leer(V2), "v2.xlsx", QUIEN)
    assert r["tipo"] == "diferencias" and r["iguales"] == 2                          # P4 10:00 y P6
    cat = {c["clave"]: c for c in r["cambios"]}
    assert cat["4|08:00|cirugia|1"]["categoria"] == "distinta" and cat["4|08:00|cirugia|1"]["editada"]
    assert cat["4|08:00|cirugia|1"]["por_defecto"] is False                         # D9: se mantiene lo editado
    # En lo editado se muestra lo que se perdería al usar la planilla nueva.
    assert cat["4|08:00|cirugia|1"]["detalle"] == ["Procedimiento: COLECISTECTOMÍA → COLECISTECTOMÍA LAPAROSCÓPICA",
                                                   "Anestesista: DRA. EDITADA → ANEST P4"]
    assert cat["7|17:00|cirugia|1"]["detalle"] == ["Pabellonera/o: PAB P7 → PAB NUEVA"]
    assert cat["7|17:00|cirugia|1"]["por_defecto"] is True                          # sin editar: se usa la nueva
    assert cat["10|12:00|cirugia|1"]["categoria"] == "nueva"
    assert cat["8|09:00|cirugia|1"]["categoria"] == "no_aparece" and cat["8|09:00|cirugia|1"]["por_defecto"]
    # Nada cambió todavía: los avisos siguen saliendo de la planilla guardada.
    assert participaciones(datos_guardados(tmp_path), 8) != []

    cuenta = tabla_dia.aplicar_planilla(tmp_path, leer(V2), "v2.xlsx", {}, r["huella_guardada"], QUIEN)
    assert cuenta == {"actualizadas": 2, "mantenidas": 1, "agregadas": 1, "no_agregadas": 0, "eliminadas": 1,
                      "se_mantienen": 0}
    k = por_clave(tmp_path)
    assert k["4|08:00|cirugia|1"]["equipo"]["Anestesista"] == "DRA. EDITADA"
    assert k["4|08:00|cirugia|1"]["procedimiento"] == "COLECISTECTOMÍA"             # se mantuvo lo guardado
    assert k["8|09:00|cirugia|1"]["eliminada"] and k["8|09:00|cirugia|1"]["fila_excel"] is None
    datos = datos_guardados(tmp_path)
    assert participaciones(datos, 8) == [] and len(participaciones(datos, 10)) == 6
    assert ("PAB NUEVA", "17:00") in participaciones(datos, 7) and ("PAB P7", "17:00") not in participaciones(datos, 7)
    assert participaciones(datos, 4).count(("DRA. EDITADA", "08:00")) == 1
    assert tabla_dia.cargar_planilla(tmp_path, leer(V2), "v2.xlsx", QUIEN)["tipo"] == "igual"
    # La edición de antes ya no se deshace: la planilla se volvió a cargar después.
    h = tabla_dia.historial_de(tmp_path, FECHA, id_editada)
    assert h[0]["titulo"].startswith("La planilla nueva traía cambios: se mantuvo lo guardado")
    assert h[1]["accion"] == "modificar" and h[1]["deshacer"] == "planilla"
    with pytest.raises(tabla_dia.ErrorTablaDia, match="se volvió a cargar después"):
        tabla_dia.deshacer(tmp_path, FECHA, h[1]["n"], QUIEN)


def test_volver_a_cargar_con_decisiones_contrarias(tmp_path):
    _importar_y_editar(tmp_path)
    r = tabla_dia.comparar_planilla(tmp_path, leer(V2))
    decisiones = {"4|08:00|cirugia|1": True, "7|17:00|cirugia|1": False, "10|12:00|cirugia|1": False,
                  "8|09:00|cirugia|1": False}
    cuenta = tabla_dia.aplicar_planilla(tmp_path, leer(V2), "v2.xlsx", decisiones, r["huella_guardada"], QUIEN)
    assert cuenta == {"actualizadas": 2, "mantenidas": 1, "agregadas": 0, "no_agregadas": 1, "eliminadas": 0,
                      "se_mantienen": 1}
    k = por_clave(tmp_path)
    assert k["4|08:00|cirugia|1"]["procedimiento"] == "COLECISTECTOMÍA LAPAROSCÓPICA"
    assert k["4|08:00|cirugia|1"]["equipo"]["Anestesista"] == "ANEST P4" and not k["4|08:00|cirugia|1"]["editada"]
    assert k["7|17:00|cirugia|1"]["editada"] and k["10|12:00|cirugia|1"]["eliminada"]
    datos = datos_guardados(tmp_path)
    assert ("PAB P7", "17:00") in participaciones(datos, 7) and ("PAB NUEVA", "14:00") in participaciones(datos, 7)
    assert participaciones(datos, 10) == []
    assert len(participaciones(datos, 8)) == 6                                       # se mantuvo con sus datos
    # Si alguien cargó otra planilla entretanto, no se aplica sobre algo que no se revisó.
    with pytest.raises(tabla_dia.ErrorTablaDia, match="otra persona cargó otra planilla"):
        tabla_dia.aplicar_planilla(tmp_path, leer(BASE), "v1.xlsx", {}, r["huella_guardada"], QUIEN)


def test_filas_corridas_se_actualizan_solas(tmp_path):
    tabla_dia.importar(tmp_path, leer(), "v1.xlsx", QUIEN)
    antes = {c: r["fila_excel"] for c, r in por_clave(tmp_path).items()}
    original = correos(datos_guardados(tmp_path))
    assert tabla_dia.cargar_planilla(tmp_path, leer(filas_vacias_arriba=2), "v1b.xlsx", QUIEN) == {"tipo": "actualizada"}
    despues = {c: r["fila_excel"] for c, r in por_clave(tmp_path).items()}
    assert all(despues[c] == antes[c] + 2 for c in antes)
    assert correos(datos_guardados(tmp_path)) == original


def test_fila_que_vuelve_a_aparecer_no_se_duplica(tmp_path):
    tabla_dia.importar(tmp_path, leer(), "v1.xlsx", QUIEN)
    sin_p8 = BASE[:3]
    r = tabla_dia.comparar_planilla(tmp_path, leer(sin_p8))
    tabla_dia.aplicar_planilla(tmp_path, leer(sin_p8), "v2.xlsx", {"8|09:00|cirugia|1": False}, r["huella_guardada"], QUIEN)
    id_p8 = por_clave(tmp_path)["8|09:00|cirugia|1"]["id"]
    r = tabla_dia.comparar_planilla(tmp_path, leer())
    assert [(c["categoria"], c["detalle"]) for c in r["cambios"]] == [
        ("distinta", ["Vuelve a aparecer en la planilla, sin cambios."])]
    tabla_dia.aplicar_planilla(tmp_path, leer(), "v3.xlsx", {}, r["huella_guardada"], QUIEN)
    k = por_clave(tmp_path)["8|09:00|cirugia|1"]
    assert k["id"] == id_p8 and not k["editada"] and k["fila_excel"] is not None
    assert len(participaciones(datos_guardados(tmp_path), 8)) == 6                   # una sola vez
    assert len([r for r in tabla_dia.leer_dia(tmp_path, FECHA)["cirugias"] if r.get("origen") == "excel"]) == 6


def test_historial_de_la_importacion(tmp_path):
    tabla_dia.importar(tmp_path, leer(), "v1.xlsx", QUIEN)
    reg = por_clave(tmp_path)["8|09:00|cirugia|1"]
    h = tabla_dia.historial_de(tmp_path, FECHA, reg["id"])
    assert h[0]["titulo"] == "Se importó desde la planilla v1.xlsx" and h[0]["deshacer"] == "si"
    lineas = (tmp_path / f"{FECHA}.historial.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 6 and all(json.loads(l)["accion"] == "importar" for l in lineas)
