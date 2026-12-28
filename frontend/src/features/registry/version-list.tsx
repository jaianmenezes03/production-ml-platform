import { CommitLink } from "@/components/data/identifiers";
import { EmptyState } from "@/components/feedback/states";
import { Badge } from "@/components/ui/badge";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { TextLink } from "@/components/ui/text-link";
import { modelLabel } from "@/evidence/labels";
import type { History } from "@/evidence/schema";
import { findRun } from "@/evidence/select";
import { formatInstant, formatThreshold } from "@/lib/format";

export function VersionList({ history }: { history: History }) {
  if (history.versions.length === 0) {
    return (
      <EmptyState title="There are no versions yet">
        <p>No official run was registered as a version of the model.</p>
      </EmptyState>
    );
  }
  return (
    <Table label="Versions">
      <thead>
        <tr>
          <TableHead>Version</TableHead>
          <TableHead>Model</TableHead>
          <TableHead>Registered</TableHead>
          <TableHead className="text-right">Review from</TableHead>
          <TableHead className="text-right">Decline from</TableHead>
          <TableHead>Commit</TableHead>
        </tr>
      </thead>
      <tbody>
        {history.versions.toReversed().map((version) => (
          <tr key={version.version}>
            <TableRowHead className="whitespace-nowrap">
              <TextLink to={`/registry/versions/${version.version}`}>
                Version {version.version}
              </TextLink>{" "}
              {history.champion?.version === version.version && <Badge>Champion</Badge>}
            </TableRowHead>
            <TableCell>{modelLabel(findRun(history, version.run_id)?.model ?? "")}</TableCell>
            <TableCell className="whitespace-nowrap">{formatInstant(version.created_at)}</TableCell>
            <TableCell className="text-right">
              {formatThreshold(version.review_threshold)}
            </TableCell>
            <TableCell className="text-right">
              {formatThreshold(version.decline_threshold)}
            </TableCell>
            <TableCell>
              <CommitLink commit={version.git_commit} />
            </TableCell>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
