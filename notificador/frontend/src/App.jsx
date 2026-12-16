import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api, sesion } from "./api";
import { useDatos } from "./ui";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import Trabajadores from "./pages/Trabajadores";
import Importar from "./pages/Importar";
import Asignaciones from "./pages/Asignaciones";
import AsignacionDetalle from "./pages/AsignacionDetalle";
import Envios from "./pages/Envios";
import Seguimiento from "./pages/Seguimiento";
import Notificaciones from "./pages/Notificaciones";
import Alertas from "./pages/Alertas";
import Auditoria from "./pages/Auditoria";
import Configuracion from "./pages/Configuracion";
import Portal from "./pages/Portal";

const MENU = [
  ["/", "Panel"],
  ["/importar", "Importar planilla"],
  ["/asignaciones", "Asignaciones"],
  ["/envios", "Envíos"],
  ["/seguimiento", "Seguimiento"],
  ["/alertas", "Alertas"],
  ["/notificaciones", "Notificaciones"],
  ["/trabajadores", "Trabajadores"],
  ["/auditoria", "Historial"],
  ["/configuracion", "Configuración"],
];

function Contador({ ruta }) {
  // Número de alertas abiertas junto al menú (se refresca cada minuto).
  const { datos, recargar } = useDatos(ruta);
  useEffect(() => {
    const t = setInterval(recargar, 60000);
    return () => clearInterval(t);
  }, [recargar]);
  const n = Array.isArray(datos) ? datos.length : 0;
  return n ? <span className="contador">{n}</span> : null;
}

export default function App() {
  const loc = useLocation();
  const [usuario, setUsuario] = useState(null);
  const [verificando, setVerificando] = useState(!!sesion.token());

  useEffect(() => {
    const salir = () => setUsuario(null);
    window.addEventListener("sesion-expirada", salir);
    if (sesion.token()) {
      api("/auth/yo")
        .then(setUsuario)
        .catch(() => setUsuario(null))
        .finally(() => setVerificando(false));
    }
    return () => window.removeEventListener("sesion-expirada", salir);
  }, []);

  // El portal del trabajador es público y no usa el layout administrativo.
  if (loc.pathname.startsWith("/p/")) {
    return (
      <Routes>
        <Route path="/p/:token" element={<Portal />} />
      </Routes>
    );
  }
  if (verificando) return <div className="cargando pantalla">Cargando…</div>;
  if (!usuario) return <Login onIngreso={setUsuario} />;

  return (
    <div className="layout">
      <aside className="lateral">
        <div className="marca">
          <span className="marca-punto" aria-hidden="true" />
          Notificador
        </div>
        <nav>
          {MENU.map(([ruta, texto]) => (
            <NavLink key={ruta} to={ruta} end={ruta === "/"}>
              {texto}
              {ruta === "/alertas" && <Contador ruta="/alertas" />}
            </NavLink>
          ))}
        </nav>
        <div className="usuario">
          <div>
            <strong>{usuario.nombre}</strong>
            <span>{usuario.rol === "admin" ? "Administrador" : "Encargado"}</span>
          </div>
          <button
            className="btn-texto"
            onClick={() => {
              sesion.cerrar();
              setUsuario(null);
            }}
          >
            Salir
          </button>
        </div>
      </aside>
      <main className="contenido">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/importar" element={<Importar />} />
          <Route path="/importar/:id" element={<Importar />} />
          <Route path="/asignaciones" element={<Asignaciones />} />
          <Route path="/asignaciones/:id" element={<AsignacionDetalle />} />
          <Route path="/envios" element={<Envios />} />
          <Route path="/envios/:id" element={<Envios />} />
          <Route path="/seguimiento" element={<Seguimiento />} />
          <Route path="/alertas" element={<Alertas />} />
          <Route path="/notificaciones" element={<Notificaciones />} />
          <Route path="/trabajadores" element={<Trabajadores />} />
          <Route path="/auditoria" element={<Auditoria />} />
          <Route path="/configuracion" element={<Configuracion usuario={usuario} />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </main>
    </div>
  );
}
