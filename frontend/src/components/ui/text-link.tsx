import { ArrowSquareOutIcon } from "@phosphor-icons/react/dist/csr/ArrowSquareOut";
import type { ComponentProps } from "react";
import { Link } from "react-router";
import { cn } from "@/lib/cn";

const STYLE = "text-link underline underline-offset-2 hover:no-underline";

export function TextLink({ className, ...props }: ComponentProps<typeof Link>) {
  return <Link className={cn(STYLE, className)} {...props} />;
}

export function ExternalLink({ className, children, ...props }: ComponentProps<"a">) {
  return (
    <a
      className={cn(STYLE, "inline-flex items-center gap-1", className)}
      target="_blank"
      rel="noreferrer"
      {...props}
    >
      {children}
      <ArrowSquareOutIcon weight="duotone" aria-hidden />
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}
