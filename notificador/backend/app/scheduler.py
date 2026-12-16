"""Tareas periódicas (APScheduler).

Decisión de diseño: las tareas programadas por el encargado NO se guardan como "jobs" de APScheduler.
Viven en la base (envíos con programado_para, notificaciones con proximo_intento_en) y el scheduler
solo ejecuta revisiones cada pocos segundos. Si la aplicación se cierra, al volver encuentra todo lo
vencido y lo procesa (regla 8), sin depender de jobs serializados.
"""
from __future__ import annotations

import fcntl
import logging

from apscheduler.schedulers.background import BackgroundScheduler

from .config import settings
from .db import SessionLocal
from .notificaciones import motor
from .services import configuracion, envios, recordatorios, respaldos

log = logging.getLogger("notificador.scheduler")
_scheduler: BackgroundScheduler | None = None
_lock_file = None


def tarea_envios() -> None:
    try:
        with SessionLocal() as db:
            envios.ejecutar_vencidos(db)
    except Exception:  # noqa: BLE001
        log.exception("Falló la ejecución de envíos programados")


def tarea_cola() -> None:
    try:
        motor.procesar_cola(SessionLocal)
    except Exception:  # noqa: BLE001
        log.exception("Falló el procesamiento de la cola")


def tarea_recordatorios() -> None:
    try:
        with SessionLocal() as db:
            recordatorios.revisar(db)
    except Exception:  # noqa: BLE001
        log.exception("Falló la revisión de recordatorios y alertas")


def tarea_respaldo() -> None:
    try:
        with SessionLocal() as db:
            if not configuracion.obtener(db, "respaldo_diario_activo"):
                return
            conservar = int(configuracion.obtener(db, "respaldos_a_conservar"))
        respaldos.crear_respaldo("auto")
        respaldos.rotar("auto", conservar)
    except Exception:  # noqa: BLE001
        log.exception("Falló el respaldo automático")


def iniciar() -> bool:
    """Solo un proceso puede tener el scheduler (candado de archivo), aunque se levanten varios workers."""
    global _scheduler, _lock_file
    _lock_file = open(settings.data_dir / "scheduler.lock", "w")  # noqa: SIM115
    try:
        fcntl.flock(_lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log.warning("Otro proceso ya ejecuta el scheduler; este no lo iniciará.")
        return False
    motor.recuperar_interrumpidas(SessionLocal)
    _scheduler = BackgroundScheduler(timezone="UTC", job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 300})
    _scheduler.add_job(tarea_envios, "interval", seconds=10, id="envios")
    _scheduler.add_job(tarea_cola, "interval", seconds=10, id="cola")
    _scheduler.add_job(tarea_recordatorios, "interval", seconds=60, id="recordatorios")
    _scheduler.add_job(tarea_respaldo, "cron", hour=3, minute=0, timezone=settings.zona_horaria, id="respaldo")
    _scheduler.start()
    log.info("Scheduler iniciado")
    return True


def detener() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=True)
        _scheduler = None
