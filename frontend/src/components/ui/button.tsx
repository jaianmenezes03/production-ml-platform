import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/cn";

const buttonVariants = cva(
  "inline-flex min-h-10 cursor-pointer items-center justify-center gap-2 rounded-md px-3 font-medium disabled:cursor-default disabled:opacity-60",
  {
    variants: {
      variant: {
        outline: "border-ink-secondary bg-panel hover:bg-page border",
        ghost: "hover:bg-grid",
      },
      size: { default: "", icon: "min-w-10 px-0" },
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
