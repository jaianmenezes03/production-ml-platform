// Adapted from Tremor ProgressBar v0.0.3, Apache-2.0, see LICENSE. The number always stands beside
// it, so it is hidden from a screen reader. A small value keeps its real length.
import { cn } from "@/lib/cn";

export function ProgressBar({
  value,
  max,
  className = "bg-series",
}: {
  value: number;
  max: number;
  className?: string;
}) {
  return (
    <span aria-hidden className="bg-subtle block h-2.5 w-full overflow-hidden rounded-full">
      <span
        className={cn("block h-full rounded-full", className)}
        style={{ width: `${Math.min(1, value / max) * 100}%` }}
      />
    </span>
  );
}
