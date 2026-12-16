import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import { fecha, fechaHora } from "../textos";
import { Encabezado, Estado, Pestanas, useAccion, useDatos } from "../ui";

const ESTADO_FILA = { valida: ["Válida", "ok"], advertencia: ["Con aviso", "aviso"], error: ["Error", "error"] };
const ESTADO_IMP = { vista_previa: ["Vista previa", "aviso"], aprobada: ["Aprobada", "ok"], descartada: ["Descartada", "apagado"] };

function Historial() {
  const { datos, error, cargando } = useDatos("/importaciones");
  return (
    <section className="tarjeta">
      <h2>Historial de planillas</h2>
      <Estado cargando={cargando} error={error} vacio={datos?.length === 0 && "Aún no se han importado planillas."}>
        <table className="tabla">
          <thead><tr><th>#</th><th>Archivo</th><th>Subida</th><th>Filas</th><th>Con error</th><th>Asignaciones</th><th>Estado</th></tr></thead>
          <tbody>
            {datos?.map((i) => (
              <tr key={i.id}>
                <td><Link to={`/importar/${i.id}`}>{i.id}</Link></td>
                <td>{i.nombre_archivo}{i.hoja ? ` · ${i.hoja}` : ""}</td>
                <td>{fechaHora(i.creado_en)}</td>
                <td>{i.total_filas}</td>
                <td>{i.filas_con_error}</td>
                <td>{i.asignaciones_creadas}</td>
                <td><span className={`insignia tono-${ESTADO_IMP[i.estado][1]}`}>{ESTADO_IMP[i.estado][0]}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Estado>
    </section>
  );
}

function Subida({ onSubida }) {
  const [archivo, setArchivo] = useState(null);
  const [ejecutar, ocupado] = useAccion();
  const subir = async (e) => {
    e.preventDefault();
    const form = new FormData();
    form.append("archivo", archivo);
    const r = await ejecutar(() => api("/importaciones", { method: "POST", form }), "Planilla cargada. Revise la vista previa.");
    if (r) onSubida(r.importacion.id);
  };
  return (
    <form className="tarjeta subida" onSubmit={subir}>
      <h2>Subir planilla</h2>
      <p className="descripcion">
        Excel (.xlsx) o CSV. Debe traer RUT o identificador del trabajador, fecha, horario (o turno con horario por defecto) y lugar.
        La <strong>tabla quirúrgica</strong> diaria se reconoce sola. Nada se envía al aprobar: los envíos se autorizan aparte.
      </p>
      <div className="fila-form">
        <input type="file" accept=".xlsx,.xlsm,.xls,.csv,.txt" onChange={(e) => setArchivo(e.target.files[0])} required />
        <button className="btn btn-primario" disabled={!archivo || ocupado}>{ocupado ? "Procesando…" : "Cargar y validar"}</button>
      </div>
    </form>
  );
}

const ACCION = { crear: ["Crear", "info"], actualizar: ["Actualizar", "aviso"], sin_cambios: ["Sin cambios", "apagado"] };

function NombresSinAsociar({ id, lista, editable, onGuardado }) {
  const { datos: trabajadores } = useDatos("/trabajadores?activo=true");
  const [eleccion, setEleccion] = useState(() => Object.fromEntries(lista.map((n) => [n.clave, n.sugerido_id || ""])));
  const [ejecutar, ocupado] = useAccion();
  const elegidos = Object.entries(eleccion).filter(([, v]) => v);
  const guardar = async () => {
    const r = await ejecutar(() => api(`/importaciones/${id}/alias`, {
      method: "POST", body: { asociaciones: elegidos.map(([clave, trabajador_id]) => ({ clave, trabajador_id: Number(trabajador_id) })) },
    }), (x) => `Se guardaron ${x.guardados} asociaciones. El sistema las recordará en las próximas tablas.`);
    if (r) onGuardado();
  };
  return (
    <section className="tarjeta caja-aviso">
      <div className="fila-titulo">
        <h2>Nombres sin asociar ({lista.length})</h2>
        {editable && <button className="btn btn-primario" disabled={ocupado || !elegidos.length} onClick={guardar}>Guardar {elegidos.length} asociaciones</button>}
      </div>
      <p className="descripcion">
        Indique qué trabajador es cada nombre de la tabla. Se hace una sola vez: el sistema lo recuerda.
        Las sugerencias vienen marcadas, pero revíselas. Quien quede sin asociar no se importa ni se notifica.
        Si alguien no está registrado, agréguelo en <Link to="/trabajadores">Trabajadores</Link> y vuelva aquí.
      </p>
      <div className="tabla-scroll">
        <table className="tabla compacta">
          <thead><tr><th>Nombre en la tabla</th><th>Fila</th><th>Participa en</th><th>Trabajador</th></tr></thead>
          <tbody>
            {lista.map((n) => (
              <tr key={n.clave}>
                <td><strong>{n.texto}</strong></td>
                <td>{n.fila}</td>
                <td className="sutil">{n.detalle.length} {n.detalle.length === 1 ? "bloque" : "bloques"} · {n.cargos.join(", ")}</td>
                <td>
                  <select disabled={!editable} value={eleccion[n.clave] || ""} onChange={(e) => setEleccion({ ...eleccion, [n.clave]: e.target.value })}>
                    <option value="">— sin asociar —</option>
                    {(trabajadores || []).map((t) => (
                      <option key={t.id} value={t.id}>{t.nombre}{t.id === n.sugerido_id ? " (sugerido)" : ""}</option>
                    ))}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function PanelesTablaQx({ id, qx, editable, onCambio }) {
  if (qx.error) return <div className="caja-error">{qx.error}</div>;
  return (
    <>
      <div className="caja-info">
        Tabla quirúrgica del <strong>{fecha(qx.fecha)}</strong> · {qx.lugar || "lugar no indicado"} · {qx.participaciones} participaciones.
        Se crea <strong>una asignación por persona</strong> con todas sus cirugías del día. Los datos de pacientes
        (nombre, RUT, ficha, diagnóstico) <strong>no se guardan</strong>: solo el procedimiento.
      </div>
      {qx.sin_asociar.length > 0 && <NombresSinAsociar key={qx.sin_asociar.map((n) => n.clave).join()} id={id} lista={qx.sin_asociar} editable={editable} onGuardado={onCambio} />}
      {qx.ya_no_aparecen.length > 0 && (
        <section className="tarjeta caja-aviso">
          <h2>Ya no aparecen en esta tabla ({qx.ya_no_aparecen.length})</h2>
          <p className="descripcion">Tenían asignación de una tabla anterior para este día. No se cancelan solas: revise cada caso.</p>
          <ul>{qx.ya_no_aparecen.map((x) => <li key={x.asignacion_id}><Link to={`/asignaciones/${x.asignacion_id}`}>#{x.asignacion_id}</Link> · {x.trabajador}</li>)}</ul>
        </section>
      )}
      {(qx.avisos.length > 0 || qx.pendientes.length > 0) && (
        <section className="tarjeta">
          <h2>Revisar en la tabla</h2>
          <ul className="mensajes">
            {qx.pendientes.map((p) => <li key={`p${p.fila}`}>Fila {p.fila}: {p.cargo} “{p.texto.toLowerCase()}” en {p.pabellon}. No hay a quién avisar todavía.</li>)}
            {qx.avisos.map((a, i) => <li key={i}>{a}</li>)}
          </ul>
        </section>
      )}
      {qx.no_importado.length > 0 && (
        <details className="tarjeta">
          <summary><strong>Parte final de la tabla, no importada ({qx.no_importado.length} filas)</strong>: turnos de anestesia, recuperación, auxiliares, arco C, etc. Cree esas asignaciones a mano si corresponde.</summary>
          <table className="tabla compacta"><tbody>
            {qx.no_importado.map((x) => <tr key={x.fila}><td>{x.fila}</td><td>{x.texto}</td></tr>)}
          </tbody></table>
        </details>
      )}
    </>
  );
}

function Revision({ id }) {
  const navegar = useNavigate();
  const [filtro, setFiltro] = useState("");
  const { datos, error, cargando, recargar } = useDatos(`/importaciones/${id}`);
  const [mapeo, setMapeo] = useState(null);
  const [ejecutar, ocupado] = useAccion();
  if (!datos) return <Estado cargando={cargando} error={error} />;
  const imp = datos.importacion;
  const editable = imp.estado === "vista_previa";
  const mapeoActual = mapeo || imp.mapeo;
  const res = datos.resumen;
  const faltantes = Object.entries(res.catalogos_faltantes || {}).filter(([, v]) => v.length);
  const filas = datos.filas.filter((f) => !filtro || f.estado === filtro);
  const etiquetasCat = { departamento: "Departamentos", ubicacion: "Lugares", turno: "Turnos" };
  const esTablaQx = imp.mapeo?.formato === "tabla_quirurgica";
  const cuenta = (acc) => datos.filas.filter((f) => f.estado !== "error" && f.datos_interpretados.accion === acc).length;

  const guardarMapeo = async () => {
    const r = await ejecutar(() => api(`/importaciones/${id}/mapeo`, { method: "PUT", body: { mapeo: mapeoActual } }), "Columnas actualizadas y planilla revalidada.");
    if (r) { setMapeo(null); recargar(); }
  };

  return (
    <>
      <Encabezado titulo={`Importación #${imp.id}`} descripcion={`${imp.nombre_archivo} · subida ${fechaHora(imp.creado_en)}`}>
        <Link className="btn" to="/importar">Volver</Link>
        {editable && (
          <>
            <button className="btn" disabled={ocupado} onClick={async () => {
              if (await ejecutar(() => api(`/importaciones/${id}/descartar`, { method: "POST" }), "Importación descartada.")) recargar();
            }}>Descartar</button>
            <button className="btn btn-primario" disabled={ocupado || res.filas_validas === 0} onClick={async () => {
              const texto = esTablaQx
                ? `Se crearán ${cuenta("crear")} asignaciones y se actualizarán ${cuenta("actualizar")} (deberán confirmar de nuevo). Las ${res.filas_con_error} personas con error se omitirán. ¿Continuar?`
                : `Se crearán ${res.filas_validas} asignaciones. Las ${res.filas_con_error} filas con error se omitirán. ¿Continuar?`;
              if (!window.confirm(texto)) return;
              const r = await ejecutar(() => api(`/importaciones/${id}/aprobar`, { method: "POST" }),
                (x) => x.asignaciones_actualizadas !== undefined
                  ? `Se crearon ${x.asignaciones_creadas} y se actualizaron ${x.asignaciones_actualizadas} asignaciones.`
                  : `Se crearon ${x.asignaciones_creadas} asignaciones.`);
              if (r) navegar(`/asignaciones?importacion_id=${id}`);
            }}>Aprobar {res.filas_validas} {esTablaQx ? "personas" : "filas"}</button>
          </>
        )}
        {imp.estado === "aprobada" && <Link className="btn btn-primario" to={`/asignaciones?importacion_id=${id}`}>Ver asignaciones creadas</Link>}
      </Encabezado>

      <div className="indicadores compactos">
        <div className="indicador"><span className="indicador-titulo">{esTablaQx ? "Personas" : "Filas"}</span><span className="indicador-valor">{res.total_filas}</span></div>
        <div className="indicador tono-borde-ok"><span className="indicador-titulo">Válidas</span><span className="indicador-valor">{res.filas_validas}</span></div>
        <div className="indicador tono-borde-aviso"><span className="indicador-titulo">Con aviso</span><span className="indicador-valor">{res.filas_con_advertencia}</span></div>
        <div className="indicador tono-borde-error"><span className="indicador-titulo">Con error (no se importan)</span><span className="indicador-valor">{res.filas_con_error}</span></div>
      </div>
      {res.archivo_ya_importado && (
        <div className="caja-aviso">Este mismo archivo ya fue aprobado en la importación #{res.archivo_ya_importado}. Las filas repetidas aparecerán como duplicadas.</div>
      )}
      {res.error_mapeo && <div className="caja-error">{res.error_mapeo}</div>}

      {esTablaQx && res.tabla_qx && <PanelesTablaQx id={id} qx={res.tabla_qx} editable={editable} onCambio={recargar} />}

      {editable && !esTablaQx && (
        <section className="tarjeta">
          <h2>Asociación de columnas</h2>
          <p className="descripcion">El sistema sugirió esta asociación según los encabezados. Corríjala si es necesario y presione “Revalidar”.</p>
          <div className="grilla-mapeo">
            {Object.entries(datos.campos).map(([campo, etiqueta]) => (
              <label key={campo} className="campo">
                <span className="campo-etiqueta">{etiqueta}</span>
                <select value={mapeoActual[campo] || ""} onChange={(e) => setMapeo({ ...mapeoActual, [campo]: e.target.value || null })}>
                  <option value="">— no usar —</option>
                  {imp.columnas.map((c) => <option key={c} value={c}>{c}</option>)}
                </select>
              </label>
            ))}
          </div>
          <button className="btn" disabled={ocupado} onClick={guardarMapeo}>Revalidar</button>
        </section>
      )}

      {editable && faltantes.length > 0 && (
        <section className="tarjeta caja-aviso">
          <h2>Valores que no existen en los catálogos</h2>
          {faltantes.map(([k, v]) => <p key={k}><strong>{etiquetasCat[k]}:</strong> {v.join(", ")}</p>)}
          <p className="descripcion">Si son correctos, créelos y la planilla se revalidará. Si son errores de tipeo, corrija la planilla y vuelva a subirla.</p>
          <button className="btn" disabled={ocupado} onClick={async () => {
            if (await ejecutar(() => api(`/importaciones/${id}/crear-catalogos`, { method: "POST" }), "Catálogos creados.")) recargar();
          }}>Crear estos valores</button>
        </section>
      )}

      <section className="tarjeta">
        <div className="fila-titulo">
          <h2>Vista previa</h2>
          <Pestanas valor={filtro} onCambio={setFiltro} opciones={[["", "Todas"], ["valida", "Válidas"], ["advertencia", "Con aviso"], ["error", "Con error"]]} />
        </div>
        <div className="tabla-scroll">
          <table className="tabla">
            {esTablaQx
              ? <thead><tr><th>Fila</th><th>Estado</th><th>Nombre en la tabla</th><th>Trabajador</th><th>Horario</th><th>Acción</th><th>Cirugías / turnos</th><th>Observaciones del sistema</th></tr></thead>
              : <thead><tr><th>Fila</th><th>Estado</th><th>Trabajador</th><th>Fecha</th><th>Horario</th><th>Turno</th><th>Lugar</th><th>Observaciones del sistema</th></tr></thead>}
            <tbody>
              {filas.map((f) => {
                const d = f.datos_interpretados;
                if (esTablaQx) return (
                  <tr key={f.id} className={f.estado === "error" ? "fila-error" : ""}>
                    <td>{f.numero_fila}</td>
                    <td><span className={`insignia tono-${ESTADO_FILA[f.estado][1]}`}>{ESTADO_FILA[f.estado][0]}</span></td>
                    <td><strong>{d.alias}</strong></td>
                    <td>{d.trabajador || <span className="sutil">—</span>}</td>
                    <td>{d.hora_inicio}–{d.hora_termino}</td>
                    <td>{f.estado !== "error" && d.accion && <span className={`insignia tono-${ACCION[d.accion][1]}`}>{ACCION[d.accion][0]}</span>}</td>
                    <td><ul className="mensajes">{(d.detalle || []).map((x, i) => <li key={i}>{x}</li>)}</ul></td>
                    <td>
                      {f.mensajes.length ? <ul className="mensajes">{f.mensajes.map((m, i) => <li key={i}>{m}</li>)}</ul> : <span className="sutil">OK</span>}
                      {f.asignacion_id && <Link to={`/asignaciones/${f.asignacion_id}`}>asignación #{f.asignacion_id}</Link>}
                    </td>
                  </tr>
                );
                return (
                  <tr key={f.id} className={f.estado === "error" ? "fila-error" : ""}>
                    <td>{f.numero_fila}</td>
                    <td><span className={`insignia tono-${ESTADO_FILA[f.estado][1]}`}>{ESTADO_FILA[f.estado][0]}</span></td>
                    <td>{d.trabajador || <span className="sutil">{d.rut || d.id_interno || "—"}</span>}</td>
                    <td>{d.fecha ? fecha(d.fecha) : "—"}</td>
                    <td>{d.hora_inicio ? `${d.hora_inicio}–${d.hora_termino}` : "—"}</td>
                    <td>{d.turno || "—"}</td>
                    <td>{d.ubicacion || "—"}</td>
                    <td>
                      {f.mensajes.length ? <ul className="mensajes">{f.mensajes.map((m, i) => <li key={i}>{m}</li>)}</ul> : <span className="sutil">OK</span>}
                      {f.asignacion_id && <Link to={`/asignaciones/${f.asignacion_id}`}>asignación #{f.asignacion_id}</Link>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

export default function Importar() {
  const { id } = useParams();
  const navegar = useNavigate();
  if (id) return <Revision id={id} key={id} />;
  return (
    <>
      <Encabezado titulo="Importar planilla" descripcion="Cargue la planilla de asignaciones, revise la vista previa y apruebe." />
      <Subida onSubida={(nuevo) => navegar(`/importar/${nuevo}`)} />
      <Historial />
    </>
  );
}
