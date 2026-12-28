import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import type { components } from "@/api/generated/schema";

type Schemas = components["schemas"];

const PREDICTIONS = "**/api/v1/predictions";
const answerPanel = (page: Page) => page.getByRole("region", { name: "Prediction result" });
const send = (page: Page) => page.getByRole("button", { name: "Run prediction" }).click();

async function expectAccessible(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([]);
  const extra = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(extra).toBe(0);
}

/** No service is running in this group, so the proxy of the console really cannot reach one. */
test("a service that is stopped is said on the page, and gives no score", async ({ page }) => {
  await page.goto("/playground");
  await page.getByRole("button", { name: "Check the service" }).click();
  await expect(page.getByText("Service not reached")).toBeVisible();
  await send(page);
  await expect(answerPanel(page)).toContainText("The service could not be reached");
  await expect(answerPanel(page)).not.toContainText("Score");
  await expectAccessible(page);
});

test("wrong fields are marked before sending, and the keyboard goes to the first", async ({
  page,
}) => {
  let requests = 0;
  page.on("request", (request) => {
    if (request.url().includes("/api/")) requests += 1;
  });
  await page.goto("/playground");
  await page.getByLabel("Amount").fill("-1");
  await page.getByLabel("Merchant longitude").fill("");
  await page.getByLabel("Merchant longitude").press("Enter");
  await expect(page.getByLabel("Amount")).toBeFocused();
  await expect(page.getByText("This value is not accepted")).toBeVisible();
  await expect(page.getByText("This field is required")).toBeVisible();
  await expectAccessible(page);
  expect(requests).toBe(0);
});

/** Made-up answers, only for the look of the page. The real service is tested in e2e/live. */
test.describe("with answers from the test", () => {
  const ANSWER: Schemas["PredictionAnswer"] = {
    request_id: "a".repeat(32),
    score: 0.0123,
    decision: "review",
    thresholds: { review: 0.01, decline: null },
    model: { name: "test-model", version: 1, digest: "b".repeat(64) },
    card_known: true,
    latest_known_transaction: "2020-10-02T17:18:16",
  };
  const REFUSAL: Schemas["ErrorAnswer"] = {
    code: "invalid_request",
    message: "The request is not valid",
    request_id: "c".repeat(32),
    fields: [
      { field: "time", problem: "value_error" },
      { field: null, problem: "extra_forbidden" },
    ],
  };

  test("an answer is accessible, with its bodies open", async ({ page }) => {
    await page.route(PREDICTIONS, (route) => route.fulfill({ json: ANSWER }));
    await page.goto("/playground");
    await send(page);
    await expect(answerPanel(page).getByText("Review", { exact: true })).toBeVisible();
    await expect(answerPanel(page)).toContainText("2020-10-02 17:18:16");
    // On a phone it is below the form.
    await expect(answerPanel(page).getByText("0.0123", { exact: true })).toBeInViewport();
    await page.getByText("Request body").click();
    await page.getByText("Response body").click();
    await expect(page.getByRole("region", { name: "Response body" })).toContainText("test-model");
    await expectAccessible(page);
  });

  test("a refusal is accessible, and marks its field", async ({ page }) => {
    await page.route(PREDICTIONS, (route) => route.fulfill({ status: 422, json: REFUSAL }));
    await page.goto("/playground");
    await send(page);
    await expect(answerPanel(page)).toContainText("422 invalid_request");
    await expect(page.getByLabel("Time")).toBeFocused();
    await expectAccessible(page);
  });

  test("a request that is waiting can be cancelled", async ({ page }) => {
    await page.route(PREDICTIONS, () => undefined);
    await page.goto("/playground");
    await send(page);
    await expect(page.getByRole("button", { name: "Waiting for the service" })).toBeDisabled();
    await expectAccessible(page);
    await page.getByRole("button", { name: "Cancel" }).click();
    await expect(answerPanel(page)).toContainText("The request was cancelled");
    await expectAccessible(page);
  });
});
