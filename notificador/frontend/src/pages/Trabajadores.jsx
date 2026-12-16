import { useState } from "react";
import { Link } from "react-router-dom";
import { api, qs } from "../api";
import { CANALES, ESTADOS_ASIGNACION, fecha, fechaHora } from "../textos";
import { Campo, Encabezado, Estado, Insignia, Modal, SelectCatalogo, useAccion, useCatalogos, useDatos } from "../ui";

function Formulario({ inicial, onCerrar, onListo }) {
  const { deptos } = useCatalogos();
  const [f, setF] = useState(inicial || { canal_preferido: "email", canales_alternativos: [], activo: true });
  const [ejecutar, ocupado] = useAccion();
  const set = (k) => (v) => setF((x) => ({ ...x, [k]: v }));
  const alternarAlt = (c) => set("canales_alternativos")(f.canales_alternativos.includes(c) ? f.canales_alternativos.filter((x) => x !== c) : [...f.canales_alternativos, c]);
  const guardar = async (e) => {
    e.preventDefault();
    const body = { ...f, departamento_id: f.departamento_id || null };
    const r = await ejecutar(() => api(inicial ? `/trabajadores/${inicial.id}` : "/trabajadores", { method: inicial ? "PUT" : "POST", body }), "Trabajador guardado.");
    if (r) onListo(r);
  };
  return (
    <Modal titulo={inicial ? `Editar ${inicial.nombre}` : "Nuevo trabajador"} onCerrar={onCerrar}>
      <form onSubmit={guardar}>
        <Campo etiqueta="Nombre completo"><input value={f.nombre || ""} onChange={(e) => set("nombre")(e.target.value)} required /></Campo>
        <div className="dos">
          <Campo etiqueta="RUT" ayuda="Se valida el dígito verificador."><input value={f.rut || ""} onChange={(e) => set("rut")(e.target.value)} placeholder="12.345.678-5" /></Campo>
          <Campo etiqueta="Identificador interno"><input value={f.id_interno || ""} onChange={(e) => set("id_interno")(e.target.value)} placeholder="Ficha / código" /></Campo>
        </div>
        <div className="dos">
          <Campo etiqueta="Email"><input type="email" value={f.email || ""} onChange={(e) => set("email")(e.target.value)} /></Campo>
          <Campo etiqueta="Celular (SMS)"><input value={f.telefono || ""} onChange={(e) => set("telefono")(e.target.value)} placeholder="+56 9 1234 5678" /></Campo>
        </div>
        <div className="dos">
          <Campo etiqueta="WhatsApp" ayuda="Si se deja vacío, se usa el celular."><input value={f.whatsapp || ""} onChange={(e) => set("whatsapp")(e.target.value)} /></Campo>
          <Campo etiqueta="Departamento"><SelectCatalogo items={deptos} valor={f.departamento_id} onCambio={set("departamento_id")} vacio="(sin departamento)" /></Campo>
        </div>
        <div className="dos">
          <Campo etiqueta="Canal preferido">
            <select value={f.canal_preferido} onChange={(e) => set("canal_preferido")(e.target.value)}>
              {Object.entries(CANALES).map(([k, t]) => <option key={k} value={k}>{t}</option>)}
            </select>
          </Campo>
          <Campo etiqueta="Canales alternativos (solo ante fallo)">
            <div className="checks">
              {Object.entries(CANALES).filter(([k]) => k !== f.canal_preferido).map(([k, t]) => (
                <label key={k} className="check"><input type="checkbox" checked={f.canales_alternativos.includes(k)} onChange={() => alternarAlt(k)} /> {t}</label>
              ))}
            </div>
          </Campo>
        </div>
        {inicial && <label className="check"><input type="checkbox" checked={f.activo} onChange={(e) => set("activo")(e.target.checked)} /> Activo</label>}
        <div className="pie-modal"><button type="button" className="btn" onClick={onCerrar}>Cancelar</button><button className="btn btn-primario" disabled={ocupado}>Guardar</button></div>
      </form>
    </Modal>
  );
}

function Ficha({ id, onCerrar, onEditar }) {
  const { datos: t, error, cargando, recargar } = useDatos(`/trabajadores/${id}`);
  const [ejecutar, ocupado] = useAccion();
  const [fuente, setFuente] = useState("");
  if (!t) return <Modal titulo="Trabajador" onCerrar={onCerrar}><Estado cargando={cargando} error={error} /></Modal>;
  const consentir = async (canal, otorgado) => {
    if (fuente.trim().length < 3) return window.alert("Indique cómo se obtuvo o revocó el consentimiento (ej. formulario firmado).");
    if (await ejecutar(() => api(`/trabajadores/${id}/consentimientos`, { method: "POST", body: { canal, otorgado, fuente } }), "Consentimiento registrado.")) recargar();
  };
  return (
    <Modal titulo={t.nombre} onCerrar={onCerrar} ancho="820px">
      <dl className="datos">
        <dt>RUT / ID</dt><dd>{t.rut || "—"} · {t.id_interno || "—"}</dd>
        <dt>Contacto</dt><dd>{t.email || "sin email"} · {t.telefono || "sin celular"}{t.whatsapp ? ` · WA ${t.whatsapp}` : ""}</dd>
        <dt>Canal</dt><dd>{CANALES[t.canal_preferido]}{t.canales_alternativos.length ? ` (alternativos: ${t.canales_alternativos.map((c) => CANALES[c]).join(", ")})` : ""}</dd>
      </dl>
      <button className="btn" onClick={onEditar}>Editar datos</button>
      <h3>Consentimiento por canal</h3>
      <table className="tabla compacta">
        <thead><tr><th>Canal</th><th>Estado</th><th>Fuente</th><th></th></tr></thead>
        <tbody>
          {Object.entries(CANALES).map(([c, txt]) => {
            const x = t.consentimientos[c];
            return (
              <tr key={c}>
                <td>{txt}</td>
                <td>{x ? <span className={`insignia tono-${x.otorgado ? "ok" : "error"}`}>{x.otorgado ? "Otorgado" : "Revocado"}</span> : <span className="sutil">Sin registro</span>}</td>
                <td className="sutil">{x ? `${x.fuente} · ${fechaHora(x.registrado_en)}` : "—"}</td>
                <td>
                  <button className="btn-texto" disabled={ocupado} onClick={() => consentir(c, true)}>Otorgar</button>
                  <button className="btn-texto" disabled={ocupado} onClick={() => consentir(c, false)}>Revocar</button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <Campo etiqueta="Fuente del consentimiento" ayuda="Obligatorio para registrar: queda en el historial.">
        <input value={fuente} onChange={(e) => setFuente(e.target.value)} placeholder="Ej. anexo de contrato firmado 01-12-2026" />
      </Campo>
      <h3>Nombres en la tabla quirúrgica</h3>
      {t.alias?.length ? (
        <p>
          {t.alias.map((a) => (
            <span key={a.id} className="insignia tono-apagado" style={{ marginRight: 6 }}>
              {a.texto}{" "}
              <button className="btn-texto" disabled={ocupado} title="Olvidar esta asociación" onClick={async () => {
                if (!window.confirm(`¿Olvidar que “${a.texto}” corresponde a ${t.nombre}? La próxima tabla lo preguntará de nuevo.`)) return;
                if (await ejecutar(() => api(`/trabajadores/${id}/alias/${a.id}`, { method: "DELETE" }), "Asociación eliminada.")) recargar();
              }}>Quitar</button>
            </span>
          ))}
        </p>
      ) : <p className="sutil">Aún no se asocia a ningún nombre de la tabla quirúrgica (se hace al importar la tabla).</p>}
      <h3>Últimas asignaciones</h3>
      {t.asignaciones.length === 0 ? <p className="vacio">Sin asignaciones.</p> : (
        <table className="tabla compacta">
          <tbody>
            {t.asignaciones.slice(0, 15).map((a) => (
              <tr key={a.id}>
                <td><Link to={`/asignaciones/${a.id}`}>#{a.id}</Link></td><td>{fecha(a.v_fecha)}</td><td>{a.v_hora_inicio}–{a.v_hora_termino}</td>
                <td>{a.v_ubicacion}</td><td><Insignia mapa={ESTADOS_ASIGNACION} valor={a.estado} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Modal>
  );
}

function CargaMasiva({ onCerrar, onListo }) {
  const [archivo, setArchivo] = useState(null);
  const [vista, setVista] = useState(null);
  const [ejecutar, ocupado] = useAccion();
  const enviar = async (confirmar) => {
    const form = new FormData();
    form.append("archivo", archivo);
    const r = await ejecutar(() => api(`/trabajadores/carga-masiva${qs({ confirmar })}`, { method: "POST", form }), confirmar ? "Nómina cargada." : null);
    if (r) confirmar ? onListo() : setVista(r);
  };
  const conteo = (a) => vista?.filas.filter((f) => f.accion === a).length || 0;
  return (
    <Modal titulo="Carga masiva de trabajadores" onCerrar={onCerrar} ancho="820px">
      <p className="descripcion">Columnas reconocidas: rut, id, nombre, email, telefono, whatsapp, departamento, canal, consentimiento (si/no). Se crea o actualiza por RUT o ID.</p>
      <div className="fila-form">
        <input type="file" accept=".xlsx,.csv" onChange={(e) => { setArchivo(e.target.files[0]); setVista(null); }} />
        <button className="btn" disabled={!archivo || ocupado} onClick={() => enviar(false)}>Vista previa</button>
      </div>
      {vista && (
        <>
          <p>Crear: <strong>{conteo("crear")}</strong> · Actualizar: <strong>{conteo("actualizar")}</strong> · Con error: <strong>{conteo("error")}</strong></p>
          <div className="tabla-scroll alto-limitado">
            <table className="tabla compacta">
              <tbody>
                {vista.filas.map((f) => (
                  <tr key={f.fila} className={f.accion === "error" ? "fila-error" : ""}>
                    <td>{f.fila}</td><td>{f.nombre}</td><td>{f.accion}</td><td>{f.errores.join(" ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pie-modal">
            <button className="btn btn-primario" disabled={ocupado || conteo("error") === vista.filas.length} onClick={() => enviar(true)}>Confirmar carga (se omiten filas con error)</button>
          </div>
        </>
      )}
    </Modal>
  );
}

export default function Trabajadores() {
  const [q, setQ] = useState("");
  const [modal, setModal] = useState(null);
  const { datos, error, cargando, recargar } = useDatos(`/trabajadores${qs({ q })}`);
  return (
    <>
      <Encabezado titulo="Trabajadores" descripcion="Datos de contacto, canal preferido y consentimientos.">
        <button className="btn" onClick={() => setModal({ tipo: "carga" })}>Carga masiva</button>
        <button className="btn btn-primario" onClick={() => setModal({ tipo: "form" })}>Nuevo trabajador</button>
      </Encabezado>
      <div className="filtros"><input type="search" placeholder="Buscar por nombre, RUT o ID" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      <Estado cargando={cargando && !datos} error={error} vacio={datos?.length === 0 && "No hay trabajadores."}>
        <table className="tabla">
          <thead><tr><th>Nombre</th><th>RUT</th><th>ID</th><th>Departamento</th><th>Canal preferido</th><th>Alternativos</th><th>Estado</th></tr></thead>
          <tbody>
            {datos?.map((t) => (
              <tr key={t.id} className={t.activo ? "" : "fila-apagada"}>
                <td><button className="btn-texto enlace" onClick={() => setModal({ tipo: "ficha", id: t.id })}>{t.nombre}</button></td>
                <td>{t.rut || "—"}</td><td>{t.id_interno || "—"}</td><td>{t.departamento || "—"}</td>
                <td>{CANALES[t.canal_preferido]}</td><td>{t.canales_alternativos.map((c) => CANALES[c]).join(", ") || "—"}</td>
                <td>{t.activo ? "Activo" : "Inactivo"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Estado>
      {modal?.tipo === "form" && <Formulario inicial={modal.inicial} onCerrar={() => setModal(null)} onListo={() => { setModal(null); recargar(); }} />}
      {modal?.tipo === "ficha" && <Ficha id={modal.id} onCerrar={() => setModal(null)}
        onEditar={async () => setModal({ tipo: "form", inicial: await api(`/trabajadores/${modal.id}`) })} />}
      {modal?.tipo === "carga" && <CargaMasiva onCerrar={() => setModal(null)} onListo={() => { setModal(null); recargar(); }} />}
    </>
  );
}
