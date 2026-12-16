// Etiquetas legibles y tono visual de cada estado.
export const ESTADOS_ASIGNACION = {
  sin_notificar: ["Sin notificar", "neutro"],
  modificada_sin_notificar: ["Modificada · aviso pendiente", "aviso"],
  notificada: ["Notificada · pendiente", "aviso"],
  confirmada: ["Confirmada", "ok"],
  problema_reportado: ["Problema reportado", "error"],
  vencida_sin_confirmar: ["Vencida sin confirmar", "error"],
  cancelada: ["Cancelada", "apagado"],
};

export const ESTADOS_ENVIO = {
  pendiente_autorizacion: ["Pendiente de autorización", "aviso"],
  autorizado: ["Autorizado", "info"],
  completado: ["Ejecutado", "ok"],
  cancelado: ["Cancelado", "apagado"],
};

export const ESTADOS_NOTIF = {
  pendiente: ["En cola", "info"],
  enviando: ["Enviando", "info"],
  enviada: ["Enviada (no es confirmación)", "ok"],
  fallida: ["Fallida", "error"],
  cancelada: ["Anulada", "apagado"],
  revision: ["Requiere revisión", "aviso"],
};

export const RESULTADOS_INTENTO = {
  en_curso: ["En curso", "info"],
  exito: ["Aceptado por proveedor", "ok"],
  error_transitorio: ["Error transitorio", "aviso"],
  error_definitivo: ["Error definitivo", "error"],
  incierto: ["Incierto", "aviso"],
};

export const TIPOS_ENVIO = {
  asignacion: "Asignación",
  modificacion: "Modificación",
  cancelacion: "Cancelación",
  recordatorio: "Recordatorio",
};

export const TIPOS_ALERTA = {
  vencimiento_proximo: "Plazo próximo",
  vencida_sin_confirmar: "Sin confirmar al inicio",
  fallo_envio: "Fallo de envío",
  problema_reportado: "Problema reportado",
  resultado_incierto: "Resultado incierto",
};

export const CANALES = { email: "Email", whatsapp: "WhatsApp", sms: "SMS" };

export const CAMPOS_VERSION = {
  fecha: "Fecha",
  hora_inicio: "Hora inicio",
  hora_termino: "Hora término",
  tipo_turno_id: "Turno",
  departamento_id: "Departamento",
  ubicacion_id: "Lugar",
  observaciones: "Observaciones",
};

const fmtFechaHora = new Intl.DateTimeFormat("es-CL", { dateStyle: "short", timeStyle: "short", timeZone: "America/Santiago" });
const fmtFecha = new Intl.DateTimeFormat("es-CL", { weekday: "short", day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC" });

export const fechaHora = (iso) => (iso ? fmtFechaHora.format(new Date(iso)) : "—");
// Las fechas de turno (AAAA-MM-DD) son fechas locales: se formatean sin conversión de zona.
export const fecha = (iso) => (iso ? fmtFecha.format(new Date(`${iso}T00:00:00Z`)) : "—");
