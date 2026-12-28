import type { ReactNode } from "react";
import { EmptyState } from "@/components/feedback/states";
import { GROUPS, modelLabel, variantLabel } from "@/evidence/labels";
import type { EvaluationGroup, History } from "@/evidence/schema";
import { MAIN_TRAINING, useRunFilters, variantKey } from "./run-filters";
import { RunTable } from "./run-table";

function Filter({
  label,
  value,
  onChange,
  children,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  children: ReactNode;
}) {
  return (
    <label className="block w-full sm:w-auto">
      <span className="text-ink-secondary mb-1 block">{label}</span>
      <select
        className="border-ink-secondary bg-panel min-h-10 w-full rounded-md border px-3 sm:max-w-80"
        value={value}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      >
        {children}
      </select>
    </label>
  );
}

const unique = (values: string[]): string[] => [...new Set(values)];

export function RunComparison({ history }: { history: History }) {
  const { filters, change } = useRunFilters(history.runs);
  const runs = history.runs.filter(
    (run) =>
      (filters.model === undefined || run.model === filters.model) &&
      (filters.variant === undefined || variantKey(run.variant) === filters.variant),
  );
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-4">
        <Filter
          label="Measured on"
          value={filters.group}
          onChange={(value) => {
            change("group", value);
          }}
        >
          {(Object.keys(GROUPS) as EvaluationGroup[]).map((group) => (
            <option key={group} value={group}>
              {GROUPS[group]}
            </option>
          ))}
        </Filter>
        <Filter
          label="Model"
          value={filters.model ?? ""}
          onChange={(value) => {
            change("model", value);
          }}
        >
          <option value="">All models</option>
          {unique(history.runs.map((run) => run.model)).map((model) => (
            <option key={model} value={model}>
              {modelLabel(model)}
            </option>
          ))}
        </Filter>
        <Filter
          label="Variant"
          value={filters.variant ?? ""}
          onChange={(value) => {
            change("variant", value);
          }}
        >
          <option value="">All variants</option>
          {unique(history.runs.map((run) => variantKey(run.variant))).map((variant) => (
            <option key={variant} value={variant}>
              {variantLabel(variant === MAIN_TRAINING ? null : variant)}
            </option>
          ))}
        </Filter>
      </div>
      <p role="status" className="text-ink-secondary">
        {runs.length} of {history.runs.length} runs
      </p>
      {runs.length === 0 ? (
        <EmptyState title="No run has this model and this variant">
          <p>Choose another combination.</p>
        </EmptyState>
      ) : (
        <RunTable
          runs={runs}
          filters={filters}
          onSort={(value) => {
            change("sort", value);
          }}
        />
      )}
    </div>
  );
}
