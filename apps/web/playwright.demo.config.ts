import { defineConfig } from "@playwright/test";

/**
 * Records the README demos against running stacks: Prosa (`docker compose up`, Ollama with
 * qwen2.5:7b), Balaio and Vintém. `npm run demo` writes docs/images/demo-widget.gif and
 * demo-console.gif. Needs ffmpeg. Not part of `npm run e2e`. Each demo opens its recorded page with
 * recordingPage() after seeding.
 */
export default defineConfig({
  testDir: "demo",
  testMatch: "*.demo.ts",
  workers: 1,
  reporter: [["list"]],
  // A model turn takes about 15 s on an M-series Mac; each demo has one or two.
  timeout: 300_000,
  use: {
    browserName: "chromium",
    launchOptions: { slowMo: 250 },
  },
});
