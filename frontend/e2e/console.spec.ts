import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

/** The built page and the committed file. Nothing is replaced in this group. */
const PAGES = [
  ["/", "Risk intelligence"],
  ["/results", "Final results"],
  ["/results?split=validation", "Final results"],
  ["/models", "Model registry"],
  ["/models/versions", "Model versions"],
  ["/models/promotion", "Promotion evidence"],
  ["/models/versions/1", "Version 1"],
  ["/models/attempts/26c4678e28e047bb87a51d134fdb5b4a", "Promotion attempt 26c4678e"],
  ["/models/attempts/e3c297feb1fe4d2d89e9776cbbf32ee2", "Promotion attempt e3c297fe"],
  ["/models/runs", "Official runs"],
  ["/playground", "Fraud playground"],
  ["/reviews", "Review queue"],
  ["/inference", "Inference lab"],
  ["/deployments", "Deployment & reliability"],
  ["/monitoring", "Model monitoring"],
  ["/incidents", "Incidents"],
  ["/evaluations", "Evaluation studio"],
  ["/models/versions/99", "Version not found"],
  ["/nothing/here", "Page not found"],
] as const;

const title = (page: Page, name: string) => page.getByRole("heading", { name, level: 1 });

async function expectAccessible(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([]);
}

// Only a table can be wider than the screen, and it scrolls in its own area.
const extraWidth = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

// The spacing of WCAG 1.4.12. It also stands for the wider fonts of other systems.
const WIDER_TEXT = "* { letter-spacing: 0.12em !important; word-spacing: 0.16em !important; }";

for (const [path, name] of PAGES) {
  test(`${path} opens by its address, after a refresh, and is accessible`, async ({
    page,
    baseURL,
  }) => {
    const problems: string[] = [];
    page.on("pageerror", (error) => problems.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error") problems.push(message.text());
    });
    page.on("request", (request) => {
      if (!request.url().startsWith(`${baseURL}/`)) problems.push(request.url());
    });
    await page.goto(path);
    await expect(title(page, name)).toBeVisible();
    await page.reload();
    await expect(title(page, name)).toBeVisible();
    await expect(page).toHaveTitle(`${name} · Fraud platform console`);
    await expectAccessible(page);
    expect(await extraWidth(page)).toBe(0);
    await page.addStyleTag({ content: WIDER_TEXT });
    expect(await extraWidth(page)).toBe(0);
    expect(problems).toEqual([]);
  });
}

test("a result is followed back to its gates and its run", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("12,628", { exact: true }).first()).toBeVisible();
  await page.getByRole("link", { name: "Every result" }).click();
  await expect(title(page, "Final results")).toBeVisible();
  await expect(page.locator(".recharts-bar-rectangle")).toHaveCount(11);
  await page.getByRole("link", { name: "Origin of version 1" }).click();
  await expect(title(page, "Version 1")).toBeVisible();
  await expect(page.getByText("fcebf6838ddd4f5abb9b6259e31207e4")).toBeVisible();
  await page.getByRole("link", { name: "26c4678e" }).click();
  await expect(page.getByText("There is no champion to compare with")).toHaveCount(2);
  await page.goBack();
  await expect(title(page, "Version 1")).toBeVisible();
});

test("the keyboard reaches the content and the menu", async ({ page, viewport }) => {
  await page.goto("/models");
  await expect(title(page, "Model registry")).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to the content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();

  if ((viewport?.width ?? 0) < 1024) {
    const open = page.getByRole("button", { name: "Open the menu" });
    await open.press("Enter");
    await expect(page.getByRole("dialog", { name: "Menu" })).toBeVisible();
    await expectAccessible(page);
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(open).toBeFocused();
    await open.press("Enter");
  }
  await page.getByRole("link", { name: /Monitoring/ }).press("Enter");
  await expect(title(page, "Model monitoring")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("the keyboard reads the bars of the chart", async ({ page }) => {
  await page.goto("/results");
  const chart = page.getByRole("application", { name: /Simulated cost by premise on test/ });
  await chart.focus();
  const details = page.locator(".recharts-tooltip-wrapper").getByRole("status");
  await expect(details).toContainText("Baseline");
  await expect(details).toContainText("12,628");
  await expectAccessible(page);
  await page.keyboard.press("ArrowDown");
  await expect(details).toContainText("Missed fraud loses 50%");
  await page.keyboard.press("ArrowRight");
  await expect(details).toContainText("Missed fraud loses 75%");
  await page.keyboard.press("ArrowUp");
  await expect(details).toContainText("Missed fraud loses 50%");
});

test("a wide table scrolls with the keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  await page.goto("/models/runs");
  const area = page.getByRole("region", { name: "Official runs" });
  await area.focus();
  await page.keyboard.press("ArrowRight");
  await expect.poll(() => area.evaluate((element) => element.scrollLeft)).toBeGreaterThan(0);
});

test("the overview is ready in time", async ({ browser, baseURL }) => {
  // About 0.3 seconds on the machine of the README. The best of three, because CI shares its own.
  const LIMIT = 2_000;
  const times: number[] = [];
  for (let load = 0; load < 3; load += 1) {
    const context = await browser.newContext();
    const page = await context.newPage();
    await page.goto(`${baseURL}/`, { waitUntil: "commit" });
    await page.waitForFunction(() => document.querySelector("main dl"), null, { polling: "raf" });
    times.push(await page.evaluate(() => performance.now()));
    await context.close();
  }
  expect(Math.min(...times)).toBeLessThan(LIMIT);
});

/** In the format of `tools/export_releases.py`. The committed file has no release of the champion that went back. */
function rollback() {
  const version = (letter: string, number: number) => ({
    image: `sha256:${letter.repeat(64)}`,
    model_version: number,
    model_digest: letter.repeat(64),
    review_threshold: 0.2,
    decline_threshold: null,
  });
  const [tried, served] = [version("b", 7), version("a", 5)];
  return {
    kind: "fraud-platform-releases",
    schema_version: 2,
    releases: [
      {
        started_at: "2027-01-02T03:04:05Z",
        origin: { kind: "release" },
        id: "1".repeat(32),
        seconds: 95.25,
        commit: "c".repeat(40),
        result: "went_back",
        tried,
        served,
        pods: ["fraud-api-with-a-long-name-one", "fraud-api-with-a-long-name-two"].map((name) => ({
          name,
          version: served,
        })),
        checks: [
          {
            image: tried.image,
            verdict: "bad",
            reason: "10.244.0.9:8000, answer 1 of 40: the thresholds are not the expected ones",
            seconds: 0.5,
            pods: [{ right: 0, tried_again: 0, slowest_milliseconds: 31.4 }],
          },
        ],
        events: [
          { step: "packed", seconds: 20 },
          { step: "answers_wrong", seconds: 61.26 },
          { step: "back", seconds: 94 },
        ],
        failure: { cause: "answers", text: "the thresholds are not the expected ones" },
      },
    ],
  };
}

test("a rollback shows the version that was tried and the one that answers", async ({ page }) => {
  await page.route("**/assets/history-releases-*.json", (route) =>
    route.fulfill({ json: rollback() }),
  );
  await page.goto("/deployments");
  const model = page
    .getByRole("region", { name: "Tried and served, table" })
    .getByRole("row", { name: /^Model Version/ });
  await expect(model.getByRole("cell")).toHaveText(["Version 7", "Version 5"]);
  await expectAccessible(page);
  expect(await extraWidth(page)).toBe(0);
  await page.addStyleTag({ content: WIDER_TEXT });
  expect(await extraWidth(page)).toBe(0);
});

test("the committed releases say that they are tests, and what a wrong setting did", async ({
  page,
}) => {
  // Without the champion, so that a version named anywhere on the page can only come from a test.
  await page.route("**/assets/history-releases-*.json", async (route) => {
    const response = await route.fetch();
    const file = (await response.json()) as { releases: { origin: { kind: string } }[] };
    const releases = file.releases.filter(({ origin }) => origin.kind === "ci_test");
    await route.fulfill({ response, json: { ...file, releases } });
  });
  await page.goto("/deployments");
  await expect(page.getByText("No release of the champion was recorded yet")).toBeVisible();
  const choice = page.getByRole("main").getByRole("combobox");
  const ids = await choice
    .getByRole("option")
    .evaluateAll((options) => options.map((option) => (option as HTMLOptionElement).value));
  expect(ids).not.toHaveLength(0);
  let settings = 0;
  for (const id of ids) {
    await choice.selectOption(id);
    // The page changes after the choice, so the rest waits for the record.
    await expect(page.getByText(id, { exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "This release is a test" })).toBeVisible();
    await expect(page.getByRole("link", { name: /Run of main in CI/ })).toBeVisible();
    await expect(page.getByRole("main")).not.toContainText(/version \d/i);
    expect(await extraWidth(page)).toBe(0);
    if (await page.getByText("A setting of the service").isVisible()) {
      settings += 1;
      await expect(page.getByText(/^FRAUD_API_BURST: /)).toBeVisible();
      await expectAccessible(page);
    }
  }
  expect(settings).toBe(1);
});

test("the committed release of the champion shows the version that its pods said", async ({
  page,
}) => {
  await page.goto("/deployments");
  const reading = page.getByRole("region", { name: "Served at the last reading" });
  await expect(reading).toContainText("Version 1");
  await expect(reading).toContainText("It is not live");
  const choice = page.getByRole("main").getByRole("combobox");
  const champion = choice.getByRole("option").filter({ hasNotText: "CI test" });
  await expect(champion).toHaveCount(1);
  await choice.selectOption(await champion.getAttribute("value"));
  await expect(page.getByRole("region", { name: "This release is a test" })).toHaveCount(0);
  const pods = page.getByRole("region", { name: "Pods at the end, table" });
  await expect(pods.getByRole("cell", { name: "Version 1", exact: true })).toHaveCount(2);
  await expectAccessible(page);
  expect(await extraWidth(page)).toBe(0);
});

/** Failures of the file that the real one does not have. */
test.describe("when the file with the results fails", () => {
  const FILE = "**/assets/history-*.json";

  test("it is missing, and comes back", async ({ page }) => {
    await page.route(FILE, (route) => route.fulfill({ status: 404 }));
    await page.goto("/");
    await expect(page.getByRole("alert")).toContainText("did not load");
    await expectAccessible(page);
    await page.unroute(FILE);
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(title(page, "Risk intelligence")).toBeVisible();
  });

  test("it is damaged", async ({ page }) => {
    await page.route(FILE, (route) => route.fulfill({ body: '{"kind": "fraud-platform-history"' }));
    await page.goto("/models");
    await expect(page.getByRole("alert")).toContainText("damaged");
    await expect(page.getByText("Champion")).toHaveCount(0);
  });

  test("a reload fails, and the page says how old it is", async ({ page }) => {
    await page.goto("/");
    await expect(title(page, "Risk intelligence")).toBeVisible();
    await page.route(FILE, (route) => route.abort());
    await page.getByRole("button", { name: "Reload the recorded results" }).click();
    await expect(page.getByRole("alert")).toContainText("may be out of date");
    await expect(page.getByText("12,628", { exact: true }).first()).toBeVisible();
    await expectAccessible(page);
  });
});
