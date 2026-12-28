import { CostChart } from "@/components/charts/cost-chart";
import { CostPremisesList } from "@/components/data/cost-premises";
import { FieldList } from "@/components/data/field-list";
import { Code, CommitLink } from "@/components/data/identifiers";
import { Figure, MetricTile, NotMeasured } from "@/components/data/metric-value";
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
import { SPLITS, useSplit, type Split } from "./split";

function SplitChoice({ current }: { current: Split }) {
  return (
    <nav aria-label="Split" className="border-grid bg-subtle inline-flex rounded-md border p-0.5">
      {SPLITS.map((split) => (
        <TextLink
          key={split}
          to={{ search: `?split=${split}` }}
          replace
          preventScrollReset
          aria-current={split === current ? "true" : undefined}
          className={cn(
            "text-ink-secondary hover:text-ink flex min-h-9 items-center rounded border border-transparent px-3 no-underline lg:min-h-7",
            split === current && "border-control bg-panel text-ink shadow-card font-medium",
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
  main = false,
}: {
  label: string;
  interval: Interval;
  digits: number;
  confidence: string;
  main?: boolean;
}) {
  const format = (value: number) => formatFixed(value, digits);
  return (
    <MetricTile
      main={main}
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
      <dl className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        <RankingTile
          main
          label="PR-AUC"
          interval={metrics.pr_auc}
          digits={3}
          confidence={confidence}
        />
        <MetricTile
          main
          label="Simulated cost"
          value={formatCost(baseline.total_cost)}
          note="No interval was measured"
        />
        <MetricTile
          main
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
        <div className="mb-4">
          <CostChart
            label={`Simulated cost by premise on ${split}. The table below has the same values.`}
            bars={scenarios.map((scenario) => ({
              name: scenarioLabel(scenario.scenario),
              cost: scenario.total_cost,
              main: scenario === baseline,
              details: [
                { label: "Missed fraud", value: formatCost(scenario.fraud_loss) },
                { label: "Good declined", value: formatCount(scenario.false_declines) },
                { label: "Reviews", value: formatCount(scenario.reviews) },
              ],
            }))}
          />
        </div>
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
        action={<SplitChoice current={split} />}
      >
        <FieldList
          fields={[
            {
              label: "Period",
              value: evaluation ? (
                <Figure>
                  {formatDay(evaluation.split_period.first_timestamp)} to{" "}
                  {formatDay(evaluation.split_period.last_timestamp)}
                </Figure>
              ) : (
                <NotMeasured />
              ),
            },
            {
              label: "Transactions",
              value: evaluation ? <Figure>{formatCount(evaluation.rows)}</Figure> : <NotMeasured />,
            },
            {
              label: "Frauds",
              value: evaluation ? (
                <Figure>{formatCount(evaluation.frauds)}</Figure>
              ) : (
                <NotMeasured />
              ),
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
  const split = useSplit();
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
