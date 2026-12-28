import { beforeEach, expect, test, vi } from "vitest";
import { ANSWER, REFUSAL, REQUEST } from "@/test/service";
import { answer } from "@/test/render";
import { askReadiness, predict, TIMEOUT } from "./client";
import { isAnswer, isRequest, refusedFields, type ErrorCode } from "./contract";
import generated from "./generated/contract.json";

const fetchService = vi.fn<typeof fetch>();
const never = () => new AbortController().signal;

beforeEach(() => {
  fetchService.mockReset();
  vi.stubGlobal("fetch", fetchService);
});

test("the request goes to the origin of the page, with the body and without a key", async () => {
  fetchService.mockResolvedValue(answer(ANSWER));
  expect(await predict(REQUEST, never())).toMatchObject({ kind: "answer", answer: ANSWER });
  const [sent] = fetchService.mock.calls[0] ?? [];
  if (!(sent instanceof Request)) throw new Error("No request was sent");
  expect([sent.method, sent.url]).toEqual(["POST", `${window.location.origin}/api/v1/predictions`]);
  expect(await sent.json()).toEqual(REQUEST);
  expect([...sent.headers.keys()]).not.toContain("x-api-key");
});

test.each(generated.definitions.ErrorCode.enum as ErrorCode[])(
  "%s is a refusal, and it is never sent again",
  async (code) => {
    const refusal = { ...REFUSAL, code };
    fetchService.mockResolvedValue(answer(refusal, 503));
    expect(await predict(REQUEST, never())).toMatchObject({
      kind: "refused",
      status: 503,
      error: refusal,
      retryAfter: null,
    });
    expect(fetchService).toHaveBeenCalledTimes(1);
  },
);

test.each([
  ["a gateway without the service", "", 502, { kind: "unreachable" }],
  ["a gateway that waited too long", "<html>", 504, { kind: "unreachable" }],
  ["another page", "<!doctype html>", 200, { kind: "unreadable", status: 200 }],
  ["an empty answer", "", 200, { kind: "unreadable", status: 200 }],
  ["an unknown error", { detail: "x" }, 500, { kind: "unreadable", status: 500 }],
  [
    "a code out of the contract",
    { ...REFUSAL, code: "x" },
    503,
    { kind: "unreadable", status: 503 },
  ],
  ["an unknown decision", { ...ANSWER, decision: "x" }, 200, { kind: "unreadable", status: 200 }],
  ["a score above one", { ...ANSWER, score: 1.1 }, 200, { kind: "unreadable", status: 200 }],
  ["a score as text", { ...ANSWER, score: "0.1" }, 200, { kind: "unreadable", status: 200 }],
])("%s is not an answer", async (_, body, status, expected) => {
  fetchService.mockResolvedValue(answer(body, status));
  expect(await predict(REQUEST, never())).toEqual(expected);
});

test("a lost connection, a limit of time and a cancel are different", async () => {
  fetchService.mockRejectedValue(new TypeError("offline"));
  expect(await predict(REQUEST, never())).toEqual({ kind: "unreachable" });
  fetchService.mockRejectedValue(new DOMException("late", "TimeoutError"));
  expect(await predict(REQUEST, never())).toEqual({ kind: "timeout" });
  const controller = new AbortController();
  controller.abort();
  fetchService.mockRejectedValue(new DOMException("stop", "AbortError"));
  expect(await predict(REQUEST, controller.signal)).toEqual({ kind: "cancelled" });
});

test("the browser stops waiting by itself", async () => {
  const limit = new AbortController();
  const timeout = vi.spyOn(AbortSignal, "timeout").mockReturnValue(limit.signal);
  fetchService.mockImplementation((sent) => {
    if (!(sent instanceof Request)) throw new Error("No request was sent");
    const { signal } = sent;
    return new Promise((_, reject) => {
      signal.addEventListener("abort", () => {
        reject(signal.reason as Error);
      });
    });
  });
  const outcome = predict(REQUEST, never());
  await vi.waitFor(() => {
    expect(fetchService).toHaveBeenCalled();
  });
  limit.abort(new DOMException("late", "TimeoutError"));
  expect(await outcome).toEqual({ kind: "timeout" });
  expect(timeout).toHaveBeenCalledWith(TIMEOUT);
});

test.each([
  [{ status: "ready" }, 200, "ready"],
  [{ status: "alive" }, 200, "unreadable"],
  ["<!doctype html>", 200, "unreadable"],
  [{ ...REFUSAL, code: "not_ready" }, 503, "not_ready"],
  [{ ...REFUSAL, code: "internal_error" }, 500, "unreadable"],
  ["", 502, "unreachable"],
])("the readiness %j with %i is %s", async (body, status, expected) => {
  fetchService.mockResolvedValue(answer(body, status));
  expect(await askReadiness(never())).toBe(expected);
});

test("the contract decides what a request can have", () => {
  expect(isRequest(REQUEST)).toBe(true);
  expect(refusedFields(REQUEST)).toEqual([]);
  const wrong = {
    ...REQUEST,
    transaction_id: "a b",
    // A browser rounds it, and it would be another card.
    card_id: 2 ** 53,
    time: "2020-07-01 12:30:00",
    amount: 0,
    category: "casino",
    latitude: 90.1,
    longitude: -180.1,
    merchant_latitude: "40",
  };
  expect(isRequest(wrong)).toBe(false);
  expect(refusedFields(wrong)).toEqual([
    "transaction_id",
    "card_id",
    "time",
    "amount",
    "category",
    "latitude",
    "longitude",
    "merchant_latitude",
  ]);
  expect(isRequest({ ...REQUEST, extra: 1 })).toBe(false);
});

test("a time without zone is accepted, and a threshold can be off", () => {
  expect(isAnswer({ ...ANSWER, latest_known_transaction: "2020-10-02T17:18:16" })).toBe(true);
  expect(isAnswer({ ...ANSWER, thresholds: { review: null, decline: null } })).toBe(true);
  expect(isAnswer({ ...ANSWER, thresholds: { review: 0.1 } })).toBe(false);
});
