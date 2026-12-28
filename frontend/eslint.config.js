import { readdirSync } from "node:fs";
import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import { defineConfig } from "eslint/config";
import tseslint from "typescript-eslint";

const TESTS = ["src/**/*.test.{ts,tsx}", "src/test/**"];

// With no parent paths, every import between folders goes through "@/" and is seen here.
const parents = { group: ["../*"], message: "Import from another folder with @/." };
const fixtures = { group: ["@/test/*"], message: "Test code never reaches the application." };
const upwards = {
  group: ["@/app/*", "@/routes/*", "@/features/*"],
  message: "Shared code does not know the pages that use it.",
};

/**
 * @param {{ group: string[], message: string }[]} patterns
 * @returns {import("eslint").Linter.RulesRecord}
 */
const restrict = (...patterns) => ({
  "no-restricted-imports": ["error", { patterns: [parents, ...patterns] }],
});

const features = readdirSync(new URL("./src/features", import.meta.url));

/** @type {import("eslint").Linter.Config[]} */
const boundaries = features.flatMap((feature) => {
  const others = {
    group: [
      "@/app/*",
      "@/routes/*",
      ...features.filter((name) => name !== feature).map((name) => `@/features/${name}/*`),
    ],
    message: "A feature never imports another feature or a page.",
  };
  const files = [`src/features/${feature}/**`];
  return [
    { files, ignores: TESTS, rules: restrict(fixtures, others) },
    { files: [`src/features/${feature}/**/*.test.{ts,tsx}`], rules: restrict(others) },
  ];
});

export default defineConfig(
  { ignores: ["dist", "playwright-report", "test-results"] },
  { linterOptions: { reportUnusedDisableDirectives: "error" } },
  js.configs.recommended,
  tseslint.configs.strictTypeChecked,
  tseslint.configs.stylisticTypeChecked,
  {
    languageOptions: {
      parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname },
    },
    rules: {
      ...restrict(),
      "no-console": "error",
      "@typescript-eslint/restrict-template-expressions": ["error", { allowNumber: true }],
    },
  },
  {
    files: ["src/**/*.{ts,tsx}"],
    extends: [reactHooks.configs.flat["recommended-latest"]],
  },
  { files: ["src/**"], ignores: TESTS, rules: restrict(fixtures) },
  {
    files: ["src/api/**", "src/components/**", "src/evidence/**", "src/lib/**"],
    ignores: TESTS,
    rules: restrict(fixtures, upwards),
  },
  ...boundaries,
  {
    files: ["tools/**"],
    languageOptions: { globals: { console: "readonly", process: "readonly" } },
    rules: { "no-console": "off" },
  },
);
