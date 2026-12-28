import { describe, expect, test } from "vitest";
import {
  formatCost,
  formatDatasetTime,
  formatDay,
  formatInstant,
  formatNumber,
  formatRange,
  formatShare,
  formatThreshold,
  formatWait,
  shortId,
} from "./format";

describe("format", () => {
  test("costs are whole numbers and zero stays zero", () => {
    expect(formatCost(12628.43)).toBe("12,628");
    expect(formatCost(0)).toBe("0");
  });

  test("shares keep one decimal, also above 100%", () => {
    expect(formatShare(0.13302406983712572)).toBe("13.3%");
    expect(formatShare(5.52690002673405)).toBe("552.7%");
    expect(formatShare(0.05)).toBe("5%");
  });

  test("numbers are not rounded", () => {
    expect(formatNumber(0.008757670816967301)).toBe("0.008757670816967301");
  });

  test("a threshold that is off is not a number", () => {
    expect(formatThreshold("off")).toBe("Off");
    expect(formatThreshold(0)).toBe("0.0000");
    expect(formatThreshold(0.14971826073609534)).toBe("0.1497");
  });

  test("times say that they are in UTC, and days of the dataset have no zone", () => {
    expect(formatInstant("2026-12-27T22:48:34.874Z")).toBe("2026-12-27 22:48 UTC");
    expect(formatDay("2020-10-03T00:59:48")).toBe("2020-10-03");
    expect(formatDatasetTime("2020-10-03T00:59:48.5")).toBe("2020-10-03 00:59:48.5");
    expect(formatWait(1234.5)).toBe("1,235 ms");
  });

  test("a range has both bounds, and an id is cut", () => {
    expect(formatRange({ estimate: 2, lower: 1, upper: 3 }, formatCost)).toBe("1 to 3");
    expect(shortId("fcebf6838ddd4f5abb9b6259e31207e4")).toBe("fcebf683");
  });
});
