import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { championRun, recordedHistory } from "@/test/history";
import { openDesignPage, openPage } from "@/test/render";

const tile = (label: string) => screen.getByText(label, { selector: "dt" }).parentElement;

test("test results are the ones of the model card, with interval and run", async () => {
  openPage("/results");
  await screen.findByRole("heading", { name: "Final results", level: 1 });
  expect(tile("PR-AUC")).toHaveTextContent("0.95995% interval, 0.942 to 0.972");
  expect(tile("ROC-AUC")).toHaveTextContent("0.998795% interval, 0.9971 to 0.9997");
  expect(tile("Brier score")).toHaveTextContent("0.0004695% interval, 0.00037 to 0.00058");
  expect(tile("Simulated cost")).toHaveTextContent("12,628No interval was measured");
  expect(tile("Simulated cost of approving everything")).toHaveTextContent("483,346");
  expect(tile("Good transactions declined")).toHaveTextContent("1861,359 transactions sent");
  expect(tile("Period")).toHaveTextContent("2020-10-03 to 2020-12-31");
  expect(tile("Transactions")).toHaveTextContent("277,860");
  expect(tile("Frauds")).toHaveTextContent("924");
  expect(tile("Run in MLflow")).toHaveTextContent("fcebf6838ddd4f5abb9b6259e31207e4");
  expect(screen.getByText("2026-12-27 22:48 UTC")).toBeInTheDocument();
  expect(screen.getByText("Historical")).toBeInTheDocument();
});

test("the split is in the address, and every number follows it", async () => {
  const { router } = openPage("/results");
  await userEvent.click(await screen.findByRole("link", { name: "Validation" }));
  expect(router.state.location.search).toBe("?split=validation");
  expect(tile("Simulated cost")).toHaveTextContent("15,059");
  expect(tile("Frauds")).toHaveTextContent("1,221");
  const table = screen.getByRole("table");
  expect(within(table).getByRole("row", { name: /Review costs 10/ })).toHaveTextContent("20,542");
});

test("a split that does not exist gives the test results", async () => {
  openPage("/results?split=train");
  await screen.findByRole("heading", { name: "Final results", level: 1 });
  expect(tile("Simulated cost")).toHaveTextContent("12,628");
});

test("a run that was not measured on test shows no number", async () => {
  const history = recordedHistory();
  delete championRun(history).evaluations.test;
  openPage("/results", history);
  expect(await screen.findByText("This run was not measured on test")).toBeInTheDocument();
  expect(tile("Transactions")).toHaveTextContent("Not measured");
  expect(screen.queryByText("PR-AUC")).not.toBeInTheDocument();
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
});

test("a result of zero is a result", async () => {
  const history = recordedHistory();
  const { test: results } = championRun(history).evaluations;
  if (results) results.scenarios[0].false_declines = 0;
  openPage("/results", history);
  await screen.findByRole("heading", { name: "Final results", level: 1 });
  expect(tile("Good transactions declined")).toHaveTextContent(/declined0/);
});

test("without a champion there are no results, and the limitations stay", async () => {
  openPage("/results", { ...recordedHistory(), champion: null });
  expect(await screen.findByText("There is no champion yet")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Limitations" })).toBeInTheDocument();
});

describe("overview", () => {
  const region = (name: string) => screen.findByRole("region", { name });

  test("the first page has the frozen test and the champion, and serves nothing", async () => {
    openPage("/");
    const impact = await region("Historical impact");
    // 1 - 12,628 / 483,346, worked out by hand.
    expect(impact).toHaveTextContent("Lower simulated decision cost97.4%");
    expect(impact).toHaveTextContent("PR-AUC0.95995% interval, 0.942 to 0.972");
    expect(impact).toHaveTextContent("Approve all483,346");
    expect(impact).toHaveTextContent("Decision policy12,628");
    expect(await region("Model champion")).toHaveTextContent("XGBoost v1");
    expect(await region("Platform provenance")).toHaveTextContent(
      "Served versionNot known, arrives with Phase 5",
    );
  });

  test("what nobody recorded is said, and has no number", async () => {
    openPage("/");
    expect(await region("Replay activity")).toHaveTextContent("No replay recorded its decisions");
    expect(await region("Incident activity")).toHaveTextContent("No incident was recorded");
    const mix = await region("Decision mix");
    expect(mix).toHaveTextContent("Sent to review1,359");
    expect(mix).toHaveTextContent("Approved and declined, in totalNot recorded");
    expect(screen.queryByText(/illustrative/i)).not.toBeInTheDocument();
  });

  test("a policy that costs more is not called an improvement", async () => {
    const history = recordedHistory();
    const { test: results } = championRun(history).evaluations;
    if (results) {
      Object.assign(results.scenarios[0], {
        total_cost: 150,
        approve_all_cost: 100,
        cost_reduction: -0.5,
      });
    }
    openPage("/", history);
    expect(await region("Historical impact")).toHaveTextContent(
      "Higher simulated decision cost50%",
    );
  });

  test("the share is the recorded one, and is not worked out from the costs", async () => {
    const history = recordedHistory();
    const { test: results } = championRun(history).evaluations;
    if (results) results.scenarios[0].cost_reduction = 0.123;
    openPage("/", history);
    expect(await region("Historical impact")).toHaveTextContent(
      "Lower simulated decision cost12.3%",
    );
  });

  test("a share that does not exist is not shown as zero", async () => {
    const history = recordedHistory();
    const { test: results } = championRun(history).evaluations;
    if (results) results.scenarios[0].cost_reduction = null;
    openPage("/", history);
    const impact = await region("Historical impact");
    expect(impact).toHaveTextContent("Not defined");
    expect(impact).not.toHaveTextContent("0%");
  });

  test("a champion without the test split has no impact to show", async () => {
    const history = recordedHistory();
    delete championRun(history).evaluations.test;
    openPage("/", history);
    const impact = await region("Historical impact");
    expect(impact).toHaveTextContent("This run was not measured on test");
    expect(impact).not.toHaveTextContent("%");
  });

  test("in the design profile the chart and the mix have the same window", async () => {
    const { router } = openDesignPage("/");
    const replay = await region("Replay activity");
    expect(replay).toHaveTextContent("Illustrative replay, not live");
    await userEvent.selectOptions(within(replay).getByLabelText("Time window"), "15");
    expect(router.state.location.search).toBe("?window=15");
    expect(await region("Decision mix")).toHaveTextContent("The same 15 minutes of the replay.");
    // The header and one row for each minute, with both ends.
    expect(await within(replay).findAllByRole("row", { hidden: true })).toHaveLength(17);
  });
});
