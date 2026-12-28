import { EmptyState } from "@/components/feedback/states";
import { ProgressBar } from "@/components/tremor/progress-bar";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { intervalLabel } from "@/evidence/labels";
import type { ChampionRecord } from "@/evidence/select";
import { formatCost, formatFixed, formatRange, formatShare, shortId } from "@/lib/format";

const digits = (value: number) => formatFixed(value, 3);

function CostBar({
  label,
  cost,
  of,
  className,
}: {
  label: string;
  cost: number;
  of: number;
  className: string;
}) {
  return (
    <div className="grid grid-cols-[6.5rem_minmax(0,1fr)_4.5rem] items-center gap-3">
      <dt>{label}</dt>
      <dd className="contents">
        <span className="[&>span]:h-6 [&>span]:rounded-md">
          <ProgressBar value={cost} max={of} className={className} />
        </span>
        <span className="text-right font-semibold tabular-nums">{formatCost(cost)}</span>
      </dd>
    </div>
  );
}

/** The frozen test of the champion. The share is the only number that is worked out here. */
export function HistoricalImpact({ champion }: { champion: ChampionRecord | undefined }) {
  const evaluation = champion?.run.evaluations.test;
  if (!champion || !evaluation) {
    return (
      <Panel title="Historical impact" className="lg:col-span-8">
        <EmptyState
          title={champion ? "This run was not measured on test" : "There is no champion yet"}
        >
          <p>
            There is no result to show, which is different from a result of zero.{" "}
            <TextLink to="/models/promotion">See the attempts</TextLink>
          </p>
        </EmptyState>
      </Panel>
    );
  }
  const { pr_auc: interval } = evaluation.metrics;
  const [{ total_cost: cost, approve_all_cost: approveAll }] = evaluation.scenarios;
  const reduction = 1 - cost / approveAll;
  return (
    <Panel
      title="Historical impact"
      description="Simulated costs, without a currency. No interval was measured for them."
      action={<TextLink to="/results">Every result</TextLink>}
      className="lg:col-span-8"
    >
      <dl className="divide-grid grid gap-4 sm:grid-cols-2 sm:divide-x">
        <div>
          <dt className="text-ink-secondary">
            {reduction >= 0 ? "Lower" : "Higher"} simulated decision cost
          </dt>
          <dd className="mt-1 text-4xl font-semibold tracking-tight tabular-nums">
            {formatShare(Math.abs(reduction))}
          </dd>
          <dd className="text-ink-secondary mt-1 text-xs">Against approving everything</dd>
        </div>
        <div className="sm:pl-6">
          <dt className="text-ink-secondary">PR-AUC</dt>
          <dd className="mt-1 text-4xl font-semibold tracking-tight tabular-nums">
            {digits(interval.estimate)}
          </dd>
          <dd className="text-ink-secondary mt-1 text-xs tabular-nums">
            {intervalLabel(champion.run)}, {formatRange(interval, digits)}
          </dd>
        </div>
      </dl>
      <dl className="mt-6 space-y-2.5">
        <CostBar label="Approve all" cost={approveAll} of={approveAll} className="bg-series-soft" />
        <CostBar label="Decision policy" cost={cost} of={approveAll} className="bg-series" />
      </dl>
      <p className="text-ink-secondary mt-4 text-xs">
        Frozen test split, opened once. Source, run {shortId(champion.run.run_id)}.
      </p>
    </Panel>
  );
}
