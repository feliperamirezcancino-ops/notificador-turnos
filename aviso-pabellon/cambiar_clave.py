"""Cambia la cuenta y la contraseña de aplicación del correo en .env, sin mostrarlas en pantalla.

Uso (en una terminal):  cd aviso-pabellon && .venv/bin/python cambiar_clave.py
"""
import getpass
import os
import re
from pathlib import Path

import correo

ENV = Path(__file__).resolve().parent / ".env"


def enmascarar(cuenta: str) -> str:
    if "@" not in cuenta:
        return "(sin cuenta)"
    usuario, dominio = cuenta.split("@", 1)
    return f"{usuario[:3]}…{usuario[-2:]}@{dominio}"


def actualizar_env(ruta: Path, cuenta: str, clave: str) -> None:
    """Reemplaza usuario, clave y remitente; deja el resto del archivo igual. Respalda antes."""
    correo.actualizar_env({"SMTP_USUARIO": cuenta, "SMTP_CLAVE": clave,
                           "SMTP_REMITENTE": f"Aviso de pabellón <{cuenta}>"}, ruta)


def main() -> None:
    actual = correo.leer_config().get("SMTP_USUARIO", "")
    print("Cuenta Gmail que enviará los avisos.")
    cuenta = input(f"Escríbala (o presione Enter para mantener {enmascarar(actual)}): ").strip() or actual
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", cuenta):
        print("Esa cuenta de correo no parece válida. No se cambió nada.")
        return
    print("Pegue la contraseña de aplicación de 16 letras (no se verá mientras la escribe).")
    clave = "".join(getpass.getpass("Contraseña de aplicación: ").split())  # sin espacios
    if not re.fullmatch(r"[A-Za-z]{16}", clave):
        print(f"Se esperaban 16 letras y llegaron {len(clave)} caracteres. No se cambió nada.")
        return
    actualizar_env(ENV, cuenta, clave)
    print(f"Guardado en .env (respaldo anterior en .env.respaldo). Cuenta: {enmascarar(cuenta)}")

    print("Comprobando con Gmail (no se envía ningún correo)...")
    config = correo.leer_config()
    config["MODO"] = "real"
    try:
        with correo.Enviador(config, Path(os.devnull)):
            pass
    except RuntimeError as e:
        print("Gmail NO aceptó la cuenta o la contraseña:\n ", e)
        print("Revise que la contraseña se haya creado en esa misma cuenta y que tenga la verificación en 2 pasos.")
    else:
        print("¡Listo! Gmail aceptó la cuenta y la contraseña.")


if __name__ == "__main__":
    main()
