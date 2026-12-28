import { NotMeasured } from "@/components/data/metric-value";
import { ProgressBar } from "@/components/tremor/progress-bar";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";
import { formatCount, formatFixed, formatShare } from "@/lib/format";
import type { Judge } from "./results";

const BARS = ["bg-series-third", "bg-series-other", "bg-rose", "bg-series"];

export function JudgeTable({ judges }: { judges: Judge[] }) {
  return (
    <Table label="Judges">
      <thead>
        <tr>
          <TableHead>Judge</TableHead>
          <TableHead>Agreement with a person</TableHead>
          <TableHead numeric>Abstained</TableHead>
          <TableHead numeric>Cost of 1,000</TableHead>
          <TableHead numeric>p95</TableHead>
        </tr>
      </thead>
      <tbody>
        {judges.map(({ id, name, measured }, index) => (
          <tr key={id}>
            <TableRowHead>{name}</TableRowHead>
            {measured ? (
              <>
                <TableCell className="min-w-56">
                  <span className="grid grid-cols-[3.25rem_minmax(4rem,1fr)_4.5rem] items-center gap-3 tabular-nums">
                    <span className="font-medium">
                      {formatShare(measured.agreed / measured.labelled)}
                    </span>
                    <ProgressBar
                      value={measured.agreed}
                      max={measured.labelled}
                      className={BARS[index] ?? "bg-series"}
                    />
                    <span className="text-ink-secondary text-xs">
                      {formatCount(measured.agreed)} of {formatCount(measured.labelled)}
                    </span>
                  </span>
                </TableCell>
                <TableCell numeric>{formatShare(measured.abstained / measured.labelled)}</TableCell>
                <TableCell numeric>{formatFixed(measured.costPerThousand, 2)}</TableCell>
                <TableCell numeric>{formatFixed(measured.p95, 1)} ms</TableCell>
              </>
            ) : (
              <TableCell colSpan={4}>
                <NotMeasured>Provider unavailable, not evaluated</NotMeasured>
              </TableCell>
            )}
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
