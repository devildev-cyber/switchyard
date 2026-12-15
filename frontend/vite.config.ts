/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The production bundle is written into the Python package so the wheel
// can serve it without Node being present at runtime.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../src/switchyard/web/dist",
    emptyOutDir: true,
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
  },
});
