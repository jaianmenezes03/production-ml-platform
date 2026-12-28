import { expect, test, type Page, type Response } from "@playwright/test";
import type { components } from "@/api/generated/schema";

type Answer = components["schemas"]["PredictionAnswer"];
type Refusal = components["schemas"]["ErrorAnswer"];

const LATE_STORE = "http://127.0.0.1:4274";
const WRONG_KEY = "http://127.0.0.1:4275";

const SCORE = "Score, on simulated data";

const answerPanel = (page: Page) => page.getByRole("region", { name: "Prediction result" });
const value = (page: Page, label: string) =>
  answerPanel(page).locator("dl > div").filter({ hasText: label }).locator("dd");

async function send(page: Page): Promise<Response> {
  const response = page.waitForResponse("**/api/v1/predictions");
  await page.getByRole("button", { name: "Run prediction" }).click();
  return response;
}

async function expectRefusal(page: Page, response: Response, status: number, code: string) {
  const refusal = (await response.json()) as Refusal;
  expect([response.status(), refusal.code]).toEqual([status, code]);
  await expect(answerPanel(page)).toContainText(`${status} ${code}`);
  await expect(answerPanel(page)).toContainText(refusal.message);
  await expect(answerPanel(page)).toContainText(refusal.request_id);
  await expect(value(page, SCORE)).toHaveCount(0);
}

for (const [example, known] of [
  ["Groceries at noon", false],
  ["Online purchase at night", false],
  ["Card with history", true],
] as const) {
  test(`${example}, the page shows exactly what the service answered`, async ({ page }) => {
    await page.goto("/playground");
    await page.getByLabel("Scenario preset").selectOption(example);
    const response = await send(page);
    expect(response.status()).toBe(200);
    const answer = (await response.json()) as Answer;
    expect(answer.card_known).toBe(known);
    expect(answer.model.digest).toBe(process.env["FRAUD_API_DIGEST"]);

    const shown = Number(await value(page, SCORE).textContent());
    expect(shown).toBe(answer.score);
    await expect(value(page, "Decision")).toHaveText(new RegExp(`^${answer.decision}$`, "i"));
    await expect(value(page, "Version that answered")).toContainText(
      `${answer.model.name} ${answer.model.version}`,
    );
    await expect(value(page, "Request id")).toHaveText(answer.request_id);
    await expect(value(page, "Digest of the files")).toHaveText(answer.model.digest);
    await expect(value(page, "Latest known transaction")).toHaveText(
      answer.latest_known_transaction?.replace("T", " ") ?? "None",
    );
    await expect(value(page, "Review from")).toHaveText(String(answer.thresholds.review ?? "Off"));
    await expect(value(page, "Decline from")).toHaveText(
      String(answer.thresholds.decline ?? "Off"),
    );
  });
}

test("a day that does not exist is refused by the service, in its field", async ({ page }) => {
  await page.goto("/playground");
  const time = page.getByLabel("Time");
  await time.fill("2020-02-31T12:00:00");
  await expectRefusal(page, await send(page), 422, "invalid_request");
  await expect(time).toBeFocused();
  await expect(time).toHaveAccessibleDescription(/The service refused it/);
  await time.fill("2020-02-28T12:00:00");
  expect((await send(page)).status()).toBe(200);
  await expect(value(page, SCORE)).toHaveCount(1);
});

test("a transaction before the history is a conflict", async ({ page }) => {
  await page.goto("/playground");
  await page.getByLabel("Scenario preset").selectOption("Older than the history");
  await expectRefusal(page, await send(page), 409, "history_conflict");
});

test("a store that is late gives an error and no score", async ({ page }) => {
  await page.goto(`${LATE_STORE}/playground`);
  await expectRefusal(page, await send(page), 503, "store_unavailable");
});

test("a console with another key is refused", async ({ page }) => {
  await page.goto(`${WRONG_KEY}/playground`);
  await expectRefusal(page, await send(page), 401, "unauthorized");
});

test("the check says that the model is ready", async ({ page }) => {
  await page.goto("/playground");
  await page.getByRole("button", { name: "Check the service" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Model ready" })).toContainText("UTC");
});

test("the key never reaches the browser, and another site cannot use it", async ({ page }) => {
  const key = process.env["FRAUD_CONSOLE_API_KEY"] ?? "";
  expect(key).toHaveLength(64);
  const received: Promise<string>[] = [];
  const keep = (response: Response) => {
    received.push(response.text().then((text) => text + JSON.stringify(response.headers())));
  };
  page.on("response", keep);
  await page.goto("/playground");
  const response = await send(page);
  expect(response.status()).toBe(200);
  expect(await response.request().allHeaders()).not.toHaveProperty("x-api-key");
  page.off("response", keep);
  const texts = await Promise.all(received);
  expect(texts.length).toBeGreaterThan(5);
  expect(texts.filter((text) => text.includes(key))).toEqual([]);

  // Same body, from another origin. The browser hides the answer, so the status is read here.
  await page.goto(LATE_STORE);
  const refused = page.waitForResponse("http://127.0.0.1:4273/api/v1/predictions");
  await page.evaluate(async (body) => {
    await fetch("http://127.0.0.1:4273/api/v1/predictions", {
      method: "POST",
      mode: "no-cors",
      body,
    });
  }, response.request().postData());
  expect((await refused).status()).toBe(401);
});
