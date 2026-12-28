import { useId, type ReactNode } from "react";
import { cn } from "@/lib/cn";

/** The surface of everything that stands on the page. */
export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <div
      className={cn(
        "border-grid bg-panel shadow-card min-w-0 rounded-xl border p-4 sm:p-5",
        className,
      )}
    >
      {children}
    </div>
  );
}

export function Panel({
  title,
  badge,
  description,
  action,
  className,
  children,
}: {
  title: string;
  badge?: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  const heading = useId();
  return (
    <section
      aria-labelledby={heading}
      className={cn(
        "border-grid bg-panel shadow-card flex min-w-0 flex-col rounded-xl border",
        className,
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3 px-4 pt-4 sm:px-5">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <h2 id={heading} className="text-base font-semibold tracking-tight">
              {title}
            </h2>
            {badge}
          </div>
          {description && (
            <p className="text-ink-secondary mt-0.5 max-w-prose text-[0.8125rem]">{description}</p>
          )}
        </div>
        {action}
      </div>
      <div className="min-w-0 flex-1 p-4 sm:p-5">{children}</div>
    </section>
  );
}
