import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { failedAttempt, first, recordedHistory } from "@/test/history";
import { openPage } from "@/test/render";

const PASSED = "/registry/attempts/26c4678e28e047bb87a51d134fdb5b4a";
const BLOCKED = "/registry/attempts/e3c297feb1fe4d2d89e9776cbbf32ee2";

const gateRows = async () =>
  within(await screen.findByRole("table", { name: "" }))
    .getAllByRole("row")
    .slice(1);
const bodyRows = () => screen.getAllByRole("row").slice(1);

describe("registry", () => {
  test("the champion is shown with its origin and never as deployed", async () => {
    openPage("/registry");
    const champion = await screen.findByRole("region", { name: "Champion" });
    expect(champion).toHaveTextContent("fraud-model 1, XGBoost");
    expect(champion).toHaveTextContent("fcebf6838ddd4f5abb9b6259e31207e4");
    expect(champion).toHaveTextContent("0.0088");
    expect(screen.getByRole("region", { name: "Deployed version" })).toHaveTextContent(
      "Not available, arrives with Phase 5",
    );
  });

  test("a failed attempt is neither passed nor blocked", async () => {
    const history = recordedHistory();
    openPage("/registry", { ...history, attempts: [...history.attempts, failedAttempt()] });
    const row = await screen.findByRole("row", { name: /ffffffff/ });
    expect(row).toHaveTextContent("Stopped by an error");
    expect(row).not.toHaveTextContent(/Passed|Blocked/);
  });

  test("an attempt that failed after its report does not count as passed", async () => {
    const history = recordedHistory();
    const { report } = first(history.attempts);
    const attempt = { ...failedAttempt(), report };
    openPage("/registry", { ...history, attempts: [...history.attempts, attempt] });
    const row = await screen.findByRole("row", { name: /ffffffff/ });
    expect(row).toHaveTextContent("Stopped by an error");
    expect(row).not.toHaveTextContent("Passed");
  });

  test("the list says which gates stopped an attempt", async () => {
    const history = recordedHistory();
    const { report } = first(history.attempts);
    const attempt = { ...failedAttempt(), report };
    openPage("/registry", { ...history, attempts: [...history.attempts, attempt] });
    const gates = (row: HTMLElement) => within(row).queryByRole("img");
    expect(gates(await screen.findByRole("row", { name: /e3c297fe/ }))).toHaveAccessibleName(
      "Blocked by Cost as a share of approving everything; Cost against the champion; " +
        "Upper end of the difference, as a share of the champion cost",
    );
    expect(gates(screen.getByRole("row", { name: /26c4678e/ }))).toHaveAccessibleName(
      "Every gate passed",
    );
    expect(gates(screen.getByRole("row", { name: /ffffffff/ }))).toBeNull();
  });

  test("an empty registry says so", async () => {
    openPage("/registry", { ...recordedHistory(), champion: null, attempts: [], versions: [] });
    expect(await screen.findByText("There is no champion yet")).toBeInTheDocument();
    expect(screen.getByText("There are no attempts yet")).toBeInTheDocument();
    expect(screen.getByText("There are no versions yet")).toBeInTheDocument();
  });
});

describe("benchmarks", () => {
  test("no level has a number, and each one says which task brings it", async () => {
    const { fetchFile } = openPage("/registry/benchmarks");
    await screen.findByRole("heading", { name: "Inference benchmarks", level: 1 });
    expect(bodyRows().map((row) => row.textContent)).toEqual([
      expect.stringMatching(/^Level 1, model.*Phase 4, task 5Not measured$/),
      expect.stringMatching(/^Level 2, service.*Phase 4, task 6Not measured$/),
      expect.stringMatching(/^Level 3, cluster.*Phase 4, task 9Not measured$/),
    ]);
    expect(screen.getByRole("main")).not.toHaveTextContent(/\d\s*(ms|%|MB|per second)/);
    expect(fetchFile).not.toHaveBeenCalled();
  });

  test("the views of the registry lead to it", async () => {
    const { router } = openPage("/registry");
    const views = await screen.findByRole("navigation", { name: "Views of the registry" });
    await userEvent.click(within(views).getByRole("link", { name: "Inference benchmarks" }));
    await screen.findByRole("heading", { name: "Inference benchmarks", level: 1 });
    expect(router.state.location.pathname).toBe("/registry/benchmarks");
    expect(
      within(screen.getByRole("navigation", { name: "Views of the registry" }))
        .getAllByRole("link")
        .map((link) => link.getAttribute("aria-current")),
    ).toEqual([null, null, "page"]);
  });
});

describe("version", () => {
  test("the origin is shown in full", async () => {
    openPage("/registry/versions/2");
    const origin = await screen.findByRole("region", { name: "Origin" });
    expect(origin).toHaveTextContent("6b341c6147d843cdab6def4c68eaa400");
    expect(origin).toHaveTextContent("c4bc769e232c6620136bd81afe19d5d1b35486f3");
    expect(origin).toHaveTextContent(
      "a0b7faf111de3af193eba8828c1ec29da0bae2e40387dc449d614fd95edffa0a",
    );
    expect(screen.getByText("Not the champion")).toBeInTheDocument();
  });

  test.each(["9", "0x1", "1e0", "abc"])("version %s is not found", async (number) => {
    openPage(`/registry/versions/${number}`);
    expect(await screen.findByRole("heading", { name: "Version not found" })).toBeInTheDocument();
  });
});

describe("attempt", () => {
  test("the blocked candidate shows eight gates and the three that stopped it", async () => {
    openPage(BLOCKED);
    const rows = await gateRows();
    expect(rows).toHaveLength(8);
    const stopped = rows.filter((row) => within(row).queryByText("Blocked"));
    expect(stopped.map((row) => row.textContent)).toEqual([
      expect.stringMatching(/useful\.cost.*13\.3%10%The cost is too close/),
      expect.stringMatching(/not_worse\.cost.*86,46315,059The cost is above/),
      expect.stringMatching(/not_worse\.interval.*552\.7%5%The candidate could cost/),
    ]);
    expect(screen.getByText("59,728 to 83,232")).toBeInTheDocument();
  });

  test("gates without a champion say that there was nothing to compare", async () => {
    openPage(PASSED);
    const rows = await gateRows();
    expect(rows).toHaveLength(8);
    const alone = rows.filter((row) => within(row).queryByText("Not applicable"));
    expect(alone).toHaveLength(2);
    for (const row of alone) {
      expect(row).toHaveTextContent("There is no champion to compare with");
      expect(row).not.toHaveTextContent("Not measured");
    }
  });

  test("a blocked gate without a value was not measured", async () => {
    const history = recordedHistory();
    const gates = history.attempts[1]?.report?.gates ?? [];
    Object.assign(first(gates), { passed: false, value: null, reason: "It was not measured" });
    openPage(BLOCKED, history);
    expect(first(await gateRows())).toHaveTextContent(/BlockedNot measuredYes/);
  });

  test("an attempt without a report has no gates", async () => {
    const history = recordedHistory();
    openPage(`/registry/attempts/${"f".repeat(32)}`, {
      ...history,
      attempts: [...history.attempts, failedAttempt()],
    });
    expect(await screen.findByText("This attempt has no report")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  test("text of a record is never read as HTML", async () => {
    const history = recordedHistory();
    const report = history.attempts[1]?.report;
    if (report) report.refusal = '<img src="x" alt="attack">';
    openPage(BLOCKED, history);
    expect(await screen.findByText(/<img src="x" alt="attack">/)).toBeInTheDocument();
    expect(screen.queryByAltText("attack")).not.toBeInTheDocument();
  });

  test("an unknown attempt is not found", async () => {
    openPage("/registry/attempts/26c4678e");
    expect(await screen.findByRole("heading", { name: "Attempt not found" })).toBeInTheDocument();
  });
});

describe("runs", () => {
  test("every run is listed, and the replaced ones say so", async () => {
    openPage("/registry/runs");
    expect(await screen.findByText("20 of 20 runs")).toBeInTheDocument();
    expect(bodyRows()).toHaveLength(20);
    expect(screen.getByRole("row", { name: /f570aa33/ })).toHaveTextContent(
      "Repeated later by fcebf683",
    );
    expect(first(bodyRows())).toHaveTextContent("fcebf683");
  });

  test("filters and order go to the address", async () => {
    const { router } = openPage("/registry/runs");
    await userEvent.selectOptions(await screen.findByLabelText("Model"), "XGBoost");
    await userEvent.selectOptions(screen.getByLabelText("Variant"), "Without the hour");
    expect(screen.getByText("1 of 20 runs")).toBeInTheDocument();
    expect(first(bodyRows())).toHaveTextContent("0.925 (0.908 to 0.941)25,793");

    await userEvent.selectOptions(screen.getByLabelText("Variant"), "All variants");
    await userEvent.click(screen.getByRole("button", { name: "Simulated cost" }));
    expect(first(bodyRows())).toHaveTextContent("434,098");
    await userEvent.click(screen.getByRole("button", { name: "Simulated cost" }));
    expect(first(bodyRows())).toHaveTextContent("15,059");
    expect(screen.getByRole("columnheader", { name: "Simulated cost" })).toHaveAttribute(
      "aria-sort",
      "ascending",
    );
    expect(router.state.location.search).toBe("?model=xgboost&sort=cost");
  });

  test.each(["pr_auc", "-pr_auc"])("runs without a value stay last with %s", async (sort) => {
    openPage(`/registry/runs?group=test&sort=${sort}`);
    await screen.findByText("20 of 20 runs");
    const [measured, ...others] = bodyRows();
    expect(measured).toHaveTextContent("0.959 (0.942 to 0.972)12,628");
    for (const row of others) expect(row).toHaveTextContent("Not measuredNot measured");
  });

  test("values that no run has are ignored", async () => {
    openPage("/registry/runs?model=lightgbm&variant=x&group=train&sort=name");
    expect(await screen.findByText("20 of 20 runs")).toBeInTheDocument();
  });

  test("a combination without runs says so", async () => {
    const history = recordedHistory();
    const runs = history.runs.filter((run) => run.model !== "xgboost" || run.variant === null);
    openPage("/registry/runs?model=xgboost&variant=without_hour", { ...history, runs });
    expect(await screen.findByText("No run has this model and this variant")).toBeInTheDocument();
  });
});
