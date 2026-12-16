import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api } from "./api";

// ---- Avisos (toasts) ------------------------------------------------------------------
const AvisoCtx = createContext(() => {});
export const useAviso = () => useContext(AvisoCtx);

export function ProveedorAvisos({ children }) {
  const [avisos, setAvisos] = useState([]);
  const avisar = useCallback((texto, tipo = "ok") => {
    const id = Math.random();
    setAvisos((a) => [...a, { id, texto, tipo }]);
    setTimeout(() => setAvisos((a) => a.filter((x) => x.id !== id)), tipo === "error" ? 7000 : 3500);
  }, []);
  return (
    <AvisoCtx.Provider value={avisar}>
      {children}
      <div className="avisos" role="status" aria-live="polite">
        {avisos.map((a) => (
          <div key={a.id} className={`aviso aviso-${a.tipo}`}>{a.texto}</div>
        ))}
      </div>
    </AvisoCtx.Provider>
  );
}

// ---- Carga de datos ------------------------------------------------------------------------
export function useDatos(ruta, deps = []) {
  const [datos, setDatos] = useState(null);
  const [error, setError] = useState(null);
  const [cargando, setCargando] = useState(true);
  const recargar = useCallback(async () => {
    if (!ruta) return;
    setCargando(true);
    try {
      setDatos(await api(ruta));
      setError(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setCargando(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ruta, ...deps]);
  useEffect(() => {
    recargar();
  }, [recargar]);
  return { datos, error, cargando, recargar, setDatos };
}

// Ejecuta una acción mostrando el resultado o el error al usuario.
export function useAccion() {
  const avisar = useAviso();
  const [ocupado, setOcupado] = useState(false);
  const ejecutar = useCallback(
    async (fn, mensajeOk) => {
      setOcupado(true);
      try {
        const r = await fn();
        if (mensajeOk) avisar(typeof mensajeOk === "function" ? mensajeOk(r) : mensajeOk);
        return r;
      } catch (e) {
        avisar(e.message, "error");
        return undefined;
      } finally {
        setOcupado(false);
      }
    },
    [avisar]
  );
  return [ejecutar, ocupado];
}

// ---- Componentes ------------------------------------------------------------------------------
export function Insignia({ mapa, valor }) {
  const [texto, tono] = mapa[valor] || [valor, "neutro"];
  return <span className={`insignia tono-${tono}`}>{texto}</span>;
}

export function Modal({ titulo, onCerrar, children, ancho }) {
  useEffect(() => {
    const esc = (e) => e.key === "Escape" && onCerrar();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onCerrar]);
  return (
    <div className="modal-fondo" onMouseDown={(e) => e.target === e.currentTarget && onCerrar()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={titulo} style={ancho ? { maxWidth: ancho } : undefined}>
        <header>
          <h2>{titulo}</h2>
          <button className="btn-icono" onClick={onCerrar} aria-label="Cerrar">×</button>
        </header>
        <div className="modal-cuerpo">{children}</div>
      </div>
    </div>
  );
}

export function Campo({ etiqueta, ayuda, children }) {
  return (
    <label className="campo">
      <span className="campo-etiqueta">{etiqueta}</span>
      {children}
      {ayuda && <span className="campo-ayuda">{ayuda}</span>}
    </label>
  );
}

export function Estado({ cargando, error, vacio, children }) {
  if (error) return <div className="caja-error">{error}</div>;
  if (cargando) return <div className="cargando">Cargando…</div>;
  if (vacio) return <div className="vacio">{vacio}</div>;
  return children;
}

export function Encabezado({ titulo, descripcion, children }) {
  return (
    <div className="encabezado">
      <div>
        <h1>{titulo}</h1>
        {descripcion && <p className="descripcion">{descripcion}</p>}
      </div>
      <div className="acciones">{children}</div>
    </div>
  );
}

export function Pestanas({ opciones, valor, onCambio }) {
  return (
    <div className="pestanas" role="tablist">
      {opciones.map(([v, t]) => (
        <button key={v} role="tab" aria-selected={valor === v} className={valor === v ? "activa" : ""} onClick={() => onCambio(v)}>
          {t}
        </button>
      ))}
    </div>
  );
}

// Selector de catálogo (departamentos, ubicaciones, tipos de turno).
export function useCatalogos() {
  const deptos = useDatos("/catalogos/departamentos");
  const ubic = useDatos("/catalogos/ubicaciones");
  const turnos = useDatos("/catalogos/tipos-turno");
  return { deptos: deptos.datos || [], ubicaciones: ubic.datos || [], turnos: turnos.datos || [] };
}

export function SelectCatalogo({ items, valor, onCambio, vacio = "Todos", etiqueta = (x) => x.nombre, ...resto }) {
  return (
    <select value={valor ?? ""} onChange={(e) => onCambio(e.target.value ? Number(e.target.value) : "")} {...resto}>
      <option value="">{vacio}</option>
      {items.filter((x) => x.activo !== false).map((x) => (
        <option key={x.id} value={x.id}>{etiqueta(x)}</option>
      ))}
    </select>
  );
}
