import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { config } from "zod";
import { App } from "@/app/app";
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "@/styles/index.css";

// Zod would try to compile its checks, and the policy of the page refuses it.
config({ jitless: true });

const root = document.getElementById("root");
if (root === null) throw new Error("The page has no root element");

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
