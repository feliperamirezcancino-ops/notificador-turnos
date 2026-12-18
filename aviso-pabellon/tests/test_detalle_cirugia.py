"""Cirujano e insumos (18-12-2026): se conservan, van en el correo de todo el equipo y nunca arrastran
datos de salud del paciente. Todos los datos son FICTICIOS."""
import io
import json

import openpyxl
import pytest

import avisos
import lector
import tabla_dia

PAC = "PACIENTE FICTICIO 11.111.111-1 FICHA 0000 40 AÑOS"
DIAG = "DIAGNÓSTICO FICTICIO RESERVADO"


def planilla(insumos: list[str]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    for f in [
        [None, "TABLA QUIRÚRGICA JUEVES 17 DE DICIEMBRE DE 2026", "PABELLON QX. CENTRAL"],
        [None, "PABELLON 4", "CIRUGÍA GENERAL"],
        ["8:00H", PAC, "ANESTESISTA:", "ANEST P4"],
        [None, DIAG, "ENFERMERA/O:", "ENF P4"],
        [None, "COLECISTECTOMÍA LAPAROSCÓPICA", "ARSENALERA:", "ARS P4"],
        *[[None, x, None, None] for x in insumos],
        [None, "DR. FICTICIO UNO / DRA. FICTICIA DOS", "PABELLONERA:", "PAB P4"],
    ]:
        ws.append(f)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize("lineas, esperado", [
    ([PAC, DIAG, "PROC", "CAJA LAPAROSCOPÍA N°2 - TORRE", "DR. UNO"], ("DR. UNO", "CAJA LAPAROSCOPÍA N°2 - TORRE", False)),
    ([PAC, DIAG, "PROC", "CAJA BÁSICA -", "BIPOLAR", "DR. UNO"], ("DR. UNO", "CAJA BÁSICA - BIPOLAR", False)),
    ([PAC, DIAG, "PROC", "DR. UNO", "DRA. DOS"], ("DR. UNO / DRA. DOS", None, False)),
    ([PAC, DIAG, "PROC", "CAJA BÁSICA - ALERGIA AL LÁTEX", "DR. UNO"], ("DR. UNO", None, True)),
    ([PAC, DIAG, "PROC", "AISLAMIENTO DE CONTACTO", "DR. UNO"], ("DR. UNO", None, True)),
    ([PAC, DIAG, "PROC", "PACIENTE VIH (+)", "DR. UNO"], ("DR. UNO", None, True)),
    ([PAC, DIAG, "PROC", "MLE ***ALERTA FICTICIA***", "DR. UNO"], ("DR. UNO", None, False)),  # *** nunca es insumo
    (["PACIENTE POR INFORMAR", "PROC"], (None, None, False)),
    (["PROC SIN PACIENTE", "OTRA LÍNEA"], (None, None, False)),  # sin línea de paciente: estructura dudosa
])
def test_detalle_de(lineas, esperado):
    assert lector.detalle_de(lineas) == esperado


def test_planilla_conserva_cirujano_e_insumos_y_los_pone_en_el_correo():
    datos = lector.extraer(planilla(["CAJA LAPAROSCOPÍA N°2 - TORRE DE VIDEO -", "BIPOLAR"]))
    correos = {a.clave: a.cuerpo for a in avisos.armar_avisos(datos, {}, [], "prueba")}
    assert len(correos) == 4  # los 4 del equipo; el cirujano no recibe aviso
    for cuerpo in correos.values():
        assert "   Cirujano/a: Dr. Ficticio Uno / Dra. Ficticia Dos" in cuerpo
        assert "   Insumos: CAJA LAPAROSCOPÍA N°2 - TORRE DE VIDEO - BIPOLAR" in cuerpo
    assert not any(o["tipo"] == "insumos_omitidos" for o in datos["observaciones"])


def test_insumos_con_datos_de_salud_no_se_guardan_ni_se_envian():
    contenido = planilla(["CAJA BÁSICA - PACIENTE ALÉRGICO AL LÁTEX"])
    tabla = lector.leer_excel(contenido)
    datos = lector.armar_datos(tabla)
    texto = json.dumps(tabla, ensure_ascii=False) + json.dumps(datos, ensure_ascii=False)
    texto += "".join(a.cuerpo for a in avisos.armar_avisos(datos, {}, [], "prueba"))
    for prohibido in ("ALÉRGICO", "LÁTEX", "11.111.111", "FICHA", DIAG):
        assert prohibido not in texto, prohibido
    assert [o["tipo"] for o in datos["observaciones"]] == ["insumos_omitidos"]
    # Aparece en «Revisar en la tabla» y en los problemas de la fila
    import revision
    grupos = {g["clave"]: g for g in revision.agrupar(datos)}
    assert len(grupos["insumos_omitidos"]["items"]) == 1
    fila = next(f for f in tabla_dia.filas_excel(tabla) if f["tipo"] == "cirugia")
    assert any("insumos" in t for t in tabla_dia.problemas_excel(fila, tabla))


def test_ingreso_a_mano_rechaza_datos_de_salud_en_insumos():
    base = {"pabellon": 4, "hora": "08:00", "procedimiento": "COLECISTECTOMÍA", "equipo": {}}
    ok = tabla_dia.validar(tabla_dia.normalizar_registro({**base, "insumos": "Insumos libres de látex",
                                                          "cirujano": "dr. ficticio"}), [], None)
    assert not ok["errores"]
    assert tabla_dia.normalizar_registro({**base, "cirujano": " dr.  ficticio "})["cirujano"] == "DR. FICTICIO"
    malo = tabla_dia.validar(tabla_dia.normalizar_registro({**base, "insumos": "alergia al látex"}), [], None)
    assert any("datos de salud" in e for e in malo["errores"])


def test_editar_insumos_queda_en_historial_y_cambia_el_correo(tmp_path):
    reg = tabla_dia.crear(tmp_path, "2026-12-17", {"pabellon": 4, "hora": "08:00", "procedimiento": "COLECISTECTOMÍA",
                                                   "equipo": {"Anestesista": "ANEST P4"}}, "X")
    dia = lambda: tabla_dia.combinar(None, "2026-12-17", tabla_dia.activas(tabla_dia.leer_dia(tmp_path, "2026-12-17")))  # noqa: E731
    antes = avisos.armar_avisos(lector.armar_datos(dia()), {}, [], "prueba")[0]
    tabla_dia.modificar(tmp_path, "2026-12-17", reg["id"], {**reg, "insumos": "Caja básica"}, "X")
    despues = avisos.armar_avisos(lector.armar_datos(dia()), {}, [], "prueba")[0]
    assert "Insumos: Caja básica" in despues.cuerpo and despues.huella != antes.huella
    historial = (tmp_path / "2026-12-17.historial.jsonl").read_text(encoding="utf-8")
    assert '"insumos"' in historial and "Caja básica" in historial
