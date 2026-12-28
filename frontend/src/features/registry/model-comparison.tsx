import { Figure, NotMeasured } from "@/components/data/metric-value";
import { EmptyState } from "@/components/feedback/states";
import { Badge } from "@/components/ui/badge";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { modelLabel } from "@/evidence/labels";
import type { History, ModelVersion, TrainingRun } from "@/evidence/schema";
import { findChampion, findRun } from "@/evidence/select";
import { formatCost, formatFixed, formatRange } from "@/lib/format";
import { AttemptBadge } from "./result-badge";

function VersionCard({
  history,
  version,
  role,
}: {
  history: History;
  version: ModelVersion;
  role: string;
}) {
  const run = findRun(history, version.run_id);
  const validation = run?.evaluations.validation;
  const [baseline] = validation?.scenarios ?? [];
  return (
    <div className="border-grid bg-subtle min-w-0 rounded-xl border p-4">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <TextLink to={`/registry/versions/${version.version}`}>
          {history.model_name} {version.version}
        </TextLink>
        <Badge tone={role === "Champion" ? "accent" : "neutral"}>{role}</Badge>
      </div>
      <p className="text-ink-secondary mb-3 text-xs">
        {run ? modelLabel(run.model) : "Unknown model"} · validation split
      </p>
      <dl className="grid gap-3 sm:grid-cols-2">
        <div>
          <dt className="text-ink-secondary text-xs">PR-AUC</dt>
          <dd className="mt-1 font-semibold tabular-nums">
            {validation ? formatFixed(validation.metrics.pr_auc.estimate, 3) : <NotMeasured />}
          </dd>
          <dd className="text-ink-secondary text-xs">
            {validation
              ? formatRange(validation.metrics.pr_auc, (value) => formatFixed(value, 3))
              : "Not measured"}
          </dd>
        </div>
        <div>
          <dt className="text-ink-secondary text-xs">Simulated cost</dt>
          <dd className="mt-1 font-semibold tabular-nums">
            {baseline ? <Figure>{formatCost(baseline.total_cost)}</Figure> : <NotMeasured />}
          </dd>
        </div>
      </dl>
    </div>
  );
}

function Lineage({ run, version }: { run: TrainingRun; version: ModelVersion }) {
  const steps = [
    ["Dataset", "Sparkov splits, recorded by checksum"],
    ["Validation", "Thresholds chosen on validation"],
    ["Training run", run.run_id],
    ["Registry", `Version ${version.version}`],
    ["Release", "Not available, arrives with Phase 5"],
  ] as const;
  return (
    <ol className="grid gap-3 sm:grid-cols-5">
      {steps.map(([title, detail], index) => (
        <li key={title} className="border-grid bg-panel rounded-lg border p-3">
          <p className="text-ink-secondary text-xs">
            {index + 1}. {title}
          </p>
          <p className="mt-1 text-xs break-all">{detail}</p>
        </li>
      ))}
    </ol>
  );
}

export function ModelComparison({ history }: { history: History }) {
  const champion = findChampion(history);
  const candidate = history.versions.find(
    (version) => version.version !== history.champion?.version,
  );
  const blocked = history.attempts.find((attempt) => attempt.report?.result === "blocked");

  if (!champion) {
    return (
      <Panel title="Champion and candidate">
        <EmptyState title="Nothing to compare yet">
          <p>No version passed every gate, so there is nothing to compare.</p>
        </EmptyState>
      </Panel>
    );
  }

  return (
    <>
      <Panel
        title="Champion and candidate"
        description="Compared on validation only. Test metrics of one version are not set beside validation metrics of another."
      >
        <div className="grid gap-4 lg:grid-cols-2">
          <VersionCard history={history} version={champion.version} role="Champion" />
          {candidate ? (
            <VersionCard history={history} version={candidate} role="Candidate" />
          ) : (
            <EmptyState title="There is no other version">
              <p>A comparison needs two registered versions.</p>
            </EmptyState>
          )}
        </div>
      </Panel>
      <Panel title="Model lineage" description="Recorded origin of the champion. Read only.">
        <Lineage run={champion.run} version={champion.version} />
      </Panel>
      {blocked && (
        <Panel title="Promotion check" description="Gates of the blocked attempt, as recorded.">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <TextLink to={`/registry/attempts/${blocked.attempt_id}`}>Open the attempt</TextLink>
            <AttemptBadge attempt={blocked} />
          </div>
          <ul className="space-y-2">
            {blocked.report?.gates.map((gate) => (
              <li key={gate.gate} className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="font-mono text-xs">{gate.gate}</span>
                <span className={gate.passed ? "text-passed" : "text-blocked"}>
                  {gate.passed ? "Passed" : "Blocked"}
                </span>
                <span className="text-ink-secondary w-full text-xs">{gate.reason}</span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </>
  );
}
