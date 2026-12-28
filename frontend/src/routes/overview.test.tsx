import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { championRun, recordedHistory } from "@/test/history";
import { openPage } from "@/test/render";

const tile = (label: string) => screen.getByText(label, { selector: "dt" }).parentElement;

test("test results are the ones of the model card, with interval and run", async () => {
  openPage("/");
  await screen.findByRole("heading", { name: "Overview", level: 1 });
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
  expect(screen.getAllByText("2026-12-27 22:48 UTC").length).toBeGreaterThan(0);
  expect(screen.getByText("Historical")).toBeInTheDocument();
  expect(screen.getByText("Not available, arrives with Phase 4")).toBeInTheDocument();
});

test("the split is in the address, and every number follows it", async () => {
  const { router } = openPage("/");
  await userEvent.click(await screen.findByRole("link", { name: "Validation" }));
  expect(router.state.location.search).toBe("?split=validation");
  expect(tile("Simulated cost")).toHaveTextContent("15,059");
  expect(tile("Frauds")).toHaveTextContent("1,221");
  const table = screen.getByRole("table");
  expect(within(table).getByRole("row", { name: /Review costs 10/ })).toHaveTextContent("20,542");
});

test("a split that does not exist gives the test results", async () => {
  openPage("/?split=train");
  await screen.findByRole("heading", { name: "Overview", level: 1 });
  expect(tile("Simulated cost")).toHaveTextContent("12,628");
});

test("a run that was not measured on test shows no number", async () => {
  const history = recordedHistory();
  delete championRun(history).evaluations.test;
  openPage("/", history);
  expect(await screen.findByText("This run was not measured on test")).toBeInTheDocument();
  expect(tile("Transactions")).toHaveTextContent("Not measured");
  expect(screen.queryByText("PR-AUC")).not.toBeInTheDocument();
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
});

test("a result of zero is a result", async () => {
  const history = recordedHistory();
  const { test: results } = championRun(history).evaluations;
  if (results) results.scenarios[0].false_declines = 0;
  openPage("/", history);
  await screen.findByRole("heading", { name: "Overview", level: 1 });
  expect(tile("Good transactions declined")).toHaveTextContent(/declined0/);
});

test("without a champion there are no results, and the limitations stay", async () => {
  openPage("/", { ...recordedHistory(), champion: null });
  expect(await screen.findByText("There is no champion yet")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Limitations" })).toBeInTheDocument();
});
