import { defineConfig, devices } from "@playwright/test";

// E2E_BASE_URL = the site to test (the live Vercel URL at phase end, or local dev).
const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:3000";

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL,
    trace: "off",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    // Phone size: the Phase 7 guest flow only, to keep live runs short.
    { name: "phone", use: { ...devices["Pixel 7"] }, testMatch: /phase7-polish\.spec\.ts/ },
  ],
});
