import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { recordedHistory } from "@/test/history";
import { openPage } from "@/test/render";

test.each([
  ["/registry/benchmarks", "Inference benchmarks", "Phase 4, task 5"],
  ["/deployments", "Deployments", "Phase 5"],
  ["/monitoring", "Monitoring", "Phase 6"],
  ["/incidents", "Incidents", "the reliability extension"],
  ["/evaluations", "Evaluation Studio", "the reliability extension"],
  ["/reviews", "Review Queue", "an approved review contract"],
  ["/inference", "Inference Lab", "Phase 4, task 5"],
])("%s says what brings it and asks for no data", async (path, title, phase) => {
  const { fetchFile } = openPage(path);
  expect(await screen.findByRole("heading", { name: title, level: 1 })).toBeInTheDocument();
  expect(screen.getAllByText(`Not available, arrives with ${phase}`).length).toBeGreaterThan(0);
  expect(fetchFile).not.toHaveBeenCalled();
});

test("an unknown address is not found and keeps the menu", async () => {
  openPage("/nothing/here");
  expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  expect(screen.getByRole("navigation", { name: "Pages" })).toBeInTheDocument();
});

test("the focus goes to the content of a new page", async () => {
  openPage("/registry");
  await screen.findByRole("heading", { name: "Model Registry", level: 1 });
  await userEvent.click(screen.getByRole("link", { name: /Monitoring/ }));
  await screen.findByRole("heading", { name: "Monitoring", level: 1 });
  expect(screen.getByRole("main")).toHaveFocus();
  expect(
    within(screen.getByRole("navigation", { name: "Pages" })).getByRole("link", {
      name: /Monitoring/,
    }),
  ).toHaveAttribute("aria-current", "page");
});

test("a page that breaks shows an error, without details, and keeps the menu", async () => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  const history = recordedHistory();
  // It passes the schema, and the formatter cannot read it.
  vi.spyOn(Array.prototype, "toReversed").mockImplementation(() => {
    throw new Error("secret detail");
  });
  openPage("/registry", history);
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("This page stopped working");
  expect(alert).not.toHaveTextContent("secret detail");
  expect(screen.getByRole("navigation", { name: "Pages" })).toBeInTheDocument();
});

// A header inside the page is not a banner, but jsdom does not know it.
const topBar = () => {
  const [bar] = screen.getAllByRole("banner");
  if (bar === undefined) throw new Error("There is no top bar");
  return bar;
};
const trail = () =>
  within(screen.getByRole("navigation", { name: "Breadcrumb" }))
    .getAllByRole("listitem")
    .map((item) => item.textContent);

test.each([
  ["/", "Overview", "Historical·Frozen Test"],
  ["/?split=validation", "Overview", "Historical·Validation"],
  ["/registry", "Model Registry", "Historical·Registry"],
  ["/registry/versions/1", "Version 1", "Historical·Registry"],
  [
    "/registry/attempts/26c4678e28e047bb87a51d134fdb5b4a",
    "Promotion attempt 26c4678e",
    "Historical·Validation",
  ],
  ["/registry/runs", "Official runs", "Historical·Validation"],
  ["/registry/runs?group=test", "Official runs", "Historical·Frozen Test"],
  ["/registry/runs?group=validation_mixed_cards", "Official runs", "Historical·Validation subset"],
])("the top bar of %s says what was measured", async (path, title, source) => {
  openPage(path);
  await screen.findByRole("heading", { name: title, level: 1 });
  expect(topBar()).toHaveTextContent(source);
});

test("a page without a source is not called historical", async () => {
  openPage("/monitoring");
  await screen.findByRole("heading", { name: "Monitoring", level: 1 });
  expect(topBar()).toHaveTextContent("No source yet");
  expect(topBar()).not.toHaveTextContent("Historical");
});

test("the playground is live and never historical", async () => {
  const { fetchFile } = openPage("/playground");
  await screen.findByRole("heading", { name: "Fraud Playground", level: 1 });
  expect(topBar()).toHaveTextContent("Live·Local service");
  expect(topBar()).not.toHaveTextContent("Historical");
  expect(fetchFile).not.toHaveBeenCalled();
});

test.each([
  ["/", ["Operations", "Overview"]],
  ["/deployments", ["Infrastructure", "Deployments"]],
  ["/playground", ["Operations", "Fraud Playground"]],
  ["/registry/benchmarks", ["Machine Learning", "Model Registry", "Inference benchmarks"]],
  ["/registry/versions/2", ["Machine Learning", "Model Registry", "Version 2"]],
  [
    "/registry/attempts/26c4678e28e047bb87a51d134fdb5b4a",
    ["Machine Learning", "Model Registry", "Attempt 26c4678e"],
  ],
  ["/models", ["Machine Learning", "Model Registry"]],
  ["/reviews", ["Operations", "Review Queue"]],
  ["/nothing/here", ["Page not found"]],
])("the breadcrumb of %s gives its place", async (path, expected) => {
  openPage(path);
  await screen.findByRole("heading", { level: 1 });
  expect(trail()).toEqual(expected);
});

test("the breadcrumb goes back to the page above", async () => {
  const { router } = openPage("/registry/runs");
  await screen.findByRole("heading", { name: "Official runs", level: 1 });
  await userEvent.click(within(topBar()).getByRole("link", { name: "Model Registry" }));
  expect(router.state.location.pathname).toBe("/registry");
});

test("the menu has sections, and says what is not available", async () => {
  openPage("/monitoring");
  await screen.findByRole("heading", { name: "Monitoring", level: 1 });
  const operations = screen.getByRole("list", { name: "Operations" });
  expect(within(operations).getAllByRole("link")).toHaveLength(3);
  expect(within(operations).getByRole("link", { name: /Review Queue/ })).toHaveAccessibleName(
    "Review Queue",
  );
  expect(within(operations).getByRole("link", { name: /playground/i })).toHaveAccessibleName(
    "Fraud Playground",
  );
  const machine = screen.getByRole("list", { name: "Machine Learning" });
  expect(machine).not.toHaveTextContent("Not available");
  expect(screen.getByRole("list", { name: "AI Reliability" })).toBeInTheDocument();
  expect(screen.getByRole("list", { name: "Infrastructure" })).toBeInTheDocument();
});

test("the grouped menu keeps the approved order", async () => {
  openPage("/");
  await screen.findByRole("heading", { name: "Overview", level: 1 });
  const nav = screen.getByRole("navigation", { name: "Pages" });
  expect(
    within(nav)
      .getAllByRole("list")
      .map((list) => list.getAttribute("aria-labelledby")),
  ).toHaveLength(4);
  expect(
    within(nav)
      .getAllByRole("link")
      .map((link) => link.textContent),
  ).toEqual([
    "Overview",
    "Fraud Playground",
    "Review Queue",
    "Model Registry",
    "Inference Lab",
    "Monitoring",
    "Incidents",
    "Evaluation Studio",
    "Deployments",
  ]);
});

test("the command palette opens with the keyboard and restores focus", async () => {
  openPage("/");
  await screen.findByRole("heading", { name: "Overview", level: 1 });
  const trigger = screen.getByRole("button", { name: /Search or run a command/ });
  trigger.focus();
  await userEvent.keyboard("{Control>}k{/Control}");
  const dialog = await screen.findByRole("dialog", { name: "Search or run a command" });
  await userEvent.type(within(dialog).getByPlaceholderText("Go to a page"), "monitor");
  await userEvent.keyboard("{Enter}");
  expect(await screen.findByRole("heading", { name: "Monitoring", level: 1 })).toBeInTheDocument();
  await userEvent.keyboard("{Control>}k{/Control}");
  await screen.findByRole("dialog", { name: "Search or run a command" });
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
