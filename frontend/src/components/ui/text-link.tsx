import { ArrowUpRight } from "lucide-react";
import type { ComponentProps } from "react";
import { Link } from "react-router";
import { cn } from "@/lib/cn";

const STYLE = "text-link decoration-link/35 underline underline-offset-3 hover:decoration-link";

export function TextLink({ className, ...props }: ComponentProps<typeof Link>) {
  return <Link className={cn(STYLE, className)} {...props} />;
}

export function ExternalLink({ className, children, ...props }: ComponentProps<"a">) {
  return (
    <a
      className={cn(STYLE, "inline-flex items-center gap-0.5", className)}
      target="_blank"
      rel="noreferrer"
      {...props}
    >
      {children}
      <ArrowUpRight className="size-3.5 shrink-0" aria-hidden />
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}
