import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, qs } from "../api";
import EnvioModal from "../EnvioModal";
import Filtros from "../Filtros";
import { ESTADOS_ASIGNACION, fecha } from "../textos";
import { Campo, Encabezado, Estado, Insignia, Modal, SelectCatalogo, useAccion, useCatalogos, useDatos } from "../ui";

function NuevaAsignacion({ onCerrar, onCreada }) {
  const { deptos, ubicaciones, turnos } = useCatalogos();
  const { datos: trabajadores } = useDatos("/trabajadores?activo=true");
  const [f, setF] = useState({ hora_inicio: "08:00", hora_termino: "16:00" });
  const [ejecutar, ocupado] = useAccion();
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }));
  const elegirTurno = (id) => {
    const t = turnos.find((x) => x.id === id);
    setF((x) => ({ ...x, tipo_turno_id: id, ...(t?.hora_inicio ? { hora_inicio: t.hora_inicio, hora_termino: t.hora_termino } : {}) }));
  };
  const guardar = async (e) => {
    e.preventDefault();
    const r = await ejecutar(() => api("/asignaciones", { method: "POST", body: { ...f, tipo_turno_id: f.tipo_turno_id || null, departamento_id: f.departamento_id || null } }), "Asignación creada.");
    if (r) onCreada(r);
  };
  return (
    <Modal titulo="Nueva asignación" onCerrar={onCerrar}>
      <form onSubmit={guardar}>
        <Campo etiqueta="Trabajador"><SelectCatalogo items={trabajadores || []} valor={f.trabajador_id} onCambio={set("trabajador_id")} vacio="Seleccione…" required /></Campo>
        <div className="dos">
          <Campo etiqueta="Fecha"><input type="date" value={f.fecha || ""} onChange={(e) => set("fecha")(e.target.value)} required /></Campo>
          <Campo etiqueta="Turno"><SelectCatalogo items={turnos} valor={f.tipo_turno_id} onCambio={elegirTurno} vacio="(sin turno)" /></Campo>
        </div>
        <div className="dos">
          <Campo etiqueta="Inicio"><input type="time" value={f.hora_inicio} onChange={(e) => set("hora_inicio")(e.target.value)} required /></Campo>
          <Campo etiqueta="Término" ayuda="Si es menor que el inicio, termina al día siguiente."><input type="time" value={f.hora_termino} onChange={(e) => set("hora_termino")(e.target.value)} required /></Campo>
        </div>
        <div className="dos">
          <Campo etiqueta="Departamento"><SelectCatalogo items={deptos} valor={f.departamento_id} onCambio={set("departamento_id")} vacio="(sin departamento)" /></Campo>
          <Campo etiqueta="Lugar de trabajo"><SelectCatalogo items={ubicaciones} valor={f.ubicacion_id} onCambio={set("ubicacion_id")} vacio="Seleccione…" required /></Campo>
        </div>
        <Campo etiqueta="Observaciones"><textarea rows={2} value={f.observaciones || ""} onChange={(e) => set("observaciones")(e.target.value)} /></Campo>
        <div className="pie-modal"><button type="button" className="btn" onClick={onCerrar}>Cancelar</button><button className="btn btn-primario" disabled={ocupado}>Crear</button></div>
      </form>
    </Modal>
  );
}

export default function Asignaciones() {
  const [params] = useSearchParams();
  const importacionId = params.get("importacion_id");
  const [filtros, setFiltros] = useState(params.get("estado") ? { estado: params.get("estado") } : {});
  const [texto, setTexto] = useState("");
  const [seleccion, setSeleccion] = useState(new Set());
  const [modal, setModal] = useState(null);
  const consulta = { ...filtros, q: texto, importacion_id: importacionId, por_pagina: 500 };
  const { datos, error, cargando, recargar } = useDatos(`/asignaciones${qs(consulta)}`);
  const items = datos?.items || [];
  const seleccionables = items.filter((a) => a.estado !== "cancelada");
  const todas = seleccionables.length > 0 && seleccionables.every((a) => seleccion.has(a.id));
  const alternar = (id) => setSeleccion((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });

  return (
    <>
      <Encabezado titulo="Asignaciones" descripcion={importacionId ? `Creadas por la importación #${importacionId}` : "Seleccione asignaciones para crear un envío."}>
        {importacionId && <Link className="btn" to="/asignaciones">Ver todas</Link>}
        <button className="btn" onClick={() => setModal("nueva")}>Nueva asignación</button>
        <button className="btn btn-primario" disabled={!seleccion.size} onClick={() => setModal("envio")}>Crear envío ({seleccion.size})</button>
      </Encabezado>
      <Filtros valor={filtros} onCambio={(f) => { setFiltros(f); setSeleccion(new Set()); }} />
      <div className="filtros"><input type="search" placeholder="Buscar por nombre o RUT" value={texto} onChange={(e) => setTexto(e.target.value)} /></div>
      <Estado cargando={cargando && !datos} error={error} vacio={datos && items.length === 0 && "No hay asignaciones con estos filtros."}>
        <div className="tabla-scroll">
          <table className="tabla">
            <thead>
              <tr>
                <th><input type="checkbox" aria-label="Seleccionar todas" checked={todas} onChange={() => setSeleccion(todas ? new Set() : new Set(seleccionables.map((a) => a.id)))} /></th>
                <th>#</th><th>Trabajador</th><th>Fecha</th><th>Horario</th><th>Turno</th><th>Lugar</th><th>Versión</th><th>Estado</th>
              </tr>
            </thead>
            <tbody>
              {items.map((a) => (
                <tr key={a.id} className={a.estado === "cancelada" ? "fila-apagada" : ""}>
                  <td><input type="checkbox" aria-label={`Seleccionar ${a.trabajador}`} disabled={a.estado === "cancelada"} checked={seleccion.has(a.id)} onChange={() => alternar(a.id)} /></td>
                  <td><Link to={`/asignaciones/${a.id}`}>{a.id}</Link></td>
                  <td>{a.trabajador}</td>
                  <td>{fecha(a.v_fecha)}</td>
                  <td>{a.v_hora_inicio}–{a.v_hora_termino}</td>
                  <td>{a.v_turno || "—"}</td>
                  <td>{a.v_ubicacion || "—"}</td>
                  <td>v{a.numero_version}</td>
                  <td><Insignia mapa={ESTADOS_ASIGNACION} valor={a.estado} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {datos && datos.total > items.length && <p className="sutil">Mostrando {items.length} de {datos.total}. Use los filtros para acotar.</p>}
      </Estado>
      {modal === "envio" && <EnvioModal asignacionIds={[...seleccion]} onCerrar={() => setModal(null)} />}
      {modal === "nueva" && <NuevaAsignacion onCerrar={() => setModal(null)} onCreada={() => { setModal(null); recargar(); }} />}
    </>
  );
}
