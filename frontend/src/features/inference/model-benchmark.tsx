import type { ReactNode } from "react";
import { FieldList } from "@/components/data/field-list";
import { Code, CommitLink } from "@/components/data/identifiers";
import { ProgressBar } from "@/components/tremor/progress-bar";
import { Badge } from "@/components/ui/badge";
import { FilterSelect } from "@/components/ui/filter-select";
import { Panel } from "@/components/ui/panel";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import type { Benchmark } from "@/evidence/benchmark";
import { formatCount, formatFixed, formatNumber, formatShare } from "@/lib/format";
import { useView } from "@/lib/use-view";
import { BenchmarkLevels } from "./benchmark-levels";

const RUNTIMES = {
  saved: { name: "Saved model", bar: "bg-series-third" },
  xgboost: { name: "XGBoost, called directly", bar: "bg-series" },
  onnx: { name: "ONNX Runtime", bar: "bg-series-other" },
};
const milliseconds = (value: number) => `${formatFixed(value, 2)} ms`;
const METRICS = {
  cpu_ms: { label: "CPU per prediction", format: milliseconds },
  p50_ms: { label: "p50 latency", format: milliseconds },
  p95_ms: { label: "p95 latency", format: milliseconds },
  p99_ms: { label: "p99 latency", format: milliseconds },
  per_second: { label: "Predictions per second", format: formatCount },
  peak_memory_mb: {
    label: "Peak memory",
    format: (value: number) => `${formatCount(value)} MB`,
  },
};
type Metric = keyof typeof METRICS;
const NAMES = Object.keys(METRICS) as [Metric, ...Metric[]];

const clientsText = (clients: number) => `${clients} ${clients === 1 ? "client" : "clients"}`;

function Results({
  label,
  columns,
  rows,
}: {
  label: string;
  columns: string[];
  rows: [string, ...ReactNode[]][];
}) {
  return (
    <Table label={label}>
      <thead>
        <tr>
          <TableHead>Runtime</TableHead>
          {columns.map((name) => (
            <TableHead key={name} numeric>
              {name}
            </TableHead>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map(([name, ...values], row) => (
          <tr key={row}>
            <TableRowHead className="whitespace-nowrap">{name}</TableRowHead>
            {values.map((value, column) => (
              <TableCell key={column} numeric>
                {value}
              </TableCell>
            ))}
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

export function ModelBenchmark({ benchmark }: { benchmark: Benchmark }) {
  const { cases, chosen_threads: chosen, limits, load, machine, onnx_rule: rule } = benchmark;
  const view = useView();
  const metric = view.pick("metric", NAMES);
  const { label, format } = METRICS[metric];
  const compared = cases.filter((item) => item.threads === chosen[item.runtime]);
  const longest = Math.max(...compared.map((item) => item[metric].median));
  return (
    <div className="grid gap-4 lg:grid-cols-12">
      <Panel
        title="Runtime comparison"
        description={`The median of ${load.rounds} rounds, with the lowest and the highest. ${metric === "per_second" ? "Higher" : "Lower"} is better.`}
        action={
          <FilterSelect
            label="Measure"
            value={metric}
            options={NAMES.map((value) => ({ value, label: METRICS[value].label }))}
            onChange={(value) => {
              view.change({ metric: value });
            }}
          />
        }
        className="lg:col-span-8"
      >
        <div className="space-y-5">
          {[...new Set(compared.map(({ clients }) => clients))].map((clients) => (
            <section key={clients} aria-label={`${label}, ${clientsText(clients)}`}>
              <h3 className="text-ink-secondary text-xs font-medium">
                {clientsText(clients)} at a time
              </h3>
              <ul>
                {compared
                  .filter((item) => item.clients === clients)
                  .map(({ runtime, [metric]: value }) => (
                    <li
                      key={runtime}
                      className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 py-1.5 sm:grid-cols-[11rem_minmax(0,1fr)_12rem]"
                    >
                      <span className="font-medium">{RUNTIMES[runtime].name}</span>
                      <span className="text-right tabular-nums sm:order-last">
                        <strong className="font-semibold">{format(value.median)}</strong>{" "}
                        <span className="text-ink-secondary text-xs">
                          {format(value.lowest)} to {format(value.highest)}
                        </span>
                      </span>
                      <span className="col-span-2 sm:col-span-1">
                        <ProgressBar
                          value={value.median}
                          max={longest}
                          className={RUNTIMES[runtime].bar}
                        />
                      </span>
                    </li>
                  ))}
              </ul>
            </section>
          ))}
        </div>
      </Panel>
      <Panel
        title="ONNX Runtime"
        badge={
          <Badge tone={rule.passed ? "passed" : "blocked"}>
            {rule.passed ? "Passed the first half" : "Blocked"}
          </Badge>
        }
        className="lg:col-span-4"
      >
        <p className="text-2xl font-semibold tabular-nums">
          {formatShare(rule.lowest_saving)} to {formatShare(rule.highest_saving)}
        </p>
        <p className="mt-1">
          less CPU than XGBoost called directly. Every run needs at least{" "}
          {formatShare(rule.required_saving)}.
        </p>
        <p className="text-ink-secondary mt-3">
          The benchmark of the API has the other half of the rule. Until then the service uses
          XGBoost.
        </p>
      </Panel>
      <Panel
        title="Parity with the saved model"
        description="A version that changes a decision is not timed."
        className="lg:col-span-12"
      >
        <Results
          label="Parity with the saved model"
          columns={["Threads", "Rows", "Equal scores", "Other decisions", "Largest difference"]}
          rows={benchmark.parity.map((item) => [
            RUNTIMES[item.runtime].name,
            item.threads,
            formatCount(item.rows),
            formatCount(item.exact_rows),
            formatCount(item.different_decisions),
            formatNumber(item.largest_difference),
          ])}
        />
      </Panel>
      <Panel
        title="Every case"
        description={`The median of ${load.rounds} rounds of ${formatNumber(load.seconds_per_run)} seconds.`}
        className="lg:col-span-12"
      >
        <Results
          label="Every case"
          columns={["Threads", "Clients", ...NAMES.map((name) => METRICS[name].label)]}
          rows={cases.map((item) => [
            RUNTIMES[item.runtime].name,
            item.threads ?? "As saved",
            item.clients,
            ...NAMES.map((name) => METRICS[name].format(item[name].median)),
          ])}
        />
      </Panel>
      <BenchmarkLevels />
      <Panel title="Origin" className="lg:col-span-12">
        <FieldList
          fields={[
            { label: "Commit", value: <CommitLink commit={benchmark.commit} /> },
            { label: "Model digest", value: <Code>{benchmark.model_digest}</Code> },
            { label: "Image", value: <Code>{benchmark.image}</Code> },
            {
              label: "Data",
              value: `${formatCount(load.rows)} simulated rows of ${load.split}`,
            },
            {
              label: "Limits of the container",
              value: `${formatNumber(limits.cpus)} CPU, ${formatCount(limits.memory_mb)} MB`,
            },
            {
              label: "Machine",
              value: `${machine.processor}, Docker ${machine.docker} on ${machine.system}`,
            },
          ]}
        />
      </Panel>
    </div>
  );
}
