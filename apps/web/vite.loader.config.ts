import { resolve } from "node:path";
import { defineConfig } from "vite";

// The embed script: one IIFE at dist/widget/widget.js, no imports, no CSS file.
export default defineConfig({
  build: {
    outDir: "dist/widget",
    emptyOutDir: false,
    lib: {
      entry: resolve(import.meta.dirname, "src/widget/loader.ts"),
      formats: ["iife"],
      name: "ProsaWidget",
      fileName: () => "widget.js",
    },
  },
});
