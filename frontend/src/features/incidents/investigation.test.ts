import { expect, test } from "vitest";
import { durationOf, formatDuration, spanLength, type Step } from "./investigation";

const step = (span: Step["span"]): Step => ({
  id: "a",
  name: "a",
  detail: "",
  kind: "analysis",
  state: "completed",
  tool: null,
  span,
  after: [],
  position: { x: 0, y: 0 },
  summary: "",
  fields: [],
  sources: [],
});

test("steps that ran together are not counted twice", () => {
  const steps = [step({ start: 10, end: 100 }), step({ start: 50, end: 160 })];
  expect(durationOf(steps)).toBe(150);
});

test("a step that was not recorded has no duration, and not a zero", () => {
  expect(spanLength(step(null))).toBe("Not recorded");
  expect(durationOf([step({ start: 0, end: 40 }), step(null)])).toBe(40);
  expect(durationOf([step(null)])).toBe(0);
});

test("a second changes the unit", () => {
  expect(formatDuration(999)).toBe("999 ms");
  expect(formatDuration(7490)).toBe("7.49 s");
});
