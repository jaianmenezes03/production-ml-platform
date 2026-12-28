import { Suspense } from "react";
import { DECISION_SERIES } from "@/components/charts/decision-series";
import type { ReplayPoint } from "@/components/charts/replay-chart";
import { IS_REAL_BUILD, useDesignFixture } from "@/components/data/design-profile";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { NotMeasured } from "@/components/data/metric-value";
import { LoadingState, UnavailableState } from "@/components/feedback/states";
import { CategoryBar } from "@/components/tremor/category-bar";
import { Badge } from "@/components/ui/badge";
import { FilterSelect } from "@/components/ui/filter-select";
import { Panel } from "@/components/ui/panel";
import type { Evaluation } from "@/evidence/schema";
import { formatCount, formatShare } from "@/lib/format";
import { useView } from "@/lib/use-view";

const WINDOWS = ["60", "30", "15"] as const;

function DecisionMix({ points }: { points: ReplayPoint[] }) {
  const totals = DECISION_SERIES.map(({ key, label, className }) => ({
    label,
    className,
    value: points.reduce((sum, point) => sum + point[key], 0),
  }));
  const all = totals.reduce((sum, { value }) => sum + value, 0);
  return (
    <>
      <CategoryBar categories={totals} format={(value) => `${Math.round((value / all) * 100)}%`} />
      <dl className="divide-grid mt-3 divide-y">
        {totals.map(({ label, value, className }) => (
          <div key={label} className="flex items-center gap-3 py-2">
            <span aria-hidden className={`size-3 rounded-full ${className}`} />
            <dt className="flex-1">{label}</dt>
            <dd className="text-ink-secondary tabular-nums">{formatCount(value)}</dd>
            <dd className="w-14 text-right font-semibold tabular-nums">
              {formatShare(value / all)}
            </dd>
          </div>
        ))}
      </dl>
    </>
  );
}

/** What the frozen test says about its decisions. The file does not have the total of declines. */
function RecordedDecisions({ evaluation }: { evaluation: Evaluation | undefined }) {
  const baseline = evaluation?.scenarios[0];
  const rows: [string, number | undefined][] = [
    ["Transactions", evaluation?.rows],
    ["Sent to review", baseline?.reviews],
    ["Good transactions declined", baseline?.false_declines],
  ];
  return (
    <dl className="divide-grid divide-y">
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-4 py-2 first:pt-0">
          <dt>{label}</dt>
          <dd className="font-semibold tabular-nums">
            {value === undefined ? <NotMeasured /> : formatCount(value)}
          </dd>
        </div>
      ))}
      <div className="flex justify-between gap-4 py-2">
        <dt>Approved and declined, in total</dt>
        <dd>
          <NotMeasured>Not recorded</NotMeasured>
        </dd>
      </div>
    </dl>
  );
}

/** The chart and the mix always have the same window of the same replay. */
export function ReplaySection({ evaluation }: { evaluation: Evaluation | undefined }) {
  const fixture = useDesignFixture();
  const view = useView();
  if (IS_REAL_BUILD || !fixture) {
    return (
      <>
        <Panel title="Replay activity" className="lg:col-span-8">
          <UnavailableState title="No replay recorded its decisions" phase="Phase 6">
            <p>
              The replay of Phase 3 checked the features, and did not ask for decisions. This chart
              needs the time and the decision of each transaction.
            </p>
          </UnavailableState>
        </Panel>
        <Panel
          title="Decision mix"
          badge={<Badge tone="accent">Frozen Test</Badge>}
          className="lg:col-span-4"
        >
          <RecordedDecisions evaluation={evaluation} />
        </Panel>
      </>
    );
  }
  const minutes = view.pick("window", WINDOWS);
  const { Replay } = fixture.charts;
  const points = fixture.replay.slice(-Number(minutes) - 1);
  return (
    <>
      <Panel
        title="Replay activity"
        badge={<FixtureBadge>Illustrative replay, not live</FixtureBadge>}
        action={
          <FilterSelect
            label="Time window"
            value={minutes}
            options={WINDOWS.map((value) => ({ value, label: `Last ${value} minutes` }))}
            onChange={(value) => {
              view.change({ window: value });
            }}
          />
        }
        className="lg:col-span-8"
      >
        <Suspense fallback={<LoadingState label="Loading the chart" />}>
          <Replay points={points} />
        </Suspense>
      </Panel>
      <Panel
        title="Decision mix"
        badge={<FixtureBadge>Illustrative</FixtureBadge>}
        description={`The same ${minutes} minutes of the replay.`}
        className="lg:col-span-4"
      >
        <DecisionMix points={points} />
      </Panel>
    </>
  );
}
