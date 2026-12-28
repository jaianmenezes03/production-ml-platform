import { useId, type ReactNode } from "react";
import { cn } from "@/lib/cn";

export function Panel({
  title,
  description,
  className,
  children,
}: {
  title: string;
  description?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  const heading = useId();
  return (
    <section
      aria-labelledby={heading}
      className={cn("border-grid bg-panel min-w-0 rounded-lg border p-4 sm:p-5", className)}
    >
      <h2 id={heading} className="text-base font-semibold">
        {title}
      </h2>
      {description && <p className="text-ink-secondary mt-1 max-w-prose">{description}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}
