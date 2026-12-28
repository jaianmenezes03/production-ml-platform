import type { ReactNode } from "react";
import { Link, type To } from "react-router";
import { cn } from "@/lib/cn";

export interface TabItem {
  to: To;
  label: ReactNode;
  active: boolean;
}

/** Each view has its own address, so these are links. */
export function TabLinks({ label, tabs }: { label: string; tabs: TabItem[] }) {
  return (
    <nav aria-label={label} className="border-grid mb-4 overflow-x-auto border-b">
      <ul className="flex gap-1">
        {tabs.map(({ to, label: name, active }, index) => (
          <li key={index}>
            <Link
              to={to}
              preventScrollReset
              {...(active && { "aria-current": "page" })}
              className={cn(
                "flex min-h-10 items-center rounded-t-lg border-b-2 px-4 whitespace-nowrap -outline-offset-2",
                active
                  ? "border-link bg-accent-soft text-link font-medium"
                  : "text-ink-secondary hover:text-ink border-transparent",
              )}
            >
              {name}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
