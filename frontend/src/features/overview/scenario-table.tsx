import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { scenarioLabel } from "@/evidence/labels";
import type { Scenario } from "@/evidence/schema";
import { formatCost, formatCount, formatThreshold } from "@/lib/format";

export function ScenarioTable({ scenarios }: { scenarios: readonly Scenario[] }) {
  return (
    <Table label="Simulated cost by premise">
      <thead>
        <tr>
          <TableHead>Premise</TableHead>
          <TableHead numeric>Cost</TableHead>
          <TableHead numeric>Missed fraud</TableHead>
          <TableHead numeric>Good declined</TableHead>
          <TableHead numeric>Reviews</TableHead>
          <TableHead numeric>Review from</TableHead>
          <TableHead numeric>Decline from</TableHead>
        </tr>
      </thead>
      <tbody>
        {scenarios.map((scenario) => (
          <tr key={scenario.scenario}>
            <TableRowHead className="min-w-48">{scenarioLabel(scenario.scenario)}</TableRowHead>
            <TableCell numeric>{formatCost(scenario.total_cost)}</TableCell>
            <TableCell numeric>{formatCost(scenario.fraud_loss)}</TableCell>
            <TableCell numeric>{formatCount(scenario.false_declines)}</TableCell>
            <TableCell numeric>{formatCount(scenario.reviews)}</TableCell>
            <TableCell numeric>{formatThreshold(scenario.review_threshold)}</TableCell>
            <TableCell numeric>{formatThreshold(scenario.decline_threshold)}</TableCell>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
