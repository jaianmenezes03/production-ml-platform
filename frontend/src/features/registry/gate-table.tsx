import type { ReactNode } from "react";
import { Checksums, Code } from "@/components/data/identifiers";
import { NotMeasured } from "@/components/data/metric-value";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import type { Gate } from "@/evidence/schema";
import { formatCost, formatNumber, formatShare } from "@/lib/format";
import { GateBadge } from "./result-badge";

const GATES: Record<string, { title: string; format?: (value: number) => string }> = {
  "origin.official_run": { title: "Finished official run" },
  "origin.commit_on_main": { title: "Commit on main" },
  "origin.data": { title: "Current data" },
  "integrity.files": { title: "Registered files" },
  "integrity.cost": { title: "Cost of the run, measured again", format: formatCost },
  "useful.cost": { title: "Cost as a share of approving everything", format: formatShare },
  "not_worse.cost": { title: "Cost against the champion", format: formatCost },
  "not_worse.interval": {
    title: "Upper end of the difference, as a share of the champion cost",
    format: formatShare,
  },
};

function GateValue({ gate, value }: { gate: Gate; value: Gate["value"] }): ReactNode {
  // The reason of the gate says more. A gate that passed had nothing to compare with.
  if (value === null) {
    return <NotMeasured>{gate.passed ? "Not applicable" : "Not measured"}</NotMeasured>;
  }
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return (GATES[gate.gate]?.format ?? formatNumber)(value);
  if (typeof value === "string") return <Code>{value}</Code>;
  return <Checksums checksums={value} />;
}

export function GateTable({ gates }: { gates: Gate[] }) {
  return (
    <Table label="Gates">
      <thead>
        <tr>
          <TableHead>Gate</TableHead>
          <TableHead>Result</TableHead>
          <TableHead>Value</TableHead>
          <TableHead>Limit</TableHead>
          <TableHead>Reason</TableHead>
        </tr>
      </thead>
      <tbody>
        {gates.map((gate) => (
          <tr key={gate.gate}>
            <TableRowHead className="min-w-44">
              {GATES[gate.gate]?.title ?? gate.gate}
              <span className="text-ink-secondary block text-xs font-normal">{gate.gate}</span>
            </TableRowHead>
            <TableCell>
              <GateBadge passed={gate.passed} />
            </TableCell>
            <TableCell className="min-w-40">
              <GateValue gate={gate} value={gate.value} />
            </TableCell>
            <TableCell className="min-w-40">
              <GateValue gate={gate} value={gate.limit} />
            </TableCell>
            <TableCell className="min-w-56">{gate.reason}</TableCell>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
