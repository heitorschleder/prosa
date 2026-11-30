import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Two pages, served by the agent service: the chat frame the widget loads in an iframe
// (/widget/frame.html) and the operator console (/console/). The loader script is a separate
// build (vite.loader.config.ts) because it runs on the host page and must be one classic script.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "dist",
    assetsDir: "widget/assets",
    rollupOptions: {
      input: {
        frame: resolve(import.meta.dirname, "widget/frame.html"),
        console: resolve(import.meta.dirname, "console/index.html"),
      },
    },
  },
  server: {
    port: 8612,
    proxy: {
      "/widget/api": "http://127.0.0.1:8611",
      "/handoffs": "http://127.0.0.1:8611",
      "/conversations": "http://127.0.0.1:8611",
      "/actions": "http://127.0.0.1:8611",
    },
  },
});
