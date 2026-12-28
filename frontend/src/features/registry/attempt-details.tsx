import { CostPremisesList } from "@/components/data/cost-premises";
import { FieldList } from "@/components/data/field-list";
import { Code, CommitLink } from "@/components/data/identifiers";
import { Figure, NotMeasured } from "@/components/data/metric-value";
import { EmptyState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";
import { ExternalLink, TextLink } from "@/components/ui/text-link";
import { modelLabel } from "@/evidence/labels";
import type { Attempt, AttemptReport, History } from "@/evidence/schema";
import { findRun } from "@/evidence/select";
import {
  formatCost,
  formatCount,
  formatInstant,
  formatNumber,
  formatRange,
  formatShare,
} from "@/lib/format";
import { PROMOTION_RULES_URL } from "@/lib/links";
import { GateTable } from "./gate-table";
import { AttemptBadge } from "./result-badge";

function VersionLink({ version }: { version: AttemptReport["candidate"] }) {
  if (version === null) return <NotMeasured>None</NotMeasured>;
  return (
    <TextLink to={`/registry/versions/${version.version}`}>Version {version.version}</TextLink>
  );
}

function Comparison({ comparison }: { comparison: AttemptReport["comparison"] }) {
  if (comparison === null) {
    return (
      <EmptyState title="The costs were not compared">
        <p>There was no champion, or the candidate could not be measured. The gates say which.</p>
      </EmptyState>
    );
  }
  const { difference, confidence, resamples } = comparison;
  return (
    <FieldList
      fields={[
        {
          label: "Cost of the candidate minus the champion",
          value: <Figure>{formatCost(difference.estimate)}</Figure>,
        },
        {
          label: `${formatShare(confidence)} interval of the difference`,
          value: <Figure>{formatRange(difference, formatCost)}</Figure>,
        },
        { label: "Resamples, by card", value: <Figure>{formatCount(resamples)}</Figure> },
      ]}
    />
  );
}

function Report({ report }: { report: AttemptReport }) {
  return (
    <>
      <Panel
        title="Gates"
        description={
          <ExternalLink href={PROMOTION_RULES_URL}>
            Every gate must pass. Read the rules
          </ExternalLink>
        }
      >
        {report.refusal !== null && (
          <p className="border-attention/25 bg-attention-soft text-attention mb-4 rounded-md border px-3 py-2">
            Not measured. {report.refusal}
          </p>
        )}
        <GateTable gates={report.gates} />
      </Panel>
      <Panel title="Comparison with the champion">
        <Comparison comparison={report.comparison} />
      </Panel>
      <Panel title="Rules of this attempt" description="The limits are provisional.">
        <FieldList
          fields={[
            {
              label: "Highest share of the cost of approving everything",
              value: <Figure>{formatShare(report.rules.max_share_of_approve_all)}</Figure>,
            },
            {
              label: "Highest upper end of the difference, as a share of the champion cost",
              value: <Figure>{formatShare(report.rules.max_interval_share_of_champion)}</Figure>,
            },
            { label: "Confidence", value: <Figure>{formatShare(report.rules.confidence)}</Figure> },
            { label: "Resamples", value: <Figure>{formatNumber(report.rules.resamples)}</Figure> },
            { label: "Seed", value: <Code>{String(report.rules.seed)}</Code> },
          ]}
        />
        <h3 className="mt-6 mb-3 font-medium">Cost premises</h3>
        <CostPremisesList premises={report.cost_premises} />
      </Panel>
    </>
  );
}

export function AttemptDetails({ history, attempt }: { history: History; attempt: Attempt }) {
  const { report, candidate_run_id: runId } = attempt;
  const run = runId === null ? undefined : findRun(history, runId);
  return (
    <div className="space-y-5">
      <Panel title="Attempt">
        <FieldList
          fields={[
            { label: "Result", value: <AttemptBadge attempt={attempt} /> },
            { label: "Candidate", value: <VersionLink version={report?.candidate ?? null} /> },
            {
              label: "Champion at the time",
              value: report ? <VersionLink version={report.champion} /> : <NotMeasured />,
            },
            {
              label: "Model",
              value: run ? modelLabel(run.model) : <NotMeasured>Not an official run</NotMeasured>,
            },
            { label: "Started", value: <Figure>{formatInstant(attempt.started_at)}</Figure> },
            {
              label: "Ended",
              value:
                attempt.ended_at === null ? (
                  <NotMeasured>Not recorded</NotMeasured>
                ) : (
                  <Figure>{formatInstant(attempt.ended_at)}</Figure>
                ),
            },
            {
              label: "Run of the candidate",
              value:
                runId === null ? <NotMeasured>Not recorded</NotMeasured> : <Code>{runId}</Code>,
            },
            { label: "Id in MLflow", value: <Code>{attempt.attempt_id}</Code> },
            { label: "Commit that decided", value: <CommitLink commit={attempt.git_commit} /> },
          ]}
        />
      </Panel>
      {report ? (
        <Report report={report} />
      ) : (
        <Panel title="Gates">
          <EmptyState title="This attempt has no report">
            <p>It stopped before its gates were saved, so no gate passed or was blocked.</p>
          </EmptyState>
        </Panel>
      )}
    </div>
  );
}
