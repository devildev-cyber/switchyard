import { defineConfig, devices } from "@playwright/test";

// The end-to-end tests start the installed `switchyard` command themselves,
// because the workflow includes restarting the server. See scripts/e2e.sh.
export default defineConfig({
  testDir: "e2e",
  timeout: 180_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["junit", { outputFile: "test-results/e2e-junit.xml" }]],
  use: {
    ...devices["Desktop Chrome"],
    viewport: { width: 1600, height: 950 },
    trace: "retain-on-failure",
    acceptDownloads: true,
  },
});
