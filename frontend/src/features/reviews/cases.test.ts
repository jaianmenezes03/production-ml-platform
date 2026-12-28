import { expect, test } from "vitest";
import { decide, selectCases, type QueueFilters, type ReviewCase } from "./cases";

const NOW = "2026-01-14T11:00:00Z";
const ALL: QueueFilters = { status: "all", risk: "all", hours: "24", sort: "score", search: "" };

const item = (id: string, changes: Partial<ReviewCase> = {}): ReviewCase => ({
  id,
  at: "2026-01-14T10:30:00Z",
  amount: 10,
  category: "travel",
  card: "card",
  distance: "1 km",
  score: 0.05,
  modelDecision: "Review",
  modelVersion: "v1",
  status: "waiting",
  evidence: [],
  contributions: [],
  trace: [],
  history: [],
  ...changes,
});
const ids = (cases: ReviewCase[], filters: Partial<QueueFilters>) =>
  selectCases(cases, { ...ALL, ...filters }, NOW).map(({ id }) => id);

test("a score on a limit is in one range only", () => {
  const cases = [
    item("low", { score: 0.0499 }),
    item("edge", { score: 0.05 }),
    item("top", { score: 0.1 }),
  ];
  expect(ids(cases, { risk: "low" })).toEqual(["low"]);
  expect(ids(cases, { risk: "medium" })).toEqual(["edge"]);
  expect(ids(cases, { risk: "high" })).toEqual(["top"]);
});

test("the window counts from the given time", () => {
  const cases = [item("new"), item("old", { at: "2026-01-14T09:59:59Z" })];
  expect(ids(cases, { hours: "1" })).toEqual(["new"]);
  expect(ids(cases, { hours: "6" })).toEqual(["new", "old"]);
});

test("equal scores have a fixed order", () => {
  expect(ids([item("b"), item("a")], {})).toEqual(["a", "b"]);
});

test("a decision keeps what the model decided, and is recorded", () => {
  const next = decide(item("a", { history: [] }), "declined", "Not recognized", NOW);
  expect(next).toMatchObject({
    status: "declined",
    modelDecision: "Review",
    history: [{ at: NOW, action: "Declined in review. Not recognized" }],
  });
});

test("a reviewed case cannot be decided again", () => {
  expect(decide(item("a", { status: "approved" }), "declined", "x", NOW)).toBe("conflict");
});
