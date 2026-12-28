import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { scenarioLabel } from "@/evidence/labels";
import type { Scenario } from "@/evidence/schema";
import { formatCost, formatCount, formatThreshold } from "@/lib/format";

export function ScenarioTable({ scenarios }: { scenarios: readonly Scenario[] }) {
  return (
    <Table label="Simulated cost by premise" className="mt-4">
      <thead>
        <tr>
          <TableHead>Premise</TableHead>
          <TableHead className="text-right">Cost</TableHead>
          <TableHead className="text-right">Missed fraud</TableHead>
          <TableHead className="text-right">Good declined</TableHead>
          <TableHead className="text-right">Reviews</TableHead>
          <TableHead className="text-right">Review from</TableHead>
          <TableHead className="text-right">Decline from</TableHead>
        </tr>
      </thead>
      <tbody>
        {scenarios.map((scenario) => (
          <tr key={scenario.scenario}>
            <TableRowHead className="min-w-48">{scenarioLabel(scenario.scenario)}</TableRowHead>
            <TableCell className="text-right">{formatCost(scenario.total_cost)}</TableCell>
            <TableCell className="text-right">{formatCost(scenario.fraud_loss)}</TableCell>
            <TableCell className="text-right">{formatCount(scenario.false_declines)}</TableCell>
            <TableCell className="text-right">{formatCount(scenario.reviews)}</TableCell>
            <TableCell className="text-right">
              {formatThreshold(scenario.review_threshold)}
            </TableCell>
            <TableCell className="text-right">
              {formatThreshold(scenario.decline_threshold)}
            </TableCell>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
