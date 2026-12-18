"""Etapa 10: criterios de aceptación de la propuesta (sección 19) que no tenían una prueba propia.
Todos los datos son FICTICIOS."""
import ingreso
import lector
import tabla_dia
from tests.test_ingreso import FECHA, cirugia
from tests.test_planilla_guardada import BASE, QUIEN, correos, datos_guardados, eq, leer

CAMPOS = ("pabellon", "especialidad", "hora", "procedimiento", "cirujano", "insumos", "equipo")
# La tabla ficticia de la etapa 8 más un pabellón con un cargo «POR CONFIRMAR».
CON_PENDIENTE = BASE + [(9, "GINECOLOGÍA", [("11:00H", "HISTERECTOMÍA")], ["POR CONFIRMAR"] + eq("P9")[1:])]
# Observaciones que solo pueden salir de leer el Excel (dependen del texto abreviado de la hora y del orden de
# las filas: «2H» después de «17H»). A mano la hora se escribe completa (14:00), así que no hay ambigüedad.
SOLO_LECTURA = {"hora", "hora_no_reconocida"}


def _sin_filas(lista, campos):
    # Lo que dice cada observación o pendiente, sin el número de fila (que a mano no existe).
    return sorted(tuple(str(x.get(c)) for c in campos) for x in lista)


def test_criterio_5_y_9_misma_tabla_por_excel_y_a_mano(tmp_path):
    """La misma tabla cargada desde Excel e ingresada a mano da las mismas validaciones y los mismos correos."""
    excel, mano = tmp_path / "excel", tmp_path / "mano"
    tabla_dia.importar(excel, leer(CON_PENDIENTE), "tabla_ficticia.xlsx", QUIEN)
    for r in tabla_dia.leer_dia(excel, FECHA)["cirugias"]:
        tabla_dia.crear(mano, FECHA, {k: r[k] for k in CAMPOS}, QUIEN)
    d_excel = datos_guardados(excel)
    # Un día sin planilla toma el lugar del nombre del servicio configurado (NOMBRE_SERVICIO); aquí, el mismo
    # que trae el encabezado de la planilla.
    d_mano = lector.armar_datos(tabla_dia.tabla_para_avisos(tabla_dia.leer_dia(mano, FECHA), lugar=d_excel["lugar"]))
    # La única diferencia es la observación de lectura de «2H»; el resto de las validaciones es igual.
    assert [o["tipo"] for o in d_excel["observaciones"]] == ["hora"]
    assert [o for o in d_mano["observaciones"] if o["tipo"] in SOLO_LECTURA] == []
    assert _sin_filas([o for o in d_excel["observaciones"] if o["tipo"] not in SOLO_LECTURA], ["tipo", "pabellon"]) \
        == _sin_filas(d_mano["observaciones"], ["tipo", "pabellon"])
    assert _sin_filas(d_excel["pendientes"], ["cargo", "pabellon"]) == _sin_filas(d_mano["pendientes"], ["cargo", "pabellon"])
    assert [p["cargo"] for p in d_excel["pendientes"]] == ["Anestesista"]
    assert _sin_filas(d_excel["vacantes"], ["cargo", "pabellon", "procedimiento"]) \
        == _sin_filas(d_mano["vacantes"], ["cargo", "pabellon", "procedimiento"])
    assert correos(d_excel) == correos(d_mano)
    assert len(correos(d_excel)) == 29


def test_criterio_3_misma_tabla_con_filtros_y_conteos(tmp_path):
    """Excel y a mano en la misma tabla del día: el resumen cuenta bien y los filtros por origen separan."""
    tabla_dia.importar(tmp_path, leer(), "tabla_ficticia.xlsx", QUIEN)                    # E-001 … E-006
    tabla_dia.crear(tmp_path, FECHA, cirugia(pabellon=9, hora="11:00"), QUIEN)          # M-001 completa
    tabla_dia.crear(tmp_path, FECHA, cirugia(pabellon=10, borrador=True), QUIEN)        # M-002 borrador
    tabla_dia.crear(tmp_path, FECHA, cirugia(pabellon=11, hora="12:00"), QUIEN)         # M-003, se elimina
    tabla_dia.eliminar(tmp_path, FECHA, ["M-003", "E-006"], QUIEN)
    filas = ingreso._filas_del_dia(tabla_dia.leer_dia(tmp_path, FECHA), None)
    conteo = ingreso._conteo(filas)
    assert conteo == {"total": 7, "excel": 5, "manual": 2, "eliminada": 2, "completa": 5, "pendiente": 0,
                      "para_revisar": 1, "borrador": 1}

    def ids(filtro, pabs=(), buscar=""):
        return [f["id"] for f in ingreso._filtrar(filas, filtro, list(pabs), buscar, "Pabellón y hora")]

    assert ids("excel") == ["E-001", "E-002", "E-003", "E-005", "E-004"]  # en P7, la de 14:00 antes que la de 17:00
    assert ids("manual") == ["M-001", "M-002"]
    assert ids("eliminada") == ["E-006", "M-003"]
    assert ids("para_revisar") == ["E-005"]
    assert ids("borrador") == ["M-002"]
    assert ids("total", pabs=[4]) == ["E-001", "E-002"]
    assert ids("total", buscar="m-001") == ["M-001"]
    assert ids("excel", buscar="artroscop") == ["E-005"]
    # Los avisos salen de las 5 vigentes de la planilla y de la completa a mano (no del borrador ni las eliminadas).
    pabellones = {p["pabellon"] for p in datos_guardados(tmp_path)["participaciones"]}
    assert pabellones == {"Pabellón 4", "Pabellón 6", "Pabellón 7", "Pabellón 9"}
