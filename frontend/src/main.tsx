import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { queryClient } from "./api/queries";
import { WorkbenchProvider } from "./state/controller";
import "./styles.css";

const root = document.getElementById("root");
if (root === null) {
  throw new Error("missing #root element");
}
createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <WorkbenchProvider>
        <App />
      </WorkbenchProvider>
    </QueryClientProvider>
  </StrictMode>,
);
