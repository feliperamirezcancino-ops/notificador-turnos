import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../api";
import { fechaHora } from "../textos";

// Portal del trabajador: pensado para abrirse desde el celular, sin cuenta ni contraseña.
export default function Portal() {
  const { token } = useParams();
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [respuesta, setRespuesta] = useState(null);
  const [reportando, setReportando] = useState(false);
  const [mensaje, setMensaje] = useState("");
  const [ocupado, setOcupado] = useState(false);

  useEffect(() => {
    api(`/portal/${token}`, { auth: false }).then(setD).catch((e) => setError(e.message));
  }, [token]);

  const accion = async (tipo) => {
    setOcupado(true);
    try {
      const r = await api(`/portal/${token}/accion`, { method: "POST", auth: false, body: { accion: tipo, version: d.version, mensaje: tipo === "reportar_problema" ? mensaje : null } });
      setRespuesta(r);
      setD(r.asignacion);
      setReportando(false);
    } catch (e) {
      setRespuesta({ resultado: "error", mensaje: e.message });
    } finally {
      setOcupado(false);
    }
  };

  if (error) return <div className="portal"><div className="portal-caja"><h1>No pudimos abrir tu asignación</h1><p>{error}</p></div></div>;
  if (!d) return <div className="portal"><div className="portal-caja">Cargando…</div></div>;

  const confirmada = d.respuesta_vigente?.accion === "confirmar";
  return (
    <div className="portal">
      <div className="portal-caja">
        <p className="portal-org">{d.organizacion}</p>
        <h1>Hola {d.trabajador}</h1>

        {d.cancelada && <div className="portal-aviso error">Esta asignación fue <strong>cancelada</strong>. No debes presentarte a este turno.</div>}
        {!d.cancelada && d.modificada_desde_aviso && (
          <div className="portal-aviso">Esta asignación <strong>cambió</strong> después del mensaje que recibiste{d.campos_cambiados.length ? ` (${d.campos_cambiados.join(", ")})` : ""}. Revisa la versión actual.</div>
        )}

        <dl className="portal-datos">
          <dt>Fecha</dt><dd className="grande">{d.fecha_texto}</dd>
          <dt>Horario</dt><dd className="grande">{d.hora_inicio} a {d.hora_termino}</dd>
          {d.turno && <><dt>Turno</dt><dd>{d.turno}</dd></>}
          {d.departamento && <><dt>Departamento</dt><dd>{d.departamento}</dd></>}
          <dt>Lugar</dt><dd>{d.lugar || "—"}{d.direccion && <span className="sutil"><br />{d.direccion}</span>}</dd>
          {d.observaciones && <><dt>Observaciones</dt><dd className="multilinea">{d.observaciones}</dd></>}
        </dl>

        {respuesta && <div className={`portal-aviso ${respuesta.resultado === "registrada" ? "ok" : "error"}`}>{respuesta.mensaje}</div>}

        {confirmada && !respuesta && (
          <div className="portal-aviso ok">Ya confirmaste esta asignación el {fechaHora(d.respuesta_vigente.fecha)}.</div>
        )}
        {d.respuesta_vigente?.accion === "reportar_problema" && !respuesta && (
          <div className="portal-aviso">Informaste un problema el {fechaHora(d.respuesta_vigente.fecha)}. El encargado lo revisará.</div>
        )}

        {d.puede_responder && !confirmada && !reportando && (
          <div className="portal-acciones">
            <button className="btn btn-primario grande" disabled={ocupado} onClick={() => accion("confirmar")}>Confirmo que recibí y revisé mi asignación</button>
            <button className="btn grande" disabled={ocupado} onClick={() => setReportando(true)}>Tengo un problema con esta asignación</button>
            <p className="sutil">Plazo para confirmar: {fechaHora(d.plazo_confirmacion)} (inicio del turno).</p>
          </div>
        )}
        {reportando && (
          <div className="portal-acciones">
            <label className="campo">
              <span className="campo-etiqueta">Cuéntanos el problema</span>
              <textarea rows={4} value={mensaje} onChange={(e) => setMensaje(e.target.value)} maxLength={2000} autoFocus />
            </label>
            <button className="btn btn-primario grande" disabled={ocupado || !mensaje.trim()} onClick={() => accion("reportar_problema")}>Enviar al encargado</button>
            <button className="btn-texto" onClick={() => setReportando(false)}>Volver</button>
          </div>
        )}
        {!d.puede_responder && !d.cancelada && !confirmada && (
          <div className="portal-aviso">El plazo para responder terminó con el inicio del turno. Si necesitas algo, comunícate con el encargado.</div>
        )}
      </div>
    </div>
  );
}
