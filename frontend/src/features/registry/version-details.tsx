import { CostPremisesList } from "@/components/data/cost-premises";
import { FieldList } from "@/components/data/field-list";
import { Checksums, Code, CommitLink } from "@/components/data/identifiers";
import { Figure } from "@/components/data/metric-value";
import { EmptyState } from "@/components/feedback/states";
import { Badge } from "@/components/ui/badge";
import { Panel } from "@/components/ui/panel";
import { TextLink } from "@/components/ui/text-link";
import { modelLabel } from "@/evidence/labels";
import type { History, ModelVersion } from "@/evidence/schema";
import { findRun } from "@/evidence/select";
import { formatCount, formatInstant, formatThreshold, shortId } from "@/lib/format";
import { AttemptBadge } from "./result-badge";

export function VersionDetails({ history, version }: { history: History; version: ModelVersion }) {
  const run = findRun(history, version.run_id);
  const attempts = history.attempts.filter(
    (attempt) => attempt.report?.candidate?.version === version.version,
  );
  return (
    <div className="space-y-5">
      <Panel title="Version">
        <FieldList
          fields={[
            { label: "Model", value: run && modelLabel(run.model) },
            {
              label: "Role",
              value:
                history.champion?.version === version.version ? (
                  <Badge tone="accent">Champion, not deployed</Badge>
                ) : (
                  "Not the champion"
                ),
            },
            { label: "Registered", value: <Figure>{formatInstant(version.created_at)}</Figure> },
            {
              label: "Review from a score of",
              value: <Figure>{formatThreshold(version.review_threshold)}</Figure>,
            },
            {
              label: "Decline from a score of",
              value: <Figure>{formatThreshold(version.decline_threshold)}</Figure>,
            },
            { label: "Digest of the files", value: <Code>{version.digest}</Code> },
          ]}
        />
      </Panel>
      <Panel title="Promotion attempts">
        {attempts.length === 0 ? (
          <EmptyState title="This version was never a candidate">
            <p>No attempt has it in its report.</p>
          </EmptyState>
        ) : (
          <ul className="space-y-2">
            {attempts.map((attempt) => (
              <li key={attempt.attempt_id} className="flex flex-wrap items-center gap-3">
                <TextLink to={`/registry/attempts/${attempt.attempt_id}`}>
                  <Code>{shortId(attempt.attempt_id)}</Code>
                </TextLink>
                <span className="text-ink-secondary font-mono text-xs">
                  {formatInstant(attempt.started_at)}
                </span>
                <AttemptBadge attempt={attempt} />
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <Panel title="Origin">
        <FieldList
          fields={[
            { label: "Run in MLflow", value: <Code>{version.run_id}</Code> },
            { label: "Commit", value: <CommitLink commit={version.git_commit} full /> },
            { label: "Trained", value: run && <Figure>{formatInstant(run.started_at)}</Figure> },
            { label: "Seed", value: run && <Code>{String(run.seed)}</Code> },
            {
              label: "Features",
              value: run && <Figure>{formatCount(run.features.length)}</Figure>,
            },
          ]}
        />
        <h3 className="mt-6 mb-2 font-medium">Checksums of the data</h3>
        <Checksums checksums={version.data_checksums} />
      </Panel>
      <Panel
        title="Cost premises"
        description="The simulated costs that the thresholds were chosen for."
      >
        <CostPremisesList premises={version.cost_premises} />
      </Panel>
    </div>
  );
}
