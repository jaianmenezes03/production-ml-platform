import { Ban, Check, Circle, CircleDashed, X, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/cn";
import { VERDICTS, type Verdict } from "./results";

const ICONS: Record<Verdict, LucideIcon> = {
  pass: Check,
  fail: X,
  needs_review: Circle,
  blocked: Ban,
  not_evaluated: CircleDashed,
  provider_unavailable: CircleDashed,
};

const LOOKS = {
  passed: "bg-passed-soft text-passed",
  blocked: "bg-blocked-soft text-blocked",
  attention: "bg-attention-soft text-attention",
  neutral: "bg-subtle text-ink-secondary",
};

export function VerdictMark({ verdict, className }: { verdict: Verdict; className?: string }) {
  const { label, tone } = VERDICTS[verdict];
  const Icon = ICONS[verdict];
  return (
    <span
      className={cn(
        "inline-flex min-h-7 items-center justify-center gap-1.5 rounded-md px-2 text-xs whitespace-nowrap",
        LOOKS[tone],
        className,
      )}
    >
      <Icon className="size-3.5 shrink-0" aria-hidden />
      {label}
    </span>
  );
}
