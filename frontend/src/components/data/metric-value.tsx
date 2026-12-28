import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

/** A value that nobody measured is said in words, because a zero would be a result. */
export function NotMeasured({ children = "Not measured" }: { children?: ReactNode }) {
  return <span className="text-ink-secondary font-sans italic">{children}</span>;
}

/** The number of a result, a cost or a threshold, with digits of the same width. */
export function Figure({ children }: { children: ReactNode }) {
  return <span className="font-mono tabular-nums">{children}</span>;
}

export function MetricTile({
  label,
  value,
  note,
  main = false,
}: {
  label: string;
  value: ReactNode;
  note: ReactNode;
  /** The results that the page is about. */
  main?: boolean;
}) {
  return (
    <div className="border-grid bg-panel shadow-card flex min-w-0 flex-col rounded-lg border p-4 sm:px-5">
      <dt className="text-ink-secondary text-[0.8125rem] font-medium">{label}</dt>
      <dd
        className={cn(
          "mt-2 font-mono font-semibold tracking-tight tabular-nums",
          main ? "text-3xl" : "text-xl",
        )}
      >
        {value}
      </dd>
      <dd className="text-ink-secondary mt-1 text-xs">{note}</dd>
    </div>
  );
}
