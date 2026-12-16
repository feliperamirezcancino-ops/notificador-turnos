import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { qs } from "../api";
import Filtros from "../Filtros";
import { TIPOS_ALERTA, TIPOS_ENVIO, fechaHora } from "../textos";
import { Encabezado, Estado, useDatos } from "../ui";

function Indicador({ titulo, valor, tono, enlace, nota }) {
  const contenido = (
    <>
      <span className="indicador-titulo">{titulo}</span>
      <span className="indicador-valor">{valor ?? "—"}</span>
      {nota && <span className="indicador-nota">{nota}</span>}
    </>
  );
  return enlace ? (
    <Link to={enlace} className={`indicador tono-borde-${tono || "neutro"}`}>{contenido}</Link>
  ) : (
    <div className={`indicador tono-borde-${tono || "neutro"}`}>{contenido}</div>
  );
}

export default function Dashboard() {
  const [filtros, setFiltros] = useState({});
  const { datos: d, error, cargando, recargar } = useDatos(`/dashboard${qs(filtros)}`);
  useEffect(() => {
    const t = setInterval(recargar, 30000);
    return () => clearInterval(t);
  }, [recargar]);

  return (
    <>
      <Encabezado titulo="Panel" descripcion="Estado de asignaciones, envíos y confirmaciones. Se actualiza cada 30 segundos." />
      <Filtros valor={filtros} onCambio={setFiltros} />
      <Estado cargando={cargando && !d} error={error}>
        {d && (
          <>
            <div className="indicadores">
              <Indicador titulo="Total de asignaciones" valor={d.total_asignaciones} enlace="/asignaciones" />
              <Indicador titulo="Trabajadores notificados" valor={d.trabajadores_notificados} tono="info" />
              <Indicador titulo="Confirmaciones recibidas" valor={d.confirmaciones_recibidas} tono="ok" />
              <Indicador titulo="Pendientes de confirmación" valor={d.pendientes_confirmacion} tono="aviso"
                nota={d.sin_notificar ? `${d.sin_notificar} aún sin notificar` : null} enlace="/seguimiento" />
              <Indicador titulo="Notificaciones fallidas" valor={d.notificaciones_fallidas} tono="error" enlace="/notificaciones" />
              <Indicador titulo="Problemas reportados" valor={d.problemas_reportados} tono="error" enlace="/seguimiento" />
              <Indicador titulo="Vencidas sin confirmar" valor={d.vencidas_sin_confirmar} tono="error" enlace="/seguimiento" />
              <Indicador titulo="Alertas abiertas" valor={d.alertas_abiertas} tono="aviso" enlace="/alertas" />
            </div>

            <div className="columnas">
              <section className="tarjeta">
                <h2>Pendientes de autorización <span className="cuenta">{d.pendientes_autorizacion.length}</span></h2>
                {d.pendientes_autorizacion.length === 0 ? (
                  <p className="vacio">Nada pendiente.</p>
                ) : (
                  <ul className="lista">
                    {d.pendientes_autorizacion.map((e) => (
                      <li key={e.id}>
                        <Link to={`/envios/${e.id}`}>#{e.id} · {TIPOS_ENVIO[e.tipo]}</Link>
                        <span className="sutil">{e.total_items} destinatario(s) · {e.origen === "manual" ? "manual" : "por cambio"}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
              <section className="tarjeta">
                <h2>Próximos envíos programados <span className="cuenta">{d.proximos_envios.length}</span></h2>
                {d.proximos_envios.length === 0 ? (
                  <p className="vacio">No hay envíos programados.</p>
                ) : (
                  <ul className="lista">
                    {d.proximos_envios.map((e) => (
                      <li key={e.id}>
                        <Link to={`/envios/${e.id}`}>#{e.id} · {TIPOS_ENVIO[e.tipo]}</Link>
                        <span className="sutil">{fechaHora(e.programado_para)} · {e.total_items} destinatario(s)</span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>

            <section className="tarjeta">
              <h2>Alertas recientes</h2>
              {d.alertas.length === 0 ? (
                <p className="vacio">Sin alertas abiertas.</p>
              ) : (
                <ul className="lista">
                  {d.alertas.map((a) => (
                    <li key={a.id}>
                      <span className={`insignia tono-${a.severidad === "alta" ? "error" : "aviso"}`}>{TIPOS_ALERTA[a.tipo] || a.tipo}</span>
                      <span>{a.mensaje}</span>
                      {a.asignacion_id && <Link to={`/asignaciones/${a.asignacion_id}`} className="sutil">ver</Link>}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </>
        )}
      </Estado>
    </>
  );
}
