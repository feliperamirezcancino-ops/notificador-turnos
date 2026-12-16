"""Canal de correo por SMTP (Gmail/Google Workspace, Microsoft 365, servidor propio, etc.)."""
from __future__ import annotations

import smtplib
import socket
import ssl
from email.message import EmailMessage
from email.utils import make_msgid

from ...config import settings
from .base import MensajeSaliente, ResultadoEnvio


class CanalSMTP:
    nombre = "email"

    def enviar(self, mensaje: MensajeSaliente) -> ResultadoEnvio:
        if not settings.smtp_host or not settings.smtp_remitente:
            return ResultadoEnvio("error_definitivo", codigo_error="smtp_no_configurado",
                                  detalle_error="Falta SMTP_HOST o SMTP_REMITENTE en la configuración del servidor.")
        msg = EmailMessage()
        msg["From"] = settings.smtp_remitente
        msg["To"] = mensaje.destino
        msg["Subject"] = mensaje.asunto
        msg_id = make_msgid(domain=settings.smtp_remitente.split("@")[-1].strip(">"))
        msg["Message-ID"] = msg_id
        msg.set_content(mensaje.cuerpo)

        try:
            contexto = ssl.create_default_context()
            if settings.smtp_ssl:
                servidor = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout, context=contexto)
            else:
                servidor = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout)
        except (OSError, smtplib.SMTPException) as e:
            # No hubo conexión: es seguro reintentar.
            return ResultadoEnvio("error_transitorio", codigo_error="smtp_conexion", detalle_error=str(e)[:500])

        with servidor:
            # Fase 1: negociación y login. Todavía no se transmitió el mensaje: reintentar es seguro.
            try:
                if settings.smtp_starttls and not settings.smtp_ssl:
                    servidor.starttls(context=contexto)
                if settings.smtp_usuario:
                    servidor.login(settings.smtp_usuario, settings.smtp_password)
            except smtplib.SMTPAuthenticationError as e:
                return ResultadoEnvio("error_definitivo", codigo_error="smtp_autenticacion",
                                      detalle_error=f"Usuario o contraseña SMTP incorrectos ({e.smtp_code}).")
            except (OSError, smtplib.SMTPException) as e:
                return ResultadoEnvio("error_transitorio", codigo_error="smtp_negociacion", detalle_error=str(e)[:500])
            # Fase 2: transmisión del mensaje.
            return self._transmitir(servidor, msg, msg_id)

    @staticmethod
    def _transmitir(servidor: smtplib.SMTP, msg: EmailMessage, msg_id: str) -> ResultadoEnvio:
        try:
            rechazados = servidor.send_message(msg)
            if rechazados:
                return ResultadoEnvio("error_definitivo", codigo_error="destinatario_rechazado",
                                      detalle_error=str(rechazados)[:500])
            return ResultadoEnvio("exito", id_mensaje_proveedor=msg_id)
        except smtplib.SMTPRecipientsRefused as e:
            return ResultadoEnvio("error_definitivo", codigo_error="destinatario_rechazado", detalle_error=str(e)[:500])
        except smtplib.SMTPResponseException as e:
            # 4xx = temporal, 5xx = permanente (RFC 5321).
            tipo = "error_transitorio" if 400 <= e.smtp_code < 500 else "error_definitivo"
            return ResultadoEnvio(tipo, codigo_error=f"smtp_{e.smtp_code}", detalle_error=str(e.smtp_error)[:500])
        except (socket.timeout, smtplib.SMTPServerDisconnected) as e:
            # Se cortó a mitad del diálogo: el servidor pudo haber aceptado el mensaje.
            return ResultadoEnvio("incierto", codigo_error="smtp_corte", detalle_error=str(e)[:500])
        except (OSError, smtplib.SMTPException) as e:
            return ResultadoEnvio("incierto", codigo_error="smtp_error", detalle_error=str(e)[:500])
