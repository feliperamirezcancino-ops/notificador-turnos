"""Etapa 7: detalle, «Dejar como está (revisado)», historial y deshacer.
Todos los datos son FICTICIOS."""
import pytest

import lector
import tabla_dia
from tests.test_ingreso import EQUIPO, FECHA, cirugia, excel_equivalente

QUIEN = "Operadora Ficticia"


def _estado(carpeta, id_registro, excel=None):
    return tabla_dia.estados(tabla_dia.leer_dia(carpeta, FECHA)["cirugias"], excel)[id_registro]


def _registro(carpeta, id_registro):
    return next(r for r in tabla_dia.leer_dia(carpeta, FECHA)["cirugias"] if r["id"] == id_registro)


def test_dejar_como_esta_saca_de_para_revisar_y_se_deshace(tmp_path):
    tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)                                   # M-001, Pabellón 4
    r2 = tabla_dia.crear(tmp_path, FECHA, cirugia(pabellon=6, equipo={"Anestesista": "DR. FUENTES"}), QUIEN)
    assert _estado(tmp_path, "M-002") == "para_revisar"
    dia = tabla_dia.leer_dia(tmp_path, FECHA)["cirugias"]
    probs = tabla_dia.problemas(r2, dia)
    assert [p["tipo"] for p in probs] == ["aviso"] and "DR. FUENTES ya está en el Pabellón 4" in probs[0]["texto"]
    assert probs[0]["se_puede_dejar"] and not probs[0]["revisado"]

    tabla_dia.marcar_revisado(tmp_path, FECHA, "M-002", probs[0]["texto"], QUIEN)
    assert _estado(tmp_path, "M-002") == "pendiente"           # ya no es «Para revisar»; le faltan 5 cargos
    assert tabla_dia.problemas(_registro(tmp_path, "M-002"), dia)[0]["revisado"]
    h = tabla_dia.historial_de(tmp_path, FECHA, "M-002")
    assert h[0]["titulo"] == "La dejó como está (revisado)" and h[0]["deshacer"] == "si"
    assert h[0]["detalle"] == ["Problema: " + probs[0]["texto"]]

    tabla_dia.deshacer(tmp_path, FECHA, h[0]["n"], "Otra Persona")
    assert _estado(tmp_path, "M-002") == "para_revisar"
    h = tabla_dia.historial_de(tmp_path, FECHA, "M-002")
    assert h[0]["accion"] == "deshacer" and h[0]["quien"] == "Otra Persona"
    assert h[0]["detalle"] == ["Vuelve a contar: " + probs[0]["texto"]]
    assert h[1]["deshacer"] == "deshecho"
    # Un error no se puede dejar como está; un problema que ya no existe tampoco.
    with pytest.raises(tabla_dia.ErrorTablaDia, match="ya no está"):
        tabla_dia.marcar_revisado(tmp_path, FECHA, "M-002", "Problema inventado", QUIEN)


def test_sin_equipo_revisado(tmp_path):
    tabla_dia.crear(tmp_path, FECHA, cirugia(equipo={}), QUIEN)
    texto = tabla_dia.problemas(_registro(tmp_path, "M-001"), [])[0]["texto"]
    assert texto.startswith("Sin equipo")
    tabla_dia.marcar_revisado(tmp_path, FECHA, "M-001", texto, QUIEN)
    assert _estado(tmp_path, "M-001") == "pendiente"


def test_duplicado_con_excel_se_resuelve_como_otra_cirugia(tmp_path):
    tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)              # se ingresó a mano antes de cargar la planilla
    excel = lector.leer_excel(excel_equivalente())                   # la planilla trae la misma cirugía
    assert _estado(tmp_path, "M-001", excel) == "para_revisar"
    probs = tabla_dia.problemas(_registro(tmp_path, "M-001"), [], excel)
    dup = next(p for p in probs if p["tipo"] == "duplicado")
    assert "planilla Excel ya tiene" in dup["texto"] and "elimine una" in dup["sugerencia"]
    tabla_dia.marcar_revisado(tmp_path, FECHA, "M-001", dup["texto"], QUIEN, tabla_excel=excel)
    assert _registro(tmp_path, "M-001")["es_otra"] is True
    h = tabla_dia.historial_de(tmp_path, FECHA, "M-001")
    assert h[0]["titulo"] == "Marcó que es otra cirugía (no es un duplicado)"


def test_deshacer_modificacion_rehacer_y_conflicto(tmp_path):
    r = tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)
    r, _ = tabla_dia.modificar(tmp_path, FECHA, "M-001", cirugia(hora="09:00", equipo={**EQUIPO, "Enfermera/o": "ANA P."}),
                               QUIEN, antes=r)
    h = tabla_dia.historial_de(tmp_path, FECHA, "M-001")
    assert h[0]["titulo"] == "Modificó 2 datos"
    assert h[0]["detalle"] == ["Hora: 08:00 → 09:00", "Enfermera/o: ELENA B. → ANA P."]
    n_mod = h[0]["n"]

    reg, nota = tabla_dia.deshacer(tmp_path, FECHA, n_mod, QUIEN)
    assert nota is None and reg["hora"] == "08:00" and reg["equipo"]["Enfermera/o"] == "ELENA B."
    with pytest.raises(tabla_dia.ErrorTablaDia, match="ya está deshecho"):
        tabla_dia.deshacer(tmp_path, FECHA, n_mod, QUIEN)
    # Deshacer el «deshacer» vuelve a aplicar el cambio (rehacer).
    n_desh = tabla_dia.historial_de(tmp_path, FECHA, "M-001")[0]["n"]
    reg, _ = tabla_dia.deshacer(tmp_path, FECHA, n_desh, QUIEN)
    assert reg["hora"] == "09:00"

    # Si la hora se volvió a cambiar después, no se deshace el cambio antiguo (no se pisa lo posterior).
    tabla_dia.modificar(tmp_path, FECHA, "M-001", cirugia(hora="10:00", equipo={**EQUIPO, "Enfermera/o": "ANA P."}),
                        QUIEN, antes=reg)
    assert tabla_dia.historial_de(tmp_path, FECHA, "M-001")[-2]["deshacer"] == "despues"  # la modificación original
    with pytest.raises(tabla_dia.ErrorTablaDia, match="Hora se volvió a cambiar después"):
        tabla_dia.deshacer(tmp_path, FECHA, n_mod, QUIEN)
    assert _registro(tmp_path, "M-001")["hora"] == "10:00"


def test_deshacer_crear_eliminar_y_recuperar(tmp_path):
    tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)
    n_crear = tabla_dia.historial_de(tmp_path, FECHA, "M-001")[0]["n"]
    reg, _ = tabla_dia.deshacer(tmp_path, FECHA, n_crear, QUIEN)            # deshacer la creación = eliminarla
    assert reg["eliminada"] is True
    h = tabla_dia.historial_de(tmp_path, FECHA, "M-001")
    assert h[0]["titulo"].startswith("Deshizo «Creó la cirugía»") and "quedó eliminada" in h[0]["titulo"]
    reg, _ = tabla_dia.deshacer(tmp_path, FECHA, h[0]["n"], QUIEN)           # y vuelve
    assert reg["eliminada"] is False

    tabla_dia.eliminar(tmp_path, FECHA, ["M-001"], QUIEN)
    n_elim = tabla_dia.historial_de(tmp_path, FECHA, "M-001")[0]["n"]
    # Con la cirugía eliminada no se deshacen otros cambios, solo la eliminación.
    assert [(e["accion"], e["deshacer"]) for e in tabla_dia.historial_de(tmp_path, FECHA, "M-001")] == [
        ("eliminar", "si"), ("deshacer", "no"), ("deshacer", "si"), ("crear", "no")]
    reg, _ = tabla_dia.deshacer(tmp_path, FECHA, n_elim, QUIEN)              # deshacer la eliminación = recuperarla
    assert reg["eliminada"] is False


def test_deshacer_que_duplicaria_queda_como_borrador(tmp_path):
    r1 = tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)                  # M-001 a las 08:00
    r1, _ = tabla_dia.modificar(tmp_path, FECHA, "M-001", cirugia(hora="09:00"), QUIEN, antes=r1)
    n_mod = tabla_dia.historial_de(tmp_path, FECHA, "M-001")[0]["n"]
    tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)                       # M-002 ocupa ahora las 08:00
    reg, nota = tabla_dia.deshacer(tmp_path, FECHA, n_mod, QUIEN)
    assert reg["hora"] == "08:00" and reg["borrador"] is True and "borrador" in nota
    assert [x["id"] for x in tabla_dia.activas(tabla_dia.leer_dia(tmp_path, FECHA))] == ["M-002"]  # sin aviso doble


def test_deshacer_recuperacion_que_paso_a_borrador(tmp_path):
    tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)
    tabla_dia.eliminar(tmp_path, FECHA, ["M-001"], QUIEN)
    tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)                       # M-002 en el mismo pabellón y hora
    tabla_dia.recuperar(tmp_path, FECHA, ["M-001"], QUIEN)                   # vuelve como borrador
    h = tabla_dia.historial_de(tmp_path, FECHA, "M-001")
    assert h[0]["titulo"].startswith("La recuperó: volvió como borrador")
    reg, _ = tabla_dia.deshacer(tmp_path, FECHA, h[0]["n"], QUIEN)
    assert reg["eliminada"] is True and reg["borrador"] is False             # queda como estaba antes de recuperarla


def test_historial_solo_se_agrega(tmp_path):
    r = tabla_dia.crear(tmp_path, FECHA, cirugia(), QUIEN)
    tabla_dia.modificar(tmp_path, FECHA, "M-001", cirugia(hora="09:00"), QUIEN, antes=r)
    ruta = tmp_path / f"{FECHA}.historial.jsonl"
    antes = ruta.read_text(encoding="utf-8")
    tabla_dia.deshacer(tmp_path, FECHA, 1, QUIEN)
    despues = ruta.read_text(encoding="utf-8")
    assert despues.startswith(antes) and len(despues.splitlines()) == 3      # nunca se borra ni reescribe historia
    with pytest.raises(tabla_dia.ErrorTablaDia, match="No se encontró ese cambio"):
        tabla_dia.deshacer(tmp_path, FECHA, 99, QUIEN)
    with pytest.raises(tabla_dia.ErrorTablaDia, match="Quién ingresa"):
        tabla_dia.deshacer(tmp_path, FECHA, 2, "")
    assert "11.111.111-1" not in despues


def test_problemas_de_una_fila_de_la_planilla():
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
    filas = {f["id"]: f for f in tabla_dia.filas_excel(excel)}
    assert tabla_dia.problemas_excel(filas["Fila 3"], excel) == []
    assert tabla_dia.problemas_excel(filas["Fila 5"], excel) == [
        "La hora «2H» se leyó como 14:00, pero la cirugía anterior del mismo pabellón es a las 17:00."]
