export const VERDICTS = {
  pass: { label: "Pass", tone: "passed" },
  fail: { label: "Fail", tone: "blocked" },
  needs_review: { label: "Needs review", tone: "attention" },
  blocked: { label: "Blocked", tone: "blocked" },
  not_evaluated: { label: "Not evaluated", tone: "neutral" },
  provider_unavailable: { label: "Provider unavailable", tone: "neutral" },
} as const;
export type Verdict = keyof typeof VERDICTS;

export interface Judge {
  id: string;
  name: string;
  /** Null when the judge was not measured, which is never a zero. */
  measured: {
    /** Cases where it agrees with a person, and the cases that a person labelled. */
    agreed: number;
    labelled: number;
    abstained: number;
    costPerThousand: number;
    p95: number;
  } | null;
}

export interface Criterion {
  id: string;
  name: string;
  /** A deterministic check that no judge can overrule. */
  hardGate: boolean;
  rubric: string;
}

export interface CaseResult {
  verdict: Verdict;
  rationale: string;
}

export interface EvaluationCase {
  id: string;
  response: string;
  evidence: string;
  /** By criterion, and then by judge. What is not here was not evaluated. */
  results: Record<string, Record<string, CaseResult>>;
}

export interface EvaluationRun {
  id: string;
  dataset: string;
  rubric: string;
  judges: [Judge, ...Judge[]];
  criteria: [Criterion, ...Criterion[]];
  cases: [EvaluationCase, ...EvaluationCase[]];
}

const NOT_EVALUATED: CaseResult = {
  verdict: "not_evaluated",
  rationale: "There is no record of this check.",
};

export const resultOf = (item: EvaluationCase, criterion: string, judge: string): CaseResult =>
  item.results[criterion]?.[judge] ?? NOT_EVALUATED;

/** The hybrid follows a hard gate that failed, whatever the other judges said. */
export function overall(run: EvaluationRun, item: EvaluationCase, judge: string): Verdict {
  const verdicts = run.criteria.map((criterion) => ({
    hardGate: criterion.hardGate,
    verdict: resultOf(item, criterion.id, judge).verdict,
  }));
  if (verdicts.some(({ hardGate, verdict }) => hardGate && verdict === "fail")) return "blocked";
  for (const verdict of [
    "blocked",
    "fail",
    "provider_unavailable",
    "not_evaluated",
    "needs_review",
  ] as const) {
    if (verdicts.some((item) => item.verdict === verdict)) return verdict;
  }
  return "pass";
}

const DECIDED: Verdict[] = ["pass", "fail", "needs_review", "blocked"];

/** Two judges that answered differently. One that did not answer does not disagree. */
export const disagrees = (run: EvaluationRun, item: EvaluationCase): boolean =>
  run.criteria.some((criterion) => {
    const answers = run.judges
      .map((judge) => resultOf(item, criterion.id, judge.id).verdict)
      .filter((verdict) => DECIDED.includes(verdict));
    return new Set(answers).size > 1;
  });

/** Only runs with the same dataset and the same rubric can be compared. */
export const comparableRuns = (runs: EvaluationRun[], run: EvaluationRun): EvaluationRun[] =>
  runs.filter(({ dataset, rubric }) => dataset === run.dataset && rubric === run.rubric);
