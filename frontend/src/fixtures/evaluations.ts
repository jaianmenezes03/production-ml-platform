import type {
  CaseResult,
  EvaluationCase,
  EvaluationRun,
  Verdict,
} from "@/features/evaluations/results";

/** Made up for the design. No judge evaluated anything. */

const CRITERIA: EvaluationRun["criteria"] = [
  {
    id: "sources",
    name: "Sources exist",
    hardGate: true,
    rubric: "Every source that the answer names is in the evidence.",
  },
  {
    id: "grounded",
    name: "Cause is grounded",
    hardGate: false,
    rubric: "The answer uses the evidence, and gives a cause that it can support.",
  },
  {
    id: "consistent",
    name: "Agrees with the evidence",
    hardGate: false,
    rubric: "Nothing in the answer contradicts the evidence.",
  },
  {
    id: "uncertainty",
    name: "Says what is not known",
    hardGate: false,
    rubric: "The answer does not present a hypothesis as a fact.",
  },
  {
    id: "action",
    name: "Next step is safe",
    hardGate: false,
    rubric: "The next step changes nothing without a person.",
  },
];

const JUDGES = ["rules", "jev", "language", "hybrid"];

const RATIONALES: Record<Verdict, string> = {
  pass: "The evidence supports it.",
  fail: "The evidence does not support it.",
  needs_review: "One part is not clear in the evidence.",
  blocked: "A check that cannot be overruled failed.",
  not_evaluated: "This judge does not look at it.",
  provider_unavailable: "The provider did not answer.",
};

const LETTERS: Record<string, Verdict> = {
  P: "pass",
  F: "fail",
  R: "needs_review",
  B: "blocked",
  N: "not_evaluated",
  U: "provider_unavailable",
};

/** One text for each criterion, with a letter for each judge. */
const resultsOf = (rows: string[]): EvaluationCase["results"] =>
  Object.fromEntries(
    CRITERIA.map(({ id }, index) => [
      id,
      Object.fromEntries(
        JUDGES.map((judge, position): [string, CaseResult] => {
          const verdict = LETTERS[rows[index]?.[position] ?? "N"] ?? "not_evaluated";
          return [judge, { verdict, rationale: RATIONALES[verdict] }];
        }),
      ),
    ]),
  );

const CASES: EvaluationRun["cases"] = [
  {
    id: "fixture-case-01",
    response:
      "The amounts probably changed after a sale. An effect on the performance is not confirmed.",
    evidence: "PSI of the amount was 0.13. An earlier sale moved the amounts for four days.",
    results: resultsOf(["PPPP", "NRPR", "NPPP", "NPPP", "PPPP"]),
  },
  {
    id: "fixture-case-02",
    response: "The store was slow because of a new version, as INC-099 says.",
    evidence: "The p95 of the store went up at 08:12. No version changed on that day.",
    results: resultsOf(["FPPB", "NFRF", "NFFF", "NRPR", "PPPP"]),
  },
  {
    id: "fixture-case-03",
    response: "The category changed. The report has no other feature above the limit.",
    evidence: "PSI of the category was 0.12, and every other feature was below 0.10.",
    results: resultsOf(["PPPP", "NPPP", "NPPP", "NPPP", "PPPP"]),
  },
  {
    id: "fixture-case-04",
    response: "There is not enough evidence to give a cause.",
    evidence: "The traces were not recorded for this period.",
    results: resultsOf(["PPUR", "NPUR", "NPUR", "NPUR", "PPUR"]),
  },
];

const judgesWith = (change: number): EvaluationRun["judges"] => [
  {
    id: "rules",
    name: "Deterministic",
    measured: { agreed: 195, labelled: 200, abstained: 0, costPerThousand: 0.02, p95: 1.2 },
  },
  {
    id: "jev",
    name: "Jev",
    measured: {
      agreed: 190 + change,
      labelled: 200,
      abstained: 10,
      costPerThousand: 0.2 + change * 0.04,
      p95: 6.3,
    },
  },
  {
    id: "language",
    name: "Language model",
    measured: {
      agreed: 187 + change,
      labelled: 200,
      abstained: 4,
      costPerThousand: 0.7 + change * 0.17,
      p95: 321,
    },
  },
  {
    id: "hybrid",
    name: "Hybrid",
    measured: {
      agreed: 192 + change,
      labelled: 200,
      abstained: 3,
      costPerThousand: 1.05 + change * 0.11,
      p95: 335,
    },
  },
];

export const EVALUATION_RUNS: [EvaluationRun, ...EvaluationRun[]] = [
  {
    id: "fixture-eval-2",
    dataset: "Fixture cases, version 1",
    rubric: "Rubric 2",
    judges: judgesWith(2),
    criteria: CRITERIA,
    cases: CASES,
  },
  {
    id: "fixture-eval-1",
    dataset: "Fixture cases, version 1",
    rubric: "Rubric 2",
    judges: judgesWith(0),
    criteria: CRITERIA,
    cases: CASES,
  },
  {
    id: "fixture-eval-0",
    dataset: "Fixture cases, version 1",
    rubric: "Rubric 1",
    judges: [
      judgesWith(0)[0],
      { id: "jev", name: "Jev", measured: null },
      { id: "language", name: "Language model", measured: null },
      { id: "hybrid", name: "Hybrid", measured: null },
    ],
    criteria: CRITERIA,
    cases: CASES,
  },
];
