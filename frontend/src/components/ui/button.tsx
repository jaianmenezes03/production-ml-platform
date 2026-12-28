import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/cn";

const buttonVariants = cva(
  "inline-flex min-h-10 cursor-pointer items-center justify-center gap-2 rounded-md px-3 font-medium transition-colors disabled:cursor-default disabled:opacity-60 lg:min-h-8",
  {
    variants: {
      variant: {
        outline: "border-control bg-panel shadow-card hover:bg-subtle border",
        ghost: "text-ink-secondary hover:bg-subtle hover:text-ink",
      },
      size: { default: "", icon: "min-w-10 px-0 lg:min-w-8" },
    },
    defaultVariants: { variant: "outline", size: "default" },
  },
);

export function Button({
  className,
  variant,
  size,
  ...props
}: ComponentProps<"button"> & VariantProps<typeof buttonVariants>) {
  return (
    <button type="button" className={cn(buttonVariants({ variant, size }), className)} {...props} />
  );
}
