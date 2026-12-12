import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// În docker compose: VITE_API_TARGET=http://api:8000
const apiTarget = process.env.VITE_API_TARGET ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": apiTarget,
      "/media": apiTarget,
    },
  },
});
