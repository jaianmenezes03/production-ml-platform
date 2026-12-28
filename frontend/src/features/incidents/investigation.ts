export type StepKind = "signal" | "analysis" | "retrieval" | "reasoning" | "evaluation";
export type StepState = "completed" | "needs_review" | "failed" | "not_recorded";

export interface Source {
  id: string;
  title: string;
  rank: number;
  /** Cosine similarity. It is not a probability. */
  similarity: number;
  /** Text of the source. It can come from anywhere, so it is only ever shown as text. */
  excerpt: string;
  verified: boolean;
}

/** One recorded execution. The graph, the trace and the inspector find it by its id. */
export interface Step {
  id: string;
  name: string;
  detail: string;
  kind: StepKind;
  state: StepState;
  tool: string | null;
  /** Milliseconds after the start of the investigation. Null when the span was not recorded. */
  span: { start: number; end: number } | null;
  /** The steps whose result this one used. */
  after: string[];
  /** Place in the drawing, and nothing else. */
  position: { x: number; y: number };
  summary: string;
  fields: { label: string; value: string }[];
  sources: Source[];
}

export interface Incident {
  id: string;
  title: string;
  openedAt: string;
  state: "Needs review" | "Open" | "Closed";
  area: string;
  hypothesis: string;
  steps: [Step, ...Step[]];
}

export const KINDS: Record<StepKind, { label: string; bar: string }> = {
  signal: { label: "Signal", bar: "bg-series-third" },
  analysis: { label: "Analysis", bar: "bg-series-third-soft border border-series-third" },
  retrieval: { label: "Retrieval", bar: "bg-series-soft border border-series" },
  reasoning: { label: "Reasoning", bar: "bg-series-other" },
  evaluation: { label: "Evaluation", bar: "bg-series" },
};

export const STATES: Record<
  StepState,
  { label: string; tone: "passed" | "rose" | "blocked" | "neutral" }
> = {
  completed: { label: "Completed", tone: "passed" },
  needs_review: { label: "Needs review", tone: "rose" },
  failed: { label: "Failed", tone: "blocked" },
  not_recorded: { label: "Not recorded", tone: "neutral" },
};

/** From the first start to the last end. Steps that ran together are not counted twice. */
export function durationOf(steps: Step[]): number {
  const spans = steps.flatMap(({ span }) => span ?? []);
  if (spans.length === 0) return 0;
  return Math.max(...spans.map(({ end }) => end)) - Math.min(...spans.map(({ start }) => start));
}

export const formatDuration = (milliseconds: number): string =>
  milliseconds < 1000 ? `${milliseconds} ms` : `${(milliseconds / 1000).toFixed(2)} s`;

export const spanLength = ({ span }: Step): string =>
  span ? formatDuration(span.end - span.start) : "Not recorded";

export const allSources = (incident: Incident): { step: Step; source: Source }[] =>
  incident.steps.flatMap((step) => step.sources.map((source) => ({ step, source })));
