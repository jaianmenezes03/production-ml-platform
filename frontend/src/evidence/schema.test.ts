import { describe, expect, test } from "vitest";
import { championRun, first, recordedHistory } from "@/test/history";
import { historySchema, type History } from "./schema";

const damages: [string, (history: History) => unknown][] = [
  ["another version of the format", (h) => ({ ...h, schema_version: 2 })],
  ["a file of another kind", (h) => ({ ...h, kind: "other" })],
  ["a field that nobody knows", (h) => ({ ...h, extra: 1 })],
  ["no runs", (h) => ({ ...h, runs: [] })],
  [
    "a missing cost",
    (h) => {
      Reflect.deleteProperty(championRun(h).evaluations.validation.scenarios[0], "total_cost");
      return h;
    },
  ],
  [
    "a cost that is null",
    (h) => {
      Reflect.set(championRun(h).evaluations.validation.scenarios[0], "total_cost", null);
      return h;
    },
  ],
  [
    "a threshold written as inf",
    (h) => {
      Reflect.set(first(h.versions), "decline_threshold", "inf");
      return h;
    },
  ],
  [
    "an interval with swapped bounds",
    (h) => {
      const interval = championRun(h).evaluations.validation.metrics.pr_auc;
      [interval.lower, interval.upper] = [interval.upper, interval.lower];
      return h;
    },
  ],
  [
    "a baseline that is not the first scenario",
    (h) => {
      Reflect.set(championRun(h).evaluations.validation.scenarios[0], "scenario", "review_cost=1");
      return h;
    },
  ],
  [
    "an attempt that passed with a blocked gate",
    (h) => {
      const gate = h.attempts[0]?.report?.gates[0];
      if (gate) gate.passed = false;
      return h;
    },
  ],
  [
    "an attempt without one of its gates",
    (h) => {
      h.attempts[0]?.report?.gates.pop();
      return h;
    },
  ],
  [
    "a run id that was cut",
    (h) => {
      first(h.runs).run_id = "fcebf683";
      return h;
    },
  ],
  ["a repeated run", (h) => ({ ...h, runs: [...h.runs, first(h.runs)] })],
  [
    "a version without its run",
    (h) => ({
      ...h,
      runs: h.runs.filter((run) => run.run_id !== first(h.versions).run_id),
    }),
  ],
  ["a champion without its version", (h) => ({ ...h, champion: { ...h.champion, version: 9 } })],
  ["a champion without its attempt", (h) => ({ ...h, attempts: h.attempts.slice(1) })],
  [
    "a champion approved by the attempt of another version",
    (h) => ({
      ...h,
      champion: { ...h.champion, version: 2 },
    }),
  ],
];

describe("schema of the recorded results", () => {
  test("the committed file is accepted", () => {
    const history = recordedHistory();
    expect(history.runs).toHaveLength(20);
    expect(history.champion?.version).toBe(1);
  });

  test("a history without a champion is accepted", () => {
    expect(historySchema.safeParse({ ...recordedHistory(), champion: null }).success).toBe(true);
  });

  test.each(damages)("%s is refused", (_, damage) => {
    expect(historySchema.safeParse(damage(recordedHistory())).success).toBe(false);
  });
});
