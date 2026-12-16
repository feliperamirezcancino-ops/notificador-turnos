"""Motor de notificaciones: cola persistente, reintentos, canales alternativos e idempotencia.

Es independiente de los módulos de asignaciones y trabajadores (sección 14): no conoce reglas de
turnos. La aplicación le entrega tres funciones ("hooks") al arrancar:
- validar(db, notif) -> (ok, motivo): última verificación antes de enviar (p. ej. versión reemplazada).
- preparar(db, notif, canal) -> (asunto, cuerpo, token_id): arma el texto final con su enlace.
- eventos(db, notif, evento): avisa 'enviada' / 'fallida' / 'incierta' para actualizar estados y alertas.

Garantías:
- Un mensaje lógico = una fila con clave_idempotencia única; reintentar nunca crea otra (regla 3).
- La notificación se "reclama" con un UPDATE condicional antes de enviar; dos procesos no la envían dos veces.
- El intento se guarda ANTES de llamar al proveedor. Si el proceso muere a mitad, al reiniciar queda
  como 'incierto' y se deriva a revisión manual en vez de reenviarse a ciegas.
- Un fallo de canal o una excepción se aísla por notificación: el resto sigue funcionando (regla 7).
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import settings
from ..models import CANALES, Consentimiento, Notificacion, NotificacionIntento, Trabajador
from ..seguridad import enmascarar
from ..services import configuracion
from ..tiempo import ahora_utc
from .canales.base import Canal, MensajeSaliente, ResultadoEnvio
from .canales.simulado import CanalSimulado
from .canales.smtp import CanalSMTP

log = logging.getLogger("notificador.motor")

Validador = Callable[[Session, Notificacion], tuple[bool, str | None]]
Preparador = Callable[[Session, Notificacion, str], tuple[str, str, int | None]]
Oyente = Callable[[Session, Notificacion, str], None]

_hooks: dict[str, Any] = {"validar": None, "preparar": None, "eventos": None}
_canales: dict[str, Canal] = {}


def registrar_hooks(validar: Validador, preparar: Preparador, eventos: Oyente) -> None:
    _hooks.update(validar=validar, preparar=preparar, eventos=eventos)


def configurar_canales(canales: dict[str, Canal] | None = None) -> None:
    """Por defecto: email por SMTP si EMAIL_MODO=smtp; WhatsApp y SMS simulados.
    Para conectar un proveedor real basta con registrar otro adaptador con el mismo contrato."""
    _canales.clear()
    if canales:
        _canales.update(canales)
        return
    _canales["email"] = CanalSMTP() if settings.email_modo == "smtp" else CanalSimulado("email")
    _canales["whatsapp"] = CanalSimulado("whatsapp")
    _canales["sms"] = CanalSimulado("sms")


def canales_activos() -> dict[str, str]:
    return {k: type(v).__name__ for k, v in _canales.items()}


# ---- Planificación ------------------------------------------------------------------

def calcular_plan(trabajador: Trabajador, modo_canal: str, canal: str | None, permitir_alternativos: bool) -> list[list[str]]:
    """Devuelve una lista de planes; cada plan genera UNA notificación.
    - preferido: [preferido, alternativos...] (los alternativos solo se usan ante fallo definitivo)
    - canal_especifico: [canal] (+ alternativos del trabajador si se permite)
    - todos_los_canales: un plan por canal, sin alternativos. Solo cuando el encargado lo pide (sección 5).
    """
    alternativos = [c for c in (trabajador.canales_alternativos or []) if c in CANALES]
    if modo_canal == "todos_los_canales":
        return [[c] for c in CANALES]
    principal = canal if modo_canal == "canal_especifico" and canal else trabajador.canal_preferido
    plan = [principal]
    if permitir_alternativos:
        plan += [c for c in [trabajador.canal_preferido, *alternativos] if c not in plan]
    return [plan]


def encolar(
    db: Session, *, clave: str, trabajador_id: int, asignacion_id: int, numero_version: int, tipo: str,
    plan_canales: list[str], permitir_alternativos: bool, asunto: str, cuerpo: str,
    envio_id: int | None = None, cuando=None,
) -> tuple[Notificacion, bool]:
    """Idempotente: si la clave ya existe devuelve la notificación existente y False."""
    existente = db.scalar(select(Notificacion).where(Notificacion.clave_idempotencia == clave))
    if existente is not None:
        return existente, False
    n = Notificacion(
        clave_idempotencia=clave, envio_id=envio_id, trabajador_id=trabajador_id, asignacion_id=asignacion_id,
        numero_version=numero_version, tipo=tipo, plan_canales=plan_canales, indice_canal=0,
        permitir_alternativos=permitir_alternativos, estado="pendiente", asunto=asunto, cuerpo=cuerpo,
        proximo_intento_en=cuando or ahora_utc(),
    )
    db.add(n)
    db.flush()
    return n, True


# ---- Destino y consentimiento --------------------------------------------------------

def destino_para(trabajador: Trabajador, canal: str) -> str | None:
    return {"email": trabajador.email, "whatsapp": trabajador.whatsapp or trabajador.telefono,
            "sms": trabajador.telefono}.get(canal) or None


def tiene_consentimiento(db: Session, trabajador_id: int, canal: str) -> bool:
    ultimo = db.scalar(select(Consentimiento).where(
        Consentimiento.trabajador_id == trabajador_id, Consentimiento.canal == canal,
    ).order_by(Consentimiento.id.desc()).limit(1))
    return bool(ultimo and ultimo.otorgado)


def consentimiento_requerido(db: Session, canal: str) -> bool:
    return bool(configuracion.obtener(db, "consentimiento_requerido").get(canal, True))


# ---- Procesamiento de la cola ---------------------------------------------------------

def procesar_cola(fabrica_sesion: Callable[[], Session], limite: int = 50, rondas: int = 4) -> int:
    """Procesa notificaciones vencidas. Repite algunas rondas para que el paso a un canal
    alternativo (que queda vencido de inmediato) no espere al siguiente ciclo del scheduler."""
    total = 0
    for _ in range(rondas):
        hechas = _procesar_ronda(fabrica_sesion, limite)
        total += hechas
        if hechas == 0:
            break
    return total


def _procesar_ronda(fabrica_sesion: Callable[[], Session], limite: int) -> int:
    with fabrica_sesion() as db:
        ids = db.scalars(select(Notificacion.id).where(
            Notificacion.estado == "pendiente", Notificacion.proximo_intento_en <= ahora_utc(),
        ).order_by(Notificacion.proximo_intento_en).limit(limite)).all()
    procesadas = 0
    for nid in ids:
        try:
            with fabrica_sesion() as db:
                if _reclamar(db, nid):
                    _procesar_una(db, nid)
                    procesadas += 1
        except Exception:  # noqa: BLE001 - aislar fallos por notificación (regla 7)
            log.exception("Error inesperado procesando la notificación %s", nid)
            with fabrica_sesion() as db:
                _marcar_incierta_si_corresponde(db, nid, "Error interno inesperado durante el envío.")
    return procesadas


def _reclamar(db: Session, nid: int) -> bool:
    res = db.execute(update(Notificacion).where(Notificacion.id == nid, Notificacion.estado == "pendiente")
                     .values(estado="enviando", actualizado_en=ahora_utc()))
    db.commit()
    return res.rowcount == 1


def _emitir(db: Session, n: Notificacion, evento: str) -> None:
    if _hooks["eventos"]:
        _hooks["eventos"](db, n, evento)


def _procesar_una(db: Session, nid: int) -> None:
    n = db.get(Notificacion, nid)
    assert n is not None

    if _hooks["validar"]:
        ok, motivo = _hooks["validar"](db, n)
        if not ok:
            n.estado, n.motivo, n.actualizado_en = "cancelada", motivo, ahora_utc()
            db.commit()
            return

    canal = n.plan_canales[n.indice_canal]
    trabajador = db.get(Trabajador, n.trabajador_id)
    destino = destino_para(trabajador, canal)
    n.intentos += 1
    intento = NotificacionIntento(notificacion_id=n.id, numero=n.intentos, canal=canal,
                                  destino_enmascarado=enmascarar(destino))
    db.add(intento)

    # Verificaciones previas: no se llama al proveedor si no hay destino o falta consentimiento.
    previo: ResultadoEnvio | None = None
    if not destino:
        previo = ResultadoEnvio("error_definitivo", codigo_error="sin_destino",
                                detalle_error=f"El trabajador no tiene dato de contacto para {canal}.")
    elif consentimiento_requerido(db, canal) and not tiene_consentimiento(db, n.trabajador_id, canal):
        previo = ResultadoEnvio("error_definitivo", codigo_error="sin_consentimiento",
                                detalle_error=f"No hay consentimiento vigente para {canal}.")
    elif canal not in _canales:
        previo = ResultadoEnvio("error_definitivo", codigo_error="canal_no_configurado",
                                detalle_error=f"El canal {canal} no está configurado.")

    if previo is None:
        asunto, cuerpo, token_id = _hooks["preparar"](db, n, canal) if _hooks["preparar"] else (n.asunto, n.cuerpo, None)
        intento.token_id = token_id
        db.commit()  # el intento queda registrado ANTES de llamar al proveedor
        try:
            resultado = _canales[canal].enviar(MensajeSaliente(destino, asunto, cuerpo, n.clave_idempotencia))
        except Exception as e:  # noqa: BLE001 - un adaptador que explota no debe tumbar el motor
            log.exception("El adaptador %s lanzó una excepción", canal)
            resultado = ResultadoEnvio("incierto", codigo_error="excepcion_adaptador", detalle_error=str(e)[:500])
    else:
        resultado = previo

    _aplicar_resultado(db, n, intento, canal, resultado)
    db.commit()


def _aplicar_resultado(db: Session, n: Notificacion, intento: NotificacionIntento, canal: str, r: ResultadoEnvio) -> None:
    ahora = ahora_utc()
    intento.resultado, intento.finalizado_en = r.resultado, ahora
    intento.id_mensaje_proveedor, intento.codigo_error, intento.detalle_error = r.id_mensaje_proveedor, r.codigo_error, r.detalle_error
    n.actualizado_en = ahora

    if r.resultado == "exito":
        n.estado, n.canal_entrega, n.enviada_en, n.motivo = "enviada", canal, ahora, None
        _emitir(db, n, "enviada")
        return

    if r.resultado == "incierto":
        n.estado, n.motivo = "revision", f"Resultado incierto en {canal}: revisar antes de reenviar."
        _emitir(db, n, "incierta")
        return

    max_reintentos = int(configuracion.obtener(db, "reintentos_por_canal"))
    if r.resultado == "error_transitorio":
        n.intentos_canal_actual += 1
        if n.intentos_canal_actual < max_reintentos:
            esperas = configuracion.obtener(db, "espera_reintento_minutos") or [5]
            espera = esperas[min(n.intentos_canal_actual - 1, len(esperas) - 1)]
            n.estado, n.proximo_intento_en = "pendiente", ahora + timedelta(minutes=espera)
            n.motivo = f"Reintento {n.intentos_canal_actual + 1}/{max_reintentos} por {canal}: {r.codigo_error}"
            return
        # Agotó los reintentos: el canal se considera con fallo definitivo.

    # Fallo definitivo del canal actual -> alternativo si está permitido (sección 5).
    if n.permitir_alternativos and n.indice_canal + 1 < len(n.plan_canales):
        n.indice_canal += 1
        n.intentos_canal_actual = 0
        n.estado, n.proximo_intento_en = "pendiente", ahora
        n.motivo = f"Fallo definitivo en {canal} ({r.codigo_error}); se intenta {n.plan_canales[n.indice_canal]}."
        return

    n.estado, n.motivo = "fallida", f"Fallo definitivo en {canal}: {r.detalle_error or r.codigo_error}"
    _emitir(db, n, "fallida")


def _marcar_incierta_si_corresponde(db: Session, nid: int, detalle: str) -> None:
    """Si ya se había llamado al proveedor (intento 'en_curso'), el resultado es incierto -> revisión.
    Si el error ocurrió antes, el mensaje no salió: queda 'fallida' para que el encargado decida."""
    n = db.get(Notificacion, nid)
    if n is None or n.estado != "enviando":
        return
    en_curso = db.scalars(select(NotificacionIntento).where(
        NotificacionIntento.notificacion_id == nid, NotificacionIntento.resultado == "en_curso")).all()
    for it in en_curso:
        it.resultado, it.finalizado_en, it.detalle_error = "incierto", ahora_utc(), detalle
    if en_curso:
        n.estado, n.motivo = "revision", detalle
        _emitir(db, n, "incierta")
    else:
        n.estado, n.motivo = "fallida", f"{detalle} El mensaje no alcanzó a enviarse."
        _emitir(db, n, "fallida")
    db.commit()


def recuperar_interrumpidas(fabrica_sesion: Callable[[], Session]) -> int:
    """Al arrancar: notificaciones que quedaron 'enviando' por un cierre abrupto.
    Si nunca se llegó a llamar al proveedor (sin intento en curso) se devuelven a la cola;
    si había un intento en curso, el resultado es incierto y pasa a revisión manual."""
    with fabrica_sesion() as db:
        ids = db.scalars(select(Notificacion.id).where(Notificacion.estado == "enviando")).all()
        for nid in ids:
            en_curso = db.scalar(select(NotificacionIntento.id).where(
                NotificacionIntento.notificacion_id == nid, NotificacionIntento.resultado == "en_curso").limit(1))
            if en_curso is None:
                db.execute(update(Notificacion).where(Notificacion.id == nid).values(estado="pendiente"))
                db.commit()
            else:
                _marcar_incierta_si_corresponde(db, nid, "El sistema se detuvo durante el envío; no se sabe si el mensaje salió.")
        return len(ids)


def reintentar_manual(db: Session, n: Notificacion, canal: str | None = None) -> None:
    """El encargado decide reintentar una notificación fallida o en revisión.
    Reutiliza la misma notificación (misma clave), por lo que no se crea un mensaje nuevo."""
    if n.estado not in ("fallida", "revision"):
        raise ValueError("Solo se pueden reintentar notificaciones fallidas o en revisión.")
    if canal and canal not in CANALES:
        raise ValueError("Canal desconocido.")
    if canal and canal != n.plan_canales[n.indice_canal]:
        n.plan_canales = [*n.plan_canales, canal]
        n.indice_canal = len(n.plan_canales) - 1
    n.estado, n.intentos_canal_actual, n.proximo_intento_en = "pendiente", 0, ahora_utc()
    n.motivo = "Reintento manual autorizado por el encargado."
