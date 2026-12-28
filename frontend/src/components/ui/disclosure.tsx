import { ChevronDown, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

export function Disclosure({
  icon: Icon,
  title,
  note,
  children,
}: {
  icon: LucideIcon;
  title: string;
  note: string;
  children: ReactNode;
}) {
  return (
    <details className="group border-grid rounded-lg border">
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-3 px-3.5">
        <Icon className="size-4 shrink-0" aria-hidden />
        <span className="flex-1">
          <span className="font-medium">{title}</span>{" "}
          <span className="text-ink-secondary text-[0.8125rem]">{note}</span>
        </span>
        <ChevronDown className="size-4 shrink-0 group-open:rotate-180" aria-hidden />
      </summary>
      <div className="border-grid border-t px-3.5 py-3 text-[0.8125rem]">{children}</div>
    </details>
  );
}
