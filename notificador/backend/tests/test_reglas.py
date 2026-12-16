"""Pruebas de las 10 reglas no negociables (sección 15) y de los flujos principales."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from sqlalchemy import select

from app.db import SessionLocal
from app.models import (
    Alerta,
    Asignacion,
    Auditoria,
    Envio,
    Notificacion,
    NotificacionIntento,
    Trabajador,
    VersionAsignacion,
)
from app.notificaciones import motor
from app.services import asignaciones as svc_asig
from app.services import configuracion, envios, portal, recordatorios
from app.tiempo import ahora_utc

from .conftest import crear_asig, enviar_y_autorizar, procesar_todo, token_de


def _notifs(asig_id: int) -> list[Notificacion]:
    with SessionLocal() as s:
        return list(s.scalars(select(Notificacion).where(Notificacion.asignacion_id == asig_id).order_by(Notificacion.id)))


# ---- Regla 2: nada masivo sin autorización -------------------------------------------------

def test_envio_masivo_queda_pendiente_de_autorizacion(cliente, base, canales):
    a1, a2 = crear_asig(cliente, base, 0), crear_asig(cliente, base, 1)
    r = cliente.post("/api/envios", json={"tipo": "asignacion", "asignacion_ids": [a1["id"], a2["id"]]})
    assert r.json()["envio"]["estado"] == "pendiente_autorizacion"
    procesar_todo()
    assert _notifs(a1["id"]) == [] and not canales["email"].enviados

    # Un envío masivo no se puede crear y autorizar en un solo paso.
    r = cliente.post("/api/envios", json={"tipo": "asignacion", "asignacion_ids": [a1["id"], a2["id"]],
                                          "autorizar_ahora": True, "es_reenvio": True})
    assert r.status_code == 400


def test_envio_individual_autorizado_sale_por_canal_preferido(cliente, base, canales):
    a = crear_asig(cliente, base, 0)
    r = cliente.post("/api/envios", json={"tipo": "asignacion", "asignacion_ids": [a["id"]], "autorizar_ahora": True})
    assert r.json()["envio"]["estado"] == "autorizado"
    procesar_todo()
    assert len(canales["email"].enviados) == 1
    assert not canales["sms"].enviados  # no se manda por todos los canales


# ---- Regla 3: reintentos sin duplicar ----------------------------------------------------------

def test_reintentos_reutilizan_la_misma_notificacion_y_luego_usan_alternativo(cliente, base, canales):
    a = crear_asig(cliente, base, 0)  # preferido email, alternativo sms
    canales["email"].guion = ["error_transitorio"] * 3
    r = cliente.post("/api/envios", json={"tipo": "asignacion", "asignacion_ids": [a["id"]], "autorizar_ahora": True})
    assert r.status_code == 200
    for _ in range(5):
        procesar_todo()
        with SessionLocal() as s:  # adelanta el reloj de reintento
            for n in s.scalars(select(Notificacion).where(Notificacion.estado == "pendiente")):
                n.proximo_intento_en = ahora_utc() - timedelta(seconds=1)
            s.commit()
    notifs = _notifs(a["id"])
    assert len(notifs) == 1, "un solo mensaje lógico pese a los reintentos"
    n = notifs[0]
    assert n.estado == "enviada" and n.canal_entrega == "sms"
    with SessionLocal() as s:
        intentos = s.scalars(select(NotificacionIntento).where(NotificacionIntento.notificacion_id == n.id)).all()
    assert [i.resultado for i in intentos] == ["error_transitorio"] * 3 + ["exito"]
    assert len(canales["sms"].enviados) == 1 and not canales["email"].enviados


def test_scheduler_repetido_y_doble_envio_no_duplican(cliente, base, canales):
    a = crear_asig(cliente, base, 0)
    enviar_y_autorizar(cliente, [a["id"]])
    procesar_todo()
    procesar_todo()
    assert len(_notifs(a["id"])) == 1 and len(canales["email"].enviados) == 1
    # Volver a enviar la misma versión sin marcar reenvío: se rechaza.
    r = cliente.post("/api/envios", json={"tipo": "asignacion", "asignacion_ids": [a["id"]]})
    assert r.status_code == 400 and "ya fue enviada" in r.json()["detail"]
    # Con reenvío explícito sí se permite (decisión del encargado, queda auditada).
    r = cliente.post("/api/envios", json={"tipo": "asignacion", "asignacion_ids": [a["id"]], "es_reenvio": True,
                                          "autorizar_ahora": True})
    assert r.status_code == 200


def test_clave_idempotente_en_motor(base):
    t = base["trabajadores"][0]
    with SessionLocal() as s:
        asig = svc_asig.crear_asignacion(s, s.get(Trabajador, t.id), {
            "fecha": date.today() + timedelta(days=2), "hora_inicio": time(8), "hora_termino": time(16)}, None)
        kw = dict(clave="x:1", trabajador_id=t.id, asignacion_id=asig.id, numero_version=1, tipo="asignacion",
                  plan_canales=["email"], permitir_alternativos=False, asunto="a", cuerpo="b")
        _, nueva1 = motor.encolar(s, **kw)
        _, nueva2 = motor.encolar(s, **kw)
        assert nueva1 and not nueva2


# ---- Regla 4 y 6: versiones y confirmaciones ------------------------------------------------------

def test_cambio_relevante_crea_version_e_invalida_confirmacion(cliente, base, canales):
    a = crear_asig(cliente, base, 0)
    enviar_y_autorizar(cliente, [a["id"]])
    tok = token_de(canales["email"].enviados[-1])
    r = cliente.post(f"/api/portal/{tok}/accion", json={"accion": "confirmar", "version": 1})
    assert r.json()["resultado"] == "registrada"
    assert cliente.get(f"/api/asignaciones/{a['id']}").json()["estado"] == "confirmada"

    # Cambio NO relevante (observaciones): la confirmación sigue valiendo.
    r = cliente.put(f"/api/asignaciones/{a['id']}", json={"cambios": {"observaciones": "Traer credencial"},
                                                          "modo_notificacion": "automatica"})
    assert r.json()["relevante"] is False
    assert cliente.get(f"/api/asignaciones/{a['id']}").json()["estado"] == "confirmada"

    # Cambio relevante (horario): nueva versión, confirmación anterior ya no vale (regla 6).
    r = cliente.put(f"/api/asignaciones/{a['id']}", json={"cambios": {"hora_inicio": "09:00"}, "motivo": "ajuste",
                                                          "modo_notificacion": "automatica"})
    assert r.json()["relevante"] is True and r.json()["version"] == 3
    det = cliente.get(f"/api/asignaciones/{a['id']}").json()
    assert det["estado"] == "modificada_sin_notificar"  # recibió la v1, aún no el aviso de la v3
    # Regla 4: todas las versiones se conservan intactas.
    assert [v["numero_version"] for v in det["versiones"]] == [1, 2, 3]
    assert det["versiones"][0]["hora_inicio"] == "08:00" and det["versiones"][2]["hora_inicio"] == "09:00"
    assert det["versiones"][2]["campos_modificados"] == ["hora_inicio"]

    # El aviso de modificación sale automáticamente y el trabajador confirma la v3.
    procesar_todo()
    msg = canales["email"].enviados[-1]
    assert "Cambio en tu turno" in msg.asunto
    tok3 = token_de(msg)
    vista = cliente.get(f"/api/portal/{tok3}").json()
    assert vista["version"] == 3 and vista["respuesta_vigente"] is None
    # Confirmar con la versión vieja: se registra como no vigente y no confirma.
    r = cliente.post(f"/api/portal/{tok}/accion", json={"accion": "confirmar", "version": 1})
    assert r.json()["resultado"] == "version_no_vigente"
    r = cliente.post(f"/api/portal/{tok3}/accion", json={"accion": "confirmar", "version": 3})
    assert r.json()["resultado"] == "registrada"
    assert cliente.get(f"/api/asignaciones/{a['id']}").json()["estado"] == "confirmada"


def test_cambio_con_autorizacion_espera_aprobacion(cliente, base, canales):
    a = crear_asig(cliente, base, 0)
    enviar_y_autorizar(cliente, [a["id"]])
    r = cliente.put(f"/api/asignaciones/{a['id']}", json={"cambios": {"fecha": (date.today() + timedelta(days=4)).isoformat()},
                                                          "modo_notificacion": "con_autorizacion"})
    eid = r.json()["envio_aviso_id"]
    assert r.json()["envio_aviso_estado"] == "pendiente_autorizacion"
    procesar_todo()
    assert len(canales["email"].enviados) == 1  # todavía no sale
    cliente.post(f"/api/envios/{eid}/autorizar", json={})
    procesar_todo()
    assert len(canales["email"].enviados) == 2


def test_versiones_no_se_borran_en_bd(cliente, base):
    a = crear_asig(cliente, base, 0)
    for h in ("09:00", "10:00"):
        cliente.put(f"/api/asignaciones/{a['id']}", json={"cambios": {"hora_inicio": h}})
    with SessionLocal() as s:
        vs = s.scalars(select(VersionAsignacion).where(VersionAsignacion.asignacion_id == a["id"])).all()
    assert len(vs) == 3


# ---- Regla 5 y 9: entregado ≠ confirmado; el tiempo no confirma --------------------------------------

def test_enviada_no_es_confirmada_y_vencimiento_genera_alerta(cliente, base, canales):
    a = crear_asig(cliente, base, 0)
    enviar_y_autorizar(cliente, [a["id"]])
    assert _notifs(a["id"])[0].estado == "enviada"
    with SessionLocal() as s:  # estado persistido por el motor, sin recálculo al consultar
        assert s.get(Asignacion, a["id"]).estado == "notificada"
    assert cliente.get("/api/dashboard").json()["pendientes_confirmacion"] == 1

    # Se simula que el turno ya comenzó.
    with SessionLocal() as s:
        v = s.get(Asignacion, a["id"]).version_actual
        v.inicio_utc = ahora_utc() - timedelta(minutes=5)
        s.commit()
        recordatorios.revisar(s)
    det = cliente.get(f"/api/asignaciones/{a['id']}").json()
    assert det["estado"] == "vencida_sin_confirmar"  # sigue SIN confirmar: no se presume nada
    alertas = cliente.get("/api/alertas").json()
    assert any(x["tipo"] == "vencida_sin_confirmar" and x["asignacion_id"] == a["id"] for x in alertas)
    # Confirmar fuera de plazo queda registrado pero no confirma.
    tok = token_de(canales["email"].enviados[-1])
    r = cliente.post(f"/api/portal/{tok}/accion", json={"accion": "confirmar", "version": 1})
    assert r.json()["resultado"] == "fuera_de_plazo"
    assert cliente.get(f"/api/asignaciones/{a['id']}").json()["estado"] == "vencida_sin_confirmar"


# ---- Regla 7: un canal caído no detiene el sistema ------------------------------------------------

def test_adaptador_que_explota_no_detiene_otros_envios(cliente, base, canales):
    a_email = crear_asig(cliente, base, 0)       # email
    a_wsp = crear_asig(cliente, base, 1)         # whatsapp -> alternativo email
    a_sms = crear_asig(cliente, base, 2)         # sms, sin alternativos
    canales["whatsapp"].explotar = True
    r = cliente.post("/api/envios", json={"tipo": "asignacion", "asignacion_ids": [a_email["id"], a_wsp["id"], a_sms["id"]]})
    cliente.post(f"/api/envios/{r.json()['envio']['id']}/autorizar", json={})
    procesar_todo()
    assert _notifs(a_email["id"])[0].estado == "enviada"
    assert _notifs(a_sms["id"])[0].estado == "enviada"
    # El de WhatsApp queda en revisión (no se sabe si salió): no se reenvía a ciegas.
    n = _notifs(a_wsp["id"])[0]
    assert n.estado == "revision"
    assert any(x["tipo"] == "resultado_incierto" for x in cliente.get("/api/alertas").json())


def test_fallo_definitivo_usa_alternativo_y_sin_consentimiento_tambien(cliente, base, canales):
    a = crear_asig(cliente, base, 1)  # whatsapp -> email
    canales["whatsapp"].guion = ["error_definitivo"]
    enviar_y_autorizar(cliente, [a["id"]])
    motor.procesar_cola(SessionLocal)
    n = _notifs(a["id"])[0]
    assert n.estado == "enviada" and n.canal_entrega == "email"

    # Sin consentimiento para SMS y sin alternativos: falla con alerta, sin llamar al proveedor.
    cliente.post(f"/api/trabajadores/{base['trabajadores'][2].id}/consentimientos",
                 json={"canal": "sms", "otorgado": False, "fuente": "revocado por el trabajador"})
    b = crear_asig(cliente, base, 2)
    enviar_y_autorizar(cliente, [b["id"]])
    nb = _notifs(b["id"])[0]
    assert nb.estado == "fallida" and not canales["sms"].enviados
    assert any(x["tipo"] == "fallo_envio" and x["asignacion_id"] == b["id"] for x in cliente.get("/api/alertas").json())


def test_todos_los_canales_solo_si_se_pide(cliente, base, canales):
    a = crear_asig(cliente, base, 0)
    r = cliente.post("/api/envios", json={"tipo": "asignacion", "asignacion_ids": [a["id"]],
                                          "modo_canal": "todos_los_canales", "autorizar_ahora": True})
    assert r.status_code == 200
    procesar_todo()
    assert len(_notifs(a["id"])) == 3
    assert all(len(canales[c].enviados) == 1 for c in ("email", "whatsapp", "sms"))


# ---- Regla 8: tareas programadas persistentes ------------------------------------------------------

def test_envio_programado_sobrevive_reinicio_y_se_puede_reprogramar(cliente, base, canales):
    a = crear_asig(cliente, base, 0)
    r = cliente.post("/api/envios", json={"tipo": "asignacion", "asignacion_ids": [a["id"]]})
    eid = r.json()["envio"]["id"]
    futuro = (datetime.now().astimezone() + timedelta(hours=2)).isoformat()
    assert cliente.post(f"/api/envios/{eid}/autorizar", json={"programado_para": futuro}).status_code == 200
    procesar_todo()
    assert not canales["email"].enviados  # aún no es la hora
    futuro2 = (datetime.now().astimezone() + timedelta(hours=3)).isoformat()
    assert cliente.post(f"/api/envios/{eid}/reprogramar", json={"programado_para": futuro2}).status_code == 200
    # "Reinicio": el estado vive en la BD; al llegar la hora una sesión nueva lo ejecuta.
    with SessionLocal() as s:
        s.get(Envio, eid).programado_para = ahora_utc() - timedelta(minutes=1)
        s.commit()
    procesar_todo()
    assert len(canales["email"].enviados) == 1


def test_cambio_relevante_devuelve_envio_programado_a_autorizacion(cliente, base, canales):
    a = crear_asig(cliente, base, 0)
    r = cliente.post("/api/envios", json={"tipo": "asignacion", "asignacion_ids": [a["id"]]})
    eid = r.json()["envio"]["id"]
    futuro = (datetime.now().astimezone() + timedelta(hours=2)).isoformat()
    cliente.post(f"/api/envios/{eid}/autorizar", json={"programado_para": futuro})
    r = cliente.put(f"/api/asignaciones/{a['id']}", json={"cambios": {"hora_termino": "17:00"}})
    assert eid in r.json()["envios_devueltos_a_autorizacion"]
    env = cliente.get(f"/api/envios/{eid}").json()
    assert env["estado"] == "pendiente_autorizacion" and env["items"][0]["numero_version"] == 2


def test_interrupcion_durante_envio_pasa_a_revision(base):
    t = base["trabajadores"][0]
    with SessionLocal() as s:
        asig = svc_asig.crear_asignacion(s, s.get(Trabajador, t.id), {
            "fecha": date.today() + timedelta(days=2), "hora_inicio": time(8), "hora_termino": time(16)}, None)
        n, _ = motor.encolar(s, clave="k", trabajador_id=t.id, asignacion_id=asig.id, numero_version=1,
                             tipo="asignacion", plan_canales=["email"], permitir_alternativos=False, asunto="a", cuerpo="b")
        n.estado = "enviando"
        s.add(NotificacionIntento(notificacion_id=n.id, numero=1, canal="email", resultado="en_curso"))
        # Otra que quedó reclamada pero sin llegar al proveedor: vuelve a la cola.
        n2, _ = motor.encolar(s, clave="k2", trabajador_id=t.id, asignacion_id=asig.id, numero_version=1,
                              tipo="asignacion", plan_canales=["email"], permitir_alternativos=False, asunto="a", cuerpo="b")
        n2.estado = "enviando"
        s.commit()
        ids = (n.id, n2.id)
    motor.recuperar_interrumpidas(SessionLocal)
    with SessionLocal() as s:
        assert s.get(Notificacion, ids[0]).estado == "revision"
        assert s.get(Notificacion, ids[1]).estado == "pendiente"


# ---- Sección 6: recordatorios -------------------------------------------------------------------

def test_recordatorios_automaticos_se_detienen_al_confirmar_y_no_van_a_canceladas(cliente, base, canales):
    a = crear_asig(cliente, base, 0)
    b = crear_asig(cliente, base, 1)
    r = cliente.post("/api/envios", json={"tipo": "asignacion", "asignacion_ids": [a["id"], b["id"]]})
    cliente.post(f"/api/envios/{r.json()['envio']['id']}/autorizar", json={})
    procesar_todo()
    with SessionLocal() as s:
        configuracion.actualizar(s, "recordatorios_automaticos_activos", True, s.get(type(base["admin"]), base["admin"].id))
        configuracion.actualizar(s, "recordatorio_primer_aviso_horas", 0, s.get(type(base["admin"]), base["admin"].id))
        s.commit()
    # a confirma; b se cancela.
    tok_a = token_de(next(m for m in canales["email"].enviados if "t0@" in m.destino))
    cliente.post(f"/api/portal/{tok_a}/accion", json={"accion": "confirmar", "version": 1})
    cliente.post(f"/api/asignaciones/{b['id']}/cancelar", json={"motivo": "cambio de dotación", "notificar": False})
    with SessionLocal() as s:
        recordatorios.revisar(s)
    motor.procesar_cola(SessionLocal)
    tipos = [n.tipo for n in _notifs(a["id"]) + _notifs(b["id"])]
    assert "recordatorio" not in tipos

    # Con una asignación notificada y sin confirmar, sí sale (una sola vez por ciclo).
    c = crear_asig(cliente, base, 2)
    enviar_y_autorizar(cliente, [c["id"]])
    with SessionLocal() as s:
        recordatorios.revisar(s)
        recordatorios.revisar(s)
    motor.procesar_cola(SessionLocal)
    assert [n.tipo for n in _notifs(c["id"])].count("recordatorio") == 1


def test_recordatorio_manual_excluye_confirmadas(cliente, base, canales):
    a = crear_asig(cliente, base, 0)
    enviar_y_autorizar(cliente, [a["id"]])
    tok = token_de(canales["email"].enviados[-1])
    cliente.post(f"/api/portal/{tok}/accion", json={"accion": "confirmar", "version": 1})
    r = cliente.post("/api/envios", json={"tipo": "recordatorio", "asignacion_ids": [a["id"]]})
    assert r.status_code == 400 and "ya respondió" in r.json()["detail"]


# ---- Portal --------------------------------------------------------------------------------------

def test_portal_token_invalido_y_reporte_de_problema(cliente, base, canales):
    assert cliente.get("/api/portal/token-inventado").status_code == 400
    a = crear_asig(cliente, base, 0)
    enviar_y_autorizar(cliente, [a["id"]])
    tok = token_de(canales["email"].enviados[-1])
    r = cliente.post(f"/api/portal/{tok}/accion", json={"accion": "reportar_problema", "version": 1, "mensaje": "Tengo control médico"})
    assert r.json()["resultado"] == "registrada"
    assert cliente.get(f"/api/asignaciones/{a['id']}").json()["estado"] == "problema_reportado"
    assert any(x["tipo"] == "problema_reportado" for x in cliente.get("/api/alertas").json())


def test_token_vencido(cliente, base):
    a = crear_asig(cliente, base, 0)
    with SessionLocal() as s:
        asig = s.get(Asignacion, a["id"])
        crudo, tok = portal.emitir_token(s, asig, 1)
        tok.expira_en = ahora_utc() - timedelta(seconds=1)
        s.commit()
    r = cliente.get(f"/api/portal/{crudo}")
    assert r.status_code == 400 and "venció" in r.json()["detail"]


# ---- Regla 10: trazabilidad -------------------------------------------------------------------------

def test_auditoria_registra_operaciones(cliente, base, canales):
    a = crear_asig(cliente, base, 0)
    enviar_y_autorizar(cliente, [a["id"]])
    cliente.put(f"/api/asignaciones/{a['id']}", json={"cambios": {"hora_inicio": "09:00"}})
    with SessionLocal() as s:
        acciones = {r.accion for r in s.scalars(select(Auditoria))}
    assert {"auth.login", "asignacion.creada", "envio.creado", "envio.autorizado", "envio.ejecutado",
            "asignacion.modificada"} <= acciones


def test_cancelacion_notificada_y_cola_anulada(cliente, base, canales):
    a = crear_asig(cliente, base, 0)
    enviar_y_autorizar(cliente, [a["id"]])
    r = cliente.post(f"/api/asignaciones/{a['id']}/cancelar",
                     json={"motivo": "cierre del local", "modo_notificacion": "automatica"})
    assert r.json()["envio_aviso_estado"] == "autorizado"
    procesar_todo()
    assert "cancelado" in canales["email"].enviados[-1].asunto.lower()
    with SessionLocal() as s:
        assert s.scalar(select(Alerta.id).where(Alerta.tipo == "fallo_envio")) is None
    assert envios  # módulo importado (evita advertencia de import sin uso)
