import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the page is served by Vite and talks to the Python server through
// this proxy. In normal use the Python server serves the built page itself.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  // The page is one file served from this computer, so its size costs nothing on a
  // network. This keeps the build from warning about it.
  build: { chunkSizeWarningLimit: 900 },
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
