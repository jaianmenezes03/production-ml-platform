import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

export interface Origin {
  icon: LucideIcon;
  label: string;
  value: ReactNode;
}

/** Where the numbers of a page come from, in one line at its end. */
export function IntegrityStrip({ label, origins }: { label: string; origins: Origin[] }) {
  return (
    <dl
      aria-label={label}
      className="border-grid mt-5 flex flex-wrap gap-x-8 gap-y-3 border-t pt-4 text-[0.8125rem]"
    >
      {origins.map(({ icon: Icon, label: name, value }) => (
        <div key={name} className="flex min-w-0 items-center gap-2">
          <Icon className="text-link size-4 shrink-0" aria-hidden />
          <dt className="text-ink-secondary">{name}</dt>
          <dd className="min-w-0 truncate font-medium">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
