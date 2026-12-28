import createClient from "openapi-fetch";
import {
  isAnswer,
  isErrorAnswer,
  type ErrorAnswer,
  type PredictionAnswer,
  type PredictionRequest,
} from "./contract";
import type { paths } from "./generated/schema";

/** The service gives up much earlier. This is for a connection that never ends. */
export const TIMEOUT = 10_000;

const client = createClient<paths>({
  // Always the origin of the page. The proxy knows where the service is, and has its key.
  baseUrl: new URL("/api", window.location.origin).href,
  fetch: (request) => globalThis.fetch(request),
});

/** Why there is no answer that follows the contract. */
export type Silence =
  | { kind: "cancelled" }
  /** Nobody answered in time. */
  | { kind: "timeout" }
  /** The proxy could not reach the service, or the browser could not reach the proxy. */
  | { kind: "unreachable" }
  /** Something answered, and it does not follow the contract. */
  | { kind: "unreadable"; status: number };

export type Outcome =
  | { kind: "answer"; answer: PredictionAnswer; milliseconds: number; receivedAt: string }
  | {
      kind: "refused";
      status: number;
      error: ErrorAnswer;
      /** Seconds, as the service wrote them. */
      retryAfter: string | null;
      milliseconds: number;
      receivedAt: string;
    }
  | Silence;

const GATEWAY = [502, 504];

const unknownAnswer = (status: number): Silence =>
  GATEWAY.includes(status) ? { kind: "unreachable" } : { kind: "unreadable", status };

/** The signal of the caller, with the limit of time. */
const limited = (signal: AbortSignal) => AbortSignal.any([signal, AbortSignal.timeout(TIMEOUT)]);

function silenceOf(error: unknown, signal: AbortSignal): Silence {
  if (signal.aborted) return { kind: "cancelled" };
  if (error instanceof DOMException && error.name === "TimeoutError") return { kind: "timeout" };
  return { kind: "unreachable" };
}

/** An answer that is not JSON is not a failure of the network. */
function parseJson(text: string | undefined): unknown {
  try {
    return JSON.parse(text ?? "") as unknown;
  } catch {
    return undefined;
  }
}

/** Never tries again on its own, and never fails: each way to end has its own kind. */
export async function predict(body: PredictionRequest, signal: AbortSignal): Promise<Outcome> {
  const start = performance.now();
  try {
    const { data, error, response } = await client.POST("/v1/predictions", {
      body,
      signal: limited(signal),
      parseAs: "text",
    });
    const received = {
      milliseconds: performance.now() - start,
      receivedAt: new Date().toISOString(),
    };
    const { status } = response;
    const answer = parseJson(data);
    if (isAnswer(answer)) return { kind: "answer", answer, ...received };
    if (isErrorAnswer(error)) {
      const retryAfter = response.headers.get("Retry-After");
      return { kind: "refused", status, error, retryAfter, ...received };
    }
    return unknownAnswer(status);
  } catch (error) {
    return silenceOf(error, signal);
  }
}

export type Readiness = "ready" | "not_ready" | "unreachable" | "unreadable";

/** Says if the model is loaded. The store of the histories is not part of it. */
export async function askReadiness(signal: AbortSignal): Promise<Readiness> {
  try {
    const { data, error, response } = await client.GET("/readyz", {
      signal: limited(signal),
      parseAs: "text",
    });
    const answer = parseJson(data);
    if (typeof answer === "object" && answer !== null && "status" in answer) {
      return answer.status === "ready" ? "ready" : "unreadable";
    }
    if (isErrorAnswer(error)) return error.code === "not_ready" ? "not_ready" : "unreadable";
    return unknownAnswer(response.status).kind === "unreachable" ? "unreachable" : "unreadable";
  } catch {
    // Leaving the page is not a failure.
    signal.throwIfAborted();
    return "unreachable";
  }
}
