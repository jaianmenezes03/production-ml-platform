import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { recordedHistory } from "@/test/history";
import { answer, openPage } from "@/test/render";

const reload = () => screen.getByRole("button", { name: "Reload the recorded results" });

test("the page says that it is loading until the file arrives", async () => {
  const { promise, resolve } = Promise.withResolvers<Response>();
  const { fetchFile } = openPage("/models/versions");
  fetchFile.mockReturnValue(promise);
  expect(await screen.findByText("Loading the recorded results")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Champion" })).not.toBeInTheDocument();
  resolve(answer(recordedHistory()));
  expect(await screen.findByRole("heading", { name: "Champion" })).toBeInTheDocument();
});

test("a file that does not load gives an error, and can be tried again", async () => {
  const { fetchFile } = openPage("/models/versions");
  fetchFile.mockResolvedValue(answer("", 503));
  expect(await screen.findByRole("alert")).toHaveTextContent("did not load");
  // The first request and one more.
  expect(fetchFile).toHaveBeenCalledTimes(2);

  fetchFile.mockResolvedValue(answer(recordedHistory()));
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("heading", { name: "Champion" })).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

test.each([
  ["is not JSON", "<!doctype html>"],
  ["has another format", { runs: [] }],
])("a file that %s gives an error without numbers or a new request", async (_, body) => {
  const { fetchFile } = openPage("/");
  fetchFile.mockImplementation(() => Promise.resolve(answer(body)));
  expect(await screen.findByRole("alert")).toHaveTextContent("damaged");
  expect(fetchFile).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("Simulated cost")).not.toBeInTheDocument();
});

test("a failed reload keeps the page and says that it may be old", async () => {
  vi.setSystemTime(new Date("2027-01-02T03:04:05Z"));
  const { fetchFile } = openPage("/models/versions");
  await screen.findByRole("heading", { name: "Champion" });
  fetchFile.mockRejectedValue(new TypeError("offline"));
  await userEvent.click(reload());
  const notice = await screen.findByRole("alert");
  expect(notice).toHaveTextContent("may be out of date");
  expect(notice).toHaveTextContent("2027-01-02 03:04 UTC");
  expect(screen.getByRole("heading", { name: "Champion" })).toBeInTheDocument();

  fetchFile.mockImplementation(() => Promise.resolve(answer(recordedHistory())));
  await waitFor(() => {
    expect(reload()).toBeEnabled();
  });
  await userEvent.click(reload());
  await waitFor(() => {
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
  vi.useRealTimers();
});
