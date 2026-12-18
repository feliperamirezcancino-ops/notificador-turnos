"""Etapa 6: administrar las cirugías del día (editar, duplicar, eliminar, recuperar, pegar).
Todos los datos son FICTICIOS."""
import time as reloj

import pytest

import lector
import tabla_dia
from tests.test_ingreso import EQUIPO, FECHA, cirugia, excel_equivalente

QUIEN = "Operadora Ficticia"


def test_editar_registra_cada_cambio(tmp_path):
    r = tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)
    nuevo = cirugia(hora="09:30", equipo={**EQUIPO, "Anestesista": "DRA. PRUEBA"})
    reg, cambios = tabla_dia.modificar(tmp_path, FECHA, r["id"], nuevo, "Otro Ficticio", antes=r)
    assert reg["hora"] == "09:30" and reg["modificada"]["quien"] == "Otro Ficticio"
    assert cambios == {"hora": ["08:00", "09:30"], "equipo.Anestesista": ["DR. FUENTES", "DRA. PRUEBA"]}
    h = tabla_dia.leer_historial(tmp_path, FECHA)[-1]
    assert h["accion"] == "modificar" and h["cambios"] == cambios
    # Sin cambios: no se escribe nada nuevo
    version = tabla_dia.leer_dia(tmp_path, FECHA)["version"]
    _, sin = tabla_dia.modificar(tmp_path, FECHA, r["id"], nuevo, QUIEN, antes=reg)
    assert sin == {} and tabla_dia.leer_dia(tmp_path, FECHA)["version"] == version


def test_editar_no_pisa_cambios_de_otra_persona(tmp_path):
    r = tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)
    tabla_dia.modificar(tmp_path, FECHA, r["id"], cirugia(hora="09:00"), "Otra Persona", antes=r)
    with pytest.raises(tabla_dia.ErrorTablaDia, match="mientras usted la editaba"):
        tabla_dia.modificar(tmp_path, FECHA, r["id"], cirugia(hora="10:00"), QUIEN, antes=r)
    assert tabla_dia.leer_dia(tmp_path, FECHA)["cirugias"][0]["hora"] == "09:00"


def test_editar_aplica_las_mismas_reglas(tmp_path):
    tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)
    r2 = tabla_dia.crear(tmp_path, FECHA, cirugia(hora="10:00"), QUIEN)
    with pytest.raises(tabla_dia.ErrorTablaDia, match="Ya hay una cirugía"):  # quedaría duplicada con M-001
        tabla_dia.modificar(tmp_path, FECHA, r2["id"], cirugia(hora="08:00"), QUIEN, antes=r2)
    with pytest.raises(tabla_dia.ErrorTablaDia, match="datos del paciente"):
        tabla_dia.modificar(tmp_path, FECHA, r2["id"], cirugia(hora="10:00", procedimiento="RUT 11.111.111-1"),
                            QUIEN, antes=r2)
    with pytest.raises(tabla_dia.ErrorTablaDia, match="Quién ingresa"):
        tabla_dia.modificar(tmp_path, FECHA, r2["id"], cirugia(hora="11:00"), "", antes=r2)
    reg, _ = tabla_dia.modificar(tmp_path, FECHA, r2["id"], cirugia(hora="08:00", es_otra=True), QUIEN, antes=r2)
    assert reg["es_otra"] is True


def test_duplicar_crea_borradores_que_no_avisan(tmp_path):
    r = tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)
    excel = lector.leer_excel(excel_equivalente())
    fila_excel = tabla_dia.filas_excel(excel)[0]
    copias = tabla_dia.duplicar(tmp_path, FECHA, [r, fila_excel], QUIEN)
    assert [c["id"] for c in copias] == ["M-002", "M-003"]
    assert all(c["borrador"] and c["como"] == "duplicado" for c in copias)
    assert [c["duplicada_de"] for c in copias] == ["M-001", fila_excel["id"]]
    assert copias[1]["equipo"] == {**EQUIPO, "Auxiliar de anestesia": "TOMÁS G."}
    dia = tabla_dia.leer_dia(tmp_path, FECHA)
    assert [x["id"] for x in tabla_dia.activas(dia)] == ["M-001"]  # las copias no generan avisos
    assert [h["accion"] for h in tabla_dia.leer_historial(tmp_path, FECHA)][-2:] == ["duplicar", "duplicar"]
    # Al cambiarle la hora y guardarla, la copia pasa a generar avisos
    reg, _ = tabla_dia.modificar(tmp_path, FECHA, "M-002", {**copias[0], "hora": "12:00", "borrador": False}, QUIEN,
                                 antes=copias[0])
    assert not reg["borrador"] and len(tabla_dia.activas(tabla_dia.leer_dia(tmp_path, FECHA))) == 2


def test_eliminar_y_recuperar(tmp_path):
    r = tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)
    tabla_dia.crear(tmp_path, FECHA, cirugia(hora="10:00"), QUIEN)
    assert tabla_dia.eliminar(tmp_path, FECHA, ["M-001"], QUIEN) == ["M-001"]
    assert tabla_dia.eliminar(tmp_path, FECHA, ["M-001"], QUIEN) == []  # ya estaba eliminada
    dia = tabla_dia.leer_dia(tmp_path, FECHA)
    assert len(dia["cirugias"]) == 2 and [x["id"] for x in tabla_dia.activas(dia)] == ["M-002"]  # no se borra
    with pytest.raises(tabla_dia.ErrorTablaDia, match="recupérela"):
        tabla_dia.modificar(tmp_path, FECHA, "M-001", cirugia(hora="07:00"), QUIEN)
    assert tabla_dia.recuperar(tmp_path, FECHA, ["M-001"], QUIEN) == [("M-001", None)]
    assert len(tabla_dia.activas(tabla_dia.leer_dia(tmp_path, FECHA))) == 2
    # El número de una eliminada no se reutiliza
    tabla_dia.eliminar(tmp_path, FECHA, ["M-002"], QUIEN)
    assert tabla_dia.crear(tmp_path, FECHA, cirugia(hora="11:00"), QUIEN)["id"] == "M-003"
    acciones = [h["accion"] for h in tabla_dia.leer_historial(tmp_path, FECHA)]
    assert acciones == ["crear", "crear", "eliminar", "recuperar", "eliminar", "crear"]


def test_recuperar_una_que_ahora_seria_duplicada_vuelve_como_borrador(tmp_path):
    tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)
    tabla_dia.eliminar(tmp_path, FECHA, ["M-001"], QUIEN)
    tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)  # otra en el mismo pabellón y hora
    [(id_, nota)] = tabla_dia.recuperar(tmp_path, FECHA, ["M-001"], QUIEN)
    assert id_ == "M-001" and "borrador" in nota
    assert [x["id"] for x in tabla_dia.activas(tabla_dia.leer_dia(tmp_path, FECHA))] == ["M-002"]


def test_pegar_filas_con_vista_previa(tmp_path):
    tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)  # Pabellón 4 a las 08:00
    nombres = ["DR. FUENTES", "ELENA B.", "TOMÁS G.", "DIEGO F.", "ROCÍO A.", "JULIA S."]

    def fila(pab, hora, proc="Hernioplastía", equipo=nombres):
        return dict(zip(tabla_dia.COLUMNAS_PEGADO, [pab, hora, proc, *equipo]))

    filas = [
        fila("Pabellón 5", "17:00:00"),                  # 1 ok (celda con formato de hora)
        fila("6", "2"),                                  # 2 ok: 2 = 14:00, como en la tabla
        {c: "" for c in tabla_dia.COLUMNAS_PEGADO},      # 3 vacía: se ignora
        fila("", "10:00"),                               # 4 sin pabellón
        fila("7", "mañana"),                             # 5 hora no reconocida
        fila("8", "09:00", "Paciente 11.111.111-1"),     # 6 datos del paciente
        fila("4", "8:00"),                               # 7 duplicada con M-001
        fila("5", "17"),                                 # 8 duplicada con la fila 1 pegada
        fila("9", "", "", ["POR CONFIRMAR", None, float("nan"), "", "", ""]),  # 9 turno sin hora y sin equipo
    ]
    rev = tabla_dia.revisar_pegado(filas, tabla_dia.leer_dia(tmp_path, FECHA)["cirugias"])
    por_fila = {r["fila"]: r for r in rev}
    assert sorted(por_fila) == [1, 2, 4, 5, 6, 7, 8, 9]
    assert por_fila[1]["registro"]["hora"] == "17:00" and por_fila[1]["registro"]["pabellon"] == 5
    assert por_fila[2]["registro"]["hora"] == "14:00" and por_fila[2]["estado"] == "completa"
    assert "Falta el pabellón" in por_fila[4]["motivo"]
    assert "no reconocida" in por_fila[5]["motivo"]
    assert "datos del paciente" in por_fila[6]["motivo"]
    assert "ingresada a mano (M-001)" in por_fila[7]["motivo"]
    assert "fila 1 de lo pegado" in por_fila[8]["motivo"]
    assert por_fila[9]["motivo"] is None and por_fila[9]["registro"]["hora"] is None
    assert por_fila[9]["estado"] == "para_revisar"  # sin equipo: nadie recibe aviso

    validas = [r["registro"] for r in rev if not r["motivo"]]
    creadas, problemas = tabla_dia.crear_pegadas(tmp_path, FECHA, validas, QUIEN)
    assert [c["id"] for c in creadas] == ["M-002", "M-003", "M-004"] and problemas == []
    assert all(c["como"] == "pegado" for c in creadas)
    assert tabla_dia.leer_historial(tmp_path, FECHA)[-1]["como"] == "pegado"
    with pytest.raises(tabla_dia.ErrorTablaDia, match="Quién ingresa"):
        tabla_dia.crear_pegadas(tmp_path, FECHA, validas, "")


def test_filas_de_la_planilla_y_estados(tmp_path):
    excel = lector.leer_excel(excel_equivalente())
    [f] = tabla_dia.filas_excel(excel)
    assert (f["pabellon"], f["hora"], f["procedimiento"], f["origen"]) == (4, "08:00", "COLECISTECTOMÍA", "excel")
    assert f["equipo"] == EQUIPO
    tabla_dia.crear(tmp_path, FECHA, cirugia(hora="10:00", equipo={**EQUIPO, "Arsenalera/o": "POR CONFIRMAR"}), QUIEN)
    tabla_dia.crear(tmp_path, FECHA, {**cirugia(hora="12:00"), "borrador": True}, QUIEN)
    tabla_dia.eliminar(tmp_path, FECHA, ["M-002"], QUIEN)
    est = tabla_dia.estados(tabla_dia.leer_dia(tmp_path, FECHA)["cirugias"], excel)
    assert est == {"M-001": "pendiente", "M-002": "eliminada", f["id"]: "completa"}


def test_sesenta_cirugias_sin_demora(tmp_path):
    """Criterio de la etapa: un día de 60 cirugías se administra sin demora apreciable."""
    for i in range(60):
        pab, hora = 1 + i % 18, f"{8 + i // 18:02d}:{(i % 4) * 15:02d}"
        equipo = {c: f"PERSONA {i}-{j}" for j, c in enumerate(tabla_dia.CARGOS_EQUIPO)}
        tabla_dia.crear(tmp_path, FECHA, {"pabellon": pab, "hora": hora, "equipo": equipo, "es_otra": True}, QUIEN)
    excel = lector.leer_excel(excel_equivalente())
    inicio = reloj.perf_counter()
    est = tabla_dia.estados(tabla_dia.leer_dia(tmp_path, FECHA)["cirugias"], excel)
    duracion = reloj.perf_counter() - inicio
    assert len(est) == 61 and duracion < 0.5, duracion


def test_fila_de_la_planilla_con_observacion_queda_para_revisar():
    """Lo que el lector marca para revisar (aquí, «2H» = 14:00 después de una de las 17:00) se ve igual en la tabla."""
    import io
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    for f in [[None, "TABLA QUIRÚRGICA JUEVES 17 DE DICIEMBRE DE 2026", "PABELLON QX. CENTRAL"],
              [None, "PABELLON 4", "CIRUGÍA GENERAL"],
              ["17H", "HERNIOPLASTÍA", "ANESTESISTA:", "DR. FUENTES"],
              [None, None, "ENFERMERA/O:", "ELENA B."],
              ["2H", "COLECISTECTOMÍA", None, None]]:
        ws.append(f)
    buf = io.BytesIO()
    wb.save(buf)
    excel = lector.leer_excel(buf.getvalue())
    assert tabla_dia.estados([], excel) == {"Fila 3": "pendiente", "Fila 5": "para_revisar"}
