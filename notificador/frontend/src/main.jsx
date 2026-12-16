import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { ProveedorAvisos } from "./ui";
import "./styles.css";

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <BrowserRouter>
      <ProveedorAvisos>
        <App />
      </ProveedorAvisos>
    </BrowserRouter>
  </StrictMode>
);
