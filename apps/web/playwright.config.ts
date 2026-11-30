import { defineConfig, devices } from "@playwright/test";

// The agent runs with Postgres in Docker, fake downstreams and a keyword model (services/agent/
// tests/e2e_server.py), serving the built widget and console. The host page is on another origin.
export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  fullyParallel: false,
  workers: 1,
  use: { ...devices["Desktop Chrome"], trace: "retain-on-failure" },
  webServer: [
    {
      command: "uv run python tests/e2e_server.py",
      cwd: "../../services/agent",
      url: "http://127.0.0.1:8699/health",
      timeout: 120_000,
      reuseExistingServer: !process.env.CI,
    },
    {
      command: "python3 -m http.server 8698 --bind 127.0.0.1 --directory e2e/host",
      url: "http://127.0.0.1:8698/",
      reuseExistingServer: !process.env.CI,
    },
  ],
});
