import type { ReactNode } from "react";
import { Table, TableCell, TableHead, TableRowHead } from "@/components/ui/table";

export interface Mark {
  label: string;
  color: string;
  /** A line has a dash of its own, so that the color is not the only difference. */
  dash?: string | undefined;
  area?: boolean;
}

export interface ChartValues {
  /** The first column names the row. */
  columns: [string, ...string[]];
  rows: [string, ...string[]][];
}

function MarkSample({ mark: { color, dash, area = false } }: { mark: Mark }) {
  return (
    <svg viewBox="0 0 24 12" className="h-3 w-6 shrink-0" aria-hidden>
      {area ? (
        <rect x="4" y="1" width="16" height="10" rx="2" fill={color} />
      ) : (
        <>
          <line
            x1="0"
            x2="24"
            y1="6"
            y2="6"
            stroke={color}
            strokeWidth="2"
            strokeDasharray={dash}
          />
          <circle cx="12" cy="6" r="3.5" fill={color} />
        </>
      )}
    </svg>
  );
}

/** A chart with its legend, and a table with the same values for who cannot read the drawing. */
export function ChartFrame({
  label,
  marks,
  values,
  children,
}: {
  label: string;
  marks: Mark[];
  values: ChartValues;
  children: ReactNode;
}) {
  const [, ...columns] = values.columns;
  return (
    <figure className="min-w-0">
      {children}
      <figcaption className="mt-2">
        <ul className="flex flex-wrap justify-center gap-x-6 gap-y-1.5 text-xs">
          {marks.map((mark) => (
            <li key={mark.label} className="flex items-center gap-2">
              <MarkSample mark={mark} />
              {mark.label}
            </li>
          ))}
        </ul>
        <details className="mt-2">
          <summary className="text-link w-fit cursor-pointer text-xs font-medium">
            Values as a table
          </summary>
          <div className="mt-2 max-h-64 overflow-y-auto px-4 pb-4 sm:px-5 sm:pb-5">
            <Table label={label}>
              <thead>
                <tr>
                  <TableHead>{values.columns[0]}</TableHead>
                  {columns.map((column) => (
                    <TableHead key={column} numeric>
                      {column}
                    </TableHead>
                  ))}
                </tr>
              </thead>
              <tbody>
                {values.rows.map(([name, ...cells]) => (
                  <tr key={name}>
                    <TableRowHead>{name}</TableRowHead>
                    {cells.map((cell, index) => (
                      <TableCell key={columns[index]} numeric>
                        {cell}
                      </TableCell>
                    ))}
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
        </details>
      </figcaption>
    </figure>
  );
}

export interface TooltipRow {
  label: string;
  value: string;
  color?: string;
}

export function ChartTooltip({ title, rows }: { title: string; rows: TooltipRow[] }) {
  return (
    <div className="border-grid bg-panel shadow-raised min-w-40 rounded-lg border px-3 py-2 text-xs">
      <p className="font-medium">{title}</p>
      <dl className="mt-1.5 space-y-1">
        {rows.map(({ label, value, color }) => (
          <div key={label} className="flex items-center justify-between gap-6">
            <dt className="text-ink-secondary flex items-center gap-1.5">
              {color && (
                <span
                  aria-hidden
                  className="size-2 rounded-full"
                  style={{ backgroundColor: color }}
                />
              )}
              {label}
            </dt>
            <dd className="font-medium tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export const AXIS_TEXT = { fill: "var(--color-ink-secondary)", fontSize: 12 };
export const axisTitle = (value: string, side: "x" | "left" | "right") => ({
  value,
  fill: "var(--color-ink-secondary)",
  fontSize: 12,
  ...(side === "x"
    ? { position: "insideBottom" as const, offset: -4 }
    : {
        angle: side === "left" ? -90 : 90,
        position: side === "left" ? ("insideLeft" as const) : ("insideRight" as const),
        style: { textAnchor: "middle" as const },
      }),
});
