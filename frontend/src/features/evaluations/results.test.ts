import { expect, test } from "vitest";
import {
  comparableRuns,
  disagrees,
  overall,
  resultOf,
  type EvaluationCase,
  type EvaluationRun,
  type Verdict,
} from "./results";

const judge = (id: string) => ({ id, name: id, measured: null });
const RUN: EvaluationRun = {
  id: "run",
  dataset: "d1",
  rubric: "r1",
  judges: [judge("a"), judge("b")],
  criteria: [
    { id: "gate", name: "gate", hardGate: true, rubric: "" },
    { id: "soft", name: "soft", hardGate: false, rubric: "" },
  ],
  cases: [{ id: "case", response: "", evidence: "", results: {} }],
};
const withResults = (results: Record<string, Record<string, Verdict>>): EvaluationCase => ({
  ...RUN.cases[0],
  results: Object.fromEntries(
    Object.entries(results).map(([criterion, judges]) => [
      criterion,
      Object.fromEntries(
        Object.entries(judges).map(([id, verdict]) => [id, { verdict, rationale: "" }]),
      ),
    ]),
  ),
});

test("what has no record was not evaluated, and does not pass", () => {
  const item = withResults({ gate: { a: "pass" } });
  expect(resultOf(item, "soft", "a").verdict).toBe("not_evaluated");
  expect(overall(RUN, item, "a")).toBe("not_evaluated");
});

test("a provider that did not answer is not a pass", () => {
  const item = withResults({ gate: { a: "pass" }, soft: { a: "provider_unavailable" } });
  expect(overall(RUN, item, "a")).toBe("provider_unavailable");
});

test("a hard gate that failed blocks the case, whatever else passed", () => {
  expect(overall(RUN, withResults({ gate: { a: "fail" }, soft: { a: "pass" } }), "a")).toBe(
    "blocked",
  );
  expect(overall(RUN, withResults({ gate: { a: "pass" }, soft: { a: "fail" } }), "a")).toBe("fail");
});

test("every criterion has to pass", () => {
  expect(overall(RUN, withResults({ gate: { a: "pass" }, soft: { a: "pass" } }), "a")).toBe("pass");
});

test("a judge that did not answer does not disagree", () => {
  expect(disagrees(RUN, withResults({ soft: { a: "pass", b: "provider_unavailable" } }))).toBe(
    false,
  );
  expect(disagrees(RUN, withResults({ soft: { a: "pass", b: "needs_review" } }))).toBe(true);
});

test("a run with another rubric is not compared", () => {
  const other = { ...RUN, id: "other", rubric: "r2" };
  const data = { ...RUN, id: "data", dataset: "d2" };
  expect(comparableRuns([RUN, other, data], RUN)).toEqual([RUN]);
});
