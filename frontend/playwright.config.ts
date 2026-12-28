import { defineConfig, devices } from "@playwright/test";

const address = "http://127.0.0.1:4173";

// The built page, with the committed file and without any other service.
export default defineConfig({
  testDir: "e2e",
  // They need the API, see playwright.live.config.ts.
  testIgnore: "live/**",
  fullyParallel: true,
  forbidOnly: true,
  retries: 0,
  reporter: "list",
  use: { baseURL: address, trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    {
      name: "phone",
      use: { ...devices["Desktop Chrome"], viewport: { width: 360, height: 740 }, hasTouch: true },
    },
  ],
  webServer: {
    command: "pnpm preview",
    url: address,
    // Nothing listens there, also when the API is running on this machine.
    env: { FRAUD_CONSOLE_API_URL: "http://127.0.0.1:9" },
    reuseExistingServer: false,
  },
});
