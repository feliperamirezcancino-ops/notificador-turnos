"""Importación de planillas Excel/CSV.

Flujo: subir -> (detección de encabezados + sugerencia de mapeo) -> validar -> vista previa
-> [crear catálogos faltantes] -> aprobar (crea asignaciones SOLO de filas sin error) | descartar.
Aprobar NO envía nada: los envíos se crean y autorizan aparte (regla 2).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auditoria import registrar
from ..config import settings
from ..models import (
    AliasTrabajador,
    Asignacion,
    Departamento,
    FilaImportacion,
    Importacion,
    TipoTurno,
    Trabajador,
    Ubicacion,
    Usuario,
    VersionAsignacion,
)
from ..rut import es_rut_valido, normalizar_rut
from ..tiempo import ahora_utc, rango_turno_utc
from . import configuracion
from . import tabla_quirurgica as tq
from .asignaciones import ErrorNegocio, crear_asignacion, modificar_asignacion

EXTENSIONES = (".xlsx", ".xlsm", ".xls", ".csv", ".txt")
CAMPOS = {
    "rut": "RUT",
    "id_interno": "Identificador interno",
    "nombre": "Nombre (solo verificación)",
    "fecha": "Fecha",
    "hora_inicio": "Hora de inicio",
    "hora_termino": "Hora de término",
    "turno": "Turno",
    "departamento": "Departamento",
    "ubicacion": "Lugar de trabajo",
    "observaciones": "Observaciones",
}
SINONIMOS = {
    "rut": ["rut", "run", "rut trabajador", "rut del trabajador", "rut empleado"],
    "id_interno": ["id", "id interno", "codigo", "codigo trabajador", "ficha", "legajo", "n ficha", "numero ficha", "id trabajador"],
    "nombre": ["nombre", "nombres", "trabajador", "nombre trabajador", "nombre completo", "empleado", "colaborador"],
    "fecha": ["fecha", "dia", "fecha turno", "fecha asignacion"],
    "hora_inicio": ["hora inicio", "inicio", "entrada", "desde", "hora entrada", "hora de inicio", "h inicio"],
    "hora_termino": ["hora termino", "termino", "salida", "hasta", "fin", "hora salida", "hora de termino", "hora fin", "h termino"],
    "turno": ["turno", "tipo turno", "tipo de turno", "jornada"],
    "departamento": ["departamento", "depto", "area", "seccion", "unidad"],
    "ubicacion": ["ubicacion", "lugar", "lugar de trabajo", "sucursal", "local", "sector", "sede", "punto"],
    "observaciones": ["observaciones", "observacion", "obs", "comentario", "comentarios", "notas", "nota"],
}


def normalizar_texto(v: Any) -> str:
    s = unicodedata.normalize("NFKD", str(v)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def vacio(v: Any) -> bool:
    if v is None:
        return True
    try:
        if pd.isna(v):
            return True
    except (TypeError, ValueError):
        pass
    return isinstance(v, str) and not v.strip()


# ---- Lectura ------------------------------------------------------------------------

def _leer_csv(ruta: Path) -> pd.DataFrame:
    crudo = ruta.read_bytes()
    for codificacion in ("utf-8-sig", "latin-1"):
        try:
            texto = crudo.decode(codificacion)
            break
        except UnicodeDecodeError:
            continue
    try:
        separador = csv.Sniffer().sniff(texto[:5000], delimiters=";,\t|").delimiter
    except csv.Error:
        separador = ";" if texto.count(";") > texto.count(",") else ","
    return pd.read_csv(io.StringIO(texto), sep=separador, header=None, dtype=str, keep_default_na=False)


def leer_tabla(ruta: Path, hoja: str | None = None) -> tuple[pd.DataFrame, list[str], list[str]]:
    """Devuelve (datos, columnas, hojas). Busca la fila de encabezados en las primeras 15 filas:
    la que más coincide con nombres conocidos (las planillas suelen traer títulos arriba)."""
    hojas: list[str] = []
    if ruta.suffix.lower() in (".csv", ".txt"):
        bruto = _leer_csv(ruta)
    else:
        try:
            libro = pd.ExcelFile(ruta)
        except Exception as e:  # noqa: BLE001
            raise ErrorNegocio(f"No se pudo abrir el archivo Excel ({e.__class__.__name__}). ¿Está dañado o protegido?") from e
        hojas = [str(h) for h in libro.sheet_names]
        hoja = hoja if hoja in hojas else hojas[0]
        bruto = libro.parse(hoja, header=None, dtype=object)
    bruto = bruto.dropna(how="all")
    if bruto.empty:
        raise ErrorNegocio("La planilla está vacía.")

    conocidos = {s for lista in SINONIMOS.values() for s in lista}
    mejor_fila, mejor_puntaje = 0, -1
    for i in range(min(15, len(bruto))):
        puntaje = sum(1 for v in bruto.iloc[i].tolist() if not vacio(v) and normalizar_texto(v) in conocidos)
        if puntaje > mejor_puntaje:
            mejor_fila, mejor_puntaje = i, puntaje
    encabezados, vistos = [], {}
    for j, v in enumerate(bruto.iloc[mejor_fila].tolist()):
        nombre = str(v).strip() if not vacio(v) else f"Columna {j + 1}"
        if nombre in vistos:  # encabezados repetidos
            vistos[nombre] += 1
            nombre = f"{nombre} ({vistos[nombre]})"
        else:
            vistos[nombre] = 1
        encabezados.append(nombre)
    datos = bruto.iloc[mejor_fila + 1:].copy()
    datos.columns = encabezados
    # Número de fila tal como se ve en Excel (1-based).
    datos["__fila__"] = [int(i) + 1 for i in datos.index]
    return datos, encabezados, hojas


def sugerir_mapeo(columnas: list[str]) -> dict[str, str]:
    mapeo: dict[str, str] = {}
    usadas: set[str] = set()
    for campo, sinonimos in SINONIMOS.items():
        for col in columnas:
            if col not in usadas and normalizar_texto(col) in sinonimos:
                mapeo[campo] = col
                usadas.add(col)
                break
    return mapeo


# ---- Interpretación de valores --------------------------------------------------------

FORMATOS_FECHA = ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y-%m-%d", "%Y/%m/%d", "%d-%m-%y", "%d/%m/%y")


def interpretar_fecha(v: Any) -> date | None:
    """Formato chileno: día primero. Nunca se asume mes/día (evita confundir 03-04 con 4 de marzo)."""
    if vacio(v):
        return None
    if isinstance(v, pd.Timestamp):
        return v.date()
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and 20000 < float(v) < 80000:  # número de serie de Excel
        return date(1899, 12, 30) + timedelta(days=int(v))
    texto = str(v).strip().split(" ")[0].split("T")[0]
    for fmt in FORMATOS_FECHA:
        try:
            return datetime.strptime(texto, fmt).date()
        except ValueError:
            continue
    return None


def interpretar_hora(v: Any) -> time | None:
    if vacio(v):
        return None
    if isinstance(v, pd.Timestamp):
        return v.time().replace(second=0, microsecond=0)
    if isinstance(v, datetime):
        return v.time().replace(second=0, microsecond=0)
    if isinstance(v, time):
        return v.replace(second=0, microsecond=0)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        f = float(v)
        if 0 <= f < 1:  # fracción de día de Excel
            minutos = round(f * 24 * 60)
            return time((minutos // 60) % 24, minutos % 60)
        if 0 <= f <= 24 and f == int(f):
            return time(int(f) % 24, 0)
        return None
    # Acepta 8:00, 08:00:00, 8.00, 0800, 8h00, "8:00 hrs", 8
    texto = re.sub(r"\s*(hrs?|horas?)$", "", normalizar_texto(v)).strip()
    m = re.fullmatch(r"(\d{1,2})(?:\s+|h)?(\d{2})?(?:\s+\d{2})?", texto)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if h == 24 and mi == 0:
        h = 0
    if h > 23 or mi > 59:
        return None
    return time(h, mi)


# ---- Catálogos ------------------------------------------------------------------------

class Catalogos:
    """Índices en memoria para resolver nombres de la planilla contra los catálogos."""

    def __init__(self, db: Session) -> None:
        self.deptos = {normalizar_texto(d.nombre): d for d in db.scalars(select(Departamento).where(Departamento.activo))}
        self.ubic = {normalizar_texto(u.nombre): u for u in db.scalars(select(Ubicacion).where(Ubicacion.activo))}
        self.turnos: dict[str, TipoTurno] = {}
        for t in db.scalars(select(TipoTurno).where(TipoTurno.activo)):
            self.turnos[normalizar_texto(t.codigo)] = t
            self.turnos[normalizar_texto(t.nombre)] = t
        trabajadores = db.scalars(select(Trabajador)).all()
        self.por_rut = {t.rut: t for t in trabajadores if t.rut}
        self.por_id = {normalizar_texto(t.id_interno): t for t in trabajadores if t.id_interno}


def _nombres_coinciden(planilla: str, registrado: str) -> str:
    """'si' | 'parcial' | 'no' según palabras en común (ignora palabras de 1-2 letras)."""
    a = {p for p in normalizar_texto(planilla).split() if len(p) > 2}
    b = {p for p in normalizar_texto(registrado).split() if len(p) > 2}
    if not a or not b:
        return "si"
    comunes = a & b
    if not comunes:
        return "no"
    return "si" if len(comunes) >= min(2, len(a), len(b)) else "parcial"


# ---- Validación -----------------------------------------------------------------------

def validar(db: Session, imp: Importacion) -> dict[str, Any]:
    """(Re)construye las filas interpretadas y su estado. Idempotente."""
    mapeo = imp.mapeo or {}
    if mapeo.get("formato") == tq.FORMATO:
        return validar_tabla_qx(db, imp)
    if not (mapeo.get("rut") or mapeo.get("id_interno")):
        raise ErrorNegocio("Debe asociar la columna de RUT o la de identificador interno.")
    if not mapeo.get("fecha"):
        raise ErrorNegocio("Debe asociar la columna de fecha.")
    if not ((mapeo.get("hora_inicio") and mapeo.get("hora_termino")) or mapeo.get("turno")):
        raise ErrorNegocio("Debe asociar las columnas de hora de inicio y término, o la de turno.")
    for campo, col in mapeo.items():
        if campo not in CAMPOS:
            raise ErrorNegocio(f"Campo desconocido en el mapeo: {campo}")
        if col and col not in imp.columnas:
            raise ErrorNegocio(f"La columna '{col}' no existe en la planilla.")

    datos, _, _ = leer_tabla(Path(imp.ruta_archivo), imp.hoja)
    cat = Catalogos(db)
    imp.filas.clear()  # delete-orphan: borra la validación anterior
    db.flush()

    faltantes: dict[str, set[str]] = {"departamento": set(), "ubicacion": set(), "turno": set()}
    claves_vistas: dict[tuple, int] = {}
    turnos_por_trabajador: dict[int, list[tuple[datetime, datetime, int]]] = {}
    filas: list[FilaImportacion] = []

    def val(registro: dict, campo: str) -> Any:
        col = mapeo.get(campo)
        return registro.get(col) if col else None

    for registro in datos.to_dict("records"):
        n_fila = registro.pop("__fila__")
        valores_mapeados = [val(registro, c) for c in mapeo]
        if all(vacio(x) for x in valores_mapeados):
            continue  # fila en blanco
        errores: list[str] = []
        avisos: list[str] = []
        interp: dict[str, Any] = {}

        # 1) Identificación del trabajador (regla 1: nada ambiguo).
        trab_rut = trab_id = None
        rut_crudo, id_crudo = val(registro, "rut"), val(registro, "id_interno")
        if not vacio(rut_crudo):
            if not es_rut_valido(rut_crudo):
                errores.append(f"RUT inválido: '{rut_crudo}' (dígito verificador incorrecto o formato no reconocido).")
            else:
                rut = normalizar_rut(rut_crudo)
                interp["rut"] = rut
                trab_rut = cat.por_rut.get(rut)
                if trab_rut is None:
                    errores.append(f"Trabajador desconocido: no hay nadie registrado con RUT {rut}.")
        if not vacio(id_crudo):
            interp["id_interno"] = str(id_crudo).strip()
            trab_id = cat.por_id.get(normalizar_texto(id_crudo))
            if trab_id is None and vacio(rut_crudo):
                errores.append(f"Trabajador desconocido: no hay nadie con identificador '{id_crudo}'.")
        if vacio(rut_crudo) and vacio(id_crudo):
            errores.append("Falta el RUT o identificador del trabajador.")
        if trab_rut and trab_id and trab_rut.id != trab_id.id:
            errores.append("Identificación ambigua: el RUT y el identificador interno corresponden a trabajadores distintos.")
        trabajador = trab_rut or trab_id
        if trab_rut is None and trab_id is not None and not vacio(rut_crudo):
            trabajador = None  # el RUT no se pudo resolver: no se adivina por el identificador
        if trabajador is not None:
            if not trabajador.activo:
                errores.append(f"El trabajador {trabajador.nombre} está inactivo.")
            nombre_planilla = val(registro, "nombre")
            if not vacio(nombre_planilla):
                coincide = _nombres_coinciden(str(nombre_planilla), trabajador.nombre)
                if coincide == "no":
                    errores.append(f"Identificación ambigua: la planilla dice '{nombre_planilla}' pero el RUT/ID "
                                   f"corresponde a '{trabajador.nombre}'.")
                elif coincide == "parcial":
                    avisos.append(f"El nombre '{nombre_planilla}' coincide solo parcialmente con '{trabajador.nombre}'.")
            interp["trabajador"] = trabajador.nombre

        # 2) Turno, fecha y horario.
        turno = None
        turno_crudo = val(registro, "turno")
        if not vacio(turno_crudo):
            turno = cat.turnos.get(normalizar_texto(turno_crudo))
            if turno is None:
                faltantes["turno"].add(str(turno_crudo).strip())
                errores.append(f"El turno '{turno_crudo}' no existe en el catálogo.")
            else:
                interp["turno"] = turno.nombre
        fecha = interpretar_fecha(val(registro, "fecha"))
        if fecha is None:
            errores.append(f"Fecha no reconocida: '{val(registro, 'fecha')}' (use día-mes-año)." if not vacio(val(registro, "fecha"))
                           else "Falta la fecha.")
        else:
            interp["fecha"] = fecha.isoformat()
        inicio = interpretar_hora(val(registro, "hora_inicio"))
        termino = interpretar_hora(val(registro, "hora_termino"))
        for etiqueta, crudo, hora in (("inicio", val(registro, "hora_inicio"), inicio), ("término", val(registro, "hora_termino"), termino)):
            if not vacio(crudo) and hora is None:
                errores.append(f"Hora de {etiqueta} no reconocida: '{crudo}'.")
        if turno is not None:
            if inicio is None and vacio(val(registro, "hora_inicio")):
                inicio = turno.hora_inicio
            if termino is None and vacio(val(registro, "hora_termino")):
                termino = turno.hora_termino
        if inicio is None and vacio(val(registro, "hora_inicio")):
            errores.append("Falta la hora de inicio (y el turno no tiene horario por defecto).")
        if termino is None and vacio(val(registro, "hora_termino")):
            errores.append("Falta la hora de término (y el turno no tiene horario por defecto).")
        if inicio is not None and termino is not None:
            interp["hora_inicio"], interp["hora_termino"] = inicio.strftime("%H:%M"), termino.strftime("%H:%M")
            if termino == inicio:
                errores.append("La hora de inicio y la de término son iguales.")
            elif termino < inicio:
                avisos.append("Turno nocturno: termina al día siguiente.")

        # 3) Departamento y lugar.
        depto = None
        depto_crudo = val(registro, "departamento")
        if not vacio(depto_crudo):
            depto = cat.deptos.get(normalizar_texto(depto_crudo))
            if depto is None:
                faltantes["departamento"].add(str(depto_crudo).strip())
                errores.append(f"El departamento '{depto_crudo}' no existe en el catálogo.")
        elif trabajador is not None and trabajador.departamento_id:
            depto = db.get(Departamento, trabajador.departamento_id)  # por defecto, el del trabajador
        if depto is not None:
            interp["departamento"] = depto.nombre
        ubic = None
        ubic_crudo = val(registro, "ubicacion")
        if vacio(ubic_crudo):
            errores.append("Falta el lugar de trabajo.")
        else:
            ubic = cat.ubic.get(normalizar_texto(ubic_crudo))
            if ubic is None:
                faltantes["ubicacion"].add(str(ubic_crudo).strip())
                errores.append(f"El lugar '{ubic_crudo}' no existe en el catálogo.")
            else:
                interp["ubicacion"] = ubic.nombre
        obs = val(registro, "observaciones")
        if not vacio(obs):
            interp["observaciones"] = str(obs).strip()

        # 4) Duplicados (en la planilla y contra asignaciones ya existentes).
        if trabajador is not None and fecha is not None and inicio is not None:
            clave = (trabajador.id, fecha, inicio)
            if clave in claves_vistas:
                errores.append(f"Registro duplicado: repite la fila {claves_vistas[clave]} (mismo trabajador, fecha y hora).")
            else:
                claves_vistas[clave] = n_fila
                existente = db.scalar(select(Asignacion.id).join(
                    VersionAsignacion, VersionAsignacion.id == Asignacion.version_actual_id).where(
                    Asignacion.trabajador_id == trabajador.id, Asignacion.estado != "cancelada",
                    VersionAsignacion.fecha == fecha, VersionAsignacion.hora_inicio == inicio).limit(1))
                if existente is not None:
                    errores.append(f"Duplicado: ya existe la asignación #{existente} con el mismo trabajador, fecha y hora.")
            if termino is not None and termino != inicio:
                ini_utc, fin_utc = rango_turno_utc(fecha, inicio, termino)
                for otro_ini, otro_fin, otra_fila in turnos_por_trabajador.get(trabajador.id, []):
                    if ini_utc < otro_fin and otro_ini < fin_utc:
                        avisos.append(f"Se superpone con el turno de la fila {otra_fila}.")
                turnos_por_trabajador.setdefault(trabajador.id, []).append((ini_utc, fin_utc, n_fila))

        estado = "error" if errores else ("advertencia" if avisos else "valida")
        # Los ids de catálogo se guardan para reconstruir la asignación al aprobar.
        interp.update(tipo_turno_id=turno.id if turno else None, departamento_id=depto.id if depto else None,
                      ubicacion_id=ubic.id if ubic else None)
        filas.append(FilaImportacion(
            numero_fila=n_fila,
            datos_originales={k: (None if vacio(v) else str(v)) for k, v in registro.items()},
            datos_interpretados=interp, trabajador_id=trabajador.id if trabajador else None,
            estado=estado, mensajes=[*errores, *avisos],
        ))

    imp.filas.extend(filas)
    imp.total_filas = len(filas)
    imp.filas_con_error = sum(1 for f in filas if f.estado == "error")
    imp.filas_validas = imp.total_filas - imp.filas_con_error
    db.flush()
    return resumen(db, imp, {k: sorted(v) for k, v in faltantes.items()})


def resumen(db: Session, imp: Importacion, faltantes: dict[str, list[str]] | None = None) -> dict[str, Any]:
    repetido = db.scalar(select(Importacion.id).where(
        Importacion.hash_archivo == imp.hash_archivo, Importacion.id != imp.id,
        Importacion.estado == "aprobada").limit(1))
    if faltantes is None:
        faltantes = {"departamento": set(), "ubicacion": set(), "turno": set()}  # type: ignore[assignment]
        patrones = {"departamento": r"El departamento '(.+)' no existe", "ubicacion": r"El lugar '(.+)' no existe",
                    "turno": r"El turno '(.+)' no existe"}
        for f in imp.filas:
            for m in f.mensajes:
                for k, p in patrones.items():
                    r = re.match(p, m)
                    if r:
                        faltantes[k].add(r.group(1))  # type: ignore[union-attr]
        faltantes = {k: sorted(v) for k, v in faltantes.items()}
    extra = extras_tabla_qx(db, imp) if (imp.mapeo or {}).get("formato") == tq.FORMATO else {}
    return {
        **extra,
        "total_filas": imp.total_filas, "filas_validas": imp.filas_validas, "filas_con_error": imp.filas_con_error,
        "filas_con_advertencia": sum(1 for f in imp.filas if f.estado == "advertencia"),
        "catalogos_faltantes": faltantes,
        "archivo_ya_importado": repetido,
    }


# ---- Operaciones ----------------------------------------------------------------------

def subir(db: Session, nombre: str, contenido: bytes, usuario: Usuario, hoja: str | None = None) -> Importacion:
    ext = Path(nombre).suffix.lower()
    if ext not in EXTENSIONES:
        raise ErrorNegocio("Formato no soportado. Suba un archivo Excel (.xlsx) o CSV.")
    if not contenido:
        raise ErrorNegocio("El archivo está vacío.")
    if len(contenido) > 15 * 1024 * 1024:
        raise ErrorNegocio("El archivo supera los 15 MB.")
    h = hashlib.sha256(contenido).hexdigest()
    if tq.es_tabla_quirurgica(contenido, ext):
        return _subir_tabla_qx(db, nombre, contenido, h, usuario)
    ruta = settings.data_dir / "uploads" / f"{h[:16]}{ext}"
    ruta.write_bytes(contenido)
    _, columnas, hojas = leer_tabla(ruta, hoja)
    imp = Importacion(nombre_archivo=Path(nombre).name[:255], ruta_archivo=str(ruta), hash_archivo=h,
                      hoja=hoja or (hojas[0] if hojas else None), columnas=columnas,
                      mapeo=sugerir_mapeo(columnas), creado_por_id=usuario.id)
    db.add(imp)
    db.flush()
    registrar(db, "importacion.subida", usuario=usuario, entidad="importacion", entidad_id=imp.id,
              detalle={"archivo": imp.nombre_archivo, "hash": h, "hojas": hojas})
    imp._hojas = hojas  # type: ignore[attr-defined]
    return imp


def crear_catalogos_faltantes(db: Session, imp: Importacion, usuario: Usuario) -> dict[str, list[str]]:
    faltantes = resumen(db, imp)["catalogos_faltantes"]
    for nombre in faltantes["departamento"]:
        db.add(Departamento(nombre=nombre))
    for nombre in faltantes["ubicacion"]:
        db.add(Ubicacion(nombre=nombre))
    for nombre in faltantes["turno"]:
        db.add(TipoTurno(codigo=nombre[:40], nombre=nombre))
    db.flush()
    registrar(db, "catalogo.creados_desde_importacion", usuario=usuario, entidad="importacion",
              entidad_id=imp.id, detalle=faltantes)
    return faltantes


def aprobar(db: Session, imp: Importacion, usuario: Usuario) -> dict[str, Any]:
    if imp.estado != "vista_previa":
        raise ErrorNegocio("Esta importación ya fue aprobada o descartada.")
    validar(db, imp)  # se revalida: los datos pudieron cambiar desde la vista previa
    if (imp.mapeo or {}).get("formato") == tq.FORMATO:
        return _aprobar_tabla_qx(db, imp, usuario)
    creadas = 0
    for f in imp.filas:
        if f.estado == "error":
            continue  # nunca se crea (ni se envía) una fila con errores
        d = f.datos_interpretados
        asig = crear_asignacion(db, db.get(Trabajador, f.trabajador_id), {
            "fecha": date.fromisoformat(d["fecha"]),
            "hora_inicio": time.fromisoformat(d["hora_inicio"]),
            "hora_termino": time.fromisoformat(d["hora_termino"]),
            "tipo_turno_id": d.get("tipo_turno_id"), "departamento_id": d.get("departamento_id"),
            "ubicacion_id": d.get("ubicacion_id"), "observaciones": d.get("observaciones"),
        }, usuario, importacion_id=imp.id)
        f.asignacion_id = asig.id
        creadas += 1
    imp.estado, imp.asignaciones_creadas = "aprobada", creadas
    imp.resuelta_por_id = usuario.id
    imp.resuelta_en = ahora_utc()
    registrar(db, "importacion.aprobada", usuario=usuario, entidad="importacion", entidad_id=imp.id,
              detalle={"asignaciones_creadas": creadas, "filas_con_error_omitidas": imp.filas_con_error})
    return {"asignaciones_creadas": creadas, "filas_omitidas_por_error": imp.filas_con_error}


def descartar(db: Session, imp: Importacion, usuario: Usuario) -> None:
    if imp.estado != "vista_previa":
        raise ErrorNegocio("Esta importación ya fue aprobada o descartada.")
    imp.estado, imp.resuelta_por_id, imp.resuelta_en = "descartada", usuario.id, ahora_utc()
    registrar(db, "importacion.descartada", usuario=usuario, entidad="importacion", entidad_id=imp.id)


# ---- Tabla quirúrgica ------------------------------------------------------------------
# Una asignación por persona y día: inicio = su primera cirugía; término = su última cirugía
# más la duración estimada; el detalle de cirugías (sin datos del paciente) va en observaciones.

def _subir_tabla_qx(db: Session, nombre: str, contenido: bytes, h: str, usuario: Usuario) -> Importacion:
    datos = tq.extraer(contenido)
    # Solo se guarda la versión depurada: el Excel original (con datos de pacientes) no se conserva.
    ruta = settings.data_dir / "uploads" / f"{h[:16]}.tablaqx.json"
    ruta.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    imp = Importacion(nombre_archivo=Path(nombre).name[:255], ruta_archivo=str(ruta), hash_archivo=h,
                      hoja=None, columnas=[], mapeo={"formato": tq.FORMATO}, creado_por_id=usuario.id)
    db.add(imp)
    db.flush()
    registrar(db, "importacion.subida", usuario=usuario, entidad="importacion", entidad_id=imp.id,
              detalle={"archivo": imp.nombre_archivo, "hash": h, "formato": tq.FORMATO, "fecha": datos["fecha"],
                       "participaciones": len(datos["participaciones"])})
    imp._hojas = []  # type: ignore[attr-defined]
    return imp


def _datos_tabla(imp: Importacion) -> dict[str, Any]:
    try:
        return json.loads(Path(imp.ruta_archivo).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ErrorNegocio("No se encontró el contenido de esta tabla quirúrgica; vuelva a subir el archivo.") from e


def _minutos(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _hhmm(minutos: int) -> str:
    minutos %= 24 * 60
    return f"{minutos // 60:02d}:{minutos % 60:02d}"


def _es_de_tabla(db: Session, asig: Asignacion) -> bool:
    if not asig.importacion_id:
        return False
    origen = db.get(Importacion, asig.importacion_id)
    return bool(origen and (origen.mapeo or {}).get("formato") == tq.FORMATO)


def _asignaciones_del_dia(db: Session, fecha: date, trabajador_id: int | None = None) -> list[Asignacion]:
    q = select(Asignacion).join(VersionAsignacion, VersionAsignacion.id == Asignacion.version_actual_id).where(
        Asignacion.estado != "cancelada", VersionAsignacion.fecha == fecha)
    if trabajador_id is not None:
        q = q.where(Asignacion.trabajador_id == trabajador_id)
    return list(db.scalars(q.order_by(Asignacion.id)))


def sugerir_trabajador(texto: str, trabajadores: list[Trabajador]) -> int | None:
    """Sugiere a quién corresponde una abreviatura ('CATALINA R.' -> Catalina Rojas ...).
    Solo sugiere si hay un único candidato; el encargado siempre confirma."""
    palabras = [p for p in tq.normalizar(texto).split() if p not in ("dr", "dra", "m")]
    if not palabras:
        return None
    inicial = palabras[-1] if len(palabras) >= 2 and len(palabras[-1]) <= 2 else None
    completas = palabras[:-1] if inicial else palabras
    candidatos = []
    for t in trabajadores:
        if not t.activo:
            continue
        nombre = tq.normalizar(t.nombre).split()
        if not all(p in nombre for p in completas):
            continue
        if inicial and not any(n.startswith(inicial) for n in nombre if n not in completas):
            continue
        candidatos.append(t.id)
    return candidatos[0] if len(candidatos) == 1 else None


def validar_tabla_qx(db: Session, imp: Importacion) -> dict[str, Any]:
    datos = _datos_tabla(imp)
    fecha = date.fromisoformat(datos["fecha"])
    duracion = int(configuracion.obtener(db, "tabla_qx_duracion_cirugia_min"))
    sin_hora_ini = _minutos(configuracion.obtener(db, "tabla_qx_turno_sin_hora_inicio"))
    sin_hora_fin = _minutos(configuracion.obtener(db, "tabla_qx_turno_sin_hora_termino"))
    if sin_hora_fin <= sin_hora_ini:
        sin_hora_fin += 24 * 60  # turno que termina al día siguiente
    cat = Catalogos(db)
    alias = {a.clave: a.trabajador for a in db.scalars(select(AliasTrabajador))}
    imp.filas.clear()
    db.flush()

    lugar_texto = datos.get("lugar")
    ubic = cat.ubic.get(normalizar_texto(lugar_texto)) if lugar_texto else None
    faltantes: dict[str, list[str]] = {"departamento": [], "ubicacion": [], "turno": []}
    if lugar_texto and ubic is None:
        faltantes["ubicacion"].append(lugar_texto)

    # Agrupar las participaciones por persona (misma abreviatura = misma persona).
    grupos: dict[str, list[dict[str, Any]]] = {}
    for p in datos["participaciones"]:
        grupos.setdefault(tq.clave_alias(p["nombre"]), []).append(p)

    filas: list[FilaImportacion] = []
    for clave, parts in grupos.items():
        errores: list[str] = []
        avisos: list[str] = []
        texto = parts[0]["nombre"]
        trabajador = alias.get(clave)
        if trabajador is None:
            errores.append(f"Nombre sin asociar: '{texto}'. Indique a qué trabajador corresponde en “Nombres sin asociar”.")
        elif not trabajador.activo:
            errores.append(f"'{texto}' corresponde a {trabajador.nombre}, que está inactivo.")

        # Horario del día: desde la primera participación hasta el término de la última.
        tramos = []
        for p in parts:
            if p["inicio"]:
                ini = _minutos(p["inicio"])
            elif p["sin_hora"]:
                ini = sin_hora_ini
            else:
                continue
            if p["termino"]:
                fin = _minutos(p["termino"])
                fin += 24 * 60 if fin <= ini else 0
            elif p["sin_hora"] and not p["inicio"]:
                fin = sin_hora_fin
            else:
                fin = ini + duracion
            tramos.append((ini, fin, p))
        tramos.sort(key=lambda x: (x[0], x[2]["fila"]))
        inicio, termino = min(t[0] for t in tramos), max(t[1] for t in tramos)
        if termino - inicio >= 24 * 60:
            termino = inicio + 24 * 60 - 1
            avisos.append("El horario calculado supera 24 horas; se ajustó. Revise la tabla.")
        lineas: list[str] = []
        for ini, fin, p in tramos:
            partes = [f"{_hhmm(ini)}–{_hhmm(fin)} (turno)" if p["sin_hora"] or p["termino"] else _hhmm(ini),
                      p["pabellon"] or "", (p["especialidad"] or "").capitalize(), p["cargo"]]
            if p.get("procedimiento") and not p["termino"]:  # un tramo parcial cubre varias cirugías
                partes.append(p["procedimiento"].capitalize())
            linea = " · ".join(x for x in partes if x)
            if linea not in lineas:
                lineas.append(linea)
        if any(p["sin_hora"] for p in parts):
            avisos.append("Incluye un turno sin hora en la tabla: se usó el horario configurado para esos equipos.")
        observaciones = "Tabla quirúrgica (horas estimadas):\n" + "\n".join(f"• {x}" for x in lineas)

        if lugar_texto is None:
            errores.append("La tabla no indica el lugar (se espera junto al título, ej. 'PABELLÓN QX. CENTRAL').")
        elif ubic is None:
            errores.append(f"El lugar '{lugar_texto}' no existe en el catálogo.")
        interp: dict[str, Any] = {
            "alias": texto, "alias_clave": clave, "fecha": fecha.isoformat(),
            "hora_inicio": _hhmm(inicio), "hora_termino": _hhmm(termino), "observaciones": observaciones,
            "detalle": lineas, "cargos": sorted({p["cargo"] for p in parts}),
            "ubicacion_id": ubic.id if ubic else None, "tipo_turno_id": None,
            "departamento_id": trabajador.departamento_id if trabajador else None, "accion": "crear",
        }
        if ubic:
            interp["ubicacion"] = ubic.nombre
        if trabajador is not None:
            interp["trabajador"] = trabajador.nombre
            # ¿Ya existe una asignación de ese día? Si viene de una tabla anterior, se actualiza.
            for existente in _asignaciones_del_dia(db, fecha, trabajador.id):
                if _es_de_tabla(db, existente):
                    v = existente.version_actual
                    iguales = (v.hora_inicio.strftime("%H:%M"), v.hora_termino.strftime("%H:%M"), v.ubicacion_id,
                               v.observaciones) == (interp["hora_inicio"], interp["hora_termino"], interp["ubicacion_id"],
                                                    observaciones)
                    interp["asignacion_existente_id"] = existente.id
                    if iguales:
                        interp["accion"] = "sin_cambios"
                        avisos.append(f"Sin cambios respecto de la asignación #{existente.id}: no se modificará.")
                    else:
                        interp["accion"] = "actualizar"
                        avisos.append(f"Ya tiene la asignación #{existente.id} de una tabla anterior: se creará una "
                                      "versión nueva y deberá confirmar de nuevo.")
                    break
                avisos.append(f"Ya tiene la asignación #{existente.id} ese día (creada por otra vía); "
                              "se creará otra adicional.")
        estado = "error" if errores else ("advertencia" if avisos else "valida")
        filas.append(FilaImportacion(
            numero_fila=min(p["fila"] for p in parts),
            datos_originales={"Nombre en la tabla": texto,
                              "Filas de la tabla": ", ".join(str(f) for f in sorted({p["fila"] for p in parts}))},
            datos_interpretados=interp, trabajador_id=trabajador.id if trabajador else None,
            estado=estado, mensajes=[*errores, *avisos],
        ))

    imp.filas.extend(filas)
    imp.total_filas = len(filas)
    imp.filas_con_error = sum(1 for f in filas if f.estado == "error")
    imp.filas_validas = imp.total_filas - imp.filas_con_error
    db.flush()
    return resumen(db, imp, faltantes)


def extras_tabla_qx(db: Session, imp: Importacion) -> dict[str, Any]:
    """Información propia de la tabla quirúrgica para la vista previa."""
    try:
        datos = _datos_tabla(imp)
    except ErrorNegocio as e:
        return {"tabla_qx": {"error": str(e)}}
    trabajadores = list(db.scalars(select(Trabajador).where(Trabajador.activo).order_by(Trabajador.nombre)))
    sin_asociar = []
    for f in imp.filas:
        d = f.datos_interpretados
        if f.trabajador_id is None and d.get("alias_clave"):
            sin_asociar.append({"clave": d["alias_clave"], "texto": d["alias"], "fila": f.numero_fila,
                                "detalle": d.get("detalle", []), "sugerido_id": sugerir_trabajador(d["alias"], trabajadores),
                                "cargos": d.get("cargos", [])})
    ya_no_aparecen = []
    if imp.estado == "vista_previa":
        presentes = {f.trabajador_id for f in imp.filas if f.trabajador_id}
        for a in _asignaciones_del_dia(db, date.fromisoformat(datos["fecha"])):
            if a.trabajador_id not in presentes and _es_de_tabla(db, a):
                ya_no_aparecen.append({"asignacion_id": a.id, "trabajador": a.trabajador.nombre, "estado": a.estado})
    return {"tabla_qx": {
        "fecha": datos["fecha"], "lugar": datos.get("lugar"), "participaciones": len(datos["participaciones"]),
        "avisos": datos.get("avisos", []), "pendientes": datos.get("pendientes", []),
        "no_importado": datos.get("no_importado", []), "sin_asociar": sin_asociar, "ya_no_aparecen": ya_no_aparecen,
    }}


def guardar_alias(db: Session, imp: Importacion, asociaciones: list[dict[str, Any]], usuario: Usuario) -> int:
    """Recuerda a qué trabajador corresponde cada abreviatura de la tabla (queda en el historial)."""
    if imp.estado != "vista_previa":
        raise ErrorNegocio("La importación no está en vista previa.")
    textos = {f.datos_interpretados.get("alias_clave"): f.datos_interpretados.get("alias") for f in imp.filas}
    guardados = 0
    for a in asociaciones:
        clave, tid = a.get("clave"), a.get("trabajador_id")
        if not clave or not tid:
            continue
        if clave not in textos:
            raise ErrorNegocio("El nombre indicado no aparece en esta tabla.")
        trabajador = db.get(Trabajador, int(tid))
        if trabajador is None or not trabajador.activo:
            raise ErrorNegocio("El trabajador elegido no existe o está inactivo.")
        existente = db.scalar(select(AliasTrabajador).where(AliasTrabajador.clave == clave))
        if existente is not None:
            if existente.trabajador_id == trabajador.id:
                continue
            anterior = existente.trabajador_id
            existente.trabajador_id = trabajador.id
            registrar(db, "alias.cambiado", usuario=usuario, entidad="trabajador", entidad_id=trabajador.id,
                      detalle={"alias": textos[clave], "trabajador_anterior_id": anterior})
        else:
            db.add(AliasTrabajador(clave=clave, texto_original=textos[clave], trabajador_id=trabajador.id,
                                   creado_por_id=usuario.id))
            registrar(db, "alias.creado", usuario=usuario, entidad="trabajador", entidad_id=trabajador.id,
                      detalle={"alias": textos[clave], "importacion_id": imp.id})
        guardados += 1
    db.flush()
    return guardados


def _aprobar_tabla_qx(db: Session, imp: Importacion, usuario: Usuario) -> dict[str, Any]:
    creadas = actualizadas = sin_cambios = 0
    for f in imp.filas:
        if f.estado == "error":
            continue  # nunca se crea (ni se envía) una persona sin identificar
        d = f.datos_interpretados
        valores = {"fecha": date.fromisoformat(d["fecha"]), "hora_inicio": time.fromisoformat(d["hora_inicio"]),
                   "hora_termino": time.fromisoformat(d["hora_termino"]), "tipo_turno_id": None,
                   "departamento_id": d.get("departamento_id"), "ubicacion_id": d.get("ubicacion_id"),
                   "observaciones": d.get("observaciones")}
        if d.get("accion") == "sin_cambios":
            f.asignacion_id = d.get("asignacion_existente_id")
            sin_cambios += 1
        elif d.get("accion") == "actualizar":
            asig = db.get(Asignacion, d["asignacion_existente_id"])
            modificar_asignacion(db, asig, {k: valores[k] for k in ("hora_inicio", "hora_termino", "ubicacion_id",
                                                                   "observaciones")},
                                 usuario, motivo=f"Nueva tabla quirúrgica (importación #{imp.id})", forzar_relevante=True)
            asig.importacion_id = imp.id  # la asignación queda asociada a la tabla vigente
            f.asignacion_id = asig.id
            actualizadas += 1
        else:
            asig = crear_asignacion(db, db.get(Trabajador, f.trabajador_id), valores, usuario, importacion_id=imp.id)
            f.asignacion_id = asig.id
            creadas += 1
    imp.estado, imp.asignaciones_creadas = "aprobada", creadas + actualizadas
    imp.resuelta_por_id = usuario.id
    imp.resuelta_en = ahora_utc()
    registrar(db, "importacion.aprobada", usuario=usuario, entidad="importacion", entidad_id=imp.id,
              detalle={"formato": tq.FORMATO, "asignaciones_creadas": creadas, "asignaciones_actualizadas": actualizadas,
                       "sin_cambios": sin_cambios, "personas_omitidas_por_error": imp.filas_con_error})
    return {"asignaciones_creadas": creadas, "asignaciones_actualizadas": actualizadas, "sin_cambios": sin_cambios,
            "filas_omitidas_por_error": imp.filas_con_error}
