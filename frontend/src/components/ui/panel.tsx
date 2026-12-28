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
  description,
  action,
  children,
}: {
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
}) {
  const heading = useId();
  return (
    <section
      aria-labelledby={heading}
      className="border-grid bg-panel shadow-card min-w-0 rounded-xl border"
    >
      <div className="border-grid flex flex-wrap items-center justify-between gap-x-6 gap-y-3 border-b px-4 py-3 sm:px-5">
        <div className="min-w-0">
          <h2 id={heading} className="text-[1.0625rem] font-semibold">
            {title}
          </h2>
          {description && (
            <p className="text-ink-secondary mt-0.5 max-w-prose text-[0.8125rem]">{description}</p>
          )}
        </div>
        {action}
      </div>
      <div className="p-4 sm:p-5">{children}</div>
    </section>
  );
}
