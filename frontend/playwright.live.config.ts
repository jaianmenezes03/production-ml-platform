import { randomBytes } from "node:crypto";
import { defineConfig, devices } from "@playwright/test";

const { FRAUD_API_PACKAGE, FRAUD_API_DIGEST } = process.env;
if (!FRAUD_API_PACKAGE || !FRAUD_API_DIGEST) {
  throw new Error("Set FRAUD_API_PACKAGE and FRAUD_API_DIGEST, see docs/prediction-api.md");
}

// A new one for each run. The tests look for it in everything that the browser receives.
const key = (process.env["FRAUD_CONSOLE_API_KEY"] ??= randomBytes(32).toString("hex"));

const service = (port: number, settings: Record<string, string> = {}) => ({
  command: "uv run python -m fraud_platform.serving",
  cwd: "..",
  url: `http://127.0.0.1:${port}/readyz`,
  env: {
    FRAUD_API_PACKAGE,
    FRAUD_API_DIGEST,
    FRAUD_API_KEYS: JSON.stringify({ console: key }),
    FRAUD_API_PORT: String(port),
    ...settings,
  },
  reuseExistingServer: false,
});

// Vite refuses a second preview of one folder, in case it was started by mistake. These are meant.
const console = (port: number, api: number, callerKey = key) => ({
  command: `pnpm exec vite preview --bypass-lock --port ${port}`,
  url: `http://127.0.0.1:${port}`,
  env: {
    FRAUD_CONSOLE_API_URL: `http://127.0.0.1:${api}`,
    FRAUD_CONSOLE_API_KEY: callerKey,
  },
  reuseExistingServer: false,
});

// The built page, the real API and the stack that is running. Nothing is replaced.
export default defineConfig({
  testDir: "e2e/live",
  forbidOnly: true,
  retries: 0,
  reporter: "list",
  use: { ...devices["Desktop Chrome"], baseURL: "http://127.0.0.1:4273" },
  webServer: [
    service(8010),
    // The store never answers in one millisecond.
    service(8011, { FRAUD_API_STORE_SECONDS: "0.001" }),
    console(4273, 8010),
    console(4274, 8011),
    console(4275, 8010, "not-the-key-of-any-caller"),
  ],
});
