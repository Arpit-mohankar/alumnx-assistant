import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // In development the API runs separately. In production both share one URL.
  server: { proxy: { "/api": process.env.API_URL || "http://127.0.0.1:8000" } },
});
