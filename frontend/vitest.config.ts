import { defineConfig, mergeConfig } from "vitest/config";
import application from "./vite.config.ts";

export default mergeConfig(
  application,
  defineConfig({
    test: {
      environment: "jsdom",
      include: ["src/**/*.test.{ts,tsx}"],
      setupFiles: ["./src/test/setup.ts"],
      testTimeout: 15_000,
      allowOnly: false,
      passWithNoTests: false,
      restoreMocks: true,
      unstubGlobals: true,
    },
  }),
);
