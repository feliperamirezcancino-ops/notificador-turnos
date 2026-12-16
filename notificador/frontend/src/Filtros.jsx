import { ESTADOS_ASIGNACION } from "./textos";
import { SelectCatalogo, useCatalogos, useDatos } from "./ui";

// Filtros comunes: trabajador, departamento, ubicación, turno, rango de fechas y estado.
export default function Filtros({ valor, onCambio, ocultarEstado = false }) {
  const { deptos, ubicaciones, turnos } = useCatalogos();
  const { datos: trabajadores } = useDatos("/trabajadores?activo=true");
  const set = (k) => (v) => onCambio({ ...valor, [k]: v });
  return (
    <div className="filtros">
      <SelectCatalogo items={trabajadores || []} valor={valor.trabajador_id} onCambio={set("trabajador_id")} vacio="Todos los trabajadores" aria-label="Trabajador" />
      <SelectCatalogo items={deptos} valor={valor.departamento_id} onCambio={set("departamento_id")} vacio="Todos los departamentos" aria-label="Departamento" />
      <SelectCatalogo items={ubicaciones} valor={valor.ubicacion_id} onCambio={set("ubicacion_id")} vacio="Todos los lugares" aria-label="Lugar" />
      <SelectCatalogo items={turnos} valor={valor.tipo_turno_id} onCambio={set("tipo_turno_id")} vacio="Todos los turnos" aria-label="Turno" />
      <input type="date" value={valor.desde || ""} onChange={(e) => set("desde")(e.target.value)} aria-label="Desde" title="Desde" />
      <input type="date" value={valor.hasta || ""} onChange={(e) => set("hasta")(e.target.value)} aria-label="Hasta" title="Hasta" />
      {!ocultarEstado && (
        <select value={valor.estado || ""} onChange={(e) => set("estado")(e.target.value)} aria-label="Estado">
          <option value="">Todos los estados</option>
          {Object.entries(ESTADOS_ASIGNACION).map(([k, [t]]) => (
            <option key={k} value={k}>{t}</option>
          ))}
        </select>
      )}
      {Object.values(valor).some(Boolean) && (
        <button className="btn-texto" onClick={() => onCambio({})}>Limpiar</button>
      )}
    </div>
  );
}
