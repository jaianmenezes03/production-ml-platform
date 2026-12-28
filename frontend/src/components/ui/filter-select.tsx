import type { ReactNode } from "react";
import { Select } from "./field";

/** A choice that changes what the page shows, and usually goes to its address. */
export function FilterSelect({
  label,
  value,
  onChange,
  options,
  className,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: { value: string; label: string }[];
  className?: string;
}): ReactNode {
  return (
    <label className={className ?? "block w-full min-w-0 sm:w-auto sm:min-w-44"}>
      <span className="text-ink-secondary mb-1 block text-xs font-medium">{label}</span>
      <Select
        value={value}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </Select>
    </label>
  );
}
