import { EmptyState } from "@/components/feedback/states";
import { Code } from "@/components/data/identifiers";
import { NotMeasured } from "@/components/data/metric-value";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { TextLink } from "@/components/ui/text-link";
import { modelLabel } from "@/evidence/labels";
import type { Attempt, History } from "@/evidence/schema";
import { findRun } from "@/evidence/select";
import { formatInstant, shortId } from "@/lib/format";
import { GateStrip } from "./gate-strip";
import { AttemptBadge, finishedReport } from "./result-badge";

function Candidate({ history, attempt }: { history: History; attempt: Attempt }) {
  const run =
    attempt.candidate_run_id === null ? undefined : findRun(history, attempt.candidate_run_id);
  const version = attempt.report?.candidate?.version;
  if (!run) return <NotMeasured>Not an official run</NotMeasured>;
  return `${modelLabel(run.model)}${version === undefined ? ", no version" : `, version ${version}`}`;
}

export function AttemptList({ history }: { history: History }) {
  if (history.attempts.length === 0) {
    return (
      <EmptyState title="There are no attempts yet">
        <p>Nobody tried to promote a model.</p>
      </EmptyState>
    );
  }
  return (
    <Table label="Promotion attempts">
      <thead>
        <tr>
          <TableHead>Attempt</TableHead>
          <TableHead>Started</TableHead>
          <TableHead>Candidate</TableHead>
          <TableHead>Result</TableHead>
          <TableHead>Gates</TableHead>
        </tr>
      </thead>
      <tbody>
        {history.attempts.toReversed().map((attempt) => {
          const report = finishedReport(attempt);
          return (
            <tr key={attempt.attempt_id}>
              <TableRowHead>
                <TextLink to={`/registry/attempts/${attempt.attempt_id}`}>
                  <Code>{shortId(attempt.attempt_id)}</Code>
                </TextLink>
              </TableRowHead>
              <TableCell className="font-mono text-xs whitespace-nowrap">
                {formatInstant(attempt.started_at)}
              </TableCell>
              <TableCell>
                <Candidate history={history} attempt={attempt} />
              </TableCell>
              <TableCell>
                <AttemptBadge attempt={attempt} />
              </TableCell>
              <TableCell>
                {report ? <GateStrip gates={report.gates} /> : <NotMeasured>No result</NotMeasured>}
              </TableCell>
            </tr>
          );
        })}
      </tbody>
    </Table>
  );
}
