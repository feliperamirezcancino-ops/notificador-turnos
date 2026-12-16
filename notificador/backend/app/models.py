"""Modelo de datos.

Principios (ver reglas no negociables de la especificación):
- Las versiones de asignación son inmutables: modificar = insertar una versión nueva (regla 4).
- Las confirmaciones apuntan a un número de versión; solo valen si esa versión es >= la
  "versión base de confirmación" vigente (regla 6).
- Una notificación es un mensaje lógico con clave de idempotencia única; los reintentos son
  filas de NotificacionIntento, nunca notificaciones nuevas (regla 3).
- Auditoría, intentos y confirmaciones son tablas de solo inserción (regla 10).
"""
from __future__ import annotations

from datetime import date, datetime, time

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .tiempo import ahora_utc

# ---- Valores de dominio -------------------------------------------------------------
CANALES = ("email", "whatsapp", "sms")
ROLES = ("admin", "encargado")


class Usuario(Base):
    __tablename__ = "usuarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    nombre: Mapped[str] = mapped_column(String(160))
    password_hash: Mapped[str] = mapped_column(String(255))
    rol: Mapped[str] = mapped_column(String(20), default="encargado")
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)


class Departamento(Base):
    __tablename__ = "departamentos"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(120), unique=True)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)


class Ubicacion(Base):
    __tablename__ = "ubicaciones"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(160), unique=True)
    direccion: Mapped[str | None] = mapped_column(String(255))
    departamento_id: Mapped[int | None] = mapped_column(ForeignKey("departamentos.id"))
    activo: Mapped[bool] = mapped_column(Boolean, default=True)


class TipoTurno(Base):
    __tablename__ = "tipos_turno"
    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(String(40), unique=True)
    nombre: Mapped[str] = mapped_column(String(120))
    hora_inicio: Mapped[time | None] = mapped_column(Time)
    hora_termino: Mapped[time | None] = mapped_column(Time)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)


class Trabajador(Base):
    __tablename__ = "trabajadores"
    id: Mapped[int] = mapped_column(primary_key=True)
    rut: Mapped[str | None] = mapped_column(String(12), unique=True)  # normalizado: 12345678-K
    id_interno: Mapped[str | None] = mapped_column(String(60), unique=True)
    nombre: Mapped[str] = mapped_column(String(160))
    email: Mapped[str | None] = mapped_column(String(160))
    telefono: Mapped[str | None] = mapped_column(String(30))  # SMS, formato E.164 (+569...)
    whatsapp: Mapped[str | None] = mapped_column(String(30))
    departamento_id: Mapped[int | None] = mapped_column(ForeignKey("departamentos.id"))
    canal_preferido: Mapped[str] = mapped_column(String(20), default="email")
    canales_alternativos: Mapped[list] = mapped_column(JSON, default=list)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc, onupdate=ahora_utc)

    departamento: Mapped[Departamento | None] = relationship()


class Consentimiento(Base):
    """Historial de consentimiento por canal (solo inserción; vale el registro más reciente)."""
    __tablename__ = "consentimientos"
    id: Mapped[int] = mapped_column(primary_key=True)
    trabajador_id: Mapped[int] = mapped_column(ForeignKey("trabajadores.id"), index=True)
    canal: Mapped[str] = mapped_column(String(20))
    otorgado: Mapped[bool] = mapped_column(Boolean)
    fuente: Mapped[str] = mapped_column(String(200))  # ej. "formulario firmado 2026-12-01"
    registrado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)
    registrado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))


class AliasTrabajador(Base):
    """Cómo aparece un trabajador en la tabla quirúrgica (ej. 'CATALINA R.'). Se aprende al importar:
    una abreviatura corresponde siempre a una sola persona."""
    __tablename__ = "alias_trabajador"
    id: Mapped[int] = mapped_column(primary_key=True)
    clave: Mapped[str] = mapped_column(String(160), unique=True)  # normalizada (sin tildes ni signos)
    texto_original: Mapped[str] = mapped_column(String(160))
    trabajador_id: Mapped[int] = mapped_column(ForeignKey("trabajadores.id"), index=True)
    creado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)

    trabajador: Mapped[Trabajador] = relationship()


class Importacion(Base):
    __tablename__ = "importaciones"
    id: Mapped[int] = mapped_column(primary_key=True)
    nombre_archivo: Mapped[str] = mapped_column(String(255))
    ruta_archivo: Mapped[str] = mapped_column(String(500))
    hash_archivo: Mapped[str] = mapped_column(String(64), index=True)
    hoja: Mapped[str | None] = mapped_column(String(120))
    estado: Mapped[str] = mapped_column(String(20), default="vista_previa")  # vista_previa|aprobada|descartada
    columnas: Mapped[list] = mapped_column(JSON, default=list)
    mapeo: Mapped[dict] = mapped_column(JSON, default=dict)
    total_filas: Mapped[int] = mapped_column(Integer, default=0)
    filas_validas: Mapped[int] = mapped_column(Integer, default=0)
    filas_con_error: Mapped[int] = mapped_column(Integer, default=0)
    asignaciones_creadas: Mapped[int] = mapped_column(Integer, default=0)
    creado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)
    resuelta_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    resuelta_en: Mapped[datetime | None] = mapped_column(DateTime)

    filas: Mapped[list[FilaImportacion]] = relationship(
        back_populates="importacion", order_by="FilaImportacion.numero_fila", cascade="all, delete-orphan"
    )


class FilaImportacion(Base):
    __tablename__ = "filas_importacion"
    id: Mapped[int] = mapped_column(primary_key=True)
    importacion_id: Mapped[int] = mapped_column(ForeignKey("importaciones.id"), index=True)
    numero_fila: Mapped[int] = mapped_column(Integer)  # número de fila tal como se ve en Excel
    datos_originales: Mapped[dict] = mapped_column(JSON, default=dict)
    datos_interpretados: Mapped[dict] = mapped_column(JSON, default=dict)
    trabajador_id: Mapped[int | None] = mapped_column(ForeignKey("trabajadores.id"))
    estado: Mapped[str] = mapped_column(String(20), default="valida")  # valida|advertencia|error
    mensajes: Mapped[list] = mapped_column(JSON, default=list)
    asignacion_id: Mapped[int | None] = mapped_column(ForeignKey("asignaciones.id"))

    importacion: Mapped[Importacion] = relationship(back_populates="filas")


class Asignacion(Base):
    """Cabecera estable de una asignación; el contenido vive en VersionAsignacion."""
    __tablename__ = "asignaciones"
    id: Mapped[int] = mapped_column(primary_key=True)
    trabajador_id: Mapped[int] = mapped_column(ForeignKey("trabajadores.id"), index=True)
    version_actual_id: Mapped[int | None] = mapped_column(
        ForeignKey("versiones_asignacion.id", use_alter=True, name="fk_asig_version_actual")
    )
    numero_version_actual: Mapped[int] = mapped_column(Integer, default=1)
    # sin_notificar | modificada_sin_notificar | notificada | confirmada | problema_reportado | vencida_sin_confirmar | cancelada
    estado: Mapped[str] = mapped_column(String(30), default="sin_notificar", index=True)
    importacion_id: Mapped[int | None] = mapped_column(ForeignKey("importaciones.id"))
    creado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)
    cancelada_en: Mapped[datetime | None] = mapped_column(DateTime)
    cancelada_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    motivo_cancelacion: Mapped[str | None] = mapped_column(Text)

    trabajador: Mapped[Trabajador] = relationship()
    version_actual: Mapped[VersionAsignacion | None] = relationship(foreign_keys=[version_actual_id], post_update=True)
    versiones: Mapped[list[VersionAsignacion]] = relationship(
        foreign_keys="VersionAsignacion.asignacion_id", order_by="VersionAsignacion.numero_version",
        back_populates="asignacion",
    )


class VersionAsignacion(Base):
    """Fotografía inmutable de una asignación. Nunca se actualiza ni se borra."""
    __tablename__ = "versiones_asignacion"
    __table_args__ = (UniqueConstraint("asignacion_id", "numero_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    asignacion_id: Mapped[int] = mapped_column(ForeignKey("asignaciones.id"), index=True)
    numero_version: Mapped[int] = mapped_column(Integer)
    fecha: Mapped[date] = mapped_column(Date, index=True)
    hora_inicio: Mapped[time] = mapped_column(Time)
    hora_termino: Mapped[time] = mapped_column(Time)
    tipo_turno_id: Mapped[int | None] = mapped_column(ForeignKey("tipos_turno.id"))
    departamento_id: Mapped[int | None] = mapped_column(ForeignKey("departamentos.id"))
    ubicacion_id: Mapped[int | None] = mapped_column(ForeignKey("ubicaciones.id"))
    observaciones: Mapped[str | None] = mapped_column(Text)
    inicio_utc: Mapped[datetime] = mapped_column(DateTime, index=True)  # = plazo de confirmación
    termino_utc: Mapped[datetime] = mapped_column(DateTime)
    campos_modificados: Mapped[list] = mapped_column(JSON, default=list)
    cambio_relevante: Mapped[bool] = mapped_column(Boolean, default=True)
    # Confirmaciones de versiones >= a este número siguen siendo válidas para esta versión.
    version_base_confirmacion: Mapped[int] = mapped_column(Integer, default=1)
    motivo_cambio: Mapped[str | None] = mapped_column(Text)
    creado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)

    asignacion: Mapped[Asignacion] = relationship(foreign_keys=[asignacion_id], back_populates="versiones")
    tipo_turno: Mapped[TipoTurno | None] = relationship()
    departamento: Mapped[Departamento | None] = relationship()
    ubicacion: Mapped[Ubicacion | None] = relationship()


class TokenAcceso(Base):
    """Enlace individual del trabajador. Solo se guarda el hash SHA-256 del token."""
    __tablename__ = "tokens_acceso"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    trabajador_id: Mapped[int] = mapped_column(ForeignKey("trabajadores.id"))
    asignacion_id: Mapped[int] = mapped_column(ForeignKey("asignaciones.id"), index=True)
    numero_version_emitida: Mapped[int] = mapped_column(Integer)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)
    expira_en: Mapped[datetime] = mapped_column(DateTime)
    revocado_en: Mapped[datetime | None] = mapped_column(DateTime)
    ultimo_uso_en: Mapped[datetime | None] = mapped_column(DateTime)
    usos: Mapped[int] = mapped_column(Integer, default=0)


class Confirmacion(Base):
    """Cada acción del trabajador en el portal (solo inserción)."""
    __tablename__ = "confirmaciones"
    id: Mapped[int] = mapped_column(primary_key=True)
    trabajador_id: Mapped[int] = mapped_column(ForeignKey("trabajadores.id"), index=True)
    asignacion_id: Mapped[int] = mapped_column(ForeignKey("asignaciones.id"), index=True)
    numero_version: Mapped[int] = mapped_column(Integer)
    accion: Mapped[str] = mapped_column(String(30))  # confirmar | reportar_problema
    # registrada | fuera_de_plazo | version_no_vigente | asignacion_cancelada
    resultado: Mapped[str] = mapped_column(String(30))
    mensaje: Mapped[str | None] = mapped_column(Text)
    token_id: Mapped[int | None] = mapped_column(ForeignKey("tokens_acceso.id"))
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)


class Envio(Base):
    """Campaña o envío puntual. Nada sale sin pasar por estado 'autorizado' (regla 2)."""
    __tablename__ = "envios"
    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str] = mapped_column(String(20))  # asignacion | modificacion | cancelacion | recordatorio
    descripcion: Mapped[str | None] = mapped_column(String(255))
    # pendiente_autorizacion | autorizado | completado | cancelado
    estado: Mapped[str] = mapped_column(String(30), default="pendiente_autorizacion", index=True)
    modo_canal: Mapped[str] = mapped_column(String(30), default="preferido")  # preferido|canal_especifico|todos_los_canales
    canal: Mapped[str | None] = mapped_column(String(20))
    permitir_alternativos: Mapped[bool] = mapped_column(Boolean, default=True)
    programado_para: Mapped[datetime | None] = mapped_column(DateTime)
    es_reenvio: Mapped[bool] = mapped_column(Boolean, default=False)
    origen: Mapped[str] = mapped_column(String(40), default="manual")
    nota: Mapped[str | None] = mapped_column(Text)
    creado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)
    autorizado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    autorizado_en: Mapped[datetime | None] = mapped_column(DateTime)
    cancelado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    cancelado_en: Mapped[datetime | None] = mapped_column(DateTime)
    ejecutado_en: Mapped[datetime | None] = mapped_column(DateTime)

    items: Mapped[list[ItemEnvio]] = relationship(back_populates="envio", cascade="all, delete-orphan")


class ItemEnvio(Base):
    __tablename__ = "items_envio"
    id: Mapped[int] = mapped_column(primary_key=True)
    envio_id: Mapped[int] = mapped_column(ForeignKey("envios.id"), index=True)
    asignacion_id: Mapped[int] = mapped_column(ForeignKey("asignaciones.id"), index=True)
    trabajador_id: Mapped[int] = mapped_column(ForeignKey("trabajadores.id"))
    numero_version: Mapped[int] = mapped_column(Integer)
    estado: Mapped[str] = mapped_column(String(20), default="pendiente")  # pendiente|generado|omitido
    motivo: Mapped[str | None] = mapped_column(String(255))

    envio: Mapped[Envio] = relationship(back_populates="items")


class Notificacion(Base):
    __tablename__ = "notificaciones"
    id: Mapped[int] = mapped_column(primary_key=True)
    clave_idempotencia: Mapped[str] = mapped_column(String(200), unique=True)
    envio_id: Mapped[int | None] = mapped_column(ForeignKey("envios.id"), index=True)
    trabajador_id: Mapped[int] = mapped_column(ForeignKey("trabajadores.id"), index=True)
    asignacion_id: Mapped[int] = mapped_column(ForeignKey("asignaciones.id"), index=True)
    numero_version: Mapped[int] = mapped_column(Integer)
    tipo: Mapped[str] = mapped_column(String(20))
    plan_canales: Mapped[list] = mapped_column(JSON, default=list)
    indice_canal: Mapped[int] = mapped_column(Integer, default=0)
    permitir_alternativos: Mapped[bool] = mapped_column(Boolean, default=True)
    # pendiente | enviando | enviada | fallida | cancelada | revision
    estado: Mapped[str] = mapped_column(String(20), default="pendiente", index=True)
    canal_entrega: Mapped[str | None] = mapped_column(String(20))
    asunto: Mapped[str] = mapped_column(String(255))
    cuerpo: Mapped[str] = mapped_column(Text)  # con marcador {enlace}; el token real nunca se guarda
    intentos: Mapped[int] = mapped_column(Integer, default=0)
    intentos_canal_actual: Mapped[int] = mapped_column(Integer, default=0)
    proximo_intento_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc, index=True)
    enviada_en: Mapped[datetime | None] = mapped_column(DateTime)
    motivo: Mapped[str | None] = mapped_column(String(255))
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)

    trabajador: Mapped[Trabajador] = relationship()
    intentos_detalle: Mapped[list[NotificacionIntento]] = relationship(order_by="NotificacionIntento.id")


class NotificacionIntento(Base):
    """Cada intento contra un proveedor (solo inserción, salvo el cierre del propio intento)."""
    __tablename__ = "notificacion_intentos"
    id: Mapped[int] = mapped_column(primary_key=True)
    notificacion_id: Mapped[int] = mapped_column(ForeignKey("notificaciones.id"), index=True)
    numero: Mapped[int] = mapped_column(Integer)
    canal: Mapped[str] = mapped_column(String(20))
    destino_enmascarado: Mapped[str | None] = mapped_column(String(80))
    # en_curso | exito | error_transitorio | error_definitivo | incierto
    resultado: Mapped[str] = mapped_column(String(20), default="en_curso")
    id_mensaje_proveedor: Mapped[str | None] = mapped_column(String(200))
    codigo_error: Mapped[str | None] = mapped_column(String(60))
    detalle_error: Mapped[str | None] = mapped_column(Text)
    token_id: Mapped[int | None] = mapped_column(ForeignKey("tokens_acceso.id"))
    iniciado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)
    finalizado_en: Mapped[datetime | None] = mapped_column(DateTime)


class Alerta(Base):
    __tablename__ = "alertas"
    id: Mapped[int] = mapped_column(primary_key=True)
    # vencimiento_proximo | vencida_sin_confirmar | fallo_envio | problema_reportado | resultado_incierto
    tipo: Mapped[str] = mapped_column(String(40), index=True)
    clave: Mapped[str] = mapped_column(String(200), unique=True)  # evita alertas duplicadas
    severidad: Mapped[str] = mapped_column(String(20), default="media")  # baja|media|alta
    asignacion_id: Mapped[int | None] = mapped_column(ForeignKey("asignaciones.id"), index=True)
    trabajador_id: Mapped[int | None] = mapped_column(ForeignKey("trabajadores.id"))
    notificacion_id: Mapped[int | None] = mapped_column(ForeignKey("notificaciones.id"))
    mensaje: Mapped[str] = mapped_column(Text)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)
    resuelta_en: Mapped[datetime | None] = mapped_column(DateTime)
    resuelta_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    nota_resolucion: Mapped[str | None] = mapped_column(Text)


class Auditoria(Base):
    __tablename__ = "auditoria"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    actor: Mapped[str] = mapped_column(String(120))  # username, "sistema" o "trabajador#ID"
    accion: Mapped[str] = mapped_column(String(80), index=True)
    entidad: Mapped[str | None] = mapped_column(String(60), index=True)
    entidad_id: Mapped[int | None] = mapped_column(Integer, index=True)
    detalle: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str | None] = mapped_column(String(64))
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc, index=True)


class Configuracion(Base):
    __tablename__ = "configuracion"
    clave: Mapped[str] = mapped_column(String(80), primary_key=True)
    valor: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_utc)
    actualizado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
