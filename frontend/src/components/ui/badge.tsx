import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/cn";

const badgeVariants = cva(
  "inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
  {
    variants: {
      tone: {
        neutral: "border-grid bg-subtle text-ink-secondary",
        accent: "border-link/20 bg-accent-soft text-link",
        rose: "border-rose/20 bg-rose-soft text-rose",
        passed: "border-passed/25 bg-passed-soft text-passed",
        blocked: "border-blocked/25 bg-blocked-soft text-blocked",
        attention: "border-attention/25 bg-attention-soft text-attention",
      },
    },
    defaultVariants: { tone: "neutral" },
  },
);

/** The dot only repeats the color. The word always gives the state. */
export function Badge({
  className,
  tone,
  dot = false,
  children,
  ...props
}: ComponentProps<"span"> & VariantProps<typeof badgeVariants> & { dot?: boolean }) {
  return (
    <span className={cn(badgeVariants({ tone }), className)} {...props}>
      {dot && <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-current" />}
      {children}
    </span>
  );
}
