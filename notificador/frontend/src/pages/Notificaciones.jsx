import { useState } from "react";
import { Link } from "react-router-dom";
import { qs } from "../api";
import { CANALES, ESTADOS_NOTIF, RESULTADOS_INTENTO, TIPOS_ENVIO, fechaHora } from "../textos";
import { Encabezado, Estado, Insignia, Pestanas, useDatos } from "../ui";

function Mensajes() {
  const [estado, setEstado] = useState("");
  const { datos, error, cargando } = useDatos(`/notificaciones${qs({ estado, por_pagina: 300 })}`);
  return (
    <>
      <div className="filtros">
        <select value={estado} onChange={(e) => setEstado(e.target.value)} aria-label="Estado">
          <option value="">Todos los estados</option>
          {Object.entries(ESTADOS_NOTIF).map(([k, [t]]) => <option key={k} value={k}>{t}</option>)}
        </select>
      </div>
      <Estado cargando={cargando} error={error} vacio={datos?.items.length === 0 && "Sin mensajes."}>
        <table className="tabla">
          <thead><tr><th>#</th><th>Creada</th><th>Trabajador</th><th>Tipo</th><th>Asignación</th><th>Canales</th><th>Intentos</th><th>Estado</th></tr></thead>
          <tbody>
            {datos?.items.map((n) => (
              <tr key={n.id}>
                <td>{n.id}</td><td>{fechaHora(n.creado_en)}</td><td>{n.trabajador}</td><td>{TIPOS_ENVIO[n.tipo]}</td>
                <td><Link to={`/asignaciones/${n.asignacion_id}`}>#{n.asignacion_id} v{n.numero_version}</Link></td>
                <td>{n.plan_canales.map((c) => CANALES[c]).join(" → ")}</td><td>{n.intentos}</td>
                <td><Insignia mapa={ESTADOS_NOTIF} valor={n.estado} />{n.motivo && <div className="sutil">{n.motivo}</div>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Estado>
    </>
  );
}

function ErroresProveedor() {
  const { datos, error, cargando } = useDatos("/errores-proveedor");
  return (
    <Estado cargando={cargando} error={error} vacio={datos?.length === 0 && "Sin errores registrados."}>
      <table className="tabla">
        <thead><tr><th>Hora</th><th>Notificación</th><th>Canal</th><th>Destino</th><th>Resultado</th><th>Código</th><th>Detalle</th></tr></thead>
        <tbody>
          {datos?.map((i) => (
            <tr key={i.id}>
              <td>{fechaHora(i.iniciado_en)}</td><td>#{i.notificacion_id}</td><td>{CANALES[i.canal]}</td><td>{i.destino || "—"}</td>
              <td><Insignia mapa={RESULTADOS_INTENTO} valor={i.resultado} /></td><td>{i.codigo_error}</td><td>{i.detalle_error}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Estado>
  );
}

function Bandeja() {
  const { datos, error, cargando, recargar } = useDatos("/bandeja-simulada");
  return (
    <>
      <p className="descripcion">Mensajes de los canales simulados (WhatsApp, SMS y email si no hay SMTP). Sirve para probar: abra el enlace para ver el portal del trabajador. <button className="btn-texto" onClick={recargar}>Actualizar</button></p>
      <Estado cargando={cargando} error={error} vacio={datos?.length === 0 && "La bandeja simulada está vacía."}>
        <div className="bandeja">
          {datos?.map((m) => (
            <article key={m.id} className="tarjeta">
              <header className="sutil">{CANALES[m.canal]} · {m.destino} · {fechaHora(m.enviado_en)}</header>
              <strong>{m.asunto}</strong>
              <pre className="mensaje">{m.cuerpo.split(/(https?:\/\/\S+)/).map((p, i) => (p.match(/^https?:\/\//) ? <a key={i} href={p} target="_blank" rel="noreferrer">{p}</a> : p))}</pre>
            </article>
          ))}
        </div>
      </Estado>
    </>
  );
}

export default function Notificaciones() {
  const [vista, setVista] = useState("mensajes");
  return (
    <>
      <Encabezado titulo="Notificaciones" descripcion="Cada mensaje y cada intento por canal quedan registrados. “Enviada” significa aceptada por el proveedor, no confirmada por el trabajador." />
      <Pestanas valor={vista} onCambio={setVista} opciones={[["mensajes", "Mensajes"], ["errores", "Errores de proveedores"], ["bandeja", "Bandeja simulada"]]} />
      {vista === "mensajes" && <Mensajes />}
      {vista === "errores" && <ErroresProveedor />}
      {vista === "bandeja" && <Bandeja />}
    </>
  );
}
