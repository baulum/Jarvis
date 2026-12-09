// Entry of the voice pill window (island.html, created by src-tauri/src/island.rs). Own bundle: no 3D, no views.
import "@fontsource-variable/instrument-sans";
import "@fontsource-variable/martian-mono";
import { MotionConfig } from "framer-motion";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../index.css";
import "./island.css";
import { IslandApp } from "./IslandApp";

const root = document.getElementById("root");
if (!root) throw new Error("#root missing");
createRoot(root).render(
  <StrictMode>
    <MotionConfig reducedMotion="user">
      <IslandApp />
    </MotionConfig>
  </StrictMode>,
);
