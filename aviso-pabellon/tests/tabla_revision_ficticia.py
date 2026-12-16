"""Tabla quirúrgica FICTICIA que reproduce los casos a revisar de una tabla real (nombres inventados)."""
import io

import openpyxl

PAC = "PACIENTE FICTICIO 11.111.111-1 FICHA 0000 40 AÑOS"
DIAG = "DIAGNÓSTICO FICTICIO"


def tabla_demo() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    filas = [
        [None, "TABLA QUIRÚRGICA MIÉRCOLES 16 DE DICIEMBRE DE 2026", "PABELLON QX. CENTRAL"],
        # Pabellón 6 (urgencia): la columna B repite "CARGO: NOMBRE" y en dos filas está cruzada con D
        [None, "PABELLON 6", "URGENCIA"],
        [None, "ANESTESISTA: DR. FUENTES", "ANESTESISTA:", "DR. FUENTES"],
        [None, "ARSENALERA: PAULA R.", "ARSENALERA:", "CRISTINA V."],
        [None, "PABELLONERA: CRISTINA V.", "PABELLONERA:", "PAULA R."],
        # Pabellón 9: una hora que no calza y un anestesista por confirmar
        [None, "PABELLON 9", "TRAUMATOLOGÍA"],
        ["8:00H", PAC, "ANESTESISTA:", "DRA. NAVARRO"],
        [None, DIAG, "ENFERMERA/O:", "LUIS R."],
        [None, "ARTROPLASTIA DE RODILLA", "ARSENALERA:", "SOFÍA M."],
        [None, "DR. CIRUJANO UNO", "PABELLONERA:", "TOMÁS G."],
        ["5H", PAC, None, None],
        [None, DIAG, None, None],
        [None, "OSTEOSÍNTESIS DE CADERA", None, None],
        ["2H", PAC, None, None],
        [None, DIAG, None, None],
        [None, "ARTROSCOPIA DE HOMBRO", None, None],
        [None, "PABELLON 15", "CIRUGÍA GENERAL"],
        ["9:00H", PAC, "ANESTESISTA:", "POR CONFIRMAR"],
        [None, DIAG, "ENFERMERA/O:", "ELENA B."],
        [None, "COLECISTECTOMÍA", "ARSENALERA:", "DIEGO F."],
        # Pabellón 18: equipo sin cirugía y, después de una barra de programa, cirugía sin equipo
        [None, "PABELLON 18", "UROLOGÍA"],
        [None, None, "ANESTESISTA:", "DR. SALAS"],
        [None, None, "ENFERMERA/O:", "ROCÍO A."],
        [None, None, "ARSENALERA:", "IGNACIO P."],
        [None, "PROGRAMA RESOLUTIVIDAD", None, None],
        ["5H", PAC, None, None],
        [None, DIAG, None, None],
        [None, "PROSTATECTOMÍA", None, None],
        # Parte final (no va en los correos; solo se muestra)
        [None, "ANESTESISTAS DE TURNO", None, None],
        [None, "DRA. NAVARRO - DR. FUENTES", None, None],
        [None, "TENS: MAIRA Z. - CAMILA Y.", "ENFERMERA/O:", "M° JOSÉ B. (-1PM) - CARLA L."],
        [None, "RECUPERACIÓN DE ANESTESIA", None, None],
        [None, "ENFERMERA/O TURNO", "ENFERMERA/O:", "PÍA Q."],
        [None, "ENFERMERA/O DIFERIDO: (11°° - 20°°)", "ENFERMERA/O:", "CARMEN T. - CLARA W."],
        [None, "ENFERMERA/O DIF. MEDIO: (09°° - 18°°)", "ENFERMERA/O:", "MACARENA K."],
        [None, "PABELLONES PROLONGADOS", None, None],
        [None, None, "ENFERMERA/O:", "////"],
        [None, "DISTRIBUCIÓN AUXILIARES", None, None],
        [None, "PABELLÓN 1 AL 9", "AUX. DE SERVICIO:", "ROBERTO N. - JULIA S."],
        [None, "PABELLÓN 10 AL 18", "AUX. DE SERVICIO:", "MARIO E."],
    ]
    for f in filas:
        ws.append(f)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
