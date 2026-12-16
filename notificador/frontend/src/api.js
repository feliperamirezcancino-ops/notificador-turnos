// Cliente HTTP mínimo. Muestra mensajes de error entendibles (vienen en "detail" desde el backend).
const CLAVE_TOKEN = "notificador.token";

export const sesion = {
  token: () => localStorage.getItem(CLAVE_TOKEN),
  guardar: (t) => localStorage.setItem(CLAVE_TOKEN, t),
  cerrar: () => localStorage.removeItem(CLAVE_TOKEN),
};

export class ErrorApi extends Error {
  constructor(mensaje, estado) {
    super(mensaje);
    this.estado = estado;
  }
}

export async function api(ruta, { method = "GET", body, form, auth = true } = {}) {
  const headers = {};
  if (auth && sesion.token()) headers.Authorization = `Bearer ${sesion.token()}`;
  let cuerpo;
  if (form) cuerpo = form;
  else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    cuerpo = JSON.stringify(body);
  }
  let resp;
  try {
    resp = await fetch(`/api${ruta}`, { method, headers, body: cuerpo });
  } catch {
    throw new ErrorApi("No hay conexión con el servidor. Revise que esté encendido.", 0);
  }
  const datos = await resp.json().catch(() => ({}));
  if (resp.status === 401 && auth) {
    sesion.cerrar();
    window.dispatchEvent(new Event("sesion-expirada"));
  }
  if (!resp.ok) {
    const detalle = typeof datos.detail === "string" ? datos.detail : "No se pudo completar la operación.";
    throw new ErrorApi(detalle, resp.status);
  }
  return datos;
}

export const qs = (obj) => {
  const p = new URLSearchParams();
  Object.entries(obj || {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") p.set(k, v);
  });
  const s = p.toString();
  return s ? `?${s}` : "";
};
