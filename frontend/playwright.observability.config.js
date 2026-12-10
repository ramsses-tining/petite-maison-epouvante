import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/observability",
  testMatch: "**/*.spec.js",
  timeout: 90_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.GRAFANA_URL || "http://127.0.0.1:3000",
    ...devices["Desktop Chrome"],
    viewport: { width: 1600, height: 1080 },
    headless: true,
    screenshot: "only-on-failure",
    video: "off",
    trace: "off",
  },
});
