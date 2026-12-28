import { FieldList } from "@/components/data/field-list";
import { Code, CommitLink } from "@/components/data/identifiers";
import { Figure } from "@/components/data/metric-value";
import { EmptyState } from "@/components/feedback/states";
import { TextLink } from "@/components/ui/text-link";
import { modelLabel } from "@/evidence/labels";
import type { History } from "@/evidence/schema";
import { findChampion } from "@/evidence/select";
import { formatThreshold, shortId } from "@/lib/format";

export function ChampionSummary({ history }: { history: History }) {
  const champion = findChampion(history);
  if (!champion) {
    return (
      <EmptyState title="There is no champion yet">
        <p>No version passed every gate of the promotion.</p>
      </EmptyState>
    );
  }
  const { version, run, attemptId } = champion;
  return (
    <FieldList
      fields={[
        {
          label: "Version",
          value: (
            <TextLink to={`/registry/versions/${version.version}`}>
              {history.model_name} {version.version}, {modelLabel(run.model)}
            </TextLink>
          ),
        },
        {
          label: "Review from a score of",
          value: <Figure>{formatThreshold(version.review_threshold)}</Figure>,
        },
        {
          label: "Decline from a score of",
          value: <Figure>{formatThreshold(version.decline_threshold)}</Figure>,
        },
        {
          label: "Approved by attempt",
          value: (
            <TextLink to={`/registry/attempts/${attemptId}`}>
              <Code>{shortId(attemptId)}</Code>
            </TextLink>
          ),
        },
        { label: "Commit of the training", value: <CommitLink commit={version.git_commit} /> },
        { label: "Run in MLflow", value: <Code>{version.run_id}</Code> },
        { label: "Digest of the files", value: <Code>{version.digest}</Code> },
      ]}
    />
  );
}
