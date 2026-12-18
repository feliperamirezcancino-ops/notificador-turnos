"""Pruebas con una tabla quirúrgica FICTICIA (ningún dato real)."""
from __future__ import annotations

import io
import json
from datetime import date

import openpyxl
import pytest

import avisos
import correo
import lector

DIA = date(2027, 3, 8)  # lunes
PACIENTE = "PACIENTE FICTICIO 11.111.111-1 FICHA 4242 EDAD 50 AÑOS"
DIAGNOSTICO = "DIAGNOSTICO RESERVADO ALFA"


def tabla(hora_segunda: str = "2H") -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    for f in [
        [None, "TABLA QUIRÚRGICA LUNES 8 DE MARZO DE 2027", "PABELLON QX. CENTRAL"],
        [None, "PABELLON 2", "TRAUMATOLOGÍA"],
        ["8:00H", PACIENTE, "ANESTESISTA:", "DRA. SOTO"],
        [None, DIAGNOSTICO, "ENFERMERA/O:", "ANA P."],
        [None, "PROCEDIMIENTO ALFA", "ARSENALERA:", "BRUNO D."],
        [None, "MLE ***ALERGIA FICTICIA***", "PABELLONERA:", "ZOE X. - ANA P. (17-20)"],
        [None, "DR. CIRUJANO FICTICIO", "AUX. DE SERVICIO:", "POR CONFIRMAR"],
        [hora_segunda, PACIENTE, None, None],
        [None, DIAGNOSTICO, None, None],
        [None, "PROCEDIMIENTO BETA", None, None],
        [None, "PABELLON 6", "URGENCIA"],
        [None, "ANESTESISTA: DRA. SOTO", "ANESTESISTA:", "DRA. SOTO"],
        [None, "ANESTESISTAS DE TURNO", None, None],
        [None, "DRA. SOTO - DR. OTRO", None, None],
    ]:
        ws.append(f)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
def rutas(tmp_path):
    return tmp_path / "directorio.csv", tmp_path / "envios.csv", tmp_path / "bandeja.txt"


def test_un_correo_por_persona_sin_datos_del_paciente(rutas):
    directorio, _, _ = rutas
    avisos.registrar_correos(directorio, [{"nombre_en_tabla": "ANA P.", "nombre": "Ana Pérez Ficticia",
                                           "correo": "Ana@Ejemplo.cl"}])
    datos = lector.extraer(tabla())
    lista = {a.nombre_en_tabla: a for a in avisos.armar_avisos(datos, avisos.leer_directorio(directorio), [], "prueba")}
    assert set(lista) == {"DRA. SOTO", "ANA P.", "BRUNO D.", "ZOE X."}  # cirujano y "por confirmar" no reciben
    ana = lista["ANA P."]
    assert ana.correo == "ana@ejemplo.cl" and ana.estado == "listo"
    assert ana.asunto == "Tu programación de pabellón – lunes 08-03-2027"
    assert ana.cuerpo.startswith("Hola Ana:")
    assert "• 08:00 · Pabellón 2 · Traumatología · Enfermera/o · Procedimiento alfa" in ana.cuerpo
    assert "• 14:00 · Pabellón 2 · Traumatología · Enfermera/o · Procedimiento beta" in ana.cuerpo
    assert ana.cuerpo.count("17:00–20:00 (tramo)") == 1
    todo = json.dumps([a.cuerpo for a in lista.values()], ensure_ascii=False) + json.dumps(datos, ensure_ascii=False)
    for prohibido in ("11.111.111", "FICHA", "AÑOS", DIAGNOSTICO, "ALERGIA"):
        assert prohibido not in todo, prohibido
    # El cirujano va bajo su cirugía (no recibe aviso); la alerta clínica «***…***» nunca se toma como insumo.
    assert ("• 08:00 · Pabellón 2 · Traumatología · Enfermera/o · Procedimiento alfa\n"
            "   Cirujano/a: Dr. Cirujano Ficticio") in ana.cuerpo
    assert "Insumos:" not in ana.cuerpo
    assert "Turno (sin hora en la tabla) · Pabellón 6 · Urgencia · Anestesista" in lista["DRA. SOTO"].cuerpo
    assert lista["BRUNO D."].estado == "sin_correo"


def test_no_reenvia_igual_y_avisa_cambios(rutas):
    directorio, envios, bandeja = rutas
    avisos.registrar_correos(directorio, [{"nombre_en_tabla": "ana p", "correo": "ana@ejemplo.cl"}])  # misma clave
    a = next(x for x in avisos.armar_avisos(lector.extraer(tabla()), avisos.leer_directorio(directorio), [], "prueba")
             if x.nombre_en_tabla == "ANA P.")
    with correo.Enviador({"MODO": "prueba"}, bandeja) as e:
        e.enviar(a.correo, a.asunto, a.cuerpo)
    avisos.anotar_envio(envios, a, "prueba", "enviado")
    assert "PARA: ana@ejemplo.cl" in bandeja.read_text(encoding="utf-8")

    def estado(contenido, modo="prueba"):
        lista = avisos.armar_avisos(lector.extraer(contenido), avisos.leer_directorio(directorio),
                                    avisos.leer_envios(envios), modo)
        return next(x for x in lista if x.nombre_en_tabla == "ANA P.")

    assert estado(tabla()).estado == "ya_enviado"
    cambiado = estado(tabla(hora_segunda="3H"))
    assert cambiado.estado == "actualizacion" and cambiado.asunto.startswith("ACTUALIZACIÓN:")
    assert estado(tabla(), modo="real").estado == "listo"  # lo enviado en prueba no cuenta como real
    # Si se corrige el correo, lo enviado a la dirección anterior no cuenta: sale como aviso normal
    avisos.registrar_correos(directorio, [{"nombre_en_tabla": "ANA P.", "correo": "ana.nueva@ejemplo.cl"}])
    corregido = estado(tabla())
    assert corregido.estado == "listo" and not corregido.asunto.startswith("ACTUALIZACIÓN:")


def test_correos_invalidos_y_config(rutas, tmp_path, monkeypatch):
    directorio, _, _ = rutas
    with pytest.raises(ValueError):
        avisos.registrar_correos(directorio, [{"nombre_en_tabla": "ANA P.", "correo": "ana@ejemplo"}])
    monkeypatch.setattr(correo, "BASE", tmp_path)
    assert correo.leer_config()["MODO"] == "prueba"  # sin .env
    (tmp_path / ".env").write_text("MODO=real\nSMTP_SERVIDOR=smtp.ejemplo.cl\n", encoding="utf-8")
    c = correo.leer_config()
    assert c["MODO"] == "prueba" and "faltan" in c["ADVERTENCIA"]  # incompleto: nunca intenta enviar


def test_correo_de_prueba(rutas):
    _, _, bandeja = rutas
    correo.enviar_prueba({"MODO": "prueba"}, bandeja, "yo@ejemplo.cl")
    texto = bandeja.read_text(encoding="utf-8")
    assert "PARA: yo@ejemplo.cl" in texto and "ASUNTO: Prueba: Aviso de pabellón" in texto


def test_correo_de_prueba_real_con_servidor_falso(rutas, monkeypatch):
    """Modo real contra un servidor SMTP simulado: inicia sesión y envía exactamente un correo."""
    _, _, bandeja = rutas
    enviados, sesiones = [], []

    class SMTPFalso:
        def __init__(self, servidor, puerto, timeout):
            assert (servidor, puerto) == ("smtp.gmail.com", 587)
        def starttls(self): pass
        esmtp_features = {"auth": "LOGIN PLAIN"}
        def ehlo_or_helo_if_needed(self): pass
        def login(self, u, c): sesiones.append(u)
        def send_message(self, m): enviados.append(m)
        def quit(self): pass

    monkeypatch.setattr(correo.smtplib, "SMTP", SMTPFalso)
    config = {"MODO": "real", "SMTP_SERVIDOR": "smtp.gmail.com", "SMTP_PUERTO": "587", "SMTP_SSL": "no",
              "SMTP_USUARIO": "cuenta@ejemplo.cl", "SMTP_CLAVE": "clave-ficticia", "SMTP_REMITENTE": "Aviso <cuenta@ejemplo.cl>"}
    correo.enviar_prueba(config, bandeja, "yo@ejemplo.cl")
    assert sesiones == ["cuenta@ejemplo.cl"] and len(enviados) == 1
    assert enviados[0]["To"] == "yo@ejemplo.cl" and not bandeja.exists()


def test_error_de_clave_gmail_es_entendible(monkeypatch, tmp_path):
    class SMTPRechaza:
        def __init__(self, *a, **k): pass
        def starttls(self): pass
        esmtp_features = {"auth": "LOGIN PLAIN"}
        def ehlo_or_helo_if_needed(self): pass
        def login(self, u, c): raise correo.smtplib.SMTPAuthenticationError(535, b"bad credentials")
        def quit(self): pass

    monkeypatch.setattr(correo.smtplib, "SMTP", SMTPRechaza)
    config = {"MODO": "real", "SMTP_SERVIDOR": "smtp.gmail.com", "SMTP_PUERTO": "587", "SMTP_USUARIO": "x@ejemplo.cl",
              "SMTP_CLAVE": "mala", "SMTP_REMITENTE": "x@ejemplo.cl"}
    with pytest.raises(RuntimeError, match="contraseña de aplicación"):
        correo.enviar_prueba(config, tmp_path / "b.txt", "yo@ejemplo.cl")


def test_planilla_como_nueva_y_correccion(rutas):
    directorio, envios, _ = rutas
    avisos.registrar_correos(directorio, [{"nombre_en_tabla": "ANA P.", "correo": "ana@ejemplo.cl"}])

    def ana(desde=None):
        lista = avisos.armar_avisos(lector.extraer(tabla()), avisos.leer_directorio(directorio),
                                    avisos.leer_envios(envios), "prueba", como_nueva_desde=desde)
        return next(x for x in lista if x.nombre_en_tabla == "ANA P.")

    avisos.anotar_envio(envios, ana(), "prueba", "enviado")
    ya = ana()
    assert ya.estado == "ya_enviado"
    assert avisos.asunto_de_envio(ya).startswith("CORRECCIÓN: ")   # reenvío a mano
    assert ana(desde="2000-01-01 00:00:00").estado == "ya_enviado"  # lo enviado después del corte sí cuenta

    # Tratarla como nueva desde "ahora": lo anterior se olvida y sale como corrección
    nueva = ana(desde="2999-01-01 00:00:00")
    assert nueva.estado == "listo" and nueva.asunto.startswith("CORRECCIÓN: ")
    assert avisos.asunto_de_envio(nueva).count("CORRECCIÓN") == 1
    assert len(avisos.envios_de_la_tabla(avisos.leer_envios(envios), nueva.fecha, "prueba")) == 1


def test_guardar_cuenta_desde_la_app(monkeypatch, tmp_path):
    """Solo se guarda si el servidor acepta la cuenta; nunca se envía un correo al probar."""
    env = tmp_path / ".env"
    env.write_text("# comentario que se conserva\nMODO=prueba\n", encoding="utf-8")
    enviados, aceptar = [], {"ok": True}

    class SMTPFalso:
        def __init__(self, *a, **k): pass
        def starttls(self): pass
        esmtp_features = {"auth": "LOGIN PLAIN"}
        def ehlo_or_helo_if_needed(self): pass
        def login(self, u, c):
            if not aceptar["ok"]:
                raise correo.smtplib.SMTPAuthenticationError(535, b"bad credentials")
        def send_message(self, m): enviados.append(m)
        def quit(self): pass

    monkeypatch.setattr(correo.smtplib, "SMTP", SMTPFalso)
    with pytest.raises(ValueError, match="16 letras"):
        correo.guardar_cuenta("Gmail", "cuenta@ejemplo.cl", "corta", ruta=env)
    with pytest.raises(ValueError, match="cuenta de correo completa"):
        correo.guardar_cuenta("Gmail", "sin-arroba", "abcd efgh ijkl mnop", ruta=env)
    aceptar["ok"] = False
    with pytest.raises(RuntimeError, match="rechazó"):
        correo.guardar_cuenta("Gmail", "cuenta@ejemplo.cl", "abcd efgh ijkl mnop", ruta=env)
    assert "MODO=prueba" in env.read_text(encoding="utf-8")  # con error no se cambia nada

    aceptar["ok"] = True
    correo.guardar_cuenta("Gmail", "cuenta@ejemplo.cl", "abcd efgh ijkl mnop", "Pabellón Central", ruta=env)
    texto = env.read_text(encoding="utf-8")
    assert "MODO=real" in texto and "SMTP_SERVIDOR=smtp.gmail.com" in texto and "SMTP_CLAVE=abcdefghijklmnop" in texto
    assert "SMTP_REMITENTE=Pabellón Central <cuenta@ejemplo.cl>" in texto and "# comentario que se conserva" in texto
    assert oct(env.stat().st_mode & 0o777) == "0o600" and not enviados
