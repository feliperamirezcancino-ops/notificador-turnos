import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, qs } from "../api";
import EnvioModal from "../EnvioModal";
import {
  CAMPOS_VERSION, CANALES, ESTADOS_ASIGNACION, ESTADOS_NOTIF, RESULTADOS_INTENTO, TIPOS_ENVIO, fecha, fechaHora,
} from "../textos";
import { Campo, Encabezado, Estado, Insignia, Modal, SelectCatalogo, useAccion, useCatalogos, useDatos } from "../ui";

function Editar({ a, onCerrar, onListo }) {
  const { deptos, ubicaciones, turnos } = useCatalogos();
  const original = {
    fecha: a.v_fecha, hora_inicio: a.v_hora_inicio, hora_termino: a.v_hora_termino, tipo_turno_id: a.v_tipo_turno_id || "",
    departamento_id: a.v_departamento_id || "", ubicacion_id: a.v_ubicacion_id || "", observaciones: a.v_observaciones || "",
  };
  const [f, setF] = useState(original);
  const [motivo, setMotivo] = useState("");
  const [modo, setModo] = useState("");
  const [ejecutar, ocupado] = useAccion();
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }));
  const cambios = Object.fromEntries(Object.entries(f).filter(([k, v]) => String(v ?? "") !== String(original[k] ?? "")));
  const guardar = async (e) => {
    e.preventDefault();
    const r = await ejecutar(() => api(`/asignaciones/${a.id}`, { method: "PUT", body: { cambios, motivo: motivo || null, modo_notificacion: modo || null } }),
      (x) => `Versión ${x.version} creada${x.relevante ? " (requiere nueva confirmación)" : ""}.`);
    if (r) onListo(r);
  };
  return (
    <Modal titulo={`Modificar asignación #${a.id}`} onCerrar={onCerrar}>
      <form onSubmit={guardar}>
        <p className="descripcion">Se creará una versión nueva; la anterior se conserva. Cambiar fecha, horario, turno o lugar exige que el trabajador confirme de nuevo.</p>
        <div className="dos">
          <Campo etiqueta="Fecha"><input type="date" value={f.fecha} onChange={(e) => set("fecha")(e.target.value)} required /></Campo>
          <Campo etiqueta="Turno"><SelectCatalogo items={turnos} valor={f.tipo_turno_id} onCambio={set("tipo_turno_id")} vacio="(sin turno)" /></Campo>
        </div>
        <div className="dos">
          <Campo etiqueta="Inicio"><input type="time" value={f.hora_inicio} onChange={(e) => set("hora_inicio")(e.target.value)} required /></Campo>
          <Campo etiqueta="Término"><input type="time" value={f.hora_termino} onChange={(e) => set("hora_termino")(e.target.value)} required /></Campo>
        </div>
        <div className="dos">
          <Campo etiqueta="Departamento"><SelectCatalogo items={deptos} valor={f.departamento_id} onCambio={set("departamento_id")} vacio="(sin departamento)" /></Campo>
          <Campo etiqueta="Lugar"><SelectCatalogo items={ubicaciones} valor={f.ubicacion_id} onCambio={set("ubicacion_id")} vacio="Seleccione…" required /></Campo>
        </div>
        <Campo etiqueta="Observaciones"><textarea rows={2} value={f.observaciones} onChange={(e) => set("observaciones")(e.target.value)} /></Campo>
        <Campo etiqueta="Motivo del cambio"><input value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Queda en el historial" /></Campo>
        <Campo etiqueta="Aviso al trabajador" ayuda="Solo aplica si ya se le había notificado.">
          <select value={modo} onChange={(e) => setModo(e.target.value)}>
            <option value="">Según configuración general</option>
            <option value="automatica">Notificar automáticamente</option>
            <option value="con_autorizacion">Preparar aviso y esperar mi autorización</option>
          </select>
        </Campo>
        <div className="pie-modal">
          <span className="sutil">{Object.keys(cambios).length ? `Cambia: ${Object.keys(cambios).map((k) => CAMPOS_VERSION[k]).join(", ")}` : "Sin cambios"}</span>
          <button type="button" className="btn" onClick={onCerrar}>Cancelar</button>
          <button className="btn btn-primario" disabled={ocupado || !Object.keys(cambios).length}>Guardar nueva versión</button>
        </div>
      </form>
    </Modal>
  );
}

function Cancelar({ a, onCerrar, onListo }) {
  const [motivo, setMotivo] = useState("");
  const [notificar, setNotificar] = useState(true);
  const [ejecutar, ocupado] = useAccion();
  return (
    <Modal titulo={`Cancelar asignación #${a.id}`} onCerrar={onCerrar}>
      <Campo etiqueta="Motivo"><input value={motivo} onChange={(e) => setMotivo(e.target.value)} autoFocus /></Campo>
      <label className="check"><input type="checkbox" checked={notificar} onChange={(e) => setNotificar(e.target.checked)} /> Avisar la cancelación al trabajador (si ya fue notificado)</label>
      <div className="pie-modal">
        <button className="btn" onClick={onCerrar}>Volver</button>
        <button className="btn btn-peligro" disabled={ocupado || motivo.trim().length < 3} onClick={async () => {
          if (await ejecutar(() => api(`/asignaciones/${a.id}/cancelar`, { method: "POST", body: { motivo, notificar } }), "Asignación cancelada.")) onListo();
        }}>Cancelar asignación</button>
      </div>
    </Modal>
  );
}

export default function AsignacionDetalle() {
  const { id } = useParams();
  const { datos: a, error, cargando, recargar } = useDatos(`/asignaciones/${id}`);
  const { datos: auditoria } = useDatos(`/auditoria${qs({ entidad: "asignacion", entidad_id: id, por_pagina: 100 })}`, [a]);
  const [modal, setModal] = useState(null);
  const [abierta, setAbierta] = useState(null);
  const [ejecutar] = useAccion();
  if (!a) return <Estado cargando={cargando} error={error} />;
  const cancelada = a.estado === "cancelada";

  return (
    <>
      <Encabezado titulo={`Asignación #${a.id} · ${a.trabajador}`} descripcion={`Versión vigente v${a.numero_version}`}>
        <Link className="btn" to="/asignaciones">Volver</Link>
        {!cancelada && (
          <>
            <button className="btn" onClick={() => setModal("envio")}>Enviar / reenviar</button>
            {a.estado === "notificada" && <button className="btn" onClick={() => setModal("recordatorio")}>Recordatorio</button>}
            <button className="btn" onClick={() => setModal("editar")}>Modificar</button>
            <button className="btn btn-peligro" onClick={() => setModal("cancelar")}>Cancelar</button>
          </>
        )}
      </Encabezado>

      <div className="columnas">
        <section className="tarjeta">
          <h2>Versión vigente <Insignia mapa={ESTADOS_ASIGNACION} valor={a.estado} /></h2>
          <dl className="datos">
            <dt>Trabajador</dt><dd>{a.trabajador} <span className="sutil">{a.rut}</span></dd>
            <dt>Fecha</dt><dd>{fecha(a.v_fecha)}</dd>
            <dt>Horario</dt><dd>{a.v_hora_inicio} a {a.v_hora_termino}</dd>
            <dt>Turno</dt><dd>{a.v_turno || "—"}</dd>
            <dt>Departamento</dt><dd>{a.v_departamento || "—"}</dd>
            <dt>Lugar</dt><dd>{a.v_ubicacion || "—"}</dd>
            <dt>Observaciones</dt><dd className="multilinea">{a.v_observaciones || "—"}</dd>
            <dt>Plazo de confirmación</dt><dd>{fechaHora(a.v_inicio_utc)} (inicio del turno)</dd>
            {cancelada && <><dt>Cancelada</dt><dd>{fechaHora(a.cancelada_en)} · {a.motivo_cancelacion}</dd></>}
          </dl>
        </section>
        <section className="tarjeta">
          <h2>Respuestas del trabajador</h2>
          {a.confirmaciones.length === 0 ? <p className="vacio">Sin respuestas. Una notificación enviada no equivale a confirmación.</p> : (
            <ul className="lista">
              {a.confirmaciones.map((c) => (
                <li key={c.id}>
                  <strong>{c.accion === "confirmar" ? "Confirmó" : "Reportó problema"}</strong>
                  <span>v{c.numero_version} · {fechaHora(c.creado_en)}</span>
                  <span className={`insignia tono-${c.resultado === "registrada" ? "ok" : "aviso"}`}>{c.resultado.replaceAll("_", " ")}</span>
                  {c.mensaje && <em>“{c.mensaje}”</em>}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <section className="tarjeta">
        <h2>Versiones</h2>
        <div className="tabla-scroll">
          <table className="tabla">
            <thead><tr><th>Versión</th><th>Fecha</th><th>Horario</th><th>Turno</th><th>Lugar</th><th>Cambios</th><th>Creada</th></tr></thead>
            <tbody>
              {[...a.versiones].reverse().map((v) => {
                const m = (c) => (v.campos_modificados.includes(c) ? "cambiado" : "");
                return (
                  <tr key={v.id}>
                    <td>v{v.numero_version}{v.numero_version === a.numero_version && " (vigente)"}</td>
                    <td className={m("fecha")}>{fecha(v.fecha)}</td>
                    <td className={m("hora_inicio") || m("hora_termino")}>{v.hora_inicio}–{v.hora_termino}</td>
                    <td className={m("tipo_turno_id")}>{v.turno || "—"}</td>
                    <td className={m("ubicacion_id")}>{v.ubicacion || "—"}</td>
                    <td>
                      {v.campos_modificados.length ? v.campos_modificados.map((c) => CAMPOS_VERSION[c]).join(", ") : "Creación"}
                      {v.numero_version > 1 && <span className={`insignia tono-${v.cambio_relevante ? "aviso" : "neutro"}`}>{v.cambio_relevante ? "relevante" : "menor"}</span>}
                      {v.motivo_cambio && v.numero_version > 1 && <div className="sutil">{v.motivo_cambio}</div>}
                    </td>
                    <td>{fechaHora(v.creado_en)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="tarjeta">
        <h2>Comunicaciones</h2>
        {a.notificaciones.length === 0 ? <p className="vacio">Aún no se ha enviado nada.</p> : (
          <table className="tabla">
            <thead><tr><th>#</th><th>Tipo</th><th>Versión</th><th>Canales</th><th>Estado</th><th>Intentos</th><th>Enviada</th><th></th></tr></thead>
            <tbody>
              {a.notificaciones.map((n) => (
                <FilaNotif key={n.id} n={n} abierta={abierta === n.id} onAlternar={() => setAbierta(abierta === n.id ? null : n.id)}
                  onReintentar={async () => { if (await ejecutar(() => api(`/notificaciones/${n.id}/reintentar`, { method: "POST", body: {} }), "Reintento en cola.")) recargar(); }} />
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="tarjeta">
        <h2>Historial de operaciones</h2>
        <ul className="lista linea-tiempo">
          {auditoria?.items.map((r) => (
            <li key={r.id}><span className="sutil">{fechaHora(r.creado_en)}</span> <strong>{r.actor}</strong> {r.accion}</li>
          ))}
        </ul>
      </section>

      {modal === "editar" && <Editar a={a} onCerrar={() => setModal(null)} onListo={() => { setModal(null); recargar(); }} />}
      {modal === "cancelar" && <Cancelar a={a} onCerrar={() => setModal(null)} onListo={() => { setModal(null); recargar(); }} />}
      {modal === "envio" && <EnvioModal asignacionIds={[a.id]} onCerrar={() => setModal(null)} />}
      {modal === "recordatorio" && <EnvioModal asignacionIds={[a.id]} tipoInicial="recordatorio" onCerrar={() => setModal(null)} />}
    </>
  );
}

function FilaNotif({ n, abierta, onAlternar, onReintentar }) {
  return (
    <>
      <tr>
        <td>{n.id}</td>
        <td>{TIPOS_ENVIO[n.tipo]}</td>
        <td>v{n.numero_version}</td>
        <td>{n.plan_canales.map((c) => CANALES[c]).join(" → ")}</td>
        <td><Insignia mapa={ESTADOS_NOTIF} valor={n.estado} />{n.motivo && <div className="sutil">{n.motivo}</div>}</td>
        <td>{n.intentos}</td>
        <td>{n.enviada_en ? `${fechaHora(n.enviada_en)} por ${CANALES[n.canal_entrega]}` : "—"}</td>
        <td>
          <button className="btn-texto" onClick={onAlternar}>{abierta ? "Ocultar" : "Detalle"}</button>
          {["fallida", "revision"].includes(n.estado) && <button className="btn-texto" onClick={onReintentar}>Reintentar</button>}
        </td>
      </tr>
      {abierta && (
        <tr className="detalle">
          <td colSpan={8}>
            <pre className="mensaje">{n.asunto}{"\n\n"}{n.cuerpo}</pre>
            <table className="tabla compacta">
              <thead><tr><th>Intento</th><th>Canal</th><th>Destino</th><th>Resultado</th><th>Proveedor / error</th><th>Hora</th></tr></thead>
              <tbody>
                {n.intentos_detalle.map((i) => (
                  <tr key={i.id}>
                    <td>{i.numero}</td><td>{CANALES[i.canal]}</td><td>{i.destino || "—"}</td>
                    <td><Insignia mapa={RESULTADOS_INTENTO} valor={i.resultado} /></td>
                    <td>{i.id_mensaje_proveedor || [i.codigo_error, i.detalle_error].filter(Boolean).join(": ")}</td>
                    <td>{fechaHora(i.iniciado_en)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </td>
        </tr>
      )}
    </>
  );
}
