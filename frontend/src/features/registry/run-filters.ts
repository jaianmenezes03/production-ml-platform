import { useSearchParams } from "react-router";
import type { EvaluationGroup, History } from "@/evidence/schema";

/** In the address, so that a view can be shared. The main training has no variant. */
export const MAIN_TRAINING = "main";
export const SORT_COLUMNS = ["started", "pr_auc", "cost"] as const;
export type SortColumn = (typeof SORT_COLUMNS)[number];
const GROUP_NAMES: EvaluationGroup[] = ["validation", "validation_mixed_cards", "test"];

export interface RunFilters {
  model: string | undefined;
  variant: string | undefined;
  group: EvaluationGroup;
  sort: SortColumn;
  descending: boolean;
}

export const variantKey = (variant: string | null): string => variant ?? MAIN_TRAINING;

export function useRunFilters(runs: History["runs"]) {
  const [search, setSearch] = useSearchParams();
  // A value that no run has is ignored, so an old link never gives an empty page.
  const model = runs.find((run) => run.model === search.get("model"))?.model;
  const variant = runs.find((run) => variantKey(run.variant) === search.get("variant"));
  const sort = search.get("sort") ?? "";
  const filters: RunFilters = {
    model,
    variant: variant && variantKey(variant.variant),
    group: GROUP_NAMES.find((name) => name === search.get("group")) ?? "validation",
    sort: SORT_COLUMNS.find((name) => name === sort.replace(/^-/, "")) ?? "started",
    descending: sort === "" || sort.startsWith("-"),
  };
  const change = (name: string, value: string) => {
    setSearch(
      (current) => {
        const next = new URLSearchParams(current);
        if (value === "") next.delete(name);
        else next.set(name, value);
        return next;
      },
      { replace: true, preventScrollReset: true },
    );
  };
  return { filters, change };
}
