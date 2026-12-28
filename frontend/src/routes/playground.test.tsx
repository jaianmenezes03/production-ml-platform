import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { recordedHistory } from "@/test/history";
import { answer, openDesignPage, openPage } from "@/test/render";
import { ANSWER, REFUSAL } from "@/test/service";

type Reply = (request: Request) => Response | Promise<Response>;

/** The file with the results still loads, and only the service comes from the test. */
async function openPlayground(reply: Reply) {
  const service = vi.fn(reply);
  const { router, fetchFile } = openPage("/playground");
  fetchFile.mockImplementation((input) =>
    input instanceof Request
      ? Promise.resolve(service(input))
      : Promise.resolve(answer(recordedHistory())),
  );
  await screen.findByRole("heading", { name: "Fraud playground", level: 1 });
  return { service, router };
}

const send = () => userEvent.click(screen.getByRole("button", { name: "Run prediction" }));
const choose = (preset: string) =>
  userEvent.selectOptions(screen.getByLabelText("Scenario preset"), preset);
const panel = () => screen.getByRole("region", { name: "Prediction result" });
const shown = (label: string) => within(panel()).getByText(label).parentElement;

async function replace(label: string, text: string) {
  await userEvent.clear(screen.getByLabelText(label));
  if (text) await userEvent.type(screen.getByLabelText(label), text);
}

test("nothing is asked before the reader sends", async () => {
  const { service } = await openPlayground(() => answer(ANSWER));
  expect(panel()).toHaveTextContent("Nothing was sent yet");
  expect(screen.getByText("Service not checked yet")).toBeInTheDocument();
  expect(service).not.toHaveBeenCalled();
});

test("the answer is shown as it came", async () => {
  await openPlayground(() => answer(ANSWER));
  await send();
  await within(panel()).findByText("0.0123456789");
  expect(shown("Decision")).toHaveTextContent("DecisionReview");
  expect(shown("Review from a score of")).toHaveTextContent(/of0\.01$/);
  expect(shown("Decline from a score of")).toHaveTextContent(/of0\.2$/);
  expect(shown("History of the card")).toHaveTextContent("None, scored as a new card");
  expect(shown("Request id")).toHaveTextContent(ANSWER.request_id);
  expect(shown("Waited in this browser")).toHaveTextContent(/\d ms$/);
});

test("the decision is the one of the service, also when the thresholds say another", async () => {
  await openPlayground(() => answer({ ...ANSWER, score: 0.9, decision: "approve" }));
  await send();
  await within(panel()).findByText("Approve");
  expect(within(panel()).queryByText("Decline")).not.toBeInTheDocument();
});

test("a threshold that is off and a score of zero are values", async () => {
  await openPlayground(() =>
    answer({ ...ANSWER, score: 0, thresholds: { review: null, decline: 0.2 } }),
  );
  await send();
  await waitFor(() => {
    expect(shown("Score, on simulated data")).toHaveTextContent(/data0$/);
  });
  expect(shown("Review from a score of")).toHaveTextContent("Off");
});

test("the version goes to the registry only with the same digest", async () => {
  const [version] = recordedHistory().versions;
  if (!version) throw new Error("There is no version");
  const model = { name: "fraud-model", version: version.version, digest: version.digest };
  await openPlayground(() => answer({ ...ANSWER, model }));
  await send();
  expect(await within(panel()).findByRole("link", { name: "fraud-model 1" })).toHaveAttribute(
    "href",
    "/models/versions/1",
  );
});

test("another digest with the same number is not the recorded version", async () => {
  const model = { ...ANSWER.model, version: 1 };
  await openPlayground(() => answer({ ...ANSWER, model }));
  await send();
  expect(await within(panel()).findByText("It is not in the recorded registry")).toBeVisible();
  expect(within(panel()).queryByRole("link", { name: /fraud-model/ })).not.toBeInTheDocument();
});

test("the body has numbers, and each example has its own id", async () => {
  const bodies: Record<string, unknown>[] = [];
  await openPlayground(async (request) => {
    bodies.push((await request.json()) as Record<string, unknown>);
    return answer(ANSWER);
  });
  await choose("Card with history");
  await send();
  await within(panel()).findByText("Review");
  await choose("Groceries at noon");
  await send();
  await waitFor(() => {
    expect(bodies).toHaveLength(2);
  });
  expect(bodies[0]).toMatchObject({ card_id: 1, amount: 64.9, category: "gas_transport" });
  expect(bodies[0]?.["transaction_id"]).toMatch(/^playground-[0-9a-f-]{36}$/);
  expect(bodies[1]?.["transaction_id"]).not.toBe(bodies[0]?.["transaction_id"]);
});

test.each([
  ["Card id", "", "This field is required"],
  ["Card id", "9007199254740993", "This value is not accepted"],
  ["Card id", "1.5", "This value is not accepted"],
  ["Amount", "0", "This value is not accepted"],
  ["Amount", "12,5", "This value is not accepted"],
  ["Time", "yesterday", "This value is not accepted"],
  ["Merchant latitude", "91", "This value is not accepted"],
])("%s with %j is not sent", async (label, text, message) => {
  const { service } = await openPlayground(() => answer(ANSWER));
  await replace(label, text);
  await send();
  const field = screen.getByLabelText(label);
  await waitFor(() => {
    expect(field).toHaveAccessibleDescription(new RegExp(message));
  });
  expect(field).toBeInvalid();
  expect(field).toHaveFocus();
  expect(service).not.toHaveBeenCalled();
});

test("a field that the service refuses is marked in the form", async () => {
  const fields = [
    { field: "time", problem: "value_error" },
    { field: null, problem: "extra_forbidden" },
  ];
  await openPlayground(() => answer({ ...REFUSAL, code: "invalid_request", fields }, 422));
  await send();
  const time = screen.getByLabelText("Time");
  await waitFor(() => {
    expect(time).toHaveAccessibleDescription(/The service refused it, value_error/);
  });
  expect(time).toHaveFocus();
  expect(panel()).toHaveTextContent("422 invalid_request");
  expect(panel()).toHaveTextContent("request, extra_forbidden");
});

test("a late refusal does not mark the values of another example", async () => {
  const { promise, resolve } = Promise.withResolvers<Response>();
  await openPlayground(() => promise);
  await send();
  await choose("Card with history");
  const fields = [{ field: "time", problem: "value_error" }];
  resolve(answer({ ...REFUSAL, code: "invalid_request", fields }, 422));
  await within(panel()).findByText("422 invalid_request");
  await screen.findByText(/The form changed after the answer/);
  expect(screen.getByLabelText("Time")).toBeValid();
  expect(screen.getByLabelText("Time")).not.toHaveFocus();
});

test("thresholds are not rounded, and the answer arrives in a region that was there", async () => {
  const thresholds = { review: 0.008757670816967301, decline: 0.14971826073609534 };
  await openPlayground(() => answer({ ...ANSWER, score: 0.00877, thresholds }));
  const live = panel().querySelector("[aria-live]");
  await send();
  await within(panel()).findByText("0.00877");
  expect(shown("Review from a score of")).toHaveTextContent("0.008757670816967301");
  expect(shown("Decline from a score of")).toHaveTextContent("0.14971826073609534");
  expect(live).toContainElement(within(panel()).getByText("0.00877"));
});

test("a refusal has its code, its id and the time to wait, and no score", async () => {
  await openPlayground(() => {
    const response = answer({ ...REFUSAL, code: "caller_limit", message: "Slow down" }, 429);
    response.headers.set("Retry-After", "3");
    return response;
  });
  await send();
  await within(panel()).findByText("Slow down");
  expect(panel()).toHaveTextContent("429 caller_limit");
  expect(panel()).toHaveTextContent("The service asks to wait 3 s.");
  expect(panel()).toHaveTextContent(REFUSAL.request_id);
  expect(within(panel()).queryByText("Decision")).not.toBeInTheDocument();
});

test("text of the service is never read as HTML", async () => {
  await openPlayground(() => answer({ ...REFUSAL, message: '<img src="x" alt="attack">' }, 503));
  await send();
  expect(await within(panel()).findByText(/<img src="x" alt="attack">/)).toBeInTheDocument();
  expect(screen.queryByAltText("attack")).not.toBeInTheDocument();
});

test("one request at a time, and it can be cancelled and sent again", async () => {
  const replies: Reply[] = [
    ({ signal }) =>
      new Promise((_, reject) => {
        signal.addEventListener("abort", () => {
          reject(new DOMException("stop", "AbortError"));
        });
      }),
    () => answer(ANSWER),
  ];
  const { service } = await openPlayground((request) => {
    const reply = replies.shift();
    if (!reply) throw new Error("Too many requests");
    return reply(request);
  });
  await send();
  const waiting = await screen.findByRole("button", { name: "Waiting for the service" });
  expect(waiting).toBeDisabled();
  await userEvent.type(screen.getByLabelText("Amount"), "{Enter}");
  expect(service).toHaveBeenCalledTimes(1);

  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  await within(panel()).findByText("The request was cancelled");
  expect(screen.getByRole("button", { name: "Run prediction" })).toHaveFocus();
  await replace("Amount", "99");
  expect(screen.queryByText(/The form changed/)).not.toBeInTheDocument();
  await send();
  await within(panel()).findByText("0.0123456789");
  expect(service).toHaveBeenCalledTimes(2);
});

test("leaving the page stops the request", async () => {
  let signal: AbortSignal | undefined;
  const { router } = await openPlayground((request) => {
    signal = request.signal;
    return new Promise(() => undefined);
  });
  await send();
  await waitFor(() => {
    expect(signal?.aborted).toBe(false);
  });
  await act(() => router.navigate("/monitoring"));
  await screen.findByRole("heading", { name: "Model monitoring", level: 1 });
  expect(signal?.aborted).toBe(true);
});

test("a change after the answer says that the answer is of the values before", async () => {
  await openPlayground(() => answer(ANSWER));
  await send();
  await within(panel()).findByText("0.0123456789");
  expect(screen.queryByText(/The form changed/)).not.toBeInTheDocument();
  await replace("Amount", "99");
  expect(screen.getByText(/The form changed after the answer/)).toBeInTheDocument();
});

test("the check of the service has a state and a time", async () => {
  const replies = [
    answer({ ...REFUSAL, code: "not_ready" }, 503),
    answer({ status: "ready" }),
    answer("", 502),
  ];
  const { service } = await openPlayground(() => replies.shift() ?? answer("", 500));
  const check = async () => {
    await userEvent.click(await screen.findByRole("button", { name: "Check the service" }));
  };
  await check();
  expect(await screen.findByText("Model not ready")).toBeInTheDocument();
  expect(screen.getByText(/^\d{4}-\d\d-\d\d \d\d:\d\d UTC$/)).toBeInTheDocument();
  await check();
  expect(await screen.findByText("Model ready")).toBeInTheDocument();
  await check();
  expect(await screen.findByText("Service not reached")).toBeInTheDocument();
  expect(service.mock.calls.map(([{ url }]) => new URL(url).pathname)).toEqual(
    Array(3).fill("/api/readyz"),
  );
});

test("the service explains no score, and the page does not make one up", async () => {
  await openPlayground(() => answer(ANSWER));
  await send();
  await within(panel()).findByText("0.0123456789");
  const attribution = screen.getByRole("region", { name: "Feature attribution" });
  expect(attribution).toHaveTextContent("The service explains no score");
  expect(attribution).not.toHaveTextContent(/[+−]\d/);
});

test("the bodies open together, as they were sent and received", async () => {
  await openPlayground(() => answer(ANSWER));
  await send();
  await within(panel()).findByText("0.0123456789");
  const bodies = () => [
    screen.getByRole("region", { name: "Request body", hidden: true }).closest("details"),
    screen.getByRole("region", { name: "Response body", hidden: true }).closest("details"),
  ];
  for (const body of bodies()) expect(body).not.toHaveAttribute("open");
  await userEvent.click(screen.getByRole("button", { name: "Expand all" }));
  for (const body of bodies()) expect(body).toHaveAttribute("open");
  expect(screen.getByRole("region", { name: "Response body" })).toHaveTextContent("0.0123456789");
});

test("the design profile answers by itself, says so and asks no service", async () => {
  const { fetchFile } = openDesignPage("/playground");
  await screen.findByRole("heading", { name: "Fraud playground", level: 1 });
  await send();
  await within(panel()).findByText("0.082");
  expect(panel()).toHaveTextContent("Illustrative answer");
  expect(screen.getByRole("region", { name: "Feature attribution" })).toHaveTextContent(
    "Illustrative attribution",
  );
  expect(fetchFile.mock.calls.filter(([input]) => input instanceof Request)).toEqual([]);
});
