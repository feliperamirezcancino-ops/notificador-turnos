import { useState } from "react";
import { qs } from "../api";
import { fechaHora } from "../textos";
import { Encabezado, Estado, useDatos } from "../ui";

const ENTIDADES = ["", "asignacion", "envio", "importacion", "trabajador", "notificacion", "alerta", "configuracion", "usuario"];

export default function Auditoria() {
  const [f, setF] = useState({ pagina: 1 });
  const { datos, error, cargando } = useDatos(`/auditoria${qs({ ...f, por_pagina: 100 })}`);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value, pagina: 1 });
  const paginas = datos ? Math.max(1, Math.ceil(datos.total / 100)) : 1;
  return (
    <>
      <Encabezado titulo="Historial y auditoría" descripcion="Registro inalterable de cada operación: quién, qué y cuándo. Las versiones e intentos nunca se sobrescriben." />
      <div className="filtros">
        <select value={f.entidad || ""} onChange={set("entidad")} aria-label="Entidad">
          {ENTIDADES.map((e) => <option key={e} value={e}>{e || "Todas las entidades"}</option>)}
        </select>
        <input placeholder="ID de la entidad" value={f.entidad_id || ""} onChange={set("entidad_id")} inputMode="numeric" />
        <input placeholder="Acción (ej. envio.)" value={f.accion || ""} onChange={set("accion")} />
        <input placeholder="Usuario" value={f.actor || ""} onChange={set("actor")} />
      </div>
      <Estado cargando={cargando && !datos} error={error} vacio={datos?.items.length === 0 && "Sin registros."}>
        <table className="tabla">
          <thead><tr><th>Fecha</th><th>Usuario</th><th>Acción</th><th>Entidad</th><th>Detalle</th></tr></thead>
          <tbody>
            {datos?.items.map((r) => (
              <tr key={r.id}>
                <td className="nowrap">{fechaHora(r.creado_en)}</td><td>{r.actor}</td><td><code>{r.accion}</code></td>
                <td>{r.entidad ? `${r.entidad} #${r.entidad_id ?? ""}` : "—"}</td>
                <td><code className="json">{Object.keys(r.detalle || {}).length ? JSON.stringify(r.detalle) : ""}</code></td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="paginacion">
          <button className="btn" disabled={f.pagina <= 1} onClick={() => setF({ ...f, pagina: f.pagina - 1 })}>Anterior</button>
          <span>Página {f.pagina} de {paginas} · {datos?.total} registros</span>
          <button className="btn" disabled={f.pagina >= paginas} onClick={() => setF({ ...f, pagina: f.pagina + 1 })}>Siguiente</button>
        </div>
      </Estado>
    </>
  );
}
