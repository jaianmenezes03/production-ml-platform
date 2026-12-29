import { benchmarkSchema, type Benchmark } from "@/evidence/benchmark";
import measured from "@/evidence/history-benchmark.json";
import released from "@/evidence/history-releases.json";
import recorded from "@/evidence/history.json";
import { releasesSchema, type Releases } from "@/evidence/releases";
import { historySchema, type Attempt, type History } from "@/evidence/schema";

/** A new copy of the committed file, which a test can change. */
export const recordedHistory = (): History => historySchema.parse(structuredClone(recorded));

export const recordedBenchmark = (): Benchmark => benchmarkSchema.parse(structuredClone(measured));

export const recordedReleases = (): Releases => releasesSchema.parse(structuredClone(released));

export function first<T>(items: readonly T[]): T {
  const [item] = items;
  if (item === undefined) throw new Error("The list is empty");
  return item;
}

export const championRun = (history: History) =>
  first(history.runs.filter((run) => run.run_id === first(history.versions).run_id));

/** An attempt that stopped before it had a report. The committed file has none. */
export const failedAttempt = (): Attempt => ({
  attempt_id: "f".repeat(32),
  started_at: "2026-12-28T10:00:00.000Z",
  ended_at: "2026-12-28T10:00:01.000Z",
  status: "FAILED",
  git_commit: "a".repeat(40),
  candidate_run_id: null,
  report: null,
});
