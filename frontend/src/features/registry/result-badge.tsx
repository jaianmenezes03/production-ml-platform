import { CheckCircleIcon } from "@phosphor-icons/react/dist/csr/CheckCircle";
import { WarningCircleIcon } from "@phosphor-icons/react/dist/csr/WarningCircle";
import { XCircleIcon } from "@phosphor-icons/react/dist/csr/XCircle";
import { Badge } from "@/components/ui/badge";
import type { Attempt } from "@/evidence/schema";

export function GateBadge({ passed }: { passed: boolean }) {
  return passed ? (
    <Badge tone="passed">
      <CheckCircleIcon weight="duotone" aria-hidden />
      Passed
    </Badge>
  ) : (
    <Badge tone="blocked">
      <XCircleIcon weight="duotone" aria-hidden />
      Blocked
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
export function AttemptBadge({ attempt }: { attempt: Attempt }) {
  const unfinished = UNFINISHED[attempt.status];
  if (unfinished === undefined && attempt.report) {
    return <GateBadge passed={attempt.report.result === "passed"} />;
  }
  return (
    <Badge tone="attention">
      <WarningCircleIcon weight="duotone" aria-hidden />
      {unfinished ?? "No report"}
    </Badge>
  );
}
