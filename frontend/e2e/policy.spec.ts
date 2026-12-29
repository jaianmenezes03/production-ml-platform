import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

/** The built page with the policy of the image. The headers of the image are in tests/stack. */
const caddyfile = readFileSync(new URL("../Caddyfile", import.meta.url), "utf8");
const POLICY = /Content-Security-Policy "([^"]+)"/.exec(caddyfile)?.[1];

declare global {
  interface Window {
    refused: string[];
  }
}

const refused = (page: Page) => page.evaluate(() => window.refused);

test.beforeEach(async ({ page }) => {
  if (POLICY === undefined) throw new Error("The Caddyfile has no policy");
  await page.route("**/*", async (route) => {
    if (route.request().resourceType() !== "document") return route.fallback();
    const response = await route.fetch();
    const headers = { ...response.headers(), "content-security-policy": POLICY };
    return route.fulfill({ response, headers });
  });
  await page.addInitScript(() => {
    window.refused = [];
    document.addEventListener("securitypolicyviolation", (event) => {
      window.refused.push(`${event.effectiveDirective} ${event.blockedURI}`);
    });
  });
});

test("the policy refuses a script written in the page", async ({ page }) => {
  await page.goto("/");
  await page.evaluate(() => {
    const script = document.createElement("script");
    script.textContent = "document.body.id = 'changed'";
    document.body.append(script);
  });
  await expect.poll(() => refused(page)).toEqual(["script-src-elem inline"]);
  await expect(page.locator("body")).not.toHaveId("changed");
});

for (const [path, name] of [
  ["/", "Risk intelligence"],
  ["/results", "Final results"],
  ["/models/promotion", "Promotion evidence"],
  ["/models/versions/1", "Version 1"],
  ["/inference", "Inference lab"],
  ["/deployments", "Deployment & reliability"],
] as const) {
  test(`${path} needs nothing that the policy refuses`, async ({ page }) => {
    await page.goto(path);
    await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
    await page.waitForLoadState("networkidle");
    expect(await refused(page)).toEqual([]);
  });
}

test("the chart is drawn with the policy", async ({ page }) => {
  await page.goto("/results");
  await expect(page.locator(".recharts-bar-rectangle")).toHaveCount(11);
  expect(await refused(page)).toEqual([]);
});

test("the page behind an open search does not scroll", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Search pages" }).click();
  await expect(page.getByRole("dialog", { name: "Go to a page" })).toBeVisible();
  await expect(page.locator("body")).toHaveCSS("overflow", "hidden");
  expect(await refused(page)).toEqual([]);
});

test("the playground checks and sends with the policy", async ({ page }) => {
  await page.goto("/playground");
  await page.getByRole("button", { name: "Run prediction" }).click();
  const answer = page.getByRole("region", { name: "Prediction result" });
  await expect(answer).toContainText("The service could not be reached");
  expect(await refused(page)).toEqual([]);
});
