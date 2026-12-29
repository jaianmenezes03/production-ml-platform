import * as z from "zod/mini";
import { sha256, commit } from "./schema";

const count = z.int().check(z.nonnegative());
const amount = z.number().check(z.positive());
const runtime = z.enum(["saved", "xgboost", "onnx"]);
const threads = z.nullable(z.int().check(z.positive()));

/** Over the rounds of one case. */
const spread = z
  .strictObject({ median: amount, lowest: amount, highest: amount })
  .check(z.refine((value) => value.lowest <= value.median && value.median <= value.highest));

/** The file that `tools/export_benchmark.py` writes. */
export const benchmarkSchema = z
  .strictObject({
    kind: z.literal("fraud-platform-model-benchmark"),
    schema_version: z.literal(1),
    commit,
    image: z.string().check(z.regex(/^sha256:[0-9a-f]{64}$/)),
    model_digest: sha256,
    machine: z.strictObject({
      processor: z.string(),
      system: z.string(),
      docker: z.string(),
    }),
    limits: z.strictObject({ cpus: amount, memory_mb: count }),
    load: z.strictObject({
      split: z.literal("validation"),
      rows: count,
      seconds_per_run: amount,
      rounds: count,
    }),
    parity: z.array(
      z.strictObject({
        runtime,
        threads,
        rows: count,
        different_decisions: count,
        exact_rows: count,
        largest_difference: z.number().check(z.nonnegative()),
      }),
    ),
    chosen_threads: z.strictObject({ saved: threads, xgboost: threads, onnx: threads }),
    onnx_rule: z.strictObject({
      required_saving: z.number(),
      lowest_saving: z.number(),
      highest_saving: z.number(),
      passed: z.boolean(),
    }),
    cases: z
      .array(
        z.strictObject({
          runtime,
          threads,
          clients: count,
          cpu_ms: spread,
          p50_ms: spread,
          p95_ms: spread,
          p99_ms: spread,
          per_second: spread,
          peak_memory_mb: spread,
        }),
      )
      .check(z.minLength(1)),
  })
  .check(
    z.refine(
      ({ onnx_rule: rule }) => rule.passed === rule.lowest_saving >= rule.required_saving,
      "The result of the rule differs from its numbers",
    ),
  );

export type Benchmark = z.infer<typeof benchmarkSchema>;
