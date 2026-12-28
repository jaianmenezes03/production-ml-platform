import type { ReactNode } from "react";

/** A value that nobody measured is said in words, because a zero would be a result. */
export function NotMeasured({ children = "Not measured" }: { children?: ReactNode }) {
  return <span className="text-ink-secondary italic">{children}</span>;
}

export function MetricTile({
  label,
  value,
  note,
}: {
  label: string;
  value: ReactNode;
  note: ReactNode;
}) {
  return (
    <div className="border-grid bg-panel min-w-0 rounded-lg border p-4">
      <dt className="text-ink-secondary">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tabular-nums">{value}</dd>
      <dd className="text-ink-secondary mt-1">{note}</dd>
    </div>
  );
}
