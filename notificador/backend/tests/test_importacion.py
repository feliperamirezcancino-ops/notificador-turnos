"""Pruebas de importación de planillas (regla 1: nada con identificación ambigua)."""
from __future__ import annotations

import io
from datetime import date, time, timedelta

import openpyxl

from app.rut import es_rut_valido, normalizar_rut
from app.services.importacion import interpretar_fecha, interpretar_hora

from .conftest import rut_ficticio


def test_rut():
    assert normalizar_rut("12.345.678-5") == "12345678-5"
    assert es_rut_valido("12.345.678-5")
    assert not es_rut_valido("12.345.678-9")
    assert es_rut_valido(rut_ficticio(7))


def test_interpretar_fechas_y_horas():
    assert interpretar_fecha("05-03-2027") == date(2027, 3, 5)  # día primero, siempre
    assert interpretar_fecha("2027-03-05") == date(2027, 3, 5)
    assert interpretar_fecha(46000) == date(2025, 12, 9)        # serie de Excel
    assert interpretar_fecha("32-01-2027") is None
    for texto, esperado in [("8:00", time(8)), ("08:30", time(8, 30)), ("0800", time(8)), ("8.15", time(8, 15)),
                            ("22:00 hrs", time(22)), ("8h30", time(8, 30)), (0.75, time(18)), ("24:00", time(0))]:
        assert interpretar_hora(texto) == esperado, texto
    assert interpretar_hora("25:00") is None and interpretar_hora("abc") is None


def _xlsx(filas: list[list]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Planilla de turnos – semana"])  # título arriba: debe encontrar la fila de encabezados igual
    ws.append([])
    for f in filas:
        ws.append(f)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_importacion_completa(cliente, base):
    f = (date.today() + timedelta(days=5)).strftime("%d-%m-%Y")
    ruts = [t.rut for t in base["trabajadores"]]
    contenido = _xlsx([
        ["RUT", "Nombre", "Fecha", "Entrada", "Salida", "Turno", "Lugar", "Obs"],
        [ruts[0], "Ana Pérez", f, "08:00", "16:00", "M", "Casa Matriz", "Traer EPP"],        # válida
        [ruts[1], "Bruno Díaz", f, None, None, "Mañana", "casa matriz", None],               # horas desde el turno
        [ruts[0], "Ana Pérez", f, "08:00", "16:00", "M", "Casa Matriz", None],               # duplicado de fila 4
        ["12.345.678-9", "X", f, "08:00", "16:00", "M", "Casa Matriz", None],                # RUT inválido
        [rut_ficticio(99), "Desconocido", f, "08:00", "16:00", "M", "Casa Matriz", None],    # no registrado
        [ruts[2], "Pedro Otro", f, "08:00", "16:00", "M", "Casa Matriz", None],              # nombre no coincide -> ambiguo
        [ruts[2], "Carla Muñoz", "31-02-2027", "08:00", "16:00", "M", "Casa Matriz", None],  # fecha inválida
        [ruts[2], "Carla Muñoz", f, "22:00", "06:00", "N", "Bodega Sur", None],              # catálogos faltantes
    ])
    r = cliente.post("/api/importaciones", files={"archivo": ("turnos.xlsx", contenido)})
    assert r.status_code == 200, r.text
    d = r.json()
    imp_id = d["importacion"]["id"]
    assert d["importacion"]["mapeo"]["rut"] == "RUT" and d["importacion"]["mapeo"]["hora_inicio"] == "Entrada"
    assert d["importacion"]["mapeo"]["ubicacion"] == "Lugar"
    res = d["resumen"]
    assert res["total_filas"] == 8 and res["filas_validas"] == 2
    assert res["catalogos_faltantes"]["ubicacion"] == ["Bodega Sur"] and res["catalogos_faltantes"]["turno"] == ["N"]

    filas = {f["numero_fila"]: f for f in cliente.get(f"/api/importaciones/{imp_id}").json()["filas"]}
    assert "duplicado" in " ".join(filas[6]["mensajes"]).lower()
    assert "RUT inválido" in filas[7]["mensajes"][0]
    assert "desconocido" in filas[8]["mensajes"][0].lower()
    assert "ambigua" in " ".join(filas[9]["mensajes"]).lower()
    assert "Fecha no reconocida" in " ".join(filas[10]["mensajes"])
    assert filas[5]["datos_interpretados"]["hora_inicio"] == "08:00"

    # Crear los catálogos faltantes vuelve válida la fila nocturna (con aviso).
    r = cliente.post(f"/api/importaciones/{imp_id}/crear-catalogos")
    assert r.json()["resumen"]["filas_validas"] == 3
    r = cliente.post(f"/api/importaciones/{imp_id}/aprobar")
    assert r.json() == {"asignaciones_creadas": 3, "filas_omitidas_por_error": 5}
    asigs = cliente.get(f"/api/asignaciones?importacion_id={imp_id}").json()
    assert asigs["total"] == 3 and all(a["estado"] == "sin_notificar" for a in asigs["items"])  # aprobar no envía
    filas = cliente.get(f"/api/importaciones/{imp_id}").json()["filas"]
    assert sorted(f["asignacion_id"] for f in filas if f["asignacion_id"]) == sorted(a["id"] for a in asigs["items"])
    assert all(f["asignacion_id"] is None for f in filas if f["estado"] == "error")

    # Reimportar el mismo archivo: todas las filas válidas ahora son duplicados de lo existente.
    r = cliente.post("/api/importaciones", files={"archivo": ("turnos.xlsx", contenido)})
    assert r.json()["resumen"]["filas_validas"] == 0 and r.json()["resumen"]["archivo_ya_importado"] == imp_id


def test_csv_con_punto_y_coma_y_mapeo_manual(cliente, base):
    f = (date.today() + timedelta(days=5)).strftime("%d/%m/%Y")
    t = base["trabajadores"][0]
    csv = f"Código;Día;Desde;Hasta;Sucursal\n{t.id_interno};{f};9:00;18:00;Casa Matriz\n".encode("latin-1")
    r = cliente.post("/api/importaciones", files={"archivo": ("turnos.csv", csv)})
    d = r.json()
    imp_id = d["importacion"]["id"]
    # "Código" no es sinónimo exacto de id_interno tras normalizar? sí lo es ("codigo"): verificamos y forzamos mapeo.
    r = cliente.put(f"/api/importaciones/{imp_id}/mapeo", json={"mapeo": {
        "id_interno": "Código", "fecha": "Día", "hora_inicio": "Desde", "hora_termino": "Hasta", "ubicacion": "Sucursal"}})
    assert r.status_code == 200, r.text
    assert r.json()["resumen"]["filas_validas"] == 1


def test_identificacion_ambigua_rut_vs_id(cliente, base):
    f = (date.today() + timedelta(days=5)).strftime("%d-%m-%Y")
    t0, t1 = base["trabajadores"][0], base["trabajadores"][1]
    csv = f"RUT,ID,Fecha,Inicio,Termino,Lugar\n{t0.rut},{t1.id_interno},{f},08:00,16:00,Casa Matriz\n".encode()
    r = cliente.post("/api/importaciones", files={"archivo": ("t.csv", csv)})
    imp_id = r.json()["importacion"]["id"]
    assert r.json()["resumen"]["filas_validas"] == 0
    filas = cliente.get(f"/api/importaciones/{imp_id}").json()["filas"]
    assert "ambigua" in filas[0]["mensajes"][0].lower()
    r = cliente.post(f"/api/importaciones/{imp_id}/aprobar")
    assert r.json()["asignaciones_creadas"] == 0
