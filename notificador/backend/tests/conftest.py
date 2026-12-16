"""Entorno de pruebas aislado: base temporal, sin scheduler y con un canal falso que captura
los mensajes. Todos los datos son ficticios."""
from __future__ import annotations

import os
import re
import tempfile
from datetime import date, time, timedelta

_tmp = tempfile.mkdtemp(prefix="notificador-test-")
os.environ.update(DATA_DIR=_tmp, INICIAR_SCHEDULER="0", PBKDF2_ITER="1000",
                  PUBLIC_BASE_URL="http://portal.test", EMAIL_MODO="simulado")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Consentimiento, Departamento, TipoTurno, Trabajador, Ubicacion, Usuario  # noqa: E402
from app.notificaciones import motor  # noqa: E402
from app.notificaciones.canales.base import ResultadoEnvio  # noqa: E402
from app.rut import calcular_dv  # noqa: E402
from app.seguridad import hashear_password  # noqa: E402
from app.services import envios, integracion  # noqa: E402


class CanalFalso:
    """Registra cada mensaje. `guion` permite forzar resultados en orden (luego: éxito)."""

    def __init__(self, nombre: str) -> None:
        self.nombre = nombre
        self.enviados: list = []
        self.guion: list[str] = []
        self.explotar = False

    def enviar(self, mensaje):
        if self.explotar:
            raise RuntimeError("fallo simulado del adaptador")
        if self.guion:
            r = self.guion.pop(0)
            if r != "exito":
                return ResultadoEnvio(r, codigo_error="simulado", detalle_error=f"forzado: {r}")
        self.enviados.append(mensaje)
        return ResultadoEnvio("exito", id_mensaje_proveedor=f"{self.nombre}-{len(self.enviados)}")


def rut_ficticio(n: int) -> str:
    cuerpo = 20_000_000 + n
    return f"{cuerpo}-{calcular_dv(cuerpo)}"


@pytest.fixture
def canales():
    c = {k: CanalFalso(k) for k in ("email", "whatsapp", "sms")}
    integracion.inicializar()
    motor.configurar_canales(c)
    return c


@pytest.fixture
def db():
    with engine.connect() as conn:  # FK circular asignacion<->version: se desactivan para limpiar
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        Base.metadata.drop_all(conn)
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.commit()
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        yield s


@pytest.fixture
def base(db, canales):
    """Catálogos, un admin y tres trabajadores ficticios con consentimiento."""
    admin = Usuario(username="admin", nombre="Admin Prueba", rol="admin", password_hash=hashear_password("clave-segura-123"))
    depto = Departamento(nombre="Operaciones")
    db.add_all([admin, depto])
    db.flush()
    ubic = Ubicacion(nombre="Casa Matriz", direccion="Av. Ficticia 1")
    turno = TipoTurno(codigo="M", nombre="Mañana", hora_inicio=time(8), hora_termino=time(16))
    db.add_all([ubic, turno])
    trabajadores = []
    for i, (nombre, canal, alts) in enumerate([("Ana Pérez Soto", "email", ["sms"]),
                                                ("Bruno Díaz Rojas", "whatsapp", ["email"]),
                                                ("Carla Muñoz Vera", "sms", [])]):
        t = Trabajador(rut=rut_ficticio(i), id_interno=f"F{i}", nombre=nombre, email=f"t{i}@ejemplo.cl",
                       telefono=f"+5690000000{i}", departamento_id=depto.id, canal_preferido=canal,
                       canales_alternativos=alts)
        db.add(t)
        db.flush()
        for c in ("email", "whatsapp", "sms"):
            db.add(Consentimiento(trabajador_id=t.id, canal=c, otorgado=True, fuente="prueba"))
        trabajadores.append(t)
    db.commit()
    return {"admin": admin, "depto": depto, "ubic": ubic, "turno": turno, "trabajadores": trabajadores}


@pytest.fixture
def cliente(base, canales):
    with TestClient(app) as c:
        motor.configurar_canales(canales)  # el arranque de la app instaló los canales por defecto
        r = c.post("/api/auth/login", json={"username": "admin", "password": "clave-segura-123"})
        c.headers["Authorization"] = f"Bearer {r.json()['token']}"
        yield c


def manana(dias: int = 3) -> str:
    return (date.today() + timedelta(days=dias)).isoformat()


def crear_asig(cliente, base, idx=0, dias=3, inicio="08:00", termino="16:00") -> dict:
    r = cliente.post("/api/asignaciones", json={
        "trabajador_id": base["trabajadores"][idx].id, "fecha": manana(dias), "hora_inicio": inicio,
        "hora_termino": termino, "tipo_turno_id": base["turno"].id, "departamento_id": base["depto"].id,
        "ubicacion_id": base["ubic"].id})
    assert r.status_code == 200, r.text
    return r.json()


def procesar_todo() -> None:
    """Simula varias vueltas del scheduler."""
    with SessionLocal() as s:
        envios.ejecutar_vencidos(s)
    motor.procesar_cola(SessionLocal)


def enviar_y_autorizar(cliente, asig_ids, **extra) -> dict:
    r = cliente.post("/api/envios", json={"tipo": "asignacion", "asignacion_ids": asig_ids, **extra})
    assert r.status_code == 200, r.text
    eid = r.json()["envio"]["id"]
    r = cliente.post(f"/api/envios/{eid}/autorizar", json={})
    assert r.status_code == 200, r.text
    procesar_todo()
    return r.json()


def token_de(mensaje) -> str:
    m = re.search(r"/p/([A-Za-z0-9_\-]+)", mensaje.cuerpo)
    assert m, mensaje.cuerpo
    return m.group(1)
