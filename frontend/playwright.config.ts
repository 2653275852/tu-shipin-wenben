import { defineConfig } from "@playwright/test";
import path from "node:path";

const python =
  process.env.E2E_PYTHON ||
  path.resolve(
    "..",
    "backend",
    ".venv",
    process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
  );
export default defineConfig({
  testDir: "./tests",
  testMatch: "**/*.spec.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  outputDir: "test-results",
  use: {
    baseURL: "http://127.0.0.1:8910/console/",
    browserName: "chromium",
    viewport: { width: 1440, height: 1000 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: `"${python}" tests/e2e_backend.py`,
    url: "http://127.0.0.1:8910/health",
    reuseExistingServer: false,
    timeout: 30_000,
  },
});
