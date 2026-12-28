import historyUrl from "./history.json?url";
import { historySchema, type History } from "./schema";

const TIMEOUT = 15_000;

/** The message is for the reader, and the technical reason stays in the cause. */
export class EvidenceError extends Error {
  readonly reason: "unreachable" | "invalid";

  constructor(reason: EvidenceError["reason"], options?: ErrorOptions) {
    super(
      reason === "unreachable"
        ? "The file with the recorded results did not load."
        : "The file with the recorded results is damaged or has another format, so none of it is shown.",
      options,
    );
    this.name = "EvidenceError";
    this.reason = reason;
  }
}

export async function loadHistory(signal: AbortSignal): Promise<History> {
  let text: string;
  try {
    const response = await fetch(historyUrl, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(TIMEOUT)]),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    text = await response.text();
  } catch (error) {
    // Leaving the page is not a failure.
    signal.throwIfAborted();
    throw new EvidenceError("unreachable", { cause: error });
  }
  try {
    return historySchema.parse(JSON.parse(text));
  } catch (error) {
    throw new EvidenceError("invalid", { cause: error });
  }
}
