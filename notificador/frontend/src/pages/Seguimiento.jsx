import { useState } from "react";
import { Link } from "react-router-dom";
import { qs } from "../api";
import EnvioModal from "../EnvioModal";
import Filtros from "../Filtros";
import { ESTADOS_ASIGNACION, fecha, fechaHora } from "../textos";
import { Encabezado, Estado, Insignia, Pestanas, useDatos } from "../ui";

const VISTAS = [
  ["notificada", "Pendientes de confirmación"],
  ["problema_reportado", "Problemas reportados"],
  ["vencida_sin_confirmar", "Vencidas sin confirmar"],
  ["confirmada", "Confirmadas"],
  ["sin_notificar,modificada_sin_notificar", "Sin notificar / cambios sin aviso"],
  ["respuestas", "Registro de respuestas"],
];

function Respuestas() {
  const { datos, error, cargando } = useDatos("/confirmaciones");
  return (
    <Estado cargando={cargando} error={error} vacio={datos?.length === 0 && "Aún no hay respuestas."}>
      <table className="tabla">
        <thead><tr><th>Fecha</th><th>Trabajador</th><th>Asignación</th><th>Versión</th><th>Acción</th><th>Resultado</th><th>Mensaje</th></tr></thead>
        <tbody>
          {datos?.map((c) => (
            <tr key={c.id}>
              <td>{fechaHora(c.creado_en)}</td><td>{c.trabajador}</td>
              <td><Link to={`/asignaciones/${c.asignacion_id}`}>#{c.asignacion_id}</Link></td>
              <td>v{c.numero_version}</td><td>{c.accion === "confirmar" ? "Confirmar" : "Reportar problema"}</td>
              <td><span className={`insignia tono-${c.resultado === "registrada" ? "ok" : "aviso"}`}>{c.resultado.replaceAll("_", " ")}</span></td>
              <td>{c.mensaje || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Estado>
  );
}

export default function Seguimiento() {
  const [vista, setVista] = useState("notificada");
  const [filtros, setFiltros] = useState({});
  const [modal, setModal] = useState(null);
  const esLista = vista !== "respuestas";
  const consultaFiltros = { ...filtros, estado: vista };
  const { datos, error, cargando } = useDatos(esLista ? `/asignaciones${qs({ ...consultaFiltros, por_pagina: 500 })}` : null);
  const items = datos?.items || [];

  return (
    <>
      <Encabezado titulo="Seguimiento de confirmaciones"
        descripcion="La falta de confirmación no se interpreta como rechazo ni ausencia: requiere gestión manual del encargado.">
        {vista === "notificada" && items.length > 0 && (
          <button className="btn btn-primario" onClick={() => setModal("masivo")}>Recordatorio a {items.length} pendiente(s)</button>
        )}
      </Encabezado>
      <Pestanas valor={vista} onCambio={setVista} opciones={VISTAS} />
      {esLista ? (
        <>
          <Filtros valor={filtros} onCambio={setFiltros} ocultarEstado />
          <Estado cargando={cargando && !datos} error={error} vacio={datos && items.length === 0 && "No hay asignaciones en esta situación."}>
            <table className="tabla">
              <thead><tr><th>#</th><th>Trabajador</th><th>Fecha</th><th>Horario</th><th>Lugar</th><th>Plazo</th><th>Estado</th><th></th></tr></thead>
              <tbody>
                {items.map((a) => (
                  <tr key={a.id}>
                    <td><Link to={`/asignaciones/${a.id}`}>{a.id}</Link></td>
                    <td>{a.trabajador}</td><td>{fecha(a.v_fecha)}</td><td>{a.v_hora_inicio}–{a.v_hora_termino}</td>
                    <td>{a.v_ubicacion || "—"}</td><td>{fechaHora(a.v_inicio_utc)}</td>
                    <td><Insignia mapa={ESTADOS_ASIGNACION} valor={a.estado} /></td>
                    <td>{vista === "notificada" && <button className="btn-texto" onClick={() => setModal(a.id)}>Recordar</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Estado>
        </>
      ) : <Respuestas />}
      {modal === "masivo" && <EnvioModal asignacionIds={items.map((a) => a.id)} tipoInicial="recordatorio" onCerrar={() => setModal(null)} />}
      {typeof modal === "number" && <EnvioModal asignacionIds={[modal]} tipoInicial="recordatorio" onCerrar={() => setModal(null)} />}
    </>
  );
}
