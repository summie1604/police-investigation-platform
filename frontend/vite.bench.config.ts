// Benchmark-only dev server: the same frontend, proxied to the benchmark API on :8100 (pip_bench). Port 5174.
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: { port: 5174, strictPort: true, proxy: { "/api": "http://127.0.0.1:8100" } },
});
