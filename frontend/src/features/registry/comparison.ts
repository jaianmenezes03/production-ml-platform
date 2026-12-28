import type { Attempt, Evaluation, History, ModelVersion, TrainingRun } from "@/evidence/schema";
import { findRun } from "@/evidence/select";

export interface Side {
  version: ModelVersion;
  run: TrainingRun;
}

export const sideOf = (history: History, version: ModelVersion): Side | undefined => {
  const run = findRun(history, version.run_id);
  return run && { version, run };
};

const same = (first: object, second: object) => {
  const names = Object.keys({ ...first, ...second });
  const [a, b] = [new Map(Object.entries(first)), new Map(Object.entries(second))];
  return names.every((name) => a.get(name) === b.get(name));
};

/**
 * Why two versions cannot stand side by side. Both were measured on validation, so the page never
 * puts the test result of one beside the validation result of the other.
 */
export function incompatibilities(first: Side, second: Side): string[] {
  const [a, b] = [first.run.evaluations.validation, second.run.evaluations.validation];
  const FILE = "validation.parquet";
  return [
    first.run.data_checksums[FILE] !== second.run.data_checksums[FILE] &&
      "They were measured on different validation files.",
    !same(a.split_period, b.split_period) && "They were measured on different periods.",
    !same(first.version.cost_premises, second.version.cost_premises) &&
      "Their costs come from different premises.",
  ].filter((problem) => problem !== false);
}

/** The newest attempt to promote a version. The file has them from the oldest to the newest. */
export const lastAttempt = (history: History, version: number): Attempt | undefined =>
  history.attempts.findLast((attempt) => attempt.report?.candidate?.version === version);

export const baselineCost = (evaluation: Evaluation): number => evaluation.scenarios[0].total_cost;
