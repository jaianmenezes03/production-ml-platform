import type { Contribution } from "@/components/charts/attribution-chart";

export type ReviewStatus = "waiting" | "approved" | "declined";

export interface AuditEvent {
  at: string;
  actor: string;
  action: string;
}

export interface ReviewCase {
  id: string;
  /** In UTC, as 2026-01-14T10:37:26Z. */
  at: string;
  amount: number;
  category: string;
  card: string;
  distance: string;
  score: number;
  /** What the model decided. A review never changes it. */
  modelDecision: "Review";
  modelVersion: string;
  status: ReviewStatus;
  evidence: { title: string; detail: string }[];
  contributions: Contribution[];
  trace: { step: string; detail: string }[];
  history: AuditEvent[];
}

export const isWaiting = ({ status }: ReviewCase): boolean => status === "waiting";

export const STATUS_LABELS: Record<ReviewStatus, string> = {
  waiting: "Review required",
  approved: "Approved in review",
  declined: "Declined in review",
};

export const REASONS = [
  "The cardholder confirmed the purchase",
  "The purchase fits the history of the card",
  "The cardholder did not recognize the purchase",
  "The pattern matches a known fraud",
] as const;

export const STATUSES = ["waiting", "all", "approved", "declined"] as const;
export const RISKS = ["all", "high", "medium", "low"] as const;
export const WINDOWS = ["24", "6", "1"] as const;
export const SORTS = ["score", "amount", "newest"] as const;
export const PAGE_SIZE = 10;

export const RISK_RANGES: Record<
  (typeof RISKS)[number],
  { label: string; from: number; to: number }
> = {
  all: { label: "Every score", from: 0, to: 1 },
  high: { label: "0.10 and above", from: 0.1, to: 1 },
  medium: { label: "0.05 to 0.10", from: 0.05, to: 0.1 },
  low: { label: "Below 0.05", from: 0, to: 0.05 },
};

export interface QueueFilters {
  status: (typeof STATUSES)[number];
  risk: (typeof RISKS)[number];
  hours: (typeof WINDOWS)[number];
  sort: (typeof SORTS)[number];
  search: string;
}

const ORDER: Record<QueueFilters["sort"], (a: ReviewCase, b: ReviewCase) => number> = {
  score: (a, b) => b.score - a.score,
  amount: (a, b) => b.amount - a.amount,
  newest: (a, b) => b.at.localeCompare(a.at),
};

/** In a real queue the service does this. `now` is given, so that the same filters find the same cases. */
export function selectCases(cases: ReviewCase[], filters: QueueFilters, now: string): ReviewCase[] {
  const { from, to } = RISK_RANGES[filters.risk];
  const start = Date.parse(now) - Number(filters.hours) * 3_600_000;
  const search = filters.search.trim().toLowerCase();
  return cases
    .filter(
      (item) =>
        (filters.status === "all" || item.status === filters.status) &&
        item.score >= from &&
        (item.score < to || to === 1) &&
        Date.parse(item.at) >= start &&
        item.id.includes(search),
    )
    .sort((a, b) => ORDER[filters.sort](a, b) || a.id.localeCompare(b.id));
}

/** A case is reviewed once. The second decision is a conflict, and changes nothing. */
export function decide(
  item: ReviewCase,
  status: Exclude<ReviewStatus, "waiting">,
  reason: string,
  at: string,
): ReviewCase | "conflict" {
  if (!isWaiting(item)) return "conflict";
  return {
    ...item,
    status,
    history: [
      ...item.history,
      { at, actor: "You, in this tab", action: `${STATUS_LABELS[status]}. ${reason}` },
    ],
  };
}
