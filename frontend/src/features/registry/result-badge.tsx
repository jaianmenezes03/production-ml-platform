import { Badge } from "@/components/ui/badge";
import type { Attempt } from "@/evidence/schema";

export function GateBadge({ passed }: { passed: boolean }) {
  return (
    <Badge tone={passed ? "passed" : "blocked"} dot>
      {passed ? "Passed" : "Blocked"}
    </Badge>
  );
}

const UNFINISHED: Partial<Record<Attempt["status"], string>> = {
  RUNNING: "Not finished",
  SCHEDULED: "Not finished",
  FAILED: "Stopped by an error",
  KILLED: "Interrupted",
};

/** An attempt that did not finish has no result, even when its gates were already saved. */
export const finishedReport = (attempt: Attempt): Attempt["report"] =>
  UNFINISHED[attempt.status] === undefined ? attempt.report : null;

export function AttemptBadge({ attempt }: { attempt: Attempt }) {
  const report = finishedReport(attempt);
  if (report) return <GateBadge passed={report.result === "passed"} />;
  return (
    <Badge tone="attention" dot>
      {UNFINISHED[attempt.status] ?? "No report"}
    </Badge>
  );
}
