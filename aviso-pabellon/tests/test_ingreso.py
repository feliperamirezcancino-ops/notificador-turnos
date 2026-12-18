"""Etapa 5: ingreso manual de cirugías. Todos los datos son FICTICIOS."""
import io
import json

import openpyxl
import pytest

import avisos
import lector
import revision
import tabla_dia

FECHA = "2026-12-17"
EQUIPO = {"Anestesista": "DR. FUENTES", "Enfermera/o": "ELENA B.", "Auxiliar de anestesia": "TOMÁS G.",
          "Arsenalera/o": "DIEGO F.", "Pabellonera/o": "ROCÍO A.", "Auxiliar de servicio": "JULIA S."}


def cirugia(**cambios):
    base = {"pabellon": 4, "especialidad": "Cirugía general", "hora": "08:00", "procedimiento": "Colecistectomía",
            "equipo": dict(EQUIPO)}
    return {**base, **cambios}


def excel_equivalente() -> bytes:
    """La misma cirugía, pero en una planilla con el formato de la tabla quirúrgica."""
    wb = openpyxl.Workbook()
    ws = wb.active
    for f in [[None, "TABLA QUIRÚRGICA JUEVES 17 DE DICIEMBRE DE 2026", "PABELLON QX. CENTRAL"],
              [None, "PABELLON 4", "CIRUGÍA GENERAL"],
              ["8:00H", "PACIENTE FICTICIO 11.111.111-1 FICHA 1 40 AÑOS", "ANESTESISTA:", "DR. FUENTES"],
              [None, "DIAGNÓSTICO FICTICIO", "ENFERMERA/O:", "ELENA B."],
              [None, "COLECISTECTOMÍA", "AUX. ANEST:", "TOMÁS G."],
              [None, "DR. CIRUJANO", "ARSENALERA:", "DIEGO F."],
              [None, None, "PABELLONERA:", "ROCÍO A."],
              [None, None, "AUX. DE SERVICIO:", "JULIA S."]]:
        ws.append(f)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_crear_guarda_con_historial_y_sin_paciente(tmp_path):
    r1 = tabla_dia.crear(tmp_path, FECHA, cirugia(), "Operadora Ficticia", "este computador")
    r2 = tabla_dia.crear(tmp_path, FECHA, cirugia(hora="10:00"), "Operadora Ficticia")
    assert (r1["id"], r2["id"]) == ("M-001", "M-002")
    dia = tabla_dia.leer_dia(tmp_path, FECHA)
    assert dia["version"] == 2 and len(dia["cirugias"]) == 2
    assert dia["cirugias"][0]["origen"] == "manual" and dia["cirugias"][0]["creada"]["quien"] == "Operadora Ficticia"
    assert dia["cirugias"][0]["especialidad"] == "CIRUGÍA GENERAL"
    historial = tabla_dia.leer_historial(tmp_path, FECHA)
    assert [h["accion"] for h in historial] == ["crear", "crear"] and historial[1]["valores"]["hora"] == "10:00"
    assert not list(tmp_path.glob("*.tmp"))  # escritura atómica: no quedan temporales


def test_pide_quien_ingresa(tmp_path):
    with pytest.raises(tabla_dia.ErrorTablaDia, match="Quién ingresa"):
        tabla_dia.crear(tmp_path, FECHA, cirugia(), "  ")


def test_nunca_guarda_datos_del_paciente_ni_en_borrador(tmp_path):
    for borrador in (False, True):
        with pytest.raises(tabla_dia.ErrorTablaDia, match="datos del paciente"):
            tabla_dia.crear(tmp_path, FECHA, cirugia(procedimiento="Colecistectomía 11.111.111-1", borrador=borrador), "X")
    assert not (tmp_path / f"{FECHA}.json").exists()


def test_reglas_del_formulario(tmp_path):
    tabla_dia.crear(tmp_path, FECHA, cirugia(), "X")
    dia = tabla_dia.leer_dia(tmp_path, FECHA)["cirugias"]
    v = lambda **c: tabla_dia.validar(tabla_dia.normalizar_registro(cirugia(**c)), dia)  # noqa: E731
    assert v(pabellon=None)["errores"] == ["Elija el pabellón."]
    assert "del 1 al 18" in v(pabellon=25)["errores"][0]
    assert "M-001" in v(equipo={})["duplicado"]                                    # mismo pabellón y hora
    assert v(es_otra=True, equipo={})["duplicado"] is None                          # el usuario confirmó
    tabla_dia.crear(tmp_path, FECHA, cirugia(es_otra=True, equipo={}), "X")       # M-002, confirmada como otra
    dia = tabla_dia.leer_dia(tmp_path, FECHA)["cirugias"]
    assert tabla_dia.validar(dia[0], dia)["duplicado"] is None                       # M-001 ya no queda marcada
    choque = v(pabellon=6, equipo={"Anestesista": "dr. fuentes"})
    assert any("DR. FUENTES ya está en el Pabellón 4" in a for a in choque["avisos"])
    assert v(hora="12:00", equipo={})["estado"] == "para_revisar"                    # sin equipo
    assert v(hora="12:00", equipo={"Anestesista": "POR CONFIRMAR", "Enfermera/o": "ANA P."})["estado"] == "pendiente"
    assert v(pabellon=5)["estado"] == "para_revisar"                                 # todo el equipo ya está en el 4
    assert v(hora="12:00")["estado"] == "completa"


def test_duplicado_con_la_planilla_excel(tmp_path):
    excel = lector.leer_excel(excel_equivalente())
    v = tabla_dia.validar(tabla_dia.normalizar_registro(cirugia(equipo={})), [], excel)
    assert "planilla Excel ya tiene una cirugía en el Pabellón 4 a las 08:00" in v["duplicado"]
    with pytest.raises(tabla_dia.ErrorTablaDia, match="Es otra cirugía"):
        tabla_dia.crear(tmp_path, FECHA, cirugia(), "X", tabla_excel=excel)


def test_aviso_identico_por_excel_y_a_mano(tmp_path):
    # Criterio 9: la misma cirugía, ingresada por Excel o a mano, produce exactamente el mismo correo.
    por_excel = lector.armar_datos(lector.leer_excel(excel_equivalente()))
    tabla_dia.crear(tmp_path, FECHA, cirugia(cirujano="DR. CIRUJANO"), "X")
    manual = tabla_dia.activas(tabla_dia.leer_dia(tmp_path, FECHA))
    a_mano = lector.armar_datos(tabla_dia.combinar(None, FECHA, manual, lugar="PABELLON QX. CENTRAL"))
    correo = lambda d: {a.clave: (a.asunto, a.cuerpo) for a in avisos.armar_avisos(d, {}, [], "prueba")}  # noqa: E731
    assert correo(a_mano) == correo(por_excel)
    assert len(correo(a_mano)) == 6


def test_excel_mas_manual_y_mismas_reglas(tmp_path):
    tabla_dia.crear(tmp_path, FECHA, cirugia(pabellon=9, hora=None, procedimiento=None,
                                             equipo={"Anestesista": "POR CONFIRMAR", "Enfermera/o": "ana p."}), "X")
    tabla_dia.crear(tmp_path, FECHA, cirugia(pabellon=10, borrador=True), "X")  # el borrador no genera avisos
    manual = tabla_dia.activas(tabla_dia.leer_dia(tmp_path, FECHA))
    datos = lector.armar_datos(tabla_dia.combinar(lector.leer_excel(excel_equivalente()), FECHA, manual))
    ana = [p for p in datos["participaciones"] if p["nombre"] == "ANA P."]
    assert len(ana) == 1 and ana[0]["sin_hora"] and ana[0]["pabellon"] == "Pabellón 9"
    assert {p["pabellon"] for p in datos["participaciones"]} == {"Pabellón 4", "Pabellón 9"}
    aviso_ana = next(a for a in avisos.armar_avisos(datos, {}, [], "prueba") if a.nombre_en_tabla == "ANA P.")
    assert "Turno (sin hora en la tabla)" in aviso_ana.cuerpo
    # El cargo por confirmar aparece en «Revisar en la tabla» como ingresado a mano, no con una fila del Excel.
    pc = next(g for g in revision.agrupar(datos) if g["clave"] == "por_confirmar")["items"]
    assert pc[0]["titulo"] == "Ingresada a mano (M-001) · Pabellón 9"
    assert tabla_dia.fechas_con_cirugias(tmp_path) == [FECHA]


def test_solo_borradores_no_ofrece_el_dia(tmp_path):
    tabla_dia.crear(tmp_path, FECHA, cirugia(borrador=True, pabellon=None), "X")  # borrador sin pabellón: se permite
    assert tabla_dia.fechas_con_cirugias(tmp_path) == []
    assert json.loads((tmp_path / f"{FECHA}.json").read_text(encoding="utf-8"))["cirugias"][0]["borrador"] is True
