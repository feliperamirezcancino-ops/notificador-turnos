# Notificador de asignaciones al personal (MVP)

Implementación de la *Especificación funcional V3*: la aplicación importa planillas de turnos, genera asignaciones versionadas, las notifica por email, WhatsApp o SMS y registra la confirmación de cada trabajador desde un enlace individual.

## Puesta en marcha

```bash
# 1. Backend (Python 3.12)
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env          # ajustar URL pública y SMTP
.venv/bin/python -m app.cli crear-admin
.venv/bin/python -m app.cli datos-demo   # opcional: datos FICTICIOS para probar

# 2. Frontend (Node 20+)
cd ../frontend && npm install

# 3. Iniciar (compila el frontend si cambió y levanta http://localhost:8000)
cd .. && ./iniciar.sh
```

Desarrollo con recarga en caliente: `cd backend && .venv/bin/uvicorn app.main:app --reload` y, en paralelo, `cd frontend && npm run dev` (http://localhost:5173).

Tests: `cd backend && .venv/bin/python -m pytest`.

## Arquitectura

| Capa | Ubicación | Notas |
|---|---|---|
| API | `backend/app/routers/` | FastAPI; documentación interactiva en `/api/docs` |
| Reglas de negocio | `backend/app/services/` | asignaciones, importación, envíos, portal, recordatorios |
| Motor de notificaciones | `backend/app/notificaciones/` | independiente; se conecta por *hooks* (`services/integracion.py`) |
| Canales | `backend/app/notificaciones/canales/` | `smtp.py` (real) y `simulado.py`; para agregar Meta WhatsApp Cloud API o un proveedor de SMS basta un adaptador con el mismo contrato |
| Tareas periódicas | `backend/app/scheduler.py` | APScheduler; el estado vive en la BD |
| Frontend | `frontend/src/` | React + Vite; el portal del trabajador está en `/p/<token>` |
| Datos | `backend/data/` | SQLite (WAL), planillas subidas, respaldos, bandeja simulada |

## Cómo se cumplen las reglas no negociables

| Regla | Mecanismo | Test |
|---|---|---|
| 1. Sin identificación ambigua | RUT con dígito verificador; RUT e ID deben coincidir; el nombre de la planilla debe calzar con el registrado; las filas con error nunca se convierten en asignaciones | `test_importacion.py` |
| 2. Nada masivo sin autorización | Todo envío nace `pendiente_autorizacion`; solo los individuales pueden autorizarse en el mismo paso | `test_envio_masivo_queda_pendiente_de_autorizacion` |
| 3. Sin duplicados por reintentos | Clave de idempotencia única por mensaje; los reintentos son filas de `notificacion_intentos`; la notificación se reclama con un UPDATE condicional; si el proceso cae durante un envío, el mensaje pasa a revisión manual | `test_reintentos_*`, `test_interrupcion_*` |
| 4. Versiones inmutables | Modificar inserta una `VersionAsignacion`; nunca se actualizan ni se borran | `test_versiones_no_se_borran_en_bd` |
| 5. Entregado ≠ confirmado | Estados separados: notificación `enviada`, asignación `notificada` → `confirmada` solo con acción del trabajador | `test_enviada_no_es_confirmada_*` |
| 6. Confirmaciones no se arrastran | `version_base_confirmacion`: un cambio relevante exige confirmar de nuevo | `test_cambio_relevante_*` |
| 7. Un canal caído no detiene el sistema | Excepciones aisladas por notificación; canal alternativo solo ante fallo definitivo | `test_adaptador_que_explota_*` |
| 8. Tareas programadas persistentes | Los envíos programados y la cola viven en la BD; al reiniciar se retoman | `test_envio_programado_sobrevive_*` |
| 9. El tiempo no confirma | Al llegar el inicio sin respuesta: `vencida_sin_confirmar` + alerta; no se presume rechazo ni ausencia | `test_enviada_no_es_confirmada_*` |
| 10. Trazabilidad | Tabla `auditoria` de solo inserción, en la misma transacción que cada operación | `test_auditoria_registra_operaciones` |

## Tabla quirúrgica (formato por bloques)

`backend/app/services/tabla_quirurgica.py` reconoce sola la "TABLA QUIRÚRGICA" diaria (título con la fecha,
bloques "PABELLÓN N", barras PENSIONADO/PROGRAMA, hora en A, cargo y nombre abreviado en C/D).

- **Una asignación por persona y día**: inicio = su primera cirugía; término = última cirugía + duración estimada
  (`tabla_qx_duracion_cirugia_min`). Equipos sin hora (urgencias) usan `tabla_qx_turno_sin_hora_inicio/termino`.
- Horas `1H`–`7H` se leen como de la tarde (`2H` = 14:00). Si quedan antes que la cirugía previa, se avisa.
- **Nombres abreviados** (`CATALINA R.`): se asocian una vez a un trabajador (`alias_trabajador`) y se recuerdan.
  Una abreviatura = una persona. Sin asociar => error: no se crea ni se notifica.
- **Datos del paciente**: solo se conserva el procedimiento. Nombre, RUT, ficha, edad, diagnóstico e indicaciones no
  salen del lector, y el Excel original **no se guarda** (solo un JSON depurado en `data/uploads/*.tablaqx.json`).
- Reimportar una tabla corregida crea una versión nueva (exige confirmar de nuevo) o informa "sin cambios"; quienes
  ya no aparecen se listan, pero no se cancelan solos.
- La parte final de formato libre (turnos de anestesia, recuperación, arco C...) se muestra como "no importada".

## Canales simulados (para pruebas)

Mientras no haya proveedores contratados, WhatsApp y SMS (y el email, si `EMAIL_MODO=simulado`) dejan los mensajes en **Notificaciones → Bandeja simulada**, con el enlace del portal operativo. Para probar fallos, un destino que contiene `0000000` produce un error definitivo (se usa el canal alternativo) y uno que contiene `9999999` produce un error transitorio (reintentos).

## Pendiente antes de producción

- **URL pública**: con `localhost`, los teléfonos de los trabajadores no pueden abrir el enlace. Se necesita un dominio con HTTPS (proxy inverso como Caddy o Nginx, o un túnel).
- **WhatsApp Business**: Meta exige plantillas aprobadas para iniciar conversaciones; el adaptador real debe usar una plantilla con variables.
- **SMS**: elegir el proveedor e implementar su adaptador.
- **Consentimiento y datos personales**: los criterios por defecto (email sin consentimiento obligatorio; WhatsApp y SMS con consentimiento) deben validarse con asesoría legal según la Ley 19.628 y la Ley 21.719, de protección de datos personales.
- Migraciones de esquema (Alembic) cuando el modelo empiece a cambiar con datos reales.
