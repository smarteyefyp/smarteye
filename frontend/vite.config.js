import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// dev: API on :8000 is proxied; prod: `npm run build` and FastAPI serves dist/ at /
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" } },
});
