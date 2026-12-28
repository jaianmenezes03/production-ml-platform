import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { recordedHistory } from "@/test/history";
import { openPage } from "@/test/render";

test.each([
  ["/reviews", "Review queue", "an approved review service"],
  ["/inference", "Inference lab", "Phase 4, task 5"],
  ["/deployments", "Deployment & reliability", "Phase 5"],
  ["/monitoring", "Model monitoring", "Phase 6"],
  ["/incidents", "Incidents", "the reliability extension"],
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
  openPage("/models");
  await screen.findByRole("heading", { name: "Model registry", level: 1 });
  await userEvent.click(screen.getByRole("link", { name: /Monitoring/ }));
  await screen.findByRole("heading", { name: "Model monitoring", level: 1 });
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
  openPage("/models", history);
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
  ["/", "Risk intelligence", "Historical·Frozen Test"],
  ["/results", "Final results", "Historical·Frozen Test"],
  ["/results?split=validation", "Final results", "Historical·Validation"],
  ["/models", "Model registry", "Historical·Registry"],
  ["/models/versions", "Model versions", "Historical·Registry"],
  ["/models/promotion", "Promotion evidence", "Historical·Registry"],
  ["/models/versions/1", "Version 1", "Historical·Registry"],
  [
    "/models/attempts/26c4678e28e047bb87a51d134fdb5b4a",
    "Promotion attempt 26c4678e",
    "Historical·Validation",
  ],
  ["/models/runs", "Official runs", "Historical·Validation"],
  ["/models/runs?group=test", "Official runs", "Historical·Frozen Test"],
  ["/models/runs?group=validation_mixed_cards", "Official runs", "Historical·Validation subset"],
])("the top bar of %s says what was measured", async (path, title, source) => {
  openPage(path);
  await screen.findByRole("heading", { name: title, level: 1 });
  expect(topBar()).toHaveTextContent(source);
});

test("a page without a source is not called historical", async () => {
  openPage("/monitoring");
  await screen.findByRole("heading", { name: "Model monitoring", level: 1 });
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
  ["/results", ["Overview", "Final results"]],
  ["/models/versions", ["Model Registry", "Versions"]],
  ["/models/promotion", ["Model Registry", "Promotion evidence"]],
  ["/models/runs", ["Model Registry", "Official runs"]],
  ["/models/versions/2", ["Model Registry", "Version 2"]],
  ["/models/attempts/26c4678e28e047bb87a51d134fdb5b4a", ["Model Registry", "Attempt 26c4678e"]],
])("the breadcrumb of %s gives its place", async (path, expected) => {
  openPage(path);
  await screen.findByRole("heading", { level: 1 });
  expect(trail()).toEqual(expected);
});

test("the breadcrumb goes back to the page above", async () => {
  const { router } = openPage("/models/runs");
  await screen.findByRole("heading", { name: "Official runs", level: 1 });
  await userEvent.click(
    within(screen.getByRole("navigation", { name: "Breadcrumb" })).getByRole("link", {
      name: "Model Registry",
    }),
  );
  expect(router.state.location.pathname).toBe("/models");
});

test("the menu has sections, and says what is not available", () => {
  openPage("/monitoring");
  const operations = screen.getByRole("list", { name: "Operations" });
  expect(within(operations).getAllByRole("link")).toHaveLength(3);
  expect(within(operations).getByRole("link", { name: /Review/ })).toHaveAccessibleName(
    "Review Queue Not available yet, Proposed",
  );
  const infrastructure = screen.getByRole("list", { name: "Infrastructure" });
  expect(within(infrastructure).getByRole("link", { name: /Deployments/ })).toHaveAccessibleName(
    "Deployments Not available yet, Phase 5",
  );
  expect(within(operations).getByRole("link", { name: /Playground/ })).toHaveAccessibleName(
    "Fraud Playground",
  );
  for (const name of ["Overview", "Model Registry"]) {
    expect(screen.getByRole("link", { name })).not.toHaveTextContent("Not available");
  }
});

test("the menu has every page, in the order of its sections", () => {
  openPage("/monitoring");
  const menu = screen.getByRole("navigation", { name: "Pages" });
  expect(
    within(menu)
      .getAllByRole("link")
      .map((link) => link.getAttribute("href")),
  ).toEqual([
    "/",
    "/playground",
    "/reviews",
    "/models",
    "/inference",
    "/monitoring",
    "/incidents",
    "/evaluations",
    "/deployments",
  ]);
});

test.each(["/", "/models", "/deployments", "/nothing/here"])(
  "%s is not inside another page, so it has no breadcrumb",
  async (path) => {
    openPage(path);
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("navigation", { name: "Breadcrumb" })).not.toBeInTheDocument();
  },
);

test("a page without a source says which parts it will have", async () => {
  openPage("/monitoring");
  expect(await screen.findByRole("row", { name: /drift over time/ })).toHaveTextContent(
    "Does not exist yet",
  );
});

test.each([
  ["/registry", "/models"],
  ["/registry/runs?sort=cost", "/models/runs?sort=cost"],
  ["/registry/benchmarks", "/inference"],
  ["/registry/versions/2", "/models/versions/2"],
  [`/registry/attempts/${"a".repeat(32)}`, `/models/attempts/${"a".repeat(32)}`],
])("the old address %s goes to %s", async (before, after) => {
  const { router } = openPage(before);
  await screen.findByRole("heading", { level: 1 });
  const { pathname, search } = router.state.location;
  expect(pathname + search).toBe(after);
});

test("the keyboard finds a page by its name", async () => {
  const { router } = openPage("/monitoring");
  await screen.findByRole("heading", { level: 1 });
  await userEvent.keyboard("{Control>}k{/Control}");
  const search = await screen.findByRole("combobox", { name: "Search the pages" });
  expect(screen.getAllByRole("option")).toHaveLength(9);

  await userEvent.type(search, "machine");
  expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual([
    "Model RegistryMachine Learning",
    "Inference LabMachine Learning",
    "MonitoringMachine Learning",
  ]);
  await userEvent.keyboard("{ArrowDown}{Enter}");
  await screen.findByRole("heading", { name: "Inference lab", level: 1 });
  expect(router.state.location.pathname).toBe("/inference");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("a name that no page has finds nothing", async () => {
  const { router } = openPage("/monitoring");
  await userEvent.click(await screen.findByRole("button", { name: "Search pages" }));
  await userEvent.type(await screen.findByRole("combobox"), "invoices{Enter}");
  expect(screen.getByRole("status")).toHaveTextContent("No page has this name");
  expect(screen.queryByRole("option")).not.toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/monitoring");
});
