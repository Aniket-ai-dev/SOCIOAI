import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import SocioAIApp from "./app/App";
import "./index.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <SocioAIApp />
  </StrictMode>,
);
