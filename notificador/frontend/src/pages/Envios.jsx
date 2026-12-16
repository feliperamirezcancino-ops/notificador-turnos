import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, qs } from "../api";
import { CANALES, ESTADOS_ENVIO, ESTADOS_NOTIF, TIPOS_ENVIO, fechaHora } from "../textos";
import { Campo, Encabezado, Estado, Insignia, Modal, Pestanas, useAccion, useDatos } from "../ui";

const ORIGEN = {
  manual: "Manual", cambio_automatico: "Cambio (automático)", cambio_con_autorizacion: "Cambio (requiere autorización)",
};
const MODO = { preferido: "Canal preferido", canal_especifico: "Canal específico", todos_los_canales: "Todos los canales" };

function Programar({ envio, accion, onCerrar, onListo }) {
  const [cuando, setCuando] = useState("");
  const [ejecutar, ocupado] = useAccion();
  const enviar = async (programado) => {
    const r = await ejecutar(() => api(`/envios/${envio.id}/${accion}`, { method: "POST", body: { programado_para: programado ? cuando : null } }),
      accion === "autorizar" ? "Envío autorizado." : "Envío reprogramado.");
    if (r) onListo();
  };
  return (
    <Modal titulo={accion === "autorizar" ? `Autorizar envío #${envio.id}` : `Reprogramar envío #${envio.id}`} onCerrar={onCerrar}>
      {accion === "autorizar" && (
        <p>Va a autorizar el envío de <strong>{envio.items_pendientes}</strong> mensaje(s) de tipo <strong>{TIPOS_ENVIO[envio.tipo]}</strong> por {MODO[envio.modo_canal].toLowerCase()}{envio.canal ? ` (${CANALES[envio.canal]})` : ""}.</p>
      )}
      <Campo etiqueta="Programar para (opcional)" ayuda="Hora de Chile. Déjelo vacío para enviar de inmediato.">
        <input type="datetime-local" value={cuando} onChange={(e) => setCuando(e.target.value)} />
      </Campo>
      <div className="pie-modal">
        <button className="btn" onClick={onCerrar}>Volver</button>
        <button className="btn" disabled={ocupado || !cuando} onClick={() => enviar(true)}>Programar</button>
        <button className="btn btn-primario" disabled={ocupado} onClick={() => enviar(false)}>{accion === "autorizar" ? "Autorizar y enviar ahora" : "Enviar ahora"}</button>
      </div>
    </Modal>
  );
}

function Detalle({ id }) {
  const { datos: e, error, cargando, recargar } = useDatos(`/envios/${id}`);
  const [modal, setModal] = useState(null);
  const [ejecutar, ocupado] = useAccion();
  if (!e) return <Estado cargando={cargando} error={error} />;
  const abierto = ["pendiente_autorizacion", "autorizado"].includes(e.estado);
  return (
    <>
      <Encabezado titulo={`Envío #${e.id} · ${TIPOS_ENVIO[e.tipo]}`} descripcion={e.descripcion || ORIGEN[e.origen] || e.origen}>
        <Link className="btn" to="/envios">Volver</Link>
        {e.estado === "pendiente_autorizacion" && <button className="btn btn-primario" onClick={() => setModal("autorizar")}>Revisar y autorizar</button>}
        {e.estado === "autorizado" && <button className="btn" onClick={() => setModal("reprogramar")}>Reprogramar</button>}
        {abierto && (
          <button className="btn btn-peligro" disabled={ocupado} onClick={async () => {
            const motivo = window.prompt("Motivo de la cancelación (opcional):");
            if (motivo === null) return;
            if (await ejecutar(() => api(`/envios/${e.id}/cancelar`, { method: "POST", body: { motivo } }), "Envío cancelado.")) recargar();
          }}>Cancelar envío</button>
        )}
      </Encabezado>
      <section className="tarjeta">
        <dl className="datos">
          <dt>Estado</dt><dd><Insignia mapa={ESTADOS_ENVIO} valor={e.estado} />{e.estado === "autorizado" && e.programado_para && ` · programado para ${fechaHora(e.programado_para)}`}</dd>
          <dt>Canal</dt><dd>{MODO[e.modo_canal]}{e.canal ? ` · ${CANALES[e.canal]}` : ""}{e.modo_canal !== "todos_los_canales" && (e.permitir_alternativos ? " · con alternativos ante fallo" : " · sin alternativos")}</dd>
          <dt>Origen</dt><dd>{ORIGEN[e.origen] || e.origen}{e.es_reenvio ? " · reenvío" : ""}</dd>
          <dt>Creado</dt><dd>{fechaHora(e.creado_en)}</dd>
          <dt>Autorizado</dt><dd>{e.autorizado_en ? fechaHora(e.autorizado_en) : "—"}</dd>
          <dt>Ejecutado</dt><dd>{e.ejecutado_en ? fechaHora(e.ejecutado_en) : "—"}</dd>
          {e.nota && <><dt>Nota</dt><dd>{e.nota}</dd></>}
        </dl>
      </section>
      <section className="tarjeta">
        <h2>Destinatarios ({e.items.length})</h2>
        <table className="tabla">
          <thead><tr><th>Asignación</th><th>Trabajador</th><th>Versión</th><th>Estado</th><th></th></tr></thead>
          <tbody>
            {e.items.map((it) => (
              <tr key={it.id} className={it.estado === "omitido" ? "fila-apagada" : ""}>
                <td><Link to={`/asignaciones/${it.asignacion_id}`}>#{it.asignacion_id}</Link></td>
                <td>{it.trabajador}</td>
                <td>v{it.numero_version}</td>
                <td>{it.estado}{it.motivo && <span className="sutil"> · {it.motivo}</span>}</td>
                <td>{abierto && it.estado === "pendiente" && (
                  <button className="btn-texto" onClick={async () => {
                    if (await ejecutar(() => api(`/envios/${e.id}/items/${it.asignacion_id}`, { method: "DELETE" }), "Quitado del envío.")) recargar();
                  }}>Quitar</button>
                )}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      {e.notificaciones.length > 0 && (
        <section className="tarjeta">
          <h2>Mensajes generados</h2>
          <table className="tabla">
            <thead><tr><th>#</th><th>Trabajador</th><th>Canales</th><th>Estado</th><th>Enviada</th></tr></thead>
            <tbody>
              {e.notificaciones.map((n) => (
                <tr key={n.id}>
                  <td>{n.id}</td><td>{n.trabajador}</td><td>{n.plan_canales.map((c) => CANALES[c]).join(" → ")}</td>
                  <td><Insignia mapa={ESTADOS_NOTIF} valor={n.estado} />{n.motivo && <div className="sutil">{n.motivo}</div>}</td>
                  <td>{n.enviada_en ? `${fechaHora(n.enviada_en)} · ${CANALES[n.canal_entrega]}` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {modal && <Programar envio={e} accion={modal} onCerrar={() => setModal(null)} onListo={() => { setModal(null); recargar(); }} />}
    </>
  );
}

export default function Envios() {
  const { id } = useParams();
  const [estado, setEstado] = useState("pendiente_autorizacion");
  const { datos, error, cargando } = useDatos(id ? null : `/envios${qs({ estado })}`);
  if (id) return <Detalle id={id} key={id} />;
  return (
    <>
      <Encabezado titulo="Envíos" descripcion="Campañas y avisos. Ninguno sale sin autorización; los programados se pueden modificar o cancelar antes de ejecutarse." />
      <Pestanas valor={estado} onCambio={setEstado} opciones={[["pendiente_autorizacion", "Pendientes de autorización"], ["autorizado", "Autorizados / programados"], ["completado", "Ejecutados"], ["cancelado", "Cancelados"], ["", "Todos"]]} />
      <Estado cargando={cargando} error={error} vacio={datos?.length === 0 && "No hay envíos en este estado."}>
        <table className="tabla">
          <thead><tr><th>#</th><th>Tipo</th><th>Descripción</th><th>Origen</th><th>Destinatarios</th><th>Programado</th><th>Estado</th><th>Creado</th></tr></thead>
          <tbody>
            {datos?.map((e) => (
              <tr key={e.id}>
                <td><Link to={`/envios/${e.id}`}>{e.id}</Link></td>
                <td>{TIPOS_ENVIO[e.tipo]}</td>
                <td>{e.descripcion || "—"}</td>
                <td>{ORIGEN[e.origen] || e.origen}</td>
                <td>{e.total_items}</td>
                <td>{e.programado_para ? fechaHora(e.programado_para) : "—"}</td>
                <td><Insignia mapa={ESTADOS_ENVIO} valor={e.estado} /></td>
                <td>{fechaHora(e.creado_en)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Estado>
    </>
  );
}
