import {
  Check,
  Database,
  FileText,
  Info,
  Layers,
  SlidersHorizontal,
  TriangleAlert,
} from "lucide-react";
import { HistogramChart } from "@/components/charts/histogram-chart";
import { SeriesChart } from "@/components/charts/series-chart";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { IntegrityStrip } from "@/components/data/integrity-strip";
import { ProgressBar } from "@/components/tremor/progress-bar";
import { Badge } from "@/components/ui/badge";
import { FilterSelect } from "@/components/ui/filter-select";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { cn } from "@/lib/cn";
import { formatCount, formatFixed, formatShare } from "@/lib/format";
import { useView } from "@/lib/use-view";
import { formatReplayDay, latestPsi, ranked, WINDOWS, type DriftReport } from "./report";

const psi = (value: number) => formatFixed(value, 2);

function DriftBadge({ drifted }: { drifted: boolean }) {
  return drifted ? (
    <Badge tone="rose">
      <TriangleAlert className="size-3" aria-hidden />
      Drift detected
    </Badge>
  ) : (
    <Badge tone="passed">Stable</Badge>
  );
}

function LabelMaturity({ labels }: { labels: DriftReport["labels"] }) {
  const total = labels.confirmed + labels.pending;
  return (
    <Panel
      title="Delayed labels"
      badge={<FixtureBadge>Illustrative</FixtureBadge>}
      description="How many transactions already have a confirmed label, by days after them."
      className="lg:col-span-12"
    >
      <div className="grid items-center gap-6 lg:grid-cols-[16rem_minmax(0,1fr)_18rem]">
        <dl className="border-grid divide-grid grid grid-cols-2 divide-x rounded-lg border py-3">
          {[
            ["Confirmed", labels.confirmed],
            ["Pending", labels.pending],
          ].map(([label, value]) => (
            <div key={label} className="px-4">
              <dt className="text-[0.8125rem] font-medium">{label}</dt>
              <dd className="mt-1 text-2xl font-semibold tracking-tight tabular-nums">
                {formatShare(Number(value) / total)}
              </dd>
              <dd className="text-ink-secondary text-xs tabular-nums">
                {formatCount(Number(value))} labels
              </dd>
            </div>
          ))}
        </dl>
        <ol className="flex flex-col gap-3 sm:flex-row sm:gap-0">
          {labels.cohorts.map(({ day, state, share }, index) => (
            <li
              key={day}
              className={cn(
                "relative flex flex-1 items-center gap-3 text-xs sm:flex-col sm:gap-1 sm:text-center",
                index > 0 && [
                  "max-sm:before:hidden sm:before:absolute sm:before:top-3 sm:before:right-[calc(50%+0.75rem)] sm:before:left-[calc(-50%+0.75rem)] sm:before:border-t-2",
                  share === null
                    ? "before:border-control before:border-dashed"
                    : "before:border-series",
                ],
              )}
            >
              <span
                aria-hidden
                className={cn(
                  "flex size-6 shrink-0 items-center justify-center rounded-full border-2",
                  share === null ? "border-control bg-panel" : "border-series bg-series text-panel",
                )}
              >
                {share !== null && <Check className="size-3.5" />}
              </span>
              <span className="font-semibold">{day}</span>
              <span>{state}</span>
              <span className="text-ink-secondary tabular-nums">
                {share === null ? "Not known yet" : `${formatShare(share)} labelled`}
              </span>
            </li>
          ))}
        </ol>
        <div className="bg-selected flex gap-3 rounded-lg p-4">
          <Info className="text-link mt-0.5 size-5 shrink-0" aria-hidden />
          <div>
            <p className="text-link font-semibold">Performance not confirmed</p>
            <p className="mt-1 text-[0.8125rem]">
              Labels are still arriving. Drift does not say that the model got worse.
            </p>
          </div>
        </div>
      </div>
    </Panel>
  );
}

/** The feature and the window are in the address, and every part of the page follows them. */
export function MonitoringView({ report }: { report: DriftReport }) {
  const view = useView();
  const days = view.pick("days", WINDOWS);
  const feature =
    report.features.find(({ id }) => id === view.search.get("feature")) ?? report.features[0];
  const trend = feature.trend.slice(-Number(days));
  const ranking = ranked(report);
  const highest = Math.max(...ranking.map(latestPsi), report.threshold);
  const { incident } = report;
  // The incident is about the feature that drifted first, so it is not drawn on another one.
  const marked =
    feature === ranking[0] && trend.some(({ day }) => day === incident.day) ? incident : undefined;
  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <p className="mr-3">
          <span className="text-ink-secondary mb-1 block text-xs font-medium">Model</span>
          <span className="flex min-h-9 items-center gap-2 font-medium">
            <Layers className="text-link size-4" aria-hidden />
            {report.model}
          </span>
        </p>
        <FilterSelect
          label="Time window"
          value={days}
          options={WINDOWS.map((value) => ({ value, label: `Last ${value} days` }))}
          onChange={(value) => {
            view.change({ days: value });
          }}
        />
        <FilterSelect
          label="Feature"
          value={feature.id}
          options={report.features.map(({ id, name }) => ({ value: id, label: name }))}
          onChange={(value) => {
            view.change({ feature: value });
          }}
        />
      </div>
      <div className="grid gap-4 lg:grid-cols-12">
        <Panel
          title={`Distribution of ${feature.name.toLowerCase()}`}
          badge={<FixtureBadge />}
          description="The reference against the newest day, in the same bins."
          className="lg:col-span-7"
        >
          <HistogramChart
            label={`Reference and current distribution of ${feature.name.toLowerCase()}`}
            unit={feature.unit}
            bins={feature.bins}
          />
        </Panel>
        <div className="grid min-w-0 gap-4 lg:col-span-5">
          <Panel
            title="Drift trend"
            badge={<DriftBadge drifted={latestPsi(feature) > report.threshold} />}
            description={`Population stability index of ${feature.name.toLowerCase()}.`}
            action={marked && <TextLink to={`/incidents/${marked.id}`}>Open {marked.id}</TextLink>}
          >
            <SeriesChart
              label={`Drift of ${feature.name.toLowerCase()} by day`}
              x={{ title: "Day", format: formatReplayDay, ticks: trend.map(({ day }) => day) }}
              y={{ title: "PSI", format: psi, domain: [0, 0.2] }}
              height={190}
              threshold={{
                value: report.threshold,
                label: `Limit ${psi(report.threshold)}`,
              }}
              {...(marked && {
                events: [{ x: marked.day, label: marked.id, tone: "rose" as const }],
              })}
              series={[
                {
                  id: "psi",
                  label: `PSI of ${feature.name.toLowerCase()}`,
                  color: "var(--color-series)",
                  points: trend.map(({ day, psi: y }) => ({ x: day, y })),
                },
              ]}
            />
          </Panel>
          <Panel
            title="Drift by feature"
            badge={<FixtureBadge>Illustrative</FixtureBadge>}
            description="The newest day. Choose one to see its charts."
          >
            <ul className="divide-grid divide-y">
              {ranking.map((item) => {
                const value = latestPsi(item);
                const drifted = value > report.threshold;
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      aria-pressed={item === feature}
                      className="hover:bg-subtle aria-pressed:bg-selected grid min-h-10 w-full cursor-pointer grid-cols-[minmax(0,1fr)_2.5rem_auto] items-center gap-3 rounded-md px-2 text-left text-[0.8125rem] sm:grid-cols-[8.5rem_2.5rem_minmax(0,1fr)_7.5rem]"
                      onClick={() => {
                        view.change({ feature: item.id });
                      }}
                    >
                      <span className="font-medium">{item.name}</span>
                      <span className="tabular-nums">{psi(value)}</span>
                      <span className="hidden sm:block">
                        <ProgressBar
                          value={value}
                          max={highest}
                          className={drifted ? "bg-series-other" : "bg-series"}
                        />
                      </span>
                      <span className="justify-self-end">
                        <DriftBadge drifted={drifted} />
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </Panel>
        </div>
        <LabelMaturity labels={report.labels} />
      </div>
      <IntegrityStrip
        label="Origin of the report"
        origins={[
          { icon: FileText, label: "Report", value: report.id },
          { icon: SlidersHorizontal, label: "Method", value: report.method },
          { icon: Database, label: "Sample", value: "Every transaction, not weighted" },
        ]}
      />
    </>
  );
}
