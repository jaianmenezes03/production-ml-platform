// Adapted from Tremor CategoryBar v0.0.3, Apache-2.0, see LICENSE. It uses the tokens of the
// console, writes the share inside each part and has no marker.
import { cn } from "@/lib/cn";

export interface Category {
  label: string;
  value: number;
  className: string;
}

export function CategoryBar({
  categories,
  format,
}: {
  categories: Category[];
  format: (value: number, total: number) => string;
}) {
  const total = categories.reduce((sum, { value }) => sum + value, 0);
  return (
    <div aria-hidden className="flex h-10 w-full gap-0.5 overflow-hidden rounded-lg">
      {categories
        .filter(({ value }) => value > 0)
        .map(({ label, value, className }) => (
          <div
            key={label}
            className={cn(
              "flex min-w-0 items-center justify-center overflow-hidden text-xs font-medium tabular-nums",
              className,
            )}
            style={{ width: `${(value / total) * 100}%` }}
          >
            {value / total >= 0.08 && format(value, total)}
          </div>
        ))}
    </div>
  );
}
