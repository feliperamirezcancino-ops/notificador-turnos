"""Etapa 3: el lector en dos pasos (leer_excel -> tabla del día -> armar_datos) entrega lo mismo que antes.
Todas las tablas son FICTICIAS."""
import json
from pathlib import Path

import pytest

import lector
import test_avisos
from tabla_revision_ficticia import tabla_demo

# Resultado del lector ANTES de separarlo en dos pasos (generado con el respaldo del 17-12-2026).
REFERENCIA = json.loads((Path(__file__).parent / "referencia_lector.json").read_text(encoding="utf-8"))
TABLAS = {"tabla_demo": tabla_demo, "tabla_avisos": test_avisos.tabla,
          "tabla_avisos_17H": lambda: test_avisos.tabla("17H")}


DETALLE = ("cirujano", "insumos")  # agregados el 18-12-2026: lo único que puede diferir de la referencia


def sin_detalle(datos):
    """El resultado sin el cirujano ni los insumos, para compararlo con la referencia anterior."""
    datos = json.loads(json.dumps(datos, ensure_ascii=False))
    for lista in ("participaciones", "vacantes"):
        for x in datos.get(lista, []):
            for k in DETALLE:
                x.pop(k, None)
    return datos


@pytest.mark.parametrize("nombre", sorted(TABLAS))
def test_resultado_identico_al_lector_anterior(nombre):
    assert sin_detalle(lector.extraer(TABLAS[nombre]())) == REFERENCIA[nombre]


@pytest.mark.parametrize("nombre", sorted(TABLAS))
def test_tabla_del_dia_se_puede_guardar_y_recuperar(nombre):
    # Se guarda como JSON (etapas siguientes) y al recuperarla da exactamente los mismos avisos.
    tabla = lector.leer_excel(TABLAS[nombre]())
    recuperada = json.loads(json.dumps(tabla, ensure_ascii=False))
    assert sin_detalle(lector.armar_datos(recuperada)) == REFERENCIA[nombre]


def test_tabla_del_dia_no_contiene_datos_del_paciente():
    texto = json.dumps(lector.leer_excel(tabla_demo()), ensure_ascii=False)
    for dato in ("PACIENTE FICTICIO", "11.111.111", "FICHA", "DIAGNÓSTICO", "AÑOS"):
        assert dato not in texto
    assert "ARTROPLASTIA DE RODILLA" in texto  # el procedimiento sí se conserva
    assert "DR. CIRUJANO UNO" in texto          # y el cirujano (personal, no paciente), desde el 18-12-2026


def test_tabla_armada_a_mano_usa_las_mismas_reglas():
    # Una tabla del día escrita a mano (sin Excel) pasa por las mismas reglas que una importada.
    persona = lambda n: [{"nombre": n, "inicio": None, "termino": None}]  # noqa: E731
    tabla = {"modelo": 1, "fecha": "2026-12-17", "lugar": "PABELLÓN QX. CENTRAL", "no_importado": [], "bloques": [{
        "pabellon": "Pabellón 4", "especialidad_pab": "TRAUMATOLOGÍA", "seccion": None,
        "cirugias": [{"fila": 2, "hora_texto": "17:00", "inicio": "17:00", "procedimiento": "Artroscopia"},
                     {"fila": 3, "hora_texto": "14:00", "inicio": "14:00", "procedimiento": "Prótesis de cadera"}],
        "equipos": [{"fila": 1, "fila_fin": 1, "puestos": [
            {"fila": 1, "cargo": "Anestesista", "texto": "POR CONFIRMAR", "por_confirmar": True, "personas": []},
            {"fila": 1, "cargo": "Arsenalera/o", "texto": "ANA P.", "por_confirmar": False, "personas": persona("ANA P.")}]}],
        "observaciones_lectura": []}]}
    datos = lector.armar_datos(tabla)
    assert [(p["nombre"], p["inicio"], p["procedimiento"]) for p in datos["participaciones"]] == [
        ("ANA P.", "17:00", "Artroscopia"), ("ANA P.", "14:00", "Prótesis de cadera")]
    assert [o["tipo"] for o in datos["observaciones"]] == ["hora"]          # 14:00 después de 17:00
    assert [p["cargo"] for p in datos["pendientes"]] == ["Anestesista"]      # por confirmar
    assert len(datos["vacantes"]) == 2                                        # una por cirugía


def test_sin_equipos_mismo_error_que_antes():
    tabla = {"modelo": 1, "fecha": "2026-12-17", "lugar": None, "no_importado": [], "bloques": []}
    with pytest.raises(lector.ErrorTabla, match="no tiene equipos reconocibles"):
        lector.armar_datos(tabla)
