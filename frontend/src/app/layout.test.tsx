import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { recordedHistory } from "@/test/history";
import { openPage } from "@/test/render";

test.each([
  ["/registry/benchmarks", "Inference benchmarks", "Phase 4, task 5"],
  ["/deployments", "Deployments", "Phase 5"],
  ["/monitoring", "Monitoring", "Phase 6"],
  ["/incidents", "Incident intelligence", "the reliability extension"],
  ["/evaluations", "Evaluation studio", "the reliability extension"],
])("%s says what brings it and asks for no data", async (path, title, phase) => {
  const { fetchFile } = openPage(path);
  expect(await screen.findByRole("heading", { name: title, level: 1 })).toBeInTheDocument();
  expect(screen.getByText(`Not available, arrives with ${phase}`)).toBeInTheDocument();
  expect(fetchFile).not.toHaveBeenCalled();
});

test("an unknown address is not found and keeps the menu", async () => {
  openPage("/nothing/here");
  expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  expect(screen.getByRole("navigation", { name: "Pages" })).toBeInTheDocument();
});

test("the focus goes to the content of a new page", async () => {
  openPage("/registry");
  await screen.findByRole("heading", { name: "Model registry", level: 1 });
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
  ["/registry", "Model registry", "Historical·Registry"],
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
  await screen.findByRole("heading", { name: "Fraud playground", level: 1 });
  expect(topBar()).toHaveTextContent("Live·Local service");
  expect(topBar()).not.toHaveTextContent("Historical");
  expect(fetchFile).not.toHaveBeenCalled();
});

test.each([
  ["/", ["Results", "Overview"]],
  ["/deployments", ["Operations", "Deployments"]],
  ["/playground", ["Operations", "Fraud playground"]],
  ["/registry/benchmarks", ["Results", "Model registry", "Inference benchmarks"]],
  ["/registry/versions/2", ["Results", "Model registry", "Version 2"]],
  [
    "/registry/attempts/26c4678e28e047bb87a51d134fdb5b4a",
    ["Results", "Model registry", "Attempt 26c4678e"],
  ],
  ["/nothing/here", ["Page not found"]],
])("the breadcrumb of %s gives its place", async (path, expected) => {
  openPage(path);
  await screen.findByRole("heading", { level: 1 });
  expect(trail()).toEqual(expected);
});

test("the breadcrumb goes back to the page above", async () => {
  const { router } = openPage("/registry/runs");
  await screen.findByRole("heading", { name: "Official runs", level: 1 });
  await userEvent.click(within(topBar()).getByRole("link", { name: "Model registry" }));
  expect(router.state.location.pathname).toBe("/registry");
});

test("the menu has sections, and says what is not available", () => {
  openPage("/monitoring");
  const operations = screen.getByRole("list", { name: "Operations" });
  expect(within(operations).getAllByRole("link")).toHaveLength(3);
  expect(within(operations).getByRole("link", { name: /Deployments/ })).toHaveAccessibleName(
    "Deployments Not available yet, Phase 5",
  );
  expect(within(operations).getByRole("link", { name: /playground/ })).toHaveAccessibleName(
    "Fraud playground",
  );
  const results = screen.getByRole("list", { name: "Results" });
  expect(results).not.toHaveTextContent("Not available");
});
