import type { Attempt, History, ModelVersion, TrainingRun } from "./schema";

export const findRun = (history: History, runId: string): TrainingRun | undefined =>
  history.runs.find((run) => run.run_id === runId);

export const findVersion = (history: History, number: number): ModelVersion | undefined =>
  history.versions.find((version) => version.version === number);

export const findAttempt = (history: History, attemptId: string): Attempt | undefined =>
  history.attempts.find((attempt) => attempt.attempt_id === attemptId);

export interface ChampionRecord {
  version: ModelVersion;
  run: TrainingRun;
  attemptId: string;
}

/** The schema already refused a champion without its version or its run. */
export function findChampion(history: History): ChampionRecord | undefined {
  if (history.champion === null) return undefined;
  const version = findVersion(history, history.champion.version);
  const run = version && findRun(history, version.run_id);
  return run && { version, run, attemptId: history.champion.attempt_id };
}
