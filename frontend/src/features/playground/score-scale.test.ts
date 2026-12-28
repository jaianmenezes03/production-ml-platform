import { expect, test } from "vitest";
import { bandsOf } from "./score-scale";

const bands = (review: number | null, decline: number | null) =>
  bandsOf({ review, decline }).map(({ decision, from, to }) => [decision, from, to]);

test("the bands go from zero to one without a gap", () => {
  expect(bands(0.01, 0.2)).toEqual([
    ["approve", 0, 0.01],
    ["review", 0.01, 0.2],
    ["decline", 0.2, 1],
  ]);
});

test("a threshold that is off has no band", () => {
  expect(bands(null, 0.2)).toEqual([
    ["approve", 0, 0.2],
    ["decline", 0.2, 1],
  ]);
  expect(bands(null, null)).toEqual([["approve", 0, 1]]);
});

test("a review from zero leaves nothing to approve", () => {
  expect(bands(0, 0.2)).toEqual([
    ["review", 0, 0.2],
    ["decline", 0.2, 1],
  ]);
});
