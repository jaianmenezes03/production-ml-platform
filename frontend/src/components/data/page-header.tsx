import type { ReactNode } from "react";

export function PageHeader({
  title,
  description,
  badges,
  children,
}: {
  title: string;
  description?: ReactNode;
  badges?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="mb-5 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <title>{`${title} · Fraud platform console`}</title>
      <div className="flex min-w-0 gap-3">
        <span
          aria-hidden
          className="bg-series-other mt-1 h-7 w-1.5 shrink-0 -skew-x-12 rounded-[2px]"
        />
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <h1 className="text-2xl font-semibold tracking-tight sm:text-[1.625rem]">{title}</h1>
            {badges}
          </div>
          {description && <p className="text-ink-secondary mt-1 max-w-prose">{description}</p>}
        </div>
      </div>
      {children}
    </header>
  );
}
