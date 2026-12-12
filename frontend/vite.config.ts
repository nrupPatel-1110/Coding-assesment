import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Django serves the API in development; in production it serves this app too.
    proxy: { "/api": "http://localhost:8000" },
  },
  build: { chunkSizeWarningLimit: 700 },
  test: { environment: "node" },
});
