import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { recordedHistory } from "@/test/history";
import { openPage } from "@/test/render";

test.each([
  ["/playground", "Fraud playground", "Phase 4"],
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
