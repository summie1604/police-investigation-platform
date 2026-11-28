import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server proxies the API so cookies stay same-origin (SameSite=Strict).
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000", "/live": { target: "http://127.0.0.1:8889", rewrite: (p) => p.replace(/^\/live/, "") } } },
  build: { outDir: "dist", sourcemap: false },
});
