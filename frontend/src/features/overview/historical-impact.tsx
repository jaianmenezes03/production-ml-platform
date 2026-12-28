import { Figure } from "@/components/data/metric-value";
import { Panel } from "@/components/ui/panel";
import type { Evaluation } from "@/evidence/schema";
import { formatCost, formatFixed, formatRange } from "@/lib/format";

function CostBar({
  label,
  value,
  max,
  tone,
}: {
  label: string;
  value: number;
  max: number;
  tone: "policy" | "approve";
}) {
  // Width follows the recorded costs. The amount stays outside the bar.
  const width = max === 0 ? 0 : (value / max) * 100;
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-4">
        <p className="text-ink-secondary text-xs">{label}</p>
        <Figure>{formatCost(value)}</Figure>
      </div>
      <div className="bg-subtle h-2.5 overflow-hidden rounded-full">
        <div
          className={
            tone === "policy"
              ? "bg-series h-full rounded-full"
              : "bg-chart-reference h-full rounded-full"
          }
          style={{ width: `${width}%` }}
        />
      </div>
    </div>
  );
}

export function HistoricalImpact({ evaluation }: { evaluation: Evaluation }) {
  const [baseline] = evaluation.scenarios;
  const { pr_auc: prAuc } = evaluation.metrics;
  return (
    <Panel
      title="Historical impact"
      description="Frozen test results of the champion. Simulated costs, not real-world savings."
    >
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <dl className="grid gap-4 sm:grid-cols-2">
          <div>
            <dt className="text-ink-secondary text-xs">Historical PR-AUC</dt>
            <dd className="mt-1 text-[1.75rem] leading-none font-semibold tabular-nums">
              {formatFixed(prAuc.estimate, 3)}
            </dd>
            <dd className="text-ink-secondary mt-1 text-xs">
              95% interval, {formatRange(prAuc, (value) => formatFixed(value, 3))}
            </dd>
          </div>
          <div>
            <dt className="text-ink-secondary text-xs">Simulated policy cost</dt>
            <dd className="mt-1 text-[1.75rem] leading-none font-semibold tabular-nums">
              {formatCost(baseline.total_cost)}
            </dd>
            <dd className="text-ink-secondary mt-1 text-xs">No interval was measured</dd>
          </div>
        </dl>
        <div className="space-y-4">
          <CostBar
            label="Approve all"
            value={baseline.approve_all_cost}
            max={baseline.approve_all_cost}
            tone="approve"
          />
          <CostBar
            label="Decision policy"
            value={baseline.total_cost}
            max={baseline.approve_all_cost}
            tone="policy"
          />
        </div>
      </div>
    </Panel>
  );
}
