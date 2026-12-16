"""Aplicación FastAPI: API + frontend compilado (frontend/dist) + scheduler."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import scheduler
from .config import BASE_DIR, settings
from .db import Base, engine
from .routers import admin, operacion, portal, trabajadores
from .services import integracion
from .services.asignaciones import ErrorNegocio

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("notificador")
DIST = BASE_DIR.parent / "frontend" / "dist"


@asynccontextmanager
async def ciclo_vida(_: FastAPI):
    Base.metadata.create_all(engine)
    integracion.inicializar()
    if settings.iniciar_scheduler:
        scheduler.iniciar()
    yield
    scheduler.detener()


app = FastAPI(title="Notificador de asignaciones", lifespan=ciclo_vida, docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.middleware("http")
async def cabeceras_seguridad(request: Request, call_next):
    resp = await call_next(request)
    # no-referrer: el token del enlace nunca se filtra a otros sitios vía Referer.
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    return resp


@app.exception_handler(ErrorNegocio)
async def error_negocio(_: Request, exc: ErrorNegocio):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(RequestValidationError)
async def error_validacion(_: Request, exc: RequestValidationError):
    """Mensajes de validación legibles para usuarios no técnicos."""
    partes = []
    for e in exc.errors():
        campo = ".".join(str(x) for x in e.get("loc", [])[1:]) or "dato"
        msg = str(e.get("msg", "")).replace("Value error, ", "")
        partes.append(f"{campo}: {msg}")
    return JSONResponse(status_code=422, content={"detail": "Revise los datos ingresados. " + "; ".join(partes)})


@app.exception_handler(Exception)
async def error_inesperado(_: Request, exc: Exception):
    log.exception("Error no controlado", exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Ocurrió un error inesperado. Intente nuevamente; si persiste, avise al administrador."})


app.include_router(admin.router)
app.include_router(trabajadores.router)
app.include_router(operacion.router)
app.include_router(portal.router)


@app.get("/api/salud")
def salud():
    return {"ok": True}


# Frontend compilado (si existe). Cualquier ruta que no sea /api devuelve index.html (SPA).
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{ruta:path}", include_in_schema=False)
    def spa(ruta: str):
        if ruta.startswith("api/"):
            raise HTTPException(404, "No encontrado.")
        archivo = DIST / ruta
        if ruta and archivo.is_file() and DIST in archivo.resolve().parents:
            return FileResponse(archivo)
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-store"})
