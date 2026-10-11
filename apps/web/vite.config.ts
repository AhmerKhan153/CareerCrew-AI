import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The page calls `/api/...`; the dev server passes that on to the API, so the browser talks
// to one address and the API needs no cross-origin rules.
const API = process.env.API_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: API, changeOrigin: true, rewrite: (path) => path.replace(/^\/api/, "") },
    },
  },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
});
