import { z } from "zod";
import "@/lib/checks";

export const sha256 = z.string().regex(/^[0-9a-f]{64}$/);
export const commit = z.string().regex(/^[0-9a-f]{40}$/);
const id = z.string().regex(/^[0-9a-f]{32}$/);
const instant = z.iso.datetime({ precision: 3 });
const count = z.int().nonnegative();
const cost = z.number().nonnegative();
const checksums = z.record(z.string(), sha256);
const threshold = z.union([z.number().min(0).max(1), z.literal("off")]);

const interval = z
  .strictObject({ estimate: z.number(), lower: z.number(), upper: z.number() })
  .refine(({ lower, upper }) => lower <= upper, "The bounds of an interval are swapped");

const costPremises = z.strictObject({
  missed_fraud_loss_share: z.number(),
  review_cost: z.number(),
  declined_good_cost: z.number(),
  review_catch_share: z.number(),
});

const scenario = z.strictObject({
  scenario: z.string(),
  ...costPremises.shape,
  review_threshold: threshold,
  decline_threshold: threshold,
  transactions: count,
  total_cost: cost,
  fraud_loss: cost,
  false_declines: count,
  reviews: count,
  approve_all_cost: cost,
  // Below zero the policy costs more, and null means that approving everything costs nothing.
  cost_reduction: z.number().max(1).nullable(),
});

const evaluation = z.strictObject({
  rows: count,
  frauds: count,
  split_period: z.strictObject({
    first_timestamp: z.iso.datetime({ local: true }),
    last_timestamp: z.iso.datetime({ local: true }),
  }),
  metrics: z.strictObject({ pr_auc: interval, roc_auc: interval, brier: interval }),
  // The first one has the approved premises.
  scenarios: z.tuple([scenario.extend({ scenario: z.literal("baseline") })], scenario).readonly(),
});

const run = z.strictObject({
  run_id: id,
  started_at: instant,
  ended_at: instant,
  git_commit: commit,
  data_checksums: checksums,
  model: z.string(),
  variant: z.string().nullable(),
  selected: z.boolean().nullable(),
  seed: z.int(),
  parameters: z.record(z.string(), z.union([z.string(), z.number(), z.boolean(), z.null()])),
  features: z.array(z.string()).min(1),
  evaluations: z.strictObject({
    validation: evaluation,
    test: evaluation.optional(),
    validation_mixed_cards: evaluation.optional(),
  }),
  repeated_by: id.nullable(),
});

const describedVersion = z.strictObject({
  version: z.int().positive(),
  digest: sha256,
  run_id: id,
  git_commit: commit,
  data_checksums: checksums,
  review_threshold: threshold,
  decline_threshold: threshold,
});

const version = describedVersion.extend({ created_at: instant, cost_premises: costPremises });

const gate = z.strictObject({
  gate: z.string(),
  passed: z.boolean(),
  value: z.union([z.boolean(), z.number(), z.string(), z.record(z.string(), z.string()), z.null()]),
  limit: z.union([z.boolean(), z.number(), z.string(), z.record(z.string(), z.string()), z.null()]),
  reason: z.string(),
});

const costBreakdown = z.strictObject({
  transactions: count,
  false_negatives: cost,
  false_positives: cost,
  reviews: cost,
});

const report = z
  .strictObject({
    result: z.enum(["passed", "blocked"]),
    candidate: describedVersion.nullable(),
    champion: describedVersion.nullable(),
    // An attempt always records the eight gates of ADR-012.
    gates: z.array(gate).length(8),
    refusal: z.string().nullable(),
    rules: z.strictObject({
      max_share_of_approve_all: z.number(),
      max_interval_share_of_champion: z.number(),
      confidence: z.number(),
      resamples: count,
      seed: count,
    }),
    cost_premises: costPremises,
    comparison: z
      .strictObject({
        candidate: costBreakdown,
        champion: costBreakdown,
        difference: interval.safeExtend({ undefined_resamples: count }),
        confidence: z.number(),
        resamples: count,
      })
      .nullable(),
  })
  .refine(
    ({ result, gates }) => (result === "passed") === gates.every(({ passed }) => passed),
    "The result of an attempt differs from its gates",
  );

const attempt = z.strictObject({
  attempt_id: id,
  started_at: instant,
  ended_at: instant.nullable(),
  status: z.enum(["RUNNING", "SCHEDULED", "FINISHED", "FAILED", "KILLED"]),
  git_commit: commit,
  candidate_run_id: z.string().nullable(),
  report: report.nullable(),
});

/** The file that `fraud_platform.registry.export` writes. */
export const historySchema = z
  .strictObject({
    kind: z.literal("fraud-platform-history"),
    schema_version: z.literal(1),
    newest_record_at: instant,
    model_name: z.string(),
    experiments: z.strictObject({ training: z.string(), promotion: z.string() }),
    champion: z.strictObject({ version: z.int().positive(), attempt_id: id }).nullable(),
    versions: z.array(version),
    attempts: z.array(attempt),
    runs: z.array(run).min(1),
  })
  .superRefine((history, context) => {
    const problem = (message: string) => {
      context.addIssue({ code: "custom", message });
    };
    const runs = new Set(history.runs.map((item) => item.run_id));
    const versions = new Set(history.versions.map((item) => item.version));
    const attempts = new Set(history.attempts.map((item) => item.attempt_id));
    if (runs.size !== history.runs.length) problem("A run is repeated");
    if (versions.size !== history.versions.length) problem("A version is repeated");
    if (attempts.size !== history.attempts.length) problem("An attempt is repeated");
    if (history.versions.some((item) => !runs.has(item.run_id))) {
      problem("The run of a version is missing");
    }
    if (history.runs.some((item) => item.repeated_by !== null && !runs.has(item.repeated_by))) {
      problem("The run that repeated another one is missing");
    }
    const { champion } = history;
    if (champion === null) return;
    const approval = history.attempts.find((item) => item.attempt_id === champion.attempt_id);
    if (!versions.has(champion.version)) problem("The version of the champion is missing");
    if (
      approval?.report?.result !== "passed" ||
      approval.report.candidate?.version !== champion.version
    ) {
      problem("The attempt that approved the champion is missing or approved something else");
    }
  });

export type History = z.infer<typeof historySchema>;
export type TrainingRun = History["runs"][number];
export type Evaluation = TrainingRun["evaluations"]["validation"];
export type Scenario = Evaluation["scenarios"][number];
export type EvaluationGroup = keyof TrainingRun["evaluations"];
export type ModelVersion = History["versions"][number];
export type Attempt = History["attempts"][number];
export type AttemptReport = NonNullable<Attempt["report"]>;
export type Gate = AttemptReport["gates"][number];
export type CostPremises = ModelVersion["cost_premises"];
