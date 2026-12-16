import { useState } from "react";
import { Link } from "react-router-dom";
import { api, qs } from "../api";
import { TIPOS_ALERTA, fechaHora } from "../textos";
import { Campo, Encabezado, Estado, Modal, Pestanas, useAccion, useDatos } from "../ui";

export default function Alertas() {
  const [abiertas, setAbiertas] = useState("1");
  const [resolver, setResolver] = useState(null);
  const [nota, setNota] = useState("");
  const { datos, error, cargando, recargar } = useDatos(`/alertas${qs({ abiertas: abiertas === "1" })}`);
  const [ejecutar, ocupado] = useAccion();
  return (
    <>
      <Encabezado titulo="Alertas" descripcion="Plazos por vencer, turnos sin confirmar, fallos de envío y problemas informados por los trabajadores." />
      <Pestanas valor={abiertas} onCambio={setAbiertas} opciones={[["1", "Abiertas"], ["0", "Todas"]]} />
      <Estado cargando={cargando} error={error} vacio={datos?.length === 0 && "No hay alertas."}>
        <table className="tabla">
          <thead><tr><th>Fecha</th><th>Tipo</th><th>Detalle</th><th>Asignación</th><th>Resolución</th></tr></thead>
          <tbody>
            {datos?.map((a) => (
              <tr key={a.id} className={a.resuelta_en ? "fila-apagada" : ""}>
                <td>{fechaHora(a.creado_en)}</td>
                <td><span className={`insignia tono-${a.severidad === "alta" ? "error" : "aviso"}`}>{TIPOS_ALERTA[a.tipo] || a.tipo}</span></td>
                <td>{a.mensaje}</td>
                <td>{a.asignacion_id ? <Link to={`/asignaciones/${a.asignacion_id}`}>#{a.asignacion_id}</Link> : "—"}</td>
                <td>{a.resuelta_en ? <span className="sutil">{fechaHora(a.resuelta_en)} · {a.nota_resolucion}</span>
                  : <button className="btn-texto" onClick={() => { setResolver(a); setNota(""); }}>Marcar gestionada</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Estado>
      {resolver && (
        <Modal titulo="Registrar gestión" onCerrar={() => setResolver(null)}>
          <p>{resolver.mensaje}</p>
          <Campo etiqueta="¿Qué se hizo?" ayuda="Ej. se llamó por teléfono y confirmó; se reasignó el turno.">
            <textarea rows={3} value={nota} onChange={(e) => setNota(e.target.value)} autoFocus />
          </Campo>
          <div className="pie-modal">
            <button className="btn" onClick={() => setResolver(null)}>Volver</button>
            <button className="btn btn-primario" disabled={ocupado || nota.trim().length < 3} onClick={async () => {
              if (await ejecutar(() => api(`/alertas/${resolver.id}/resolver`, { method: "POST", body: { nota } }), "Gestión registrada.")) { setResolver(null); recargar(); }
            }}>Guardar</button>
          </div>
        </Modal>
      )}
    </>
  );
}
