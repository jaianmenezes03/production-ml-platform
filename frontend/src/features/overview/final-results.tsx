import { useSearchParams } from "react-router";
import { CostChart } from "@/components/charts/cost-chart";
import { CostPremisesList } from "@/components/data/cost-premises";
import { FieldList } from "@/components/data/field-list";
import { Code, CommitLink } from "@/components/data/identifiers";
import { MetricTile, NotMeasured } from "@/components/data/metric-value";
import { EmptyState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { GROUPS, intervalLabel, modelLabel, scenarioLabel } from "@/evidence/labels";
import type { Evaluation, History } from "@/evidence/schema";
import { findChampion, type ChampionRecord } from "@/evidence/select";
import {
  formatCost,
  formatCount,
  formatDay,
  formatFixed,
  formatRange,
  type Interval,
} from "@/lib/format";
import { cn } from "@/lib/cn";
import { ScenarioTable } from "./scenario-table";

const SPLITS = ["test", "validation"] as const;
type Split = (typeof SPLITS)[number];

function SplitChoice({ current }: { current: Split }) {
  return (
    <nav aria-label="Split" className="border-ink-secondary inline-flex rounded-md border p-0.5">
      {SPLITS.map((split) => (
        <TextLink
          key={split}
          to={{ search: `?split=${split}` }}
          replace
          preventScrollReset
          aria-current={split === current ? "true" : undefined}
          className={cn(
            "text-ink hover:bg-grid flex min-h-9 items-center rounded px-3 no-underline",
            split === current && "bg-ink text-panel hover:bg-ink font-medium",
          )}
        >
          {GROUPS[split]}
        </TextLink>
      ))}
    </nav>
  );
}

function RankingTile({
  label,
  interval,
  digits,
  confidence,
}: {
  label: string;
  interval: Interval;
  digits: number;
  confidence: string;
}) {
  const format = (value: number) => formatFixed(value, digits);
  return (
    <MetricTile
      label={label}
      value={format(interval.estimate)}
      note={`${confidence}, ${formatRange(interval, format)}`}
    />
  );
}

function Results({
  evaluation,
  split,
  confidence,
}: {
  evaluation: Evaluation;
  split: Split;
  confidence: string;
}) {
  const { metrics, scenarios } = evaluation;
  const [baseline] = scenarios;
  return (
    <>
      <dl className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <RankingTile label="PR-AUC" interval={metrics.pr_auc} digits={3} confidence={confidence} />
        <MetricTile
          label="Simulated cost"
          value={formatCost(baseline.total_cost)}
          note="No interval was measured"
        />
        <MetricTile
          label="Simulated cost of approving everything"
          value={formatCost(baseline.approve_all_cost)}
          note="On the same transactions"
        />
        <MetricTile
          label="Good transactions declined"
          value={formatCount(baseline.false_declines)}
          note={`${formatCount(baseline.reviews)} transactions sent to review`}
        />
        <RankingTile
          label="ROC-AUC"
          interval={metrics.roc_auc}
          digits={4}
          confidence={confidence}
        />
        <RankingTile
          label="Brier score"
          interval={metrics.brier}
          digits={5}
          confidence={confidence}
        />
      </dl>
      <Panel
        title="Simulated cost by premise"
        description={
          split === "test"
            ? "Each line changes one premise. Its thresholds were chosen on validation and applied to test unchanged."
            : "Each line changes one premise, with its thresholds chosen on these same rows."
        }
      >
        <CostChart
          label={`Simulated cost by premise on ${split}. The table below has the same values.`}
          bars={scenarios.map((scenario) => ({
            name: scenarioLabel(scenario.scenario),
            cost: scenario.total_cost,
          }))}
        />
        <ScenarioTable scenarios={scenarios} />
      </Panel>
    </>
  );
}

function ChampionResults({ champion, split }: { champion: ChampionRecord; split: Split }) {
  const { run, version } = champion;
  const evaluation = run.evaluations[split];
  return (
    <>
      <Panel
        title={`${modelLabel(run.model)}, version ${version.version}`}
        description={
          split === "test"
            ? "The test split was opened once, after the model and its thresholds were fixed."
            : "Validation chose the model and its thresholds, so these numbers favor it."
        }
      >
        <div className="space-y-5">
          <SplitChoice current={split} />
          <FieldList
            fields={[
              {
                label: "Period",
                value: evaluation ? (
                  `${formatDay(evaluation.split_period.first_timestamp)} to ${formatDay(evaluation.split_period.last_timestamp)}`
                ) : (
                  <NotMeasured />
                ),
              },
              {
                label: "Transactions",
                value: evaluation ? formatCount(evaluation.rows) : <NotMeasured />,
              },
              {
                label: "Frauds",
                value: evaluation ? formatCount(evaluation.frauds) : <NotMeasured />,
              },
              {
                label: "Version",
                value: (
                  <TextLink to={`/registry/versions/${version.version}`}>
                    Origin of version {version.version}
                  </TextLink>
                ),
              },
              { label: "Commit", value: <CommitLink commit={run.git_commit} /> },
              { label: "Run in MLflow", value: <Code>{run.run_id}</Code> },
            ]}
          />
        </div>
      </Panel>
      {evaluation ? (
        <Results evaluation={evaluation} split={split} confidence={intervalLabel(run)} />
      ) : (
        <Panel title="Results">
          <EmptyState title={`This run was not measured on ${split}`}>
            <p>There is no result to show, which is different from a result of zero.</p>
          </EmptyState>
        </Panel>
      )}
      <Panel
        title="Cost premises"
        description="Approved simulated premises, and not real market costs."
      >
        <CostPremisesList premises={version.cost_premises} />
      </Panel>
    </>
  );
}

export function FinalResults({ history }: { history: History }) {
  const [search] = useSearchParams();
  const split = SPLITS.find((name) => name === search.get("split")) ?? "test";
  const champion = findChampion(history);
  if (!champion) {
    return (
      <Panel title="Final results">
        <EmptyState title="There is no champion yet">
          <p>
            No version passed every gate, so there is no model to report.{" "}
            <TextLink to="/registry">See the attempts</TextLink>
          </p>
        </EmptyState>
      </Panel>
    );
  }
  return <ChampionResults champion={champion} split={split} />;
}
