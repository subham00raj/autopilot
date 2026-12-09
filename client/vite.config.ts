import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The FastAPI chatbot API: python -m autopilot.chatbot serve
const API = process.env.AUTOPILOT_API ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Same-origin proxy, so the API needs no CORS setup in development.
    proxy: {
      "/v1": { target: API, changeOrigin: true },
      "/healthz": { target: API, changeOrigin: true },
    },
  },
});
