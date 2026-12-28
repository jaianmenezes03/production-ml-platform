import { NotMeasured } from "@/components/data/metric-value";
import { Badge } from "@/components/ui/badge";
import { TextLink } from "@/components/ui/text-link";
import { modelLabel } from "@/evidence/labels";
import type { Attempt } from "@/evidence/schema";
import { cn } from "@/lib/cn";
import { formatCost, formatDay, formatFixed } from "@/lib/format";
import { baselineCost, type Side } from "./comparison";
import { AttemptBadge } from "./result-badge";

export function VersionCard({
  side: { version, run },
  role,
  attempt,
}: {
  side: Side;
  role: "Champion" | "Challenger";
  attempt: Attempt | undefined;
}) {
  const { validation } = run.evaluations;
  const champion = role === "Champion";
  const fields = [
    ["PR-AUC", formatFixed(validation.metrics.pr_auc.estimate, 3)],
    ["Simulated cost", formatCost(baselineCost(validation))],
    ["Trained", formatDay(run.started_at)],
  ] as const;
  return (
    <section
      aria-label={`${role}, ${modelLabel(run.model)}`}
      className={cn(
        "min-w-0 rounded-xl border p-4 sm:p-5",
        champion ? "border-series/25 bg-selected/60" : "border-rose/20 bg-rose-soft/60",
      )}
    >
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-lg font-semibold tracking-tight">{modelLabel(run.model)}</h2>
        <Badge tone={champion ? "accent" : "rose"}>{role}</Badge>
      </div>
      <p className="text-ink-secondary mt-1 text-[0.8125rem]">
        <TextLink to={`/models/versions/${version.version}`}>Version {version.version}</TextLink>,
        measured on validation
      </p>
      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 sm:flex sm:flex-wrap sm:gap-x-8">
        {fields.map(([label, value]) => (
          <div key={label}>
            <dt className="text-ink-secondary text-xs">{label}</dt>
            <dd className="mt-0.5 text-xl font-semibold tracking-tight tabular-nums">{value}</dd>
          </div>
        ))}
        <div>
          <dt className="text-ink-secondary text-xs">Promotion</dt>
          <dd className="mt-1">
            {attempt ? <AttemptBadge attempt={attempt} /> : <NotMeasured>Never tried</NotMeasured>}
          </dd>
        </div>
      </dl>
    </section>
  );
}
