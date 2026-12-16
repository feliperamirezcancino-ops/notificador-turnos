"""Tabla quirúrgica: lectura por bloques, protección de datos del paciente, abreviaturas aprendidas,
una asignación por persona y día, y reimportación de una tabla corregida.
Todos los nombres y datos son FICTICIOS."""
from __future__ import annotations

import hashlib
import io
import json
from datetime import date, time, timedelta

import openpyxl

from app.config import settings
from app.services import tabla_quirurgica as tq

MESES = ["", "ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO", "SEPTIEMBRE", "OCTUBRE",
         "NOVIEMBRE", "DICIEMBRE"]
DIA = date.today() + timedelta(days=5)
# Datos de "paciente" ficticios que NUNCA deben salir del lector.
PACIENTE = "PACIENTE FICTICIO UNO 11.111.111-1 FICHA 4242 EDAD 50 AÑOS AMBULATORIO"
DIAGNOSTICO = "DIAGNOSTICO RESERVADO ALFA"
INDICACION = "MLE ***ALERGIA FICTICIA***"

EQUIPO_A = [("ANESTESISTA:", "DRA. SOTO"), ("ENFERMERA/O:", "ANA P."), ("AUX. ANEST:", "BRUNO D."),
            ("ARSENALERA:", "CARLA M."), ("PABELLONERA:", "ZOE X. - ANA P. (17-20)"), ("AUX. DE SERVICIO:", "POR CONFIRMAR")]


def tabla(hora_segunda: str = "2H", con_carla: bool = True) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    filas = [
        [None, f"TABLA QUIRÚRGICA LUNES {DIA.day} DE {MESES[DIA.month]} DE {DIA.year}", "PABELLON QX. CENTRAL"],
        [None, "PABELLON 2", "TRAUMATOLOGÍA"],
        # Cirugía 1 (8:00) con su equipo; la cirugía 2 (2H) usa el mismo equipo.
        ["8:00H", PACIENTE, *EQUIPO_A[0]],
        [None, DIAGNOSTICO, *EQUIPO_A[1]],
        [None, "PROCEDIMIENTO ALFA", *EQUIPO_A[2]],
        [None, INDICACION, *(EQUIPO_A[3] if con_carla else ("ARSENALERA:", "LUIS Q."))],
        [None, "DR. CIRUJANO FICTICIO", *EQUIPO_A[4]],
        [hora_segunda, PACIENTE.replace("UNO", "DOS"), *EQUIPO_A[5]],
        [None, DIAGNOSTICO, None, None],
        [None, "PROCEDIMIENTO BETA", None, None],
        [None, "DR. CIRUJANO FICTICIO", None, None],
        [None, "PENSIONADO - CIRUGÍA GENERAL", None, None],
        ["17.15H", PACIENTE.replace("UNO", "TRES"), "ANESTESISTA:", "DRA. SOTO"],
        [None, DIAGNOSTICO, "ENFERMERA/O:", "BRUNO D."],
        [None, "PROCEDIMIENTO GAMA", None, None],
        [None, "PABELLON 6", "URGENCIA"],
        [None, "ANESTESISTA: DRA. SOTO", "ANESTESISTA:", "DRA. SOTO"],
        [None, "ARSENALERA: ANA P.", "ARSENALERA:", "BRUNO D."],  # B y D no coinciden: manda D
        [None, "ANESTESISTAS DE TURNO", None, None],
        [None, "DRA. SOTO - DR. OTRO", None, None],
        [None, "TENS: ZOE X.", "ENFERMERA/O:", "ANA P. (-1PM)"],
    ]
    for f in filas:
        ws.append(f)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_lector_y_privacidad():
    assert tq.es_tabla_quirurgica(tabla(), ".xlsx")
    d = tq.extraer(tabla())
    assert d["fecha"] == DIA.isoformat() and d["lugar"] == "PABELLON QX. CENTRAL"

    texto = json.dumps(d, ensure_ascii=False)
    for prohibido in ("11.111.111", "FICTICIO UNO", "FICHA", "AÑOS", DIAGNOSTICO, "ALERGIA", "CIRUJANO"):
        assert prohibido not in texto, prohibido

    por = {}
    for p in d["participaciones"]:
        por.setdefault(p["nombre"], []).append(p)
    # Horas: 8:00H -> 08:00, 2H -> 14:00 (tarde), 17.15H -> 17:15; un equipo cubre las dos cirugías del bloque.
    assert sorted(p["inicio"] for p in por["CARLA M."]) == ["08:00", "14:00"]
    assert {p["procedimiento"] for p in por["CARLA M."]} == {"PROCEDIMIENTO ALFA", "PROCEDIMIENTO BETA"}
    assert any(p["inicio"] == "17:15" and p["procedimiento"] == "PROCEDIMIENTO GAMA" for p in por["BRUNO D."])
    # "ZOE X. - ANA P. (17-20)": dos personas, la segunda con horario parcial.
    assert any(p["cargo"] == "Pabellonera/o" and (p["inicio"], p["termino"]) == ("17:00", "20:00") for p in por["ANA P."])
    assert any(p["cargo"] == "Pabellonera/o" and p["inicio"] == "08:00" for p in por["ZOE X."])
    # Urgencia: equipo sin hora; la columna D manda sobre B y queda el aviso.
    assert any(p["pabellon"] == "Pabellón 6" and p["sin_hora"] for p in por["BRUNO D."])
    assert any("columna D" in a for a in d["avisos"])
    assert [x["cargo"] for x in d["pendientes"]] == ["Auxiliar de servicio"]
    # La sección final no se importa (ni "TENS: ZOE X." ni "ANA P. (-1PM)").
    assert len(d["no_importado"]) == 3 and not any(p["fila"] >= 19 for p in d["participaciones"])


def test_horas_de_la_tabla():
    assert tq.interpretar_hora_tabla("8:00H") == time(8)
    assert tq.interpretar_hora_tabla("17H") == time(17)
    assert tq.interpretar_hora_tabla("17.15H") == time(17, 15)
    assert tq.interpretar_hora_tabla("2H") == time(14) and tq.interpretar_hora_tabla("5H") == time(17)
    assert tq.interpretar_rango("17-20") == (time(17), time(20))
    assert tq.interpretar_rango("-1PM") == (None, time(13))
    assert tq.interpretar_rango("11°° - 20°°") == (time(11), time(20))


def _subir(cliente, contenido):
    r = cliente.post("/api/importaciones", files={"archivo": ("tabla.xlsx", contenido)})
    assert r.status_code == 200, r.text
    return r.json()


def test_importacion_tabla_completa(cliente, base):
    ana, bruno, carla = base["trabajadores"]
    contenido = tabla()
    d = _subir(cliente, contenido)
    imp_id = d["importacion"]["id"]
    assert d["importacion"]["mapeo"] == {"formato": "tabla_quirurgica"}
    # El Excel original (con datos de pacientes) no queda guardado en el servidor; solo la versión depurada.
    huella = hashlib.sha256(contenido).hexdigest()[:16]
    assert [p.name for p in (settings.data_dir / "uploads").glob(f"{huella}*")] == [f"{huella}.tablaqx.json"]
    guardado = (settings.data_dir / "uploads" / f"{huella}.tablaqx.json").read_text(encoding="utf-8")
    assert "11.111.111" not in guardado and DIAGNOSTICO not in guardado

    res = d["resumen"]
    qx = res["tabla_qx"]
    # 5 personas (DRA. SOTO, ANA P., BRUNO D., CARLA M., ZOE X.); ninguna asociada aún -> todas con error.
    assert res["total_filas"] == 5 and res["filas_validas"] == 0
    sugeridos = {s["texto"]: s["sugerido_id"] for s in qx["sin_asociar"]}
    assert sugeridos["ANA P."] == ana.id and sugeridos["BRUNO D."] == bruno.id and sugeridos["CARLA M."] == carla.id
    assert sugeridos["ZOE X."] is None
    cargos = {s["texto"]: s["cargos"] for s in qx["sin_asociar"]}
    assert cargos["ANA P."] == ["Enfermera/o", "Pabellonera/o"] and cargos["DRA. SOTO"] == ["Anestesista"]
    assert res["catalogos_faltantes"]["ubicacion"] == ["PABELLON QX. CENTRAL"]
    assert cliente.post(f"/api/importaciones/{imp_id}/crear-catalogos").status_code == 200

    claves = {s["texto"]: s["clave"] for s in qx["sin_asociar"]}
    r = cliente.post(f"/api/importaciones/{imp_id}/alias", json={"asociaciones": [
        {"clave": claves[t], "trabajador_id": w.id} for t, w in (("ANA P.", ana), ("BRUNO D.", bruno), ("CARLA M.", carla))]})
    assert r.status_code == 200, r.text
    res = r.json()["resumen"]
    assert res["filas_validas"] == 3 and res["filas_con_error"] == 2  # DRA. SOTO y ZOE X. siguen sin asociar

    filas = {f["datos_interpretados"]["alias"]: f for f in cliente.get(f"/api/importaciones/{imp_id}").json()["filas"]}
    a = filas["ANA P."]["datos_interpretados"]
    # Ana: enfermera 08:00 y 14:00 (+120 min) y pabellonera 17:00-20:00 -> un solo día 08:00 a 20:00.
    assert (a["hora_inicio"], a["hora_termino"]) == ("08:00", "20:00")
    assert "Procedimiento alfa" in a["observaciones"] and DIAGNOSTICO.lower() not in a["observaciones"].lower()
    assert sum("17:00–20:00" in x for x in a["detalle"]) == 1  # el tramo parcial no se repite por cirugía
    b = filas["BRUNO D."]["datos_interpretados"]
    # Bruno: 08:00, 14:00, 17:15 y la urgencia sin hora (08:00-20:00 configurable).
    assert (b["hora_inicio"], b["hora_termino"]) == ("08:00", "20:00")
    assert "turno sin hora" in " ".join(filas["BRUNO D."]["mensajes"])

    r = cliente.post(f"/api/importaciones/{imp_id}/aprobar")
    assert r.status_code == 200, r.text
    assert r.json()["asignaciones_creadas"] == 3 and r.json()["filas_omitidas_por_error"] == 2
    filas_aprobadas = cliente.get(f"/api/importaciones/{imp_id}").json()["filas"]
    asig_ana = next(f["asignacion_id"] for f in filas_aprobadas if f["datos_interpretados"]["alias"] == "ANA P.")

    # Tabla corregida: la 2ª cirugía pasa a las 15:00 y Carla sale de la tabla.
    d2 = _subir(cliente, tabla(hora_segunda="3H", con_carla=False))
    imp2 = d2["importacion"]["id"]
    res2 = d2["resumen"]
    # Los nombres ya se aprendieron: no vuelve a preguntarlos.
    assert {s["texto"] for s in res2["tabla_qx"]["sin_asociar"]} == {"DRA. SOTO", "ZOE X.", "LUIS Q."}
    assert [x["trabajador"] for x in res2["tabla_qx"]["ya_no_aparecen"]] == [carla.nombre]
    acciones = {f["datos_interpretados"]["alias"]: f["datos_interpretados"]["accion"]
                for f in cliente.get(f"/api/importaciones/{imp2}").json()["filas"]}
    assert acciones["ANA P."] == "actualizar" and acciones["BRUNO D."] == "actualizar"
    r = cliente.post(f"/api/importaciones/{imp2}/aprobar")
    assert r.json()["asignaciones_actualizadas"] == 2 and r.json()["asignaciones_creadas"] == 0
    det = cliente.get(f"/api/asignaciones/{asig_ana}").json()
    vig = det["versiones"][-1]
    assert vig["numero_version"] == 2 and "15:00" in vig["observaciones"]
    assert vig["version_base_confirmacion"] == 2  # exige confirmar de nuevo

    # Subir la misma tabla otra vez: sin cambios, nada se modifica.
    d3 = _subir(cliente, tabla(hora_segunda="3H", con_carla=False))
    acciones = {f["datos_interpretados"]["alias"]: f["datos_interpretados"]["accion"]
                for f in cliente.get(f"/api/importaciones/{d3['importacion']['id']}").json()["filas"]}
    assert acciones["ANA P."] == "sin_cambios"


def test_alias_en_ficha_y_quitar(cliente, base):
    ana = base["trabajadores"][0]
    d = _subir(cliente, tabla())
    clave = next(s["clave"] for s in d["resumen"]["tabla_qx"]["sin_asociar"] if s["texto"] == "ANA P.")
    cliente.post(f"/api/importaciones/{d['importacion']['id']}/alias",
                 json={"asociaciones": [{"clave": clave, "trabajador_id": ana.id}]})
    alias = cliente.get(f"/api/trabajadores/{ana.id}").json()["alias"]
    assert [a["texto"] for a in alias] == ["ANA P."]
    assert cliente.delete(f"/api/trabajadores/{ana.id}/alias/{alias[0]['id']}").status_code == 200
    assert cliente.get(f"/api/trabajadores/{ana.id}").json()["alias"] == []
