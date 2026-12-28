import {
  Clock,
  Cpu,
  Database,
  FingerprintPattern,
  Gauge,
  Layers,
  MemoryStick,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import { SeriesChart } from "@/components/charts/series-chart";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { IntegrityStrip } from "@/components/data/integrity-strip";
import { Settle } from "@/components/motion";
import { CategoryBar } from "@/components/tremor/category-bar";
import { ProgressBar } from "@/components/tremor/progress-bar";
import { Badge } from "@/components/ui/badge";
import { FilterSelect } from "@/components/ui/filter-select";
import { Panel } from "@/components/ui/panel";
import { formatCount, formatFixed, formatNumber, formatShare } from "@/lib/format";
import { useView } from "@/lib/use-view";
import {
  atConcurrency,
  comparable,
  isBlocked,
  METRICS,
  nearest,
  REQUIRED_PARITY,
  type BenchmarkRun,
  type Choice,
  type Measurement,
  type Metric,
  type Runtime,
} from "./benchmarks";

const COLORS = ["var(--color-series)", "var(--color-series-other)", "var(--color-series-third)"];
const BARS = ["bg-series", "bg-series-other", "bg-series-third"];
const STAGES = ["bg-series-soft", "bg-selected", "bg-series-other-soft", "bg-series-third-soft"];
const milliseconds = (value: number) => `${formatFixed(value, 1)} ms`;
const exactShare = (value: number) => `${formatNumber(Number((value * 100).toFixed(4)))}%`;

function Selected({
  row,
  runtime,
  metric,
}: {
  row: Measurement;
  runtime: Runtime;
  metric: Metric;
}) {
  const facts: [LucideIcon, string, string][] = [
    [Gauge, "Throughput", `${formatCount(row.throughput)} requests/s`],
    [Layers, "Requests at a time", formatCount(row.concurrency)],
    [Clock, "p50, p95 and p99", [row.p50, row.p95, row.p99].map(milliseconds).join(", ")],
    [Cpu, "CPU, of its limit", formatShare(row.cpu)],
    [MemoryStick, "Memory (RSS)", `${formatCount(row.memory)} MB`],
  ];
  return (
    <Settle>
      <p className="text-link text-4xl font-semibold tracking-tight tabular-nums">
        {milliseconds(row[metric])}
      </p>
      <p className="text-ink-secondary mt-1 flex flex-wrap items-center gap-2">
        {runtime.name}, {metric}
        {isBlocked(runtime) && <Badge tone="blocked">Blocked by parity</Badge>}
      </p>
      <dl className="divide-grid mt-3 divide-y">
        {facts.map(([Icon, label, value]) => (
          <div key={label} className="flex items-center gap-3 py-2.5">
            <Icon className="text-link size-4 shrink-0" aria-hidden />
            <dt className="text-ink-secondary">{label}</dt>
            <dd className="ml-auto text-right font-medium tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </Settle>
  );
}

const valuesOf = (choices: [Choice, ...Choice[]]): [string, ...string[]] => {
  const [first, ...others] = choices;
  return [first.value, ...others.map(({ value }) => value)];
};

export function InferenceLab({ run }: { run: BenchmarkRun }) {
  const view = useView();
  const workload = view.pick("workload", valuesOf(run.workloads));
  const hardware = view.pick("hardware", valuesOf(run.hardware));
  const metric = view.pick("metric", METRICS);
  const rows = comparable(run, workload, hardware);
  // A point of another workload is not in these rows, so it is never shown with them.
  const row =
    rows.find(({ id }) => id === view.search.get("point")) ??
    rows.find(({ concurrency }) => concurrency === 8) ??
    rows[0];
  const runtime = run.runtimes.find(({ id }) => id === row?.runtime);
  const same = row ? atConcurrency(rows, run.runtimes, row.concurrency) : [];
  const fastest = Math.max(...same.map((item) => item.row.throughput));
  const total = run.trace.stages.reduce((sum, stage) => sum + stage.milliseconds, 0);
  const pick = (id: string | undefined) => {
    view.change({ point: id ?? null });
  };
  return (
    <>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <FilterSelect
          label="Workload"
          value={workload}
          options={run.workloads}
          onChange={(value) => {
            view.change({ workload: value, point: null });
          }}
        />
        <FilterSelect
          label="Hardware"
          value={hardware}
          options={run.hardware}
          onChange={(value) => {
            view.change({ hardware: value, point: null });
          }}
        />
        <FilterSelect
          label="Latency"
          value={metric}
          options={METRICS.map((value) => ({ value, label: value }))}
          onChange={(value) => {
            view.change({ metric: value });
          }}
        />
        <FilterSelect
          label="Measured point"
          value={row?.id ?? ""}
          options={rows.map((item) => ({
            value: item.id,
            label: `${run.runtimes.find(({ id }) => id === item.runtime)?.name ?? item.runtime}, ${item.concurrency} at a time`,
          }))}
          onChange={pick}
        />
      </div>
      <div className="grid gap-4 lg:grid-cols-12">
        <Panel
          title="Latency and throughput"
          badge={<FixtureBadge />}
          description={`${metric} for each measured point. Lower and to the right is better.`}
          className="lg:col-span-8"
        >
          <SeriesChart
            label={`${metric} latency by throughput`}
            x={{ title: "Requests per second", format: formatCount, domain: [0, "auto"] }}
            y={{ title: `${metric} latency (ms)`, format: (value) => formatFixed(value, 1) }}
            series={run.runtimes.map((item, index) => ({
              id: item.id,
              label: item.name,
              color: COLORS[index] ?? "var(--color-series)",
              points: rows
                .filter((entry) => entry.runtime === item.id)
                .map((entry) => ({ x: entry.throughput, y: entry[metric] })),
            }))}
            height={320}
            selected={row && { x: row.throughput, y: row[metric] }}
            onSelect={(throughput) => {
              pick(nearest(rows, throughput)?.id);
            }}
          />
        </Panel>
        <Panel
          title="Selected point"
          badge={<FixtureBadge>Illustrative</FixtureBadge>}
          className="bg-subtle lg:col-span-4"
        >
          <div aria-live="polite">
            {row && runtime && (
              <Selected key={row.id} row={row} runtime={runtime} metric={metric} />
            )}
          </div>
        </Panel>
        <Panel
          title="Where the time goes"
          badge={<FixtureBadge>Illustrative</FixtureBadge>}
          description="One traced request, so its stages add up. A p95 of each stage would not."
          action={<Badge tone="accent">Total {milliseconds(total)}</Badge>}
          className="lg:col-span-5"
        >
          <CategoryBar
            categories={run.trace.stages.map((stage, index) => ({
              label: stage.name,
              value: stage.milliseconds,
              className: STAGES[index] ?? "bg-subtle",
            }))}
            format={milliseconds}
          />
          <dl className="mt-4 grid grid-cols-2 gap-3 text-[0.8125rem] sm:grid-cols-4">
            {run.trace.stages.map((stage, index) => (
              <div key={stage.name}>
                <dt className="flex items-center gap-2 font-medium">
                  <span
                    aria-hidden
                    className={`border-control size-2.5 rounded-full border ${STAGES[index] ?? ""}`}
                  />
                  {stage.name}
                </dt>
                <dd className="text-ink-secondary mt-0.5 tabular-nums">
                  {milliseconds(stage.milliseconds)} ({formatShare(stage.milliseconds / total)})
                </dd>
              </div>
            ))}
          </dl>
        </Panel>
        <Panel
          title="Runtime comparison"
          badge={<FixtureBadge>Illustrative</FixtureBadge>}
          description={`The same workload and hardware, with ${row?.concurrency ?? 0} requests at a time.`}
          className="lg:col-span-7"
        >
          <ul className="divide-grid divide-y">
            {same.map(({ runtime: item, row: measured }, index) => (
              <li
                key={item.id}
                className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1.5 py-2.5 sm:grid-cols-[9rem_4.5rem_minmax(0,1fr)_7.5rem]"
              >
                <span className="font-medium">{item.name}</span>
                <span className="text-right tabular-nums">{milliseconds(measured[metric])}</span>
                <ProgressBar
                  value={measured.throughput}
                  max={fastest}
                  className={BARS[index] ?? "bg-series"}
                />
                <span className="text-right tabular-nums">
                  {formatCount(measured.throughput)} req/s
                </span>
              </li>
            ))}
          </ul>
          {run.runtimes.filter(isBlocked).map((item) => (
            <p
              key={item.id}
              className="bg-rose-soft text-rose mt-3 flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-lg px-3.5 py-2.5"
            >
              <TriangleAlert className="size-5 shrink-0" aria-hidden />
              <span className="font-medium">Decision parity of {item.name}</span>
              <span className="tabular-nums">
                {exactShare(item.parity)}, and {exactShare(REQUIRED_PARITY)} is required
              </span>
              <Badge tone="blocked" className="ml-auto">
                Blocked, also when it is faster
              </Badge>
            </p>
          ))}
        </Panel>
      </div>
      <IntegrityStrip
        label="Origin of the benchmark"
        origins={[
          { icon: Gauge, label: "Run", value: run.id },
          { icon: Clock, label: "Conditions", value: run.conditions },
          { icon: Layers, label: "Schema", value: run.origins.schema },
          { icon: FingerprintPattern, label: "Digest", value: run.origins.digest },
          { icon: Database, label: "Data", value: run.origins.data },
        ]}
      />
    </>
  );
}
