import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import RouteErrorBoundary from "./components/ui/RouteErrorBoundary";
import { AuthProvider } from "./context/AuthContext";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/animations.css";
import "./styles/layout.css";
import "./styles/stage78.css";
import "./styles/extensions.css";
import "./styles/polish.css";

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <BrowserRouter>
      <RouteErrorBoundary>
        <AuthProvider>
          <App />
        </AuthProvider>
      </RouteErrorBoundary>
    </BrowserRouter>
  </React.StrictMode>
);
