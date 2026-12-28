import type { ComponentProps } from "react";
import { cn } from "@/lib/cn";

/**
 * It reaches the edges of its card. A wide table scrolls inside its own area, which the keyboard
 * can also reach. Being relative keeps the hidden text of its links inside too, or the whole page
 * would get wider.
 */
export function Table({ label, className, ...props }: ComponentProps<"table"> & { label: string }) {
  return (
    <div
      role="region"
      aria-label={`${label}, table`}
      tabIndex={0}
      className="border-grid relative -mx-4 -mb-4 overflow-x-auto rounded-b-lg not-first:border-t first:-mt-4 focus-visible:-outline-offset-2 sm:-mx-5 sm:-mb-5 sm:first:-mt-5"
    >
      <table
        className={cn(
          "w-full text-left text-[0.8125rem] tabular-nums [&_tbody>tr]:hover:bg-page [&_tbody>tr:last-child>*]:border-b-0",
          className,
        )}
        {...props}
      />
    </div>
  );
}

const EDGES = "px-3 first:pl-4 last:pr-4 sm:first:pl-5 sm:last:pr-5";

/** Numbers stand on the right, so that their digits line up. */
const NUMERIC = "text-right font-mono whitespace-nowrap";

export function TableHead({
  className,
  numeric = false,
  ...props
}: ComponentProps<"th"> & { numeric?: boolean }) {
  return (
    <th
      scope="col"
      className={cn(
        "border-grid bg-page text-ink-secondary h-9 border-b text-xs font-medium whitespace-nowrap",
        EDGES,
        numeric && "text-right",
        className,
      )}
      {...props}
    />
  );
}

const CELL = cn("border-grid border-b py-2.5 align-baseline", EDGES);

export function TableCell({
  className,
  numeric = false,
  ...props
}: ComponentProps<"td"> & { numeric?: boolean }) {
  return <td className={cn(CELL, numeric && NUMERIC, className)} {...props} />;
}

/** The cell that names its row. */
export function TableRowHead({ className, ...props }: ComponentProps<"th">) {
  return <th scope="row" className={cn(CELL, "font-medium", className)} {...props} />;
}
