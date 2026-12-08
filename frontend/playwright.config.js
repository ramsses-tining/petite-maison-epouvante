import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/e2e",
  testMatch: "**/*.spec.js",
  globalSetup: "./tests/e2e/global-setup.js",
  timeout: 60_000,
  expect: {
    timeout: 15_000,
  },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [
    ["list"],
    ["html", { outputFolder: "playwright-report", open: "never" }],
  ],
  use: {
    baseURL: process.env.E2E_BASE_URL || process.env.FRONTEND_PUBLIC_URL || "http://localhost:5173",
    ...devices["Desktop Chrome"],
    headless: true,
    screenshot: "only-on-failure",
    video: "off",
    // Les traces navigateur peuvent contenir des données d'authentification.
    // On les désactive pour ne jamais archiver de cookies ou de jetons.
    trace: "off",
  },
});
