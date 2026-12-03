import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { mockApi } from "./mock/mockApi";

// Dev server proxies the API so cookies stay same-origin (SameSite=Strict).
// `npm run dev:mock` (mode "mock") serves fictional sample data instead, for frontend work without the backend.
export default defineConfig(({ mode }) => ({
  plugins: [react(), ...(mode === "mock" ? [mockApi()] : [])],
  server: {
    port: 5173,
    proxy: mode === "mock" ? undefined : { "/api": "http://127.0.0.1:8000", "/live": { target: "http://127.0.0.1:8889", rewrite: (p) => p.replace(/^\/live/, "") } },
  },
  build: { outDir: "dist", sourcemap: false },
}));
