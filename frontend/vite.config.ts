import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  base: "/console/",
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/v1": { target: "http://127.0.0.1:8000" },
      "/health": { target: "http://127.0.0.1:8000" },
      "/docs": { target: "http://127.0.0.1:8000" },
      "/openapi.json": { target: "http://127.0.0.1:8000" },
    },
  },
});
