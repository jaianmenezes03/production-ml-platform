import type { ReactNode } from "react";
import { Checksums, Code } from "@/components/data/identifiers";
import { NotMeasured } from "@/components/data/metric-value";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import type { Gate } from "@/evidence/schema";
import { formatNumber } from "@/lib/format";
import { GATES, gateTitle } from "./gates";
import { GateBadge } from "./result-badge";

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

function GateValueCell({ gate, value }: { gate: Gate; value: Gate["value"] }) {
  // A digest is long, so it takes several lines and starts on the left.
  const short = value === null || typeof value === "number" || typeof value === "boolean";
  return (
    <TableCell numeric={short} className={short ? undefined : "min-w-52"}>
      <GateValue gate={gate} value={value} />
    </TableCell>
  );
}

export function GateTable({ gates }: { gates: Gate[] }) {
  return (
    <Table label="Gates">
      <thead>
        <tr>
          <TableHead>Gate</TableHead>
          <TableHead>Result</TableHead>
          <TableHead numeric>Value</TableHead>
          <TableHead numeric>Limit</TableHead>
          <TableHead>Reason</TableHead>
        </tr>
      </thead>
      <tbody>
        {gates.map((gate) => (
          <tr key={gate.gate}>
            <TableRowHead className="min-w-48">
              {gateTitle(gate.gate)}
              <span className="text-ink-secondary mt-0.5 block font-mono text-xs font-normal">
                {gate.gate}
              </span>
            </TableRowHead>
            <TableCell>
              <GateBadge passed={gate.passed} />
            </TableCell>
            <GateValueCell gate={gate} value={gate.value} />
            <GateValueCell gate={gate} value={gate.limit} />
            <TableCell className="text-ink-secondary min-w-56">{gate.reason}</TableCell>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
