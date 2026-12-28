import { Suspense } from "react";
import type { Point } from "@/components/charts/series-chart";
import { IS_REAL_BUILD, useDesignFixture } from "@/components/data/design-profile";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { LoadingState } from "@/components/feedback/states";
import { Badge } from "@/components/ui/badge";
import { Panel } from "@/components/ui/panel";
import { intervalLabel, modelLabel } from "@/evidence/labels";
import { formatFixed, formatRange } from "@/lib/format";
import type { Side } from "./comparison";

const nameOf = ({ version, run }: Side) => `${modelLabel(run.model)} v${version.version}`;
const digits = (value: number) => formatFixed(value, 3);
const share = (value: number) => formatFixed(value, 2);
const COLORS = ["series", "series-other"] as const;

/** The recorded estimates on one scale from 0 to 1. The line is the interval. */
function RecordedIntervals({ sides }: { sides: Side[] }) {
  return (
    <div>
      <ul className="space-y-5">
        {sides.map((side, index) => {
          const { pr_auc: interval } = side.run.evaluations.validation.metrics;
          const color = `var(--color-${COLORS[index] ?? "series"})`;
          return (
            <li key={side.version.version}>
              <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                <span className="font-medium">{nameOf(side)}</span>
                <span className="text-ink-secondary text-[0.8125rem] tabular-nums">
                  <strong className="text-ink text-base font-semibold">
                    {digits(interval.estimate)}
                  </strong>{" "}
                  {intervalLabel(side.run)}, {formatRange(interval, digits)}
                </span>
              </div>
              <div
                aria-hidden
                className="bg-subtle border-grid relative mt-2 h-6 rounded-md border"
              >
                <span
                  className="absolute inset-y-2 rounded-full opacity-45"
                  style={{
                    left: `${interval.lower * 100}%`,
                    width: `${(interval.upper - interval.lower) * 100}%`,
                    backgroundColor: color,
                  }}
                />
                <span
                  className="border-panel absolute top-1/2 size-3.5 -translate-1/2 rounded-full border-2"
                  style={{ left: `${interval.estimate * 100}%`, backgroundColor: color }}
                />
              </div>
            </li>
          );
        })}
      </ul>
      <div aria-hidden className="text-ink-secondary mt-1.5 flex justify-between text-xs">
        {["0", "0.25", "0.5", "0.75", "1"].map((tick) => (
          <span key={tick}>{tick}</span>
        ))}
      </div>
      <p className="border-grid text-ink-secondary mt-5 max-w-prose border-t pt-4 text-[0.8125rem]">
        The points of the curve were not recorded. Each run keeps its curve only as an image, so
        this panel shows the area under it, with its interval.
      </p>
    </div>
  );
}

export function PrecisionRecall({ sides }: { sides: Side[] }) {
  const fixture = useDesignFixture();
  if (IS_REAL_BUILD || !fixture) {
    return (
      <Panel
        title="Precision and recall"
        badge={<Badge tone="accent">Validation</Badge>}
        description="The area under the curve of each version, on the same rows."
        className="lg:col-span-8"
      >
        <RecordedIntervals sides={sides} />
      </Panel>
    );
  }
  const { Series } = fixture.charts;
  const pointsOf = (side: Side): Point[] => fixture.curves[side.version.version] ?? [];
  return (
    <Panel
      title="Precision-recall curve"
      badge={<FixtureBadge />}
      description="Made-up points. The recorded runs keep this curve only as an image."
      className="lg:col-span-8"
    >
      <Suspense fallback={<LoadingState label="Loading the chart" />}>
        <Series
          label="Precision and recall of both versions, made-up points"
          x={{ title: "Recall", format: share, domain: [0, 1], ticks: [0, 0.2, 0.4, 0.6, 0.8, 1] }}
          y={{ title: "Precision", format: share, domain: [0, 1] }}
          series={sides.map((side, index) => ({
            id: String(side.version.version),
            label: nameOf(side),
            color: `var(--color-${COLORS[index] ?? "series"})`,
            points: pointsOf(side),
          }))}
        />
      </Suspense>
    </Panel>
  );
}
