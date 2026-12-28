import type { ComponentProps } from "react";
import { cn } from "@/lib/cn";

/**
 * A wide table scrolls inside its own area, which the keyboard can also reach. Being relative keeps
 * the hidden text of its links inside too, or the whole page would get wider.
 */
export function Table({ label, className, ...props }: ComponentProps<"table"> & { label: string }) {
  return (
    <div role="region" aria-label={label} tabIndex={0} className="relative overflow-x-auto">
      <table className={cn("w-full text-left tabular-nums", className)} {...props} />
    </div>
  );
}

export function TableHead({ className, ...props }: ComponentProps<"th">) {
  return (
    <th
      scope="col"
      className={cn(
        "border-grid text-ink-secondary border-b px-3 py-2 font-medium whitespace-nowrap first:pl-0 last:pr-0",
        className,
      )}
      {...props}
    />
  );
}

const CELL = "border-grid border-b px-3 py-2 align-top first:pl-0 last:pr-0";

export function TableCell({ className, ...props }: ComponentProps<"td">) {
  return <td className={cn(CELL, className)} {...props} />;
}

/** The cell that names its row. */
export function TableRowHead({ className, ...props }: ComponentProps<"th">) {
  return <th scope="row" className={cn(CELL, "font-medium", className)} {...props} />;
}
