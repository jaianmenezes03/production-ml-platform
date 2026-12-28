import { ChevronDown } from "lucide-react";
import type { ReactNode } from "react";
import { EmptyState } from "@/components/feedback/states";
import { Card } from "@/components/ui/panel";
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
      <span className="text-ink-secondary mb-1 block text-xs">{label}</span>
      <span className="relative block">
        <select
          className="border-control bg-panel shadow-card hover:bg-subtle min-h-10 w-full cursor-pointer appearance-none truncate rounded-md border pr-8 pl-2.5 text-[0.8125rem] sm:max-w-64 lg:min-h-8"
          value={value}
          onChange={(event) => {
            onChange(event.target.value);
          }}
        >
          {children}
        </select>
        <ChevronDown
          className="text-ink-secondary pointer-events-none absolute inset-y-0 right-2.5 my-auto size-4"
          aria-hidden
        />
      </span>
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
    <Card>
      <div className="mb-4 flex flex-wrap items-end gap-3">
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
        <p role="status" className="text-ink-secondary text-xs tabular-nums sm:ml-auto lg:pb-2">
          {runs.length} of {history.runs.length} runs
        </p>
      </div>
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
    </Card>
  );
}
