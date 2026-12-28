import { mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test as base, type Page } from "@playwright/test";
import { build, preview, resolveConfig } from "vite";

/** Made-up text of the fixtures. None of it can be in the console that people use. */
const MADE_UP = ["INC-024", "fixture-run-1", "fixture-report-1", "fixture-eval-1", "v3.8.0"];

const SCREENS = [
  ["/", "Risk intelligence"],
  ["/playground", "Fraud playground"],
  ["/reviews", "Review queue"],
  ["/models", "Model registry"],
  ["/inference", "Inference lab"],
  ["/monitoring", "Model monitoring"],
  ["/incidents", "Incidents"],
  ["/incidents/INC-024", "Investigation workspace"],
  ["/incidents/INC-023?tab=trace", "Investigation workspace"],
  ["/evaluations", "Evaluation studio"],
  ["/deployments", "Deployment & reliability"],
  ["/deployments?tab=reliability", "Deployment & reliability"],
] as const;

const test = base.extend<object, { design: { address: string; folder: string } }>({
  design: [
    async ({ playwright }, use, { parallelIndex }) => {
      const folder = await mkdtemp(join(tmpdir(), "console-design-"));
      await build({
        mode: "design-fixture",
        logLevel: "error",
        build: { outDir: folder, emptyOutDir: true },
      });
      const server = await preview({
        logLevel: "error",
        build: { outDir: folder },
        preview: { port: 4180 + parallelIndex },
      });
      const address = `http://127.0.0.1:${4180 + parallelIndex}`;
      const request = await playwright.request.newContext();
      expect((await request.get(address)).status()).toBe(200);
      await request.dispose();
      await use({ address, folder });
      await server.close();
      await rm(folder, { recursive: true });
    },
    { scope: "worker", timeout: 120_000 },
  ],
});

// One worker for each size of screen, so that the profile is built once for it.
test.describe.configure({ mode: "default" });

const title = (page: Page, name: string) => page.getByRole("heading", { name, level: 1 });

async function expectAccessible(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([]);
}

async function textOf(folder: string) {
  const names = (await readdir(folder)).filter((name) => name.endsWith(".js"));
  const files = await Promise.all(names.map((name) => readFile(join(folder, name), "utf8")));
  return files.join("\n");
}

// They can run side by side. With one folder, the second server deletes packages that the first one is serving.
test("the development servers of both profiles keep their packages apart", async () => {
  const folderOf = async (mode: string) => (await resolveConfig({ mode }, "serve")).cacheDir;
  expect(await folderOf("design-fixture")).not.toBe(await folderOf("development"));
});

test("the console that people use has none of the made-up data", async ({ design }) => {
  const real = await textOf("dist/assets");
  const profile = await textOf(join(design.folder, "assets"));
  for (const text of MADE_UP) {
    expect(profile).toContain(text);
    expect(real).not.toContain(text);
  }
});

for (const [path, name] of SCREENS) {
  test(`${path} of the design profile fits, is accessible and says what it is`, async ({
    page,
    design,
    viewport,
  }) => {
    const problems: string[] = [];
    page.on("pageerror", (error) => problems.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error") problems.push(message.text());
    });
    page.on("request", (request) => {
      if (!request.url().startsWith(`${design.address}/`)) problems.push(request.url());
    });
    const wide = (viewport?.width ?? 0) >= 1024;
    const sizes = wide
      ? [
          { width: 1440, height: 900 },
          { width: 1280, height: 800 },
        ]
      : [
          { width: 768, height: 1024 },
          { width: 390, height: 844 },
        ];
    await page.emulateMedia({ reducedMotion: "reduce" });
    for (const size of sizes) {
      await page.setViewportSize(size);
      await page.goto(design.address + path);
      await expect(title(page, name)).toBeVisible();
      await expect(page.getByRole("note")).toContainText("nothing was executed");
      await expect(page.getByRole("status").filter({ hasText: /^Loading/ })).toHaveCount(0);
      await expectAccessible(page);
      const extra = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(extra).toBe(0);
    }
    expect(problems).toEqual([]);
  });
}

test("the keyboard chooses a step in the graph, and the trace follows it", async ({
  page,
  design,
}) => {
  await page.goto(`${design.address}/incidents/INC-024`);
  const node = page.getByRole("button", { name: /^Runbook.*Completed$/ });
  await node.focus();
  await page.keyboard.press("Enter");
  await expect(node).toHaveAttribute("aria-pressed", "true");
  await expect(page).toHaveURL(/step=step-runbook/);
  await expect(page.getByRole("button", { name: /Runbook.*431 ms/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.getByRole("region", { name: "Runbook" })).toContainText("Source verified");
});

test("the graph has buttons for its zoom", async ({ page, design }) => {
  await page.goto(`${design.address}/incidents/INC-024`);
  const view = page.getByRole("group", { name: "View of the graph" });
  const zoom = async () => Number.parseInt(await view.getByRole("status").innerText());
  await expect.poll(zoom).not.toBe(100);
  const whole = await zoom();
  await view.getByRole("button", { name: "Zoom in" }).click();
  await expect.poll(zoom).toBeGreaterThan(whole);
  await view.getByRole("button", { name: "Show the whole graph" }).click();
  await expect.poll(zoom).toBe(whole);
});

test("a review is confirmed with the keyboard, and only this tab knows it", async ({
  page,
  design,
}) => {
  await page.goto(`${design.address}/reviews/tx_8f21`);
  await page.getByLabel("Reason of the decision").selectOption({ index: 1 });
  await page.getByRole("button", { name: "Approve" }).press("Enter");
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toBeVisible();
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Confirm in this tab" }).press("Enter");
  await expect(page.getByText("55 waiting", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText("56 waiting", { exact: true })).toBeVisible();
});
