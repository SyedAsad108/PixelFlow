import { defineConfig } from "@playwright/test";
const port = Number(process.env.PIXELFLOW_TEST_PORT || "5173");
if (!Number.isInteger(port) || port < 1024 || port > 65535)
  throw Error("Invalid test port");
const baseURL = "http://127.0.0.1:" + port;
export default defineConfig({
  testDir: "tests",
  workers: 1,
  timeout: 45000,
  expect: { timeout: 12000 },
  reporter: "list",
  outputDir: "../artifacts/frontend-tests",
  use: {
    browserName: "chromium",
    channel: process.env.PIXELFLOW_BROWSER || "chrome",
    baseURL,
    viewport: { width: 1440, height: 990 },
  },
  webServer: {
    command: "npm run dev -- --port " + port + " --strictPort",
    url: baseURL,
    reuseExistingServer: !process.env.CI,
    timeout: 90000,
  },
});
