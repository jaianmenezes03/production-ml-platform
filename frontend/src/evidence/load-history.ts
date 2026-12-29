import type * as z from "zod/mini";
import { benchmarkSchema, type Benchmark } from "./benchmark";
import benchmarkUrl from "./history-benchmark.json?url";
import releasesUrl from "./history-releases.json?url&no-inline";
import historyUrl from "./history.json?url";
import { releasesSchema, type Releases } from "./releases";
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

async function load<Content>(
  url: string,
  schema: z.ZodMiniType<Content>,
  signal: AbortSignal,
): Promise<Content> {
  let text: string;
  try {
    const response = await fetch(url, {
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
    return schema.parse(JSON.parse(text));
  } catch (error) {
    throw new EvidenceError("invalid", { cause: error });
  }
}

export const loadHistory = (signal: AbortSignal): Promise<History> =>
  load(historyUrl, historySchema, signal);

export const loadBenchmark = (signal: AbortSignal): Promise<Benchmark> =>
  load(benchmarkUrl, benchmarkSchema, signal);

// Vite would put a file this small inside the script, and the policy of the page refuses that address.
export const loadReleases = (signal: AbortSignal): Promise<Releases> =>
  load(releasesUrl, releasesSchema, signal);
