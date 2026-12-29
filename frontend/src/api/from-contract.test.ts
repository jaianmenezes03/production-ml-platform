import { describe, expect, test } from "vitest";
import { z } from "zod";
import { ANSWER, REFUSAL, REQUEST } from "@/test/service";
import { fromContract } from "./from-contract";
import generated from "./generated/contract.json";

const { request, definitions } = generated;
type JsonSchema = Extract<Parameters<typeof z.fromJSONSchema>[0], object>;

const VALUES = [
  ...[undefined, null, true, "", "x", "approve", "travel", "a b", "2020-07-01T12:30:00"],
  ...[0, -0.1, 0.5, 1, 1.1, 90, 90.1, -180, -180.1, 2 ** 53 - 1, 2 ** 53, 1e19, NaN, Infinity],
  ...[[], [null], [{ field: null, problem: "missing" }], [{ field: 1, problem: "x" }], {}],
  ...[{ review: null, decline: 1 }, { review: 0.1 }, { name: "m", version: 1.5, digest: "d" }],
];

/** The body as it is, and with each field missing, replaced by each value, or added. */
function variations(body: object): unknown[] {
  const fields = Object.keys(body);
  return [
    body,
    { ...body, extra: 1 },
    ...VALUES,
    ...fields.map((field) =>
      Object.fromEntries(Object.entries(body).filter(([name]) => name !== field)),
    ),
    ...fields.flatMap((field) => VALUES.map((value) => ({ ...body, [field]: value }))),
  ];
}

const paths = (result: { error?: { issues: { path: PropertyKey[] }[] } | undefined }) =>
  new Set(result.error?.issues.map(({ path }) => path.join(".")));

describe("the checks of the contract", () => {
  test.each([
    ["the request", request, REQUEST],
    ["the answer", { $ref: "#/$defs/PredictionAnswer" }, ANSWER],
    ["the error", { $ref: "#/$defs/ErrorAnswer" }, REFUSAL],
  ])("%s is checked as the full converter of Zod does", (_, schema, body) => {
    const small = fromContract(schema, definitions);
    const full = z.fromJSONSchema({ ...schema, $defs: definitions } as JsonSchema);
    expect(small.safeParse(body).success).toBe(true);
    for (const value of variations(body)) {
      const [ours, theirs] = [small.safeParse(value), full.safeParse(value)];
      expect([value, ours.success, paths(ours)]).toEqual([value, theirs.success, paths(theirs)]);
    }
  });

  test.each([
    [{ type: "string", minLength: 1 }, "minLength"],
    [{ type: "tuple" }, "tuple"],
    [{ type: "object", properties: {}, additionalProperties: { type: "string" } }, "additional"],
    [{ $ref: "#/$defs/Missing" }, "Missing"],
  ])("%j is refused, and not ignored", (schema, reason) => {
    expect(() => fromContract(schema, definitions)).toThrow(reason);
  });
});
