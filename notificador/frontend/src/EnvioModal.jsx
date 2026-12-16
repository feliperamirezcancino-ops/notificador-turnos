import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "./api";
import { CANALES, TIPOS_ENVIO } from "./textos";
import { Campo, Modal, useAccion } from "./ui";

// Crea un envío (campaña). Individual: puede autorizarse en el mismo paso. Masivo: queda pendiente de autorización.
export default function EnvioModal({ asignacionIds, filtros, totalFiltrado, tipoInicial = "asignacion", onCerrar, onListo }) {
  const navegar = useNavigate();
  const [tipo, setTipo] = useState(tipoInicial);
  const [modo, setModo] = useState("preferido");
  const [canal, setCanal] = useState("email");
  const [alternativos, setAlternativos] = useState(true);
  const [reenvio, setReenvio] = useState(false);
  const [descripcion, setDescripcion] = useState("");
  const [programar, setProgramar] = useState(false);
  const [cuando, setCuando] = useState("");
  const [ejecutar, ocupado] = useAccion();
  const n = asignacionIds?.length || totalFiltrado || 0;
  const individual = n === 1 && asignacionIds?.length === 1;

  const crear = async (autorizar) => {
    const body = {
      tipo, modo_canal: modo, canal: modo === "canal_especifico" ? canal : null, permitir_alternativos: alternativos,
      es_reenvio: reenvio, descripcion: descripcion || null,
      ...(asignacionIds?.length ? { asignacion_ids: asignacionIds } : { filtros }),
      autorizar_ahora: autorizar,
      programado_para: autorizar && programar && cuando ? cuando : null,
    };
    const r = await ejecutar(() => api("/envios", { method: "POST", body }));
    if (!r) return;
    if (r.excluidas.length) {
      window.alert(`Se excluyeron ${r.excluidas.length} asignación(es):\n` +
        r.excluidas.slice(0, 15).map((x) => `#${x.asignacion_id} ${x.trabajador || ""}: ${x.motivo}`).join("\n"));
    }
    onListo?.(r.envio);
    navegar(`/envios/${r.envio.id}`);
  };

  return (
    <Modal titulo={`Nuevo envío · ${n} asignación(es)`} onCerrar={onCerrar}>
      <Campo etiqueta="Tipo de mensaje">
        <select value={tipo} onChange={(e) => setTipo(e.target.value)}>
          {["asignacion", "recordatorio"].map((t) => <option key={t} value={t}>{TIPOS_ENVIO[t]}</option>)}
        </select>
      </Campo>
      <Campo etiqueta="Canal" ayuda={modo === "todos_los_canales" ? "Se enviará el mismo mensaje por email, WhatsApp y SMS. Úselo solo si es necesario." : "Los canales alternativos solo se usan si el principal falla de forma definitiva."}>
        <select value={modo} onChange={(e) => setModo(e.target.value)}>
          <option value="preferido">Canal preferido de cada trabajador</option>
          <option value="canal_especifico">Un canal específico</option>
          <option value="todos_los_canales">Todos los canales (explícito)</option>
        </select>
      </Campo>
      {modo === "canal_especifico" && (
        <Campo etiqueta="Canal específico">
          <select value={canal} onChange={(e) => setCanal(e.target.value)}>
            {Object.entries(CANALES).map(([k, t]) => <option key={k} value={k}>{t}</option>)}
          </select>
        </Campo>
      )}
      {modo !== "todos_los_canales" && (
        <label className="check"><input type="checkbox" checked={alternativos} onChange={(e) => setAlternativos(e.target.checked)} /> Usar canales alternativos ante fallo definitivo</label>
      )}
      {tipo === "asignacion" && (
        <label className="check"><input type="checkbox" checked={reenvio} onChange={(e) => setReenvio(e.target.checked)} /> Es un reenvío (incluir aunque ya se haya enviado esta versión)</label>
      )}
      <Campo etiqueta="Descripción (opcional)">
        <input value={descripcion} onChange={(e) => setDescripcion(e.target.value)} placeholder="Ej. Turnos semana 51" />
      </Campo>
      {individual && (
        <>
          <label className="check"><input type="checkbox" checked={programar} onChange={(e) => setProgramar(e.target.checked)} /> Programar para más tarde</label>
          {programar && <Campo etiqueta="Fecha y hora de envío"><input type="datetime-local" value={cuando} onChange={(e) => setCuando(e.target.value)} /></Campo>}
        </>
      )}
      <div className="pie-modal">
        {!individual && <p className="sutil">Los envíos a más de una persona quedan pendientes de autorización: podrá revisar destinatarios y luego autorizar o programar.</p>}
        <button className="btn" onClick={onCerrar}>Cancelar</button>
        <button className="btn" disabled={ocupado || n === 0} onClick={() => crear(false)}>Crear (pendiente de autorización)</button>
        {individual && (
          <button className="btn btn-primario" disabled={ocupado || (programar && !cuando)} onClick={() => crear(true)}>
            {programar ? "Crear y programar" : "Crear y enviar ahora"}
          </button>
        )}
      </div>
    </Modal>
  );
}
