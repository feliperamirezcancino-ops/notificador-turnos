import { useState } from "react";
import { api } from "../api";
import { CANALES } from "../textos";
import { Campo, Encabezado, Estado, Modal, Pestanas, SelectCatalogo, useAccion, useDatos } from "../ui";

const ETIQUETAS = {
  tabla_qx_duracion_cirugia_min: "Tabla quirúrgica: duración estimada por cirugía (min)",
  tabla_qx_turno_sin_hora_inicio: "Tabla quirúrgica: inicio de turno sin hora",
  tabla_qx_turno_sin_hora_termino: "Tabla quirúrgica: término de turno sin hora",
  nombre_organizacion: "Nombre de la organización",
  modo_notificacion_cambios: "Aviso de modificaciones",
  campos_relevantes: "Campos que exigen nueva confirmación",
  consentimiento_requerido: "Consentimiento obligatorio por canal",
  recordatorios_automaticos_activos: "Recordatorios automáticos",
  recordatorio_primer_aviso_horas: "Primer recordatorio (horas tras el envío)",
  recordatorio_intervalo_horas: "Intervalo entre recordatorios (horas)",
  recordatorio_maximo: "Máximo de recordatorios por versión",
  alerta_vencimiento_horas: "Alerta de plazo próximo (horas antes del inicio)",
  reintentos_por_canal: "Reintentos por canal ante error transitorio",
  espera_reintento_minutos: "Espera entre reintentos (minutos)",
  dias_vigencia_enlace: "Vigencia del enlace tras el turno (días)",
  respaldo_diario_activo: "Respaldo diario automático",
  respaldos_a_conservar: "Respaldos automáticos a conservar",
};
const CAMPOS_REL = { fecha: "Fecha", hora_inicio: "Hora inicio", hora_termino: "Hora término", tipo_turno_id: "Turno", departamento_id: "Departamento", ubicacion_id: "Lugar", observaciones: "Observaciones" };

function EditorParametro({ p, editable, onGuardar }) {
  const [v, setV] = useState(p.valor);
  const cambiado = JSON.stringify(v) !== JSON.stringify(p.valor);
  let control;
  if (typeof p.valor === "boolean") {
    control = <label className="check"><input type="checkbox" disabled={!editable} checked={v} onChange={(e) => setV(e.target.checked)} /> {v ? "Activado" : "Desactivado"}</label>;
  } else if (p.clave === "modo_notificacion_cambios") {
    control = (
      <select disabled={!editable} value={v} onChange={(e) => setV(e.target.value)}>
        <option value="con_autorizacion">Preparar y esperar autorización</option>
        <option value="automatica">Enviar automáticamente</option>
      </select>
    );
  } else if (p.clave === "campos_relevantes") {
    control = <div className="checks">{Object.entries(CAMPOS_REL).map(([k, t]) => (
      <label key={k} className="check"><input type="checkbox" disabled={!editable} checked={v.includes(k)} onChange={() => setV(v.includes(k) ? v.filter((x) => x !== k) : [...v, k])} /> {t}</label>
    ))}</div>;
  } else if (p.clave === "consentimiento_requerido") {
    control = <div className="checks">{Object.entries(CANALES).map(([k, t]) => (
      <label key={k} className="check"><input type="checkbox" disabled={!editable} checked={!!v[k]} onChange={(e) => setV({ ...v, [k]: e.target.checked })} /> {t}</label>
    ))}</div>;
  } else if (Array.isArray(p.valor)) {
    control = <input disabled={!editable} value={v.join(", ")} onChange={(e) => setV(e.target.value.split(",").map((x) => Number(x.trim())).filter((x) => !Number.isNaN(x)))} />;
  } else if (typeof p.valor === "number") {
    control = <input type="number" min="0" disabled={!editable} value={v} onChange={(e) => setV(Number(e.target.value))} />;
  } else {
    control = <input disabled={!editable} value={v} onChange={(e) => setV(e.target.value)} />;
  }
  return (
    <div className="parametro">
      <div>
        <strong>{ETIQUETAS[p.clave] || p.clave}</strong>
        <p className="sutil">{p.descripcion}</p>
      </div>
      <div className="parametro-control">
        {control}
        {editable && cambiado && <button className="btn btn-primario" onClick={() => onGuardar(p.clave, v)}>Guardar</button>}
      </div>
    </div>
  );
}

function Parametros({ esAdmin }) {
  const { datos, error, cargando, recargar } = useDatos("/configuracion");
  const [ejecutar] = useAccion();
  const guardar = async (clave, valor) => {
    if (await ejecutar(() => api(`/configuracion/${clave}`, { method: "PUT", body: { valor } }), "Parámetro actualizado (queda en el historial).")) recargar();
  };
  return (
    <Estado cargando={cargando} error={error}>
      {datos && (
        <>
          <section className="tarjeta">
            <h2>Sistema</h2>
            <dl className="datos">
              <dt>URL pública del portal</dt><dd>{datos.sistema.url_publica} {datos.sistema.url_publica.includes("localhost") && <span className="insignia tono-aviso">solo accesible en este equipo</span>}</dd>
              <dt>Zona horaria</dt><dd>{datos.sistema.zona_horaria}</dd>
              <dt>Correo</dt><dd>{datos.sistema.email_modo === "smtp" ? (datos.sistema.smtp_configurado ? "SMTP configurado" : "SMTP sin configurar") : "Simulado"}</dd>
              <dt>Canales</dt><dd>{Object.entries(datos.sistema.canales).map(([k, v]) => `${CANALES[k]}: ${v === "CanalSimulado" ? "simulado" : v}`).join(" · ")}</dd>
            </dl>
            <p className="sutil">Estos valores se cambian en el archivo <code>backend/.env</code> y requieren reiniciar el servidor.</p>
          </section>
          <section className="tarjeta">
            <h2>Parámetros operativos</h2>
            {!esAdmin && <p className="caja-aviso">Solo un administrador puede modificar estos parámetros.</p>}
            {datos.parametros.map((p) => <EditorParametro key={p.clave + JSON.stringify(p.valor)} p={p} editable={esAdmin} onGuardar={guardar} />)}
          </section>
        </>
      )}
    </Estado>
  );
}

const CATALOGOS = {
  departamentos: { titulo: "Departamentos", campos: [["nombre", "Nombre"]] },
  ubicaciones: { titulo: "Lugares de trabajo", campos: [["nombre", "Nombre"], ["direccion", "Dirección"], ["departamento_id", "Departamento"]] },
  "tipos-turno": { titulo: "Tipos de turno", campos: [["codigo", "Código"], ["nombre", "Nombre"], ["hora_inicio", "Inicio"], ["hora_termino", "Término"]] },
};

function Catalogo({ nombre }) {
  const def = CATALOGOS[nombre];
  const { datos, error, cargando, recargar } = useDatos(`/catalogos/${nombre}`);
  const { datos: deptos } = useDatos("/catalogos/departamentos");
  const [editando, setEditando] = useState(null);
  const [ejecutar, ocupado] = useAccion();
  const guardar = async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(Object.entries(editando).map(([k, v]) => [k, v === "" ? null : v]));
    const r = await ejecutar(() => api(editando.id ? `/catalogos/${nombre}/${editando.id}` : `/catalogos/${nombre}`, { method: editando.id ? "PUT" : "POST", body }), "Guardado.");
    if (r) { setEditando(null); recargar(); }
  };
  return (
    <section className="tarjeta">
      <div className="fila-titulo"><h2>{def.titulo}</h2><button className="btn" onClick={() => setEditando({ activo: true })}>Agregar</button></div>
      <Estado cargando={cargando} error={error} vacio={datos?.length === 0 && "Sin registros."}>
        <table className="tabla compacta">
          <thead><tr>{def.campos.map(([, t]) => <th key={t}>{t}</th>)}<th>Activo</th><th></th></tr></thead>
          <tbody>
            {datos?.map((x) => (
              <tr key={x.id} className={x.activo ? "" : "fila-apagada"}>
                {def.campos.map(([k]) => <td key={k}>{k === "departamento_id" ? deptos?.find((d) => d.id === x[k])?.nombre || "—" : x[k] ?? "—"}</td>)}
                <td>{x.activo ? "Sí" : "No"}</td>
                <td><button className="btn-texto" onClick={() => setEditando(x)}>Editar</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Estado>
      {editando && (
        <Modal titulo={editando.id ? "Editar" : `Agregar a ${def.titulo.toLowerCase()}`} onCerrar={() => setEditando(null)}>
          <form onSubmit={guardar}>
            {def.campos.map(([k, t]) => (
              <Campo key={k} etiqueta={t}>
                {k === "departamento_id" ? (
                  <SelectCatalogo items={deptos || []} valor={editando[k]} onCambio={(v) => setEditando({ ...editando, [k]: v })} vacio="(ninguno)" />
                ) : (
                  <input type={k.startsWith("hora") ? "time" : "text"} value={editando[k] ?? ""} required={k === "nombre" || k === "codigo"}
                    onChange={(e) => setEditando({ ...editando, [k]: e.target.value })} />
                )}
              </Campo>
            ))}
            <label className="check"><input type="checkbox" checked={editando.activo} onChange={(e) => setEditando({ ...editando, activo: e.target.checked })} /> Activo</label>
            <div className="pie-modal"><button type="button" className="btn" onClick={() => setEditando(null)}>Cancelar</button><button className="btn btn-primario" disabled={ocupado}>Guardar</button></div>
          </form>
        </Modal>
      )}
    </section>
  );
}

function Usuarios() {
  const { datos, error, cargando, recargar } = useDatos("/usuarios");
  const [nuevo, setNuevo] = useState(null);
  const [ejecutar, ocupado] = useAccion();
  return (
    <section className="tarjeta">
      <div className="fila-titulo"><h2>Usuarios</h2><button className="btn" onClick={() => setNuevo({ rol: "encargado" })}>Nuevo usuario</button></div>
      <Estado cargando={cargando} error={error}>
        <table className="tabla compacta">
          <thead><tr><th>Usuario</th><th>Nombre</th><th>Perfil</th><th>Estado</th><th></th></tr></thead>
          <tbody>
            {datos?.map((u) => (
              <tr key={u.id} className={u.activo ? "" : "fila-apagada"}>
                <td>{u.username}</td><td>{u.nombre}</td><td>{u.rol === "admin" ? "Administrador" : "Encargado"}</td><td>{u.activo ? "Activo" : "Desactivado"}</td>
                <td>
                  <button className="btn-texto" disabled={ocupado} onClick={async () => {
                    if (await ejecutar(() => api(`/usuarios/${u.id}`, { method: "PUT", body: { activo: !u.activo } }), "Usuario actualizado.")) recargar();
                  }}>{u.activo ? "Desactivar" : "Activar"}</button>
                  <button className="btn-texto" disabled={ocupado} onClick={async () => {
                    const pw = window.prompt("Nueva contraseña (mínimo 10 caracteres):");
                    if (pw && (await ejecutar(() => api(`/usuarios/${u.id}`, { method: "PUT", body: { password: pw } }), "Contraseña restablecida."))) recargar();
                  }}>Restablecer clave</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Estado>
      {nuevo && (
        <Modal titulo="Nuevo usuario" onCerrar={() => setNuevo(null)}>
          <form onSubmit={async (e) => {
            e.preventDefault();
            if (await ejecutar(() => api("/usuarios", { method: "POST", body: nuevo }), "Usuario creado.")) { setNuevo(null); recargar(); }
          }}>
            <Campo etiqueta="Usuario"><input value={nuevo.username || ""} onChange={(e) => setNuevo({ ...nuevo, username: e.target.value })} required /></Campo>
            <Campo etiqueta="Nombre"><input value={nuevo.nombre || ""} onChange={(e) => setNuevo({ ...nuevo, nombre: e.target.value })} required /></Campo>
            <Campo etiqueta="Perfil">
              <select value={nuevo.rol} onChange={(e) => setNuevo({ ...nuevo, rol: e.target.value })}>
                <option value="encargado">Encargado</option><option value="admin">Administrador</option>
              </select>
            </Campo>
            <Campo etiqueta="Contraseña inicial" ayuda="Mínimo 10 caracteres."><input type="password" value={nuevo.password || ""} onChange={(e) => setNuevo({ ...nuevo, password: e.target.value })} required minLength={10} /></Campo>
            <div className="pie-modal"><button type="button" className="btn" onClick={() => setNuevo(null)}>Cancelar</button><button className="btn btn-primario" disabled={ocupado}>Crear</button></div>
          </form>
        </Modal>
      )}
    </section>
  );
}

function Respaldos() {
  const { datos, error, cargando, recargar } = useDatos("/respaldos");
  const [ejecutar, ocupado] = useAccion();
  return (
    <section className="tarjeta">
      <div className="fila-titulo"><h2>Respaldos</h2>
        <button className="btn" disabled={ocupado} onClick={async () => { if (await ejecutar(() => api("/respaldos", { method: "POST" }), (r) => `Respaldo creado: ${r.archivo}`)) recargar(); }}>Crear respaldo ahora</button>
      </div>
      <p className="sutil">Se guardan en <code>backend/data/respaldos/</code>. Copie periódicamente esa carpeta a otro equipo o a la nube.</p>
      <Estado cargando={cargando} error={error} vacio={datos?.length === 0 && "Aún no hay respaldos."}>
        <ul className="lista">{datos?.map((r) => <li key={r.archivo}><code>{r.archivo}</code><span className="sutil">{(r.bytes / 1024).toFixed(0)} KB</span></li>)}</ul>
      </Estado>
    </section>
  );
}

export default function Configuracion({ usuario }) {
  const esAdmin = usuario.rol === "admin";
  const [vista, setVista] = useState("parametros");
  const opciones = [["parametros", "Parámetros"], ["catalogos", "Catálogos"], ...(esAdmin ? [["usuarios", "Usuarios"], ["respaldos", "Respaldos"]] : [])];
  return (
    <>
      <Encabezado titulo="Configuración" descripcion="Cada cambio queda registrado en el historial con el usuario responsable." />
      <Pestanas valor={vista} onCambio={setVista} opciones={opciones} />
      {vista === "parametros" && <Parametros esAdmin={esAdmin} />}
      {vista === "catalogos" && Object.keys(CATALOGOS).map((c) => <Catalogo key={c} nombre={c} />)}
      {vista === "usuarios" && <Usuarios />}
      {vista === "respaldos" && <Respaldos />}
    </>
  );
}
