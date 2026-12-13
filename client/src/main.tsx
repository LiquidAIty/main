// Entity: Application Startup
// Relationship: This file installs global browser crash hooks and mounts the root React application inside its top-level recovery boundary.
// Entity: Application Shell
// Relationship: Verifies workspace access before mounting the Project and routes signed-out visitors to the product login.

import React from "react";
import { createRoot } from "react-dom/client";
// Case-exact import: on the case-insensitive Windows FS a "./app" import
// resolves but makes tsc treat app.tsx/App.tsx as two files (TS1149).
import App from "./App";
import { BrowserRouter } from "react-router-dom";
import Login from "./pages/login";
import { checkJoomlaSession } from "./features/hermes/hermesHost";
import { GraphPaperBackground } from "./components/graph/GraphCanvasChrome";
import { graphControlButtonStyle, graphGlassCardStyle } from "./components/graph/graphVisualTokens";
import FrontendCrashBoundary from "./components/diagnostics/FrontendCrashBoundary";
import { installGlobalFrontendCrashHooks } from "./lib/frontendCrashDiagnostics";
import "./styles.css";

installGlobalFrontendCrashHooks();

const el = document.getElementById("root");
if (!el) throw new Error("missing #root");
const root = createRoot(el);
const mount = () => root.render(
  <React.StrictMode>
    <FrontendCrashBoundary scopeLabel="AppRoot">
      <App />
    </FrontendCrashBoundary>
  </React.StrictMode>
);

async function openWorkspace() {
  const state = await checkJoomlaSession(location.origin);
  const here = location.pathname === "/tradingui" ? "/tradingui" : "/agentbuilder";
  const destination = here + location.search + location.hash;
  if (state === "ready") {
    if (location.pathname === "/" || location.pathname === "/login") history.replaceState(null, "", destination);
    mount();
    return;
  }
  if (state === "login") {
    if (location.pathname !== "/login") history.replaceState({ destination }, "", "/login" + location.search);
    const back = history.state?.destination;
    const target = typeof back === "string" && /^\/(?:agentbuilder|tradingui)(?:[?#]|$)/.test(back) ? back : destination;
    root.render(<BrowserRouter><Login workspaceDestination={target} /></BrowserRouter>);
    return;
  }
  const messages = {
    launch: "Open this Project in the tab where you signed in on this computer.",
    blocked: "This connection does not have access to the workspace.",
    unavailable: "The workspace is temporarily unavailable. Retry to open this Project.",
  };
  const action = graphControlButtonStyle({ width: "auto", padding: "0 18px", borderRadius: 18, fontSize: 15 });
  root.render(
    <main className="relative grid h-full place-items-center overflow-auto p-5">
      <GraphPaperBackground />
      <section className="relative max-w-md space-y-4 p-6" style={graphGlassCardStyle()}>
        <h1 className="text-xl font-medium">LiquidAIty</h1>
        <p role="status">{messages[state]}</p>
        {state === "unavailable" && (
          <button style={action} onClick={async event => {
            const button = event.currentTarget;
            button.disabled = true;
            try { await openWorkspace(); } finally { button.disabled = false; }
          }}>Retry</button>
        )}
      </section>
    </main>
  );
}

if (import.meta.env.MODE === "joomla") void openWorkspace();
else mount();
