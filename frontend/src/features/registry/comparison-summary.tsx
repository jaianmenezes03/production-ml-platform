import type { ReactNode } from "react";
import { NotMeasured } from "@/components/data/metric-value";
import { Badge } from "@/components/ui/badge";
import { Panel } from "@/components/ui/panel";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { modelLabel } from "@/evidence/labels";
import type { Attempt } from "@/evidence/schema";
import { formatCost, formatCount, formatFixed } from "@/lib/format";
import { baselineCost, type Side } from "./comparison";
import { AttemptBadge } from "./result-badge";

const ROWS: { name: string; of: (side: Side) => string }[] = [
  {
    name: "PR-AUC",
    of: ({ run }) => formatFixed(run.evaluations.validation.metrics.pr_auc.estimate, 3),
  },
  {
    name: "ROC-AUC",
    of: ({ run }) => formatFixed(run.evaluations.validation.metrics.roc_auc.estimate, 4),
  },
  {
    name: "Brier score",
    of: ({ run }) => formatFixed(run.evaluations.validation.metrics.brier.estimate, 5),
  },
  { name: "Simulated cost", of: ({ run }) => formatCost(baselineCost(run.evaluations.validation)) },
  {
    name: "Good declined",
    of: ({ run }) => formatCount(run.evaluations.validation.scenarios[0].false_declines),
  },
];

const promotion = (attempt: Attempt | undefined): ReactNode =>
  attempt ? <AttemptBadge attempt={attempt} /> : <NotMeasured>Never tried</NotMeasured>;

export function ComparisonSummary({
  sides,
  attempts,
}: {
  sides: [Side, Side];
  attempts: [Attempt | undefined, Attempt | undefined];
}) {
  const [champion, challenger] = sides;
  return (
    <Panel
      title="Comparison summary"
      badge={<Badge tone="accent">Validation</Badge>}
      className="lg:col-span-4"
    >
      <Table label="Comparison summary">
        <thead>
          <tr>
            <TableHead>Metric</TableHead>
            {sides.map(({ version, run }) => (
              <TableHead key={version.version} className="h-12 whitespace-normal">
                {modelLabel(run.model)} v{version.version}
              </TableHead>
            ))}
          </tr>
        </thead>
        <tbody>
          {ROWS.map(({ name, of }) => (
            <tr key={name}>
              <TableRowHead>{name}</TableRowHead>
              <TableCell className="text-link font-semibold">{of(champion)}</TableCell>
              <TableCell>{of(challenger)}</TableCell>
            </tr>
          ))}
          <tr>
            <TableRowHead>Promotion</TableRowHead>
            {attempts.map((attempt, index) => (
              <TableCell key={index}>{promotion(attempt)}</TableCell>
            ))}
          </tr>
        </tbody>
      </Table>
    </Panel>
  );
}
