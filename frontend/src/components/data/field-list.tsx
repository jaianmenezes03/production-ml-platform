import type { ReactNode } from "react";

export interface Field {
  label: string;
  value: ReactNode;
}

export function FieldList({ fields }: { fields: Field[] }) {
  return (
    <dl className="grid gap-x-8 gap-y-4 sm:grid-cols-2 xl:grid-cols-3">
      {fields.map(({ label, value }) => (
        <div key={label} className="min-w-0">
          <dt className="text-ink-secondary text-xs">{label}</dt>
          <dd className="mt-1 font-medium break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
