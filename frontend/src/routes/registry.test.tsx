import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { failedAttempt, first, recordedHistory } from "@/test/history";
import { openPage } from "@/test/render";

const PASSED = "/models/attempts/26c4678e28e047bb87a51d134fdb5b4a";
const BLOCKED = "/models/attempts/e3c297feb1fe4d2d89e9776cbbf32ee2";

const gateRows = async () =>
  within(await screen.findByRole("table", { name: "" }))
    .getAllByRole("row")
    .slice(1);
const bodyRows = () => screen.getAllByRole("row").slice(1);

describe("registry", () => {
  test("the champion is shown with its origin and never as deployed", async () => {
    openPage("/models/versions");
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
    openPage("/models/promotion", { ...history, attempts: [...history.attempts, failedAttempt()] });
    const row = await screen.findByRole("row", { name: /ffffffff/ });
    expect(row).toHaveTextContent("Stopped by an error");
    expect(row).not.toHaveTextContent(/Passed|Blocked/);
  });

  test("an attempt that failed after its report does not count as passed", async () => {
    const history = recordedHistory();
    const { report } = first(history.attempts);
    const attempt = { ...failedAttempt(), report };
    openPage("/models/promotion", { ...history, attempts: [...history.attempts, attempt] });
    const row = await screen.findByRole("row", { name: /ffffffff/ });
    expect(row).toHaveTextContent("Stopped by an error");
    expect(row).not.toHaveTextContent("Passed");
  });

  test("the list says which gates stopped an attempt", async () => {
    const history = recordedHistory();
    const { report } = first(history.attempts);
    const attempt = { ...failedAttempt(), report };
    openPage("/models/promotion", { ...history, attempts: [...history.attempts, attempt] });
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
    const { router } = openPage("/models/versions", {
      ...recordedHistory(),
      champion: null,
      attempts: [],
      versions: [],
    });
    expect(await screen.findByText("There is no champion yet")).toBeInTheDocument();
    expect(screen.getByText("There are no versions yet")).toBeInTheDocument();
    await act(() => router.navigate("/models/promotion"));
    expect(await screen.findByText("There are no attempts yet")).toBeInTheDocument();
    await act(() => router.navigate("/models"));
    expect(await screen.findByText("There is no champion yet")).toBeInTheDocument();
  });
});

describe("comparison", () => {
  const region = (name: string) => screen.findByRole("region", { name });

  test("both versions are measured on validation, and the test result stays out", async () => {
    openPage("/models");
    expect(await region("Champion, XGBoost")).toHaveTextContent("PR-AUC0.959Simulated cost15,059");
    expect(await region("Challenger, Logistic regression")).toHaveTextContent(
      "PR-AUC0.667Simulated cost86,463",
    );
    expect(screen.getByRole("row", { name: /^Simulated cost/ })).toHaveTextContent("15,05986,463");
    expect(screen.getByRole("main")).not.toHaveTextContent("12,628");
  });

  test("the curve was not recorded, and the page says so", async () => {
    openPage("/models");
    expect(await region("Precision and recall")).toHaveTextContent(
      "The points of the curve were not recorded",
    );
  });

  test("the checks are the gates of the challenger", async () => {
    openPage("/models");
    const checks = await region("Promotion checks");
    expect(within(checks).getAllByText("Blocked")).toHaveLength(3);
    expect(checks).toHaveTextContent("Not promoted. 3 of 8 gates blocked it.");
  });

  test("a step of the lineage opens its record", async () => {
    openPage("/models");
    const lineage = await region("Model lineage");
    const step = within(lineage).getByRole("button", { name: /^Training run/ });
    await userEvent.click(step);
    expect(step).toHaveAttribute("aria-pressed", "true");
    expect(lineage).toHaveTextContent("6b341c6147d843cdab6def4c68eaa400");
  });

  test("versions with other data are not compared", async () => {
    const history = recordedHistory();
    const [, run] = history.versions.map(({ run_id: id }) =>
      history.runs.find((item) => item.run_id === id),
    );
    if (!run) throw new Error("There is no challenger");
    run.data_checksums["validation.parquet"] = "0".repeat(64);
    openPage("/models", history);
    expect(await screen.findByText("These versions cannot be compared")).toBeInTheDocument();
    expect(screen.getByText("They were measured on different validation files.")).toBeVisible();
    expect(screen.queryByRole("region", { name: "Comparison summary" })).not.toBeInTheDocument();
  });

  test("a champion alone has nothing beside it", async () => {
    const history = recordedHistory();
    openPage("/models", { ...history, versions: history.versions.slice(0, 1) });
    expect(await screen.findByText("There is no other version to compare")).toBeInTheDocument();
  });

  test("each view of the registry says that it is the current one", async () => {
    openPage("/models/promotion");
    const views = await screen.findByRole("navigation", { name: "Views of the registry" });
    expect(
      within(views)
        .getAllByRole("link")
        .map((link) => [link.textContent, link.getAttribute("aria-current")]),
    ).toEqual([
      ["Versions", null],
      ["Compare", null],
      ["Promotion evidence", "page"],
    ]);
  });
});

describe("benchmarks", () => {
  test("only the level that was measured has a result, and the others say which task brings it", async () => {
    openPage("/inference");
    await screen.findByRole("heading", { name: "Inference lab", level: 1 });
    const levels = await screen.findByRole("region", { name: "Levels of the benchmarks, table" });
    const rows = within(levels).getAllByRole("row").slice(1);
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringMatching(/^Level 1, model.*Phase 4, task 5Measured, on this page$/),
      expect.stringMatching(/^Level 2, service.*Phase 4, task 6Not measured$/),
      expect.stringMatching(/^Level 3, cluster.*Phase 4, task 9Not measured$/),
    ]);
  });

  test("the views of the registry lead to it", async () => {
    // The benchmarks were a view of the registry, and have a page of their own now.
    const { router } = openPage("/registry/benchmarks");
    await screen.findByRole("heading", { name: "Inference lab", level: 1 });
    expect(router.state.location.pathname).toBe("/inference");
    await act(() => router.navigate("/models"));
    const views = await screen.findByRole("navigation", { name: "Views of the registry" });
    expect(views).not.toHaveTextContent(/benchmark/i);
    await userEvent.click(screen.getByRole("link", { name: /Inference Lab/ }));
    await screen.findByRole("heading", { name: "Inference lab", level: 1 });
  });
});

describe("version", () => {
  test("the origin is shown in full", async () => {
    openPage("/models/versions/2");
    const origin = await screen.findByRole("region", { name: "Origin" });
    expect(origin).toHaveTextContent("6b341c6147d843cdab6def4c68eaa400");
    expect(origin).toHaveTextContent("c4bc769e232c6620136bd81afe19d5d1b35486f3");
    expect(origin).toHaveTextContent(
      "a0b7faf111de3af193eba8828c1ec29da0bae2e40387dc449d614fd95edffa0a",
    );
    expect(screen.getByText("Not the champion")).toBeInTheDocument();
  });

  test.each(["9", "0x1", "1e0", "abc"])("version %s is not found", async (number) => {
    openPage(`/models/versions/${number}`);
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
    openPage(`/models/attempts/${"f".repeat(32)}`, {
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
    openPage("/models/attempts/26c4678e");
    expect(await screen.findByRole("heading", { name: "Attempt not found" })).toBeInTheDocument();
  });
});

describe("runs", () => {
  test("every run is listed, and the replaced ones say so", async () => {
    openPage("/models/runs");
    expect(await screen.findByText("20 of 20 runs")).toBeInTheDocument();
    expect(bodyRows()).toHaveLength(20);
    expect(screen.getByRole("row", { name: /f570aa33/ })).toHaveTextContent(
      "Repeated later by fcebf683",
    );
    expect(first(bodyRows())).toHaveTextContent("fcebf683");
  });

  test("filters and order go to the address", async () => {
    const { router } = openPage("/models/runs");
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
    openPage(`/models/runs?group=test&sort=${sort}`);
    await screen.findByText("20 of 20 runs");
    const [measured, ...others] = bodyRows();
    expect(measured).toHaveTextContent("0.959 (0.942 to 0.972)12,628");
    for (const row of others) expect(row).toHaveTextContent("Not measuredNot measured");
  });

  test("values that no run has are ignored", async () => {
    openPage("/models/runs?model=lightgbm&variant=x&group=train&sort=name");
    expect(await screen.findByText("20 of 20 runs")).toBeInTheDocument();
  });

  test("a combination without runs says so", async () => {
    const history = recordedHistory();
    const runs = history.runs.filter((run) => run.model !== "xgboost" || run.variant === null);
    openPage("/models/runs?model=xgboost&variant=without_hour", { ...history, runs });
    expect(await screen.findByText("No run has this model and this variant")).toBeInTheDocument();
  });
});
