"""Comandos de administración:
    python -m app.cli crear-admin            crea (o restablece) un administrador
    python -m app.cli datos-demo             carga catálogos y trabajadores FICTICIOS para probar
    python -m app.cli respaldo               crea un respaldo de la base
"""
from __future__ import annotations

import getpass
import sys

from sqlalchemy import select

from .auditoria import registrar
from .db import Base, SessionLocal, engine
from .models import Consentimiento, Departamento, TipoTurno, Trabajador, Ubicacion, Usuario
from .rut import calcular_dv
from .seguridad import hashear_password
from .services import respaldos


def crear_admin() -> None:
    username = (input("Usuario [admin]: ").strip() or "admin").lower()
    nombre = input("Nombre completo [Administrador]: ").strip() or "Administrador"
    pw = getpass.getpass("Contraseña (mínimo 10 caracteres): ")
    if len(pw) < 10 or pw != getpass.getpass("Repita la contraseña: "):
        sys.exit("Las contraseñas no coinciden o son demasiado cortas.")
    with SessionLocal() as db:
        u = db.scalar(select(Usuario).where(Usuario.username == username))
        if u is None:
            u = Usuario(username=username, nombre=nombre, rol="admin", password_hash=hashear_password(pw))
            db.add(u)
        else:
            u.password_hash, u.rol, u.activo = hashear_password(pw), "admin", True
        db.flush()
        registrar(db, "usuario.admin_cli", actor="cli", entidad="usuario", entidad_id=u.id)
        db.commit()
    print(f"Administrador '{username}' listo.")


def datos_demo() -> None:
    """Datos ficticios: RUT generados con dígito verificador válido, correos @ejemplo.cl, teléfonos ficticios."""
    from datetime import time
    with SessionLocal() as db:
        if db.scalar(select(Trabajador.id).limit(1)):
            sys.exit("Ya hay trabajadores cargados; no se cargan datos demo.")
        deptos = [Departamento(nombre=n) for n in ("Operaciones", "Atención al cliente", "Bodega")]
        db.add_all(deptos)
        db.flush()
        db.add_all([
            Ubicacion(nombre="Casa Matriz", direccion="Av. Ficticia 123, Santiago", departamento_id=deptos[0].id),
            Ubicacion(nombre="Sucursal Norte", direccion="Calle Inventada 456, Santiago", departamento_id=deptos[1].id),
            Ubicacion(nombre="Centro de Distribución", direccion="Camino Demo 789, Pudahuel", departamento_id=deptos[2].id),
            TipoTurno(codigo="M", nombre="Mañana", hora_inicio=time(8, 0), hora_termino=time(16, 0)),
            TipoTurno(codigo="T", nombre="Tarde", hora_inicio=time(14, 0), hora_termino=time(22, 0)),
            TipoTurno(codigo="N", nombre="Noche", hora_inicio=time(22, 0), hora_termino=time(6, 0)),
        ])
        nombres = ["Ana Pérez Soto", "Bruno Díaz Rojas", "Carla Muñoz Vera", "Diego Fuentes Lagos",
                   "Elena Castro Núñez", "Francisca Araya Toro"]
        canales = ["email", "whatsapp", "sms", "email", "whatsapp", "email"]
        for i, (nombre, canal) in enumerate(zip(nombres, canales, strict=True)):
            cuerpo = 11_111_111 * (i + 1) + 123
            usuario_mail = nombre.split()[0].lower().replace("é", "e").replace("í", "i")
            t = Trabajador(rut=f"{cuerpo}-{calcular_dv(cuerpo)}", id_interno=f"F{100 + i}", nombre=nombre,
                           email=f"{usuario_mail}@ejemplo.cl", telefono=f"+5690000{1000 + i}" if i != 4 else "+56900000000",
                           whatsapp=None, departamento_id=deptos[i % 3].id, canal_preferido=canal,
                           canales_alternativos=["email"] if canal != "email" else ["sms"])
            db.add(t)
            db.flush()
            for c in ("email", "whatsapp", "sms"):
                db.add(Consentimiento(trabajador_id=t.id, canal=c, otorgado=True, fuente="datos de demostración"))
        db.commit()
    print("Datos de demostración cargados (todos ficticios).")


def main() -> None:
    Base.metadata.create_all(engine)
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "crear-admin":
        crear_admin()
    elif cmd == "datos-demo":
        datos_demo()
    elif cmd == "respaldo":
        print(f"Respaldo creado: {respaldos.crear_respaldo('manual')}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
