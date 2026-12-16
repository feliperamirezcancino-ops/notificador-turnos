import { useState } from "react";
import { api, sesion } from "../api";

export default function Login({ onIngreso }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [ocupado, setOcupado] = useState(false);

  const ingresar = async (e) => {
    e.preventDefault();
    setOcupado(true);
    setError("");
    try {
      const r = await api("/auth/login", { method: "POST", body: { username, password }, auth: false });
      sesion.guardar(r.token);
      onIngreso(r.usuario);
    } catch (err) {
      setError(err.message);
    } finally {
      setOcupado(false);
    }
  };

  return (
    <div className="login">
      <form onSubmit={ingresar} className="login-caja">
        <div className="marca"><span className="marca-punto" aria-hidden="true" />Notificador</div>
        <p className="descripcion">Asignaciones, avisos y confirmaciones del personal.</p>
        <label className="campo">
          <span className="campo-etiqueta">Usuario</span>
          <input autoFocus autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />
        </label>
        <label className="campo">
          <span className="campo-etiqueta">Contraseña</span>
          <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </label>
        {error && <div className="caja-error">{error}</div>}
        <button className="btn btn-primario" disabled={ocupado}>{ocupado ? "Ingresando…" : "Ingresar"}</button>
      </form>
    </div>
  );
}
